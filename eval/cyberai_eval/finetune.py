"""Feature 24: fine-tune a small model to grade answers and write follow-up questions.

Pipeline (each step writes to ``eval/data/finetune/`` or ``--work``):

1. ``teacher``: a larger local model (Qwen2.5-7B-Instruct, GGUF, Apache-2.0)
   writes realistic answers for every control in the questionnaire, four per
   call (one per label), each with a maturity level, the gap and the follow-up
   question an assessor should ask. Different calls use different personas so
   the wording varies.
2. ``check``: the teacher grades each of its own answers again, blind to the
   label it was asked to write. Examples where the two disagree are dropped.
   No person checked these examples (see eval/README.md).
3. ``build``: training examples = the teacher's checked examples + the tuning
   split's template answers (labels known by construction; their gap and
   follow-up are borrowed from a teacher example for the same control and
   label). The hand-written held-out answers are never used for training.
4. ``train``: LoRA on Qwen2.5-0.5B-Instruct with PyTorch on CPU. QLoRA's
   4-bit training needs a GPU (bitsandbytes); this runs in full precision with
   LoRA adapters, then merges them into the model.
5. ``export`` (optional, not part of the measured run): convert the merged model
   to GGUF with llama.cpp's converter so the API's llama.cpp grader can load it
   (``GRADER_MODEL_PATH``).
6. ``evaluate``: on the 118 hand-written held-out answers, compare the base
   0.5B model, the fine-tuned 0.5B model, the grader in production
   (Qwen2.5-1.5B, few-shot) and the 7B teacher: accuracy, macro F1, Cohen's
   kappa, maturity error, valid output, latency, size and memory.

    python -m cyberai_eval.finetune teacher check build
    python -m cyberai_eval.finetune train --work /path/to/work
    python -m cyberai_eval.finetune evaluate --work /path/to/work --out reports/finetune.json
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import statistics
import time
from collections import Counter
from pathlib import Path

from cyberai_eval.answers import load_answers
from cyberai_eval.paths import ANSWERS_PATH, HELDOUT_ANSWERS_PATH
from cyberai_eval.systems import API_DIR  # noqa: F401  (puts the API on sys.path)

DATA = Path(__file__).resolve().parents[1] / "data" / "finetune"
LABELS = ("yes", "partial", "no", "unknown")
TEACHER = ("Qwen/Qwen2.5-7B-Instruct-GGUF", "qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf")
STUDENT = "Qwen/Qwen2.5-0.5B-Instruct"
PERSONAS = (
    "a terse IT administrator at a 50-person accounting firm",
    "a formal compliance manager at a regional hospital",
    "a casual engineer at a software start-up who names the products they use",
    "a non-technical office manager at a small charity",
    "a security lead at a university, precise about scope and exceptions",
    "a busy operations director at a logistics company who answers in one breath",
)


def student_messages(question: str, answer: str) -> list[dict]:
    """The production prompt of the fine-tuned grader (``GRADER_PROMPT=finetuned``)."""
    from app.services.grading import local_llm

    return local_llm.student_messages(question, answer)


def parse_output(raw: str) -> dict | None:
    """The first JSON object in a reply, if it has a valid label (and maturity)."""
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or data.get("label") not in LABELS:
        return None
    mat = data.get("maturity")
    if mat is not None and not (isinstance(mat, int) and 0 <= mat <= 5):
        data["maturity"] = None
    return data


def bare_label(raw: str) -> dict | None:
    """A reply that is only a label ("no", "Partial.") — not valid output, but shows what the model meant."""
    m = re.fullmatch(r"\W*(yes|partial|no|unknown)\W*", raw.strip().lower())
    return {"label": m.group(1), "maturity": None} if m else None


# ------------------------------------------------------------------ 1-2. teacher data


def _teacher():
    from llama_cpp import Llama

    return Llama.from_pretrained(
        repo_id=TEACHER[0],
        filename=TEACHER[1],
        additional_files=[TEACHER[1].replace("00001-of", "00002-of")],
        cache_dir=os.environ.get("MODEL_CACHE_DIR"),
        n_ctx=4096,
        n_threads=int(os.environ.get("TEACHER_THREADS", "4")),
        verbose=False,
    )


_EXAMPLE = {
    "type": "object",
    "properties": {
        "label": {"type": "string", "enum": list(LABELS)},
        "answer": {"type": "string"},
        "maturity": {"type": ["integer", "null"], "minimum": 0, "maximum": 5},
        "gap": {"type": "string"},
        "follow_up": {"type": "string"},
    },
    "required": ["label", "answer", "maturity", "gap", "follow_up"],
}
TEACHER_SCHEMA = {
    "type": "object",
    "properties": {"examples": {"type": "array", "items": _EXAMPLE, "minItems": 4, "maxItems": 4}},
    "required": ["examples"],
}


def teacher(per_control: int = 2, seed: int = 24) -> list[dict]:
    """The teacher writes four answers (one per label) per call; ``per_control`` calls per control."""
    rng = random.Random(seed)
    controls = {}
    for r in load_answers(ANSWERS_PATH):
        controls.setdefault(r["control_id"], r["question"])
    llm = _teacher()
    out_path = DATA / "teacher_raw.jsonl"
    DATA.mkdir(parents=True, exist_ok=True)
    done = (
        {(json.loads(x)["control_id"], json.loads(x)["call"]) for x in out_path.open()} if out_path.exists() else set()
    )
    with out_path.open("a") as f:
        for cid, q in sorted(controls.items()):
            personas = rng.sample(PERSONAS, per_control)
            for call, persona in enumerate(personas):
                if (cid, call) in done:
                    continue
                prompt = (
                    f"Control question: {q}\n\n"
                    f"Write four different answers that {persona} might give to this question: one where the "
                    "control is fully in place (label yes), one where it is only partly in place (partial), one "
                    "where it is not in place (no), and one where they do not know (unknown). Make each answer "
                    "1-3 sentences, specific and realistic, in that person's voice. Do not use the words yes, "
                    "partial or partially as a verdict.\n"
                    "For each also give: maturity (0 absent, 1 ad hoc or only planned, 2 partly implemented, "
                    "3 defined and in place, 4 measured, reviewed or audited, 5 continuously improved; null "
                    "for unknown), gap (one sentence on what is missing; empty string when nothing is) and "
                    "follow_up (the single most useful question an assessor should ask next)."
                )
                started = time.perf_counter()
                res = llm.create_chat_completion(
                    messages=[
                        {
                            "role": "system",
                            "content": "You write realistic, varied training data for a cybersecurity assessment tool.",
                        },
                        {"role": "user", "content": prompt},
                    ],
                    response_format={"type": "json_object", "schema": TEACHER_SCHEMA},
                    temperature=0.8,
                    seed=rng.randrange(2**31),
                    max_tokens=900,
                )
                try:
                    examples = json.loads(res["choices"][0]["message"]["content"])["examples"]
                except (json.JSONDecodeError, KeyError):
                    examples = []
                for e in examples:
                    row = {"control_id": cid, "question": q, "call": call, "persona": persona, **e}
                    f.write(json.dumps(row) + "\n")
                f.flush()
                print(cid, call, len(examples), f"{time.perf_counter() - started:.0f}s", flush=True)
    return [json.loads(x) for x in out_path.open()]


def check() -> dict:
    """The teacher re-grades each of its answers blind (the production grader's prompt); keep agreements."""
    from app.services.grading import local_llm

    llm = _teacher()
    rows = [json.loads(x) for x in (DATA / "teacher_raw.jsonl").open()]
    kept, agree = [], Counter()
    schema = {
        "type": "object",
        "properties": {
            "label": {"type": "string", "enum": list(LABELS)},
            "maturity": {"type": ["integer", "null"]},
            "reason": {"type": "string"},
        },
        "required": ["label", "maturity", "reason"],
    }
    for r in rows:
        res = llm.create_chat_completion(
            messages=local_llm._messages(r["question"], r["answer"]),
            response_format={"type": "json_object", "schema": schema},
            temperature=0.0,
            max_tokens=120,
        )
        try:
            blind = json.loads(res["choices"][0]["message"]["content"])["label"]
        except (json.JSONDecodeError, KeyError):
            blind = None
        ok = blind == r["label"]
        agree[(r["label"], ok)] += 1
        if ok:
            kept.append(r)
    with (DATA / "teacher.jsonl").open("w") as f:
        for r in kept:
            f.write(
                json.dumps(
                    {
                        k: r[k]
                        for k in (
                            "control_id",
                            "question",
                            "answer",
                            "label",
                            "maturity",
                            "gap",
                            "follow_up",
                            "persona",
                        )
                    }
                )
                + "\n"
            )
    stats = {
        "generated": len(rows),
        "kept": len(kept),
        "agreement_by_label": {
            lab: agree[(lab, True)] / max(1, agree[(lab, True)] + agree[(lab, False)]) for lab in LABELS
        },
    }
    (DATA / "teacher_check.json").write_text(json.dumps(stats, indent=2) + "\n")
    print(stats)
    return stats


MATURITY = {"yes": 3, "partial": 2, "no": 0}
OVERRIDE_WEIGHT = 3  # an answer a reviewer corrected is repeated: it is what the grader got wrong


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def _borrow() -> dict[tuple[str, str], dict]:
    """A teacher-written gap and follow-up per (control, label), for examples that come with a label only."""
    borrow: dict[tuple[str, str], dict] = {}
    for r in (json.loads(x) for x in (DATA / "teacher.jsonl").open()):
        borrow.setdefault((r["control_id"], r["label"]), r)
    return borrow


def reviewed_examples(path: Path, exclude: list[dict] | None = None, weight: int = OVERRIDE_WEIGHT) -> list[dict]:
    """Feature 37: reviewers' decisions (GET /review/labelled.jsonl) as training examples.

    The label is the reviewer's final label. Overridden grades are repeated ``weight`` times. Answers that
    are also in an evaluation set (``exclude``, by default the held-out answers) are dropped, so a model is
    never trained on what it is scored on. Unknown labels (injection-flagged answers) are left out.
    """
    exclude = load_answers(HELDOUT_ANSWERS_PATH) if exclude is None else exclude
    blocked = {_norm(r["answer"]) for r in exclude}
    borrow = _borrow()
    out = []
    for r in (json.loads(x) for x in path.open() if x.strip()):
        if r["label"] not in ("yes", "partial", "no") or _norm(r["answer"]) in blocked:
            continue
        b = borrow.get((r["control_id"], r["label"]), {})
        overridden = r.get("decision") == "overridden"
        example = {
            "question": r["question"],
            "answer": r["answer"],
            "label": r["label"],
            "maturity": r.get("maturity") if r.get("maturity") is not None else b.get("maturity", MATURITY[r["label"]]),
            "gap": b.get("gap", "") if r["label"] != "yes" else "",
            "follow_up": b.get("follow_up", "") if r["label"] != "yes" else "",
            "source": "reviewed-override" if overridden else "reviewed-accepted",
        }
        out += [example] * (weight if overridden else 1)
    return out


def build(seed: int = 24, reviewed: Path | None = None) -> dict:
    teacher_rows = [json.loads(x) for x in (DATA / "teacher.jsonl").open()]
    borrow = _borrow()
    examples = []
    for r in teacher_rows:
        examples.append(
            {**{k: r[k] for k in ("question", "answer", "label", "maturity", "gap", "follow_up")}, "source": "teacher"}
        )
    for r in load_answers(ANSWERS_PATH):
        b = borrow.get((r["control_id"], r["label"]), {})
        examples.append(
            {
                "question": r["question"],
                "answer": r["answer"],
                "label": r["label"],
                "maturity": r["maturity"],
                "gap": b.get("gap", ""),
                "follow_up": b.get("follow_up", ""),
                "source": "template",
            }
        )
    random.Random(seed).shuffle(examples)
    n_val = max(20, len(examples) // 20)
    splits = {"val": examples[:n_val], "train": examples[n_val:]}
    if reviewed:  # reviewers' decisions go to training only; the validation set stays as it was
        splits["train"] += reviewed_examples(reviewed)
        random.Random(seed).shuffle(splits["train"])
    for name, rows in splits.items():
        with (DATA / f"{name}.jsonl").open("w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
    stats = {
        name: {"examples": len(rows), "by_source": Counter(r["source"] for r in rows)} for name, rows in splits.items()
    }
    print(stats)
    return stats


# ------------------------------------------------------------------ 3. training


def _target(r: dict) -> str:
    return json.dumps({"label": r["label"], "maturity": r["maturity"], "gap": r["gap"], "follow_up": r["follow_up"]})


def train(
    work: Path,
    epochs: float = 1.0,
    lr: float = 2e-4,
    rank: int = 16,
    max_len: int = 384,
    limit: int | None = None,
    base: str = STUDENT,
    rows: list[dict] | None = None,
) -> dict:
    """LoRA on ``base`` (the 0.5B model, or an earlier fine-tune's merged folder to continue from it, feature 37)
    with ``rows`` (default: data/finetune/train.jsonl)."""
    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer

    torch.manual_seed(24)
    torch.set_num_threads(int(os.environ.get("TRAIN_THREADS", str(os.cpu_count()))))
    cache = os.environ.get("HF_CACHE")
    tok = AutoTokenizer.from_pretrained(base, cache_dir=cache)
    model = AutoModelForCausalLM.from_pretrained(base, cache_dir=cache, torch_dtype=torch.float32)
    model = get_peft_model(
        model,
        LoraConfig(
            r=rank,
            lora_alpha=2 * rank,
            lora_dropout=0.05,
            target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
            task_type="CAUSAL_LM",
        ),
    )
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    if os.environ.get("TRAIN_CHECKPOINTING", "1") == "1":  # recompute activations: less memory, ~30% slower
        model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
        model.enable_input_require_grads()

    def encode(r: dict) -> tuple[list[int], list[int]]:
        prompt = tok.apply_chat_template(
            student_messages(r["question"], r["answer"]), tokenize=False, add_generation_prompt=True
        )
        p_ids = tok(prompt, add_special_tokens=False)["input_ids"]
        t_ids = tok(_target(r) + "<|im_end|>", add_special_tokens=False)["input_ids"]
        ids = (p_ids + t_ids)[:max_len]
        labels = ([-100] * len(p_ids) + t_ids)[:max_len]  # loss on the answer only
        return ids, labels

    rows = rows if rows is not None else [json.loads(x) for x in (DATA / "train.jsonl").open()]
    if os.environ.get("TRAIN_LONGEST_FIRST") == "1":  # memory check: the longest examples first
        rows.sort(key=lambda r: -len(r["question"] + r["answer"] + r["gap"] + r["follow_up"]))
    rows = rows[:limit]
    val = [json.loads(x) for x in (DATA / "val.jsonl").open()]
    data = [encode(r) for r in rows]
    val_data = [encode(r) for r in val]
    # Effective batch 16. The vocabulary is 152k tokens, so logits for 4 x 384 tokens alone take ~0.9 GB in
    # fp32 (more with the loss's copies); 4 x 4 ran out of 16 GB, 2 x 8 does not.
    micro = int(os.environ.get("TRAIN_MICRO_BATCH", "2"))
    accum = 16 // micro
    steps_per_epoch = (len(data) + micro * accum - 1) // (micro * accum)
    total_steps = max(1, int(steps_per_epoch * epochs))
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=lr, weight_decay=0.0)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / 10) * max(0.0, 1 - s / total_steps))

    def batch(items):
        n = max(len(i) for i, _ in items)
        pad = tok.pad_token_id or tok.eos_token_id
        ids = torch.tensor([i + [pad] * (n - len(i)) for i, _ in items])
        lab = torch.tensor([la + [-100] * (n - len(la)) for _, la in items])
        att = torch.tensor([[1] * len(i) + [0] * (n - len(i)) for i, _ in items])
        return ids, lab, att

    def val_loss() -> float:
        model.eval()
        losses = []
        with torch.no_grad():
            for k in range(0, len(val_data), 8):
                ids, lab, att = batch(val_data[k : k + 8])
                losses.append(model(input_ids=ids, attention_mask=att, labels=lab).loss.item())
        model.train()
        return statistics.mean(losses)

    log = {"examples": len(data), "trainable_parameters": trainable, "steps": total_steps, "val_loss": [val_loss()]}
    print(log, flush=True)
    rng = random.Random(24)
    order: list[int] = []
    started = time.perf_counter()
    model.train()
    for step in range(total_steps):
        for _ in range(accum):
            if len(order) < micro:
                order += rng.sample(range(len(data)), len(data))
            items = [data[order.pop()] for _ in range(micro)]
            ids, lab, att = batch(items)
            loss = model(input_ids=ids, attention_mask=att, labels=lab).loss / accum
            loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
        sched.step()
        opt.zero_grad()
        if (step + 1) % 10 == 0 or step + 1 == total_steps:
            el = time.perf_counter() - started
            print(
                f"step {step + 1}/{total_steps} loss {loss.item() * accum:.3f} {el / (step + 1):.1f}s/step", flush=True
            )
        if (step + 1) % max(1, total_steps // 4) == 0:
            log["val_loss"].append(val_loss())
            print("val_loss", log["val_loss"][-1], flush=True)
    log["train_seconds"] = round(time.perf_counter() - started)
    work.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(work / "adapter")
    merged = model.merge_and_unload()
    merged.save_pretrained(work / "merged", safe_serialization=True)
    tok.save_pretrained(work / "merged")
    (work / "train_log.json").write_text(json.dumps(log, indent=2) + "\n")
    print(log)
    return log


# ------------------------------------------------------------------ 4. export


def export(work: Path, converter: Path, outtype: str = "q8_0") -> Path:
    """Convert the merged model to GGUF with llama.cpp's ``convert_hf_to_gguf.py``."""
    import subprocess
    import sys

    out = work / f"cyberai-grader-0.5b-{outtype}.gguf"
    subprocess.run(
        [sys.executable, str(converter), str(work / "merged"), "--outfile", str(out), "--outtype", outtype], check=True
    )
    return out


# ------------------------------------------------------------------ 5. evaluation


def _macro_f1(y: list[str], p: list[str]) -> float:
    from cyberai_eval.metrics import precision_recall_f1

    return statistics.mean(precision_recall_f1([a == lab for a in y], [b == lab for b in p])["f1"] for lab in LABELS)


def _metrics(gold: list[dict], pred: list[dict | None], seconds: list[float]) -> dict:
    from cyberai_eval.metrics import cohen_kappa

    y = [g["label"] for g in gold]
    p = [x["label"] if x else "invalid" for x in pred]
    mat = [
        abs(x["maturity"] - g["maturity"])
        for g, x in zip(gold, pred, strict=True)
        if x and g["maturity"] is not None and x.get("maturity") is not None
    ]
    return {
        "answers": len(gold),
        "valid_output": sum(x is not None for x in pred) / len(pred),
        "accuracy": sum(a == b for a, b in zip(y, p, strict=True)) / len(y),
        "macro_f1": _macro_f1(y, p),
        "kappa": cohen_kappa(y, p),
        "maturity_mae": statistics.mean(mat) if mat else None,
        "with_follow_up": sum(bool(x and str(x.get("follow_up", "")).strip().endswith("?")) for x in pred) / len(pred),
        # Where a gap and a follow-up matter: answers the model itself grades below "yes".
        **_when_needed(pred),
        "seconds_median": round(statistics.median(seconds), 2),
        "seconds_p95": round(sorted(seconds)[int(0.95 * (len(seconds) - 1))], 2),
    }


def _when_needed(pred: list[dict | None]) -> dict:
    below = [x for x in pred if x and x["label"] != "yes"]
    if not below or not any("gap" in x for x in below):
        return {}
    return {
        "graded_below_yes": len(below),
        "follow_up_when_below_yes": sum(str(x.get("follow_up", "")).strip().endswith("?") for x in below) / len(below),
        "gap_when_below_yes": sum(bool(str(x.get("gap", "")).strip()) for x in below) / len(below),
    }


def _rss_mb() -> float:
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) / 1024
    return float("nan")


def eval_transformers(path: str, rows: list[dict]) -> dict:
    """Greedy decoding with transformers (base vs fine-tuned, same runtime, same prompt)."""
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    torch.set_num_threads(int(os.environ.get("EVAL_THREADS", "4")))
    cache = os.environ.get("HF_CACHE")
    tok = AutoTokenizer.from_pretrained(path, cache_dir=cache)
    model = AutoModelForCausalLM.from_pretrained(path, cache_dir=cache, torch_dtype=torch.float32).eval()
    preds, lenient, secs, samples = [], [], [], []
    for r in rows:
        prompt = tok.apply_chat_template(
            student_messages(r["question"], r["answer"]), tokenize=False, add_generation_prompt=True
        )
        ids = tok(prompt, return_tensors="pt")
        t = time.perf_counter()
        with torch.no_grad():
            out = model.generate(**ids, max_new_tokens=128, do_sample=False)
        secs.append(time.perf_counter() - t)
        raw = tok.decode(out[0][ids["input_ids"].shape[1] :], skip_special_tokens=True)
        preds.append(parse_output(raw))
        lenient.append(preds[-1] or bare_label(raw))
        if len(samples) < 5:
            samples.append({"answer": r["answer"], "gold": r["label"], "output": raw[:400]})
    return {
        **_metrics(rows, preds, secs),
        "accuracy_lenient": _metrics(rows, lenient, secs)["accuracy"],
        "samples": samples,
        "predictions": [p and p["label"] for p in preds],
    }


def eval_gguf(path: str, rows: list[dict], production_prompt: bool) -> dict:
    """llama.cpp, as deployed. ``production_prompt``: the production grader's few-shot prompt and schema."""
    from app.services.grading import local_llm
    from llama_cpp import Llama

    before = _rss_mb()
    llm = Llama(model_path=path, n_ctx=4096, n_threads=int(os.environ.get("EVAL_THREADS", "4")), verbose=False)
    rss = _rss_mb() - before
    preds, secs = [], []
    schema = local_llm.SCHEMA if production_prompt else local_llm.STUDENT_SCHEMA
    for r in rows:
        msgs = (
            local_llm._messages(r["question"], r["answer"])
            if production_prompt
            else student_messages(r["question"], r["answer"])
        )
        t = time.perf_counter()
        res = llm.create_chat_completion(
            messages=msgs, response_format={"type": "json_object", "schema": schema}, temperature=0.0, max_tokens=160
        )
        secs.append(time.perf_counter() - t)
        preds.append(parse_output(res["choices"][0]["message"]["content"]))
    return {
        **_metrics(rows, preds, secs),
        "file_mb": round(Path(path).stat().st_size / 2**20),
        "rss_mb": round(rss),
        "predictions": [p and p["label"] for p in preds],
    }


def _gguf_path(repo: str, filename: str, extra: list[str] | None = None) -> str:
    from huggingface_hub import hf_hub_download

    cache = os.environ.get("MODEL_CACHE_DIR")
    for f in extra or []:
        hf_hub_download(repo, f, cache_dir=cache)
    return hf_hub_download(repo, filename, cache_dir=cache)


def evaluate(work: Path, systems: list[str], limit: int | None) -> dict:
    rows = load_answers(HELDOUT_ANSWERS_PATH)[:limit]
    out: dict = {}
    if os.path.exists(work / "eval_partial.json"):
        out = json.loads((work / "eval_partial.json").read_text())
    for name in systems:
        if name in out:
            continue
        print("evaluating", name, flush=True)
        if name == "base-0.5b":
            out[name] = eval_transformers(STUDENT, rows)
        elif name == "finetuned-0.5b":
            out[name] = eval_transformers(str(work / "merged"), rows)
        elif name == "finetuned-0.5b-gguf":
            ggufs = sorted(work.glob("cyberai-grader-0.5b-*.gguf"))
            if not ggufs:
                print("skipping", name, "- no exported GGUF in", work, "(run the export step first)", flush=True)
                continue
            out[name] = eval_gguf(str(ggufs[0]), rows, production_prompt=False)
        elif name == "production-1.5b":
            path = _gguf_path("Qwen/Qwen2.5-1.5B-Instruct-GGUF", "qwen2.5-1.5b-instruct-q4_k_m.gguf")
            out[name] = eval_gguf(path, rows, production_prompt=True)
        elif name == "teacher-7b":
            path = _gguf_path(TEACHER[0], TEACHER[1], [TEACHER[1].replace("00001-of", "00002-of")])
            out[name] = eval_gguf(path, rows, production_prompt=True)
            out[name]["file_mb"] = round(2 * out[name]["file_mb"])  # approx.: two split files
        print(name, {k: v for k, v in out[name].items() if k not in ("predictions", "samples")}, flush=True)
        (work / "eval_partial.json").write_text(json.dumps(out, indent=2))
    return out


def to_markdown(r: dict) -> str:
    pct = lambda x: "n/a" if x is None else f"{x:.1%}"  # noqa: E731
    lines = [
        "# Fine-tuned grader (Qwen2.5-0.5B + LoRA)",
        "",
        f"Training examples: {r['data']['train']['examples']} ({dict(r['data']['train']['by_source'])}); "
        f"validation {r['data']['val']['examples']}. Teacher examples generated: {r['teacher']['generated']}, "
        f"kept after the blind re-grade: {r['teacher']['kept']}.",
        "",
        "## Held-out hand-written answers",
        "",
        "| Model | Accuracy | Accuracy, bare label accepted | Macro F1 | Cohen's kappa | Maturity error | "
        "Valid output | Follow-up question | Median s/answer | p95 | File | Memory |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for name, x in r["results"].items():
        mae = "n/a" if x["maturity_mae"] is None else f"{x['maturity_mae']:.2f}"
        # Constrained (GGUF) and fully valid outputs: nothing to relax, the two accuracies are the same.
        lenient = x.get("accuracy_lenient", x["accuracy"] if x["valid_output"] == 1 else None)
        lines.append(
            f"| {name} | {pct(x['accuracy'])} | {pct(lenient)} | {x['macro_f1']:.3f} | {x['kappa']:.3f} | {mae} | "
            f"{pct(x['valid_output'])} | {pct(x['with_follow_up'])} | {x['seconds_median']} | {x['seconds_p95']} | "
            f"{x.get('file_mb', 'n/a')} MB | {x.get('rss_mb', 'n/a')} MB |"
        )
    for name, x in r["results"].items():
        if "follow_up_when_below_yes" in x:
            lines += [
                "",
                f"{name}: of the {x['graded_below_yes']} answers it graded below yes, "
                f"{x['gap_when_below_yes']:.1%} got a gap and {x['follow_up_when_below_yes']:.1%} a follow-up question.",
            ]
    if "train" in r:
        t = r["train"]
        lines += [
            "",
            f"Training: {t['steps']} steps, {t['trainable_parameters']:,} trainable parameters (LoRA), "
            f"{t['train_seconds'] / 3600:.1f} h on CPU; validation loss {t['val_loss'][0]:.3f} -> {t['val_loss'][-1]:.3f}.",
        ]
    return "\n".join(lines) + "\n"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("steps", nargs="+", choices=("teacher", "check", "build", "train", "export", "evaluate"))
    p.add_argument("--work", type=Path, default=Path("finetune-work"))
    p.add_argument("--per-control", type=int, default=2)
    p.add_argument("--epochs", type=float, default=1.0)
    p.add_argument("--train-limit", type=int, default=None)
    p.add_argument("--converter", type=Path)
    p.add_argument("--systems", default="base-0.5b,finetuned-0.5b,production-1.5b,teacher-7b")
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--out", type=Path)
    p.add_argument("--track", action="store_true", help="log training and evaluation to MLflow (feature 36)")
    p.add_argument("--reviewed", type=Path, help="build: add reviewers' decisions (GET /review/labelled.jsonl)")
    p.add_argument("--base", default=STUDENT, help="train: continue from this model (e.g. an earlier merged folder)")
    p.add_argument("--lr", type=float, default=2e-4)
    a = p.parse_args()
    from cyberai_eval import tracking

    for step in a.steps:
        if step == "teacher":
            teacher(a.per_control)
        elif step == "check":
            check()
        elif step == "build":
            build(reviewed=a.reviewed)
        elif step == "train":
            params = {
                "epochs": a.epochs,
                "base": a.base,
                "lr": a.lr,
                "train_limit": a.train_limit,
                "train_data": tracking.file_hash(DATA / "train.jsonl"),
                "val_data": tracking.file_hash(DATA / "val.jsonl"),
            }
            with tracking.run("finetune train", params, {"kind": "training"}, flag=a.track) as active:
                train(a.work, epochs=a.epochs, limit=a.train_limit, base=a.base, lr=a.lr)
                if active is not None:
                    log = json.loads((a.work / "train_log.json").read_text())
                    import mlflow

                    for i, loss in enumerate(log.get("val_loss", [])):
                        mlflow.log_metric("val_loss", loss, step=i)
                    tracking.log_report({k: v for k, v in log.items() if k != "val_loss"}, [a.work / "train_log.json"])
        elif step == "export":
            export(a.work, a.converter)
        elif step == "evaluate":
            report = {
                "teacher": json.loads((DATA / "teacher_check.json").read_text()),
                "data": {
                    n: {"examples": len(rs), "by_source": Counter(x["source"] for x in rs)}
                    for n in ("train", "val")
                    for rs in [[json.loads(x) for x in (DATA / f"{n}.jsonl").open()]]
                },
                "results": evaluate(a.work, a.systems.split(","), a.limit),
            }
            if (a.work / "train_log.json").exists():
                report["train"] = json.loads((a.work / "train_log.json").read_text())
            md = to_markdown(report)
            print(md)
            if a.out:
                a.out.write_text(json.dumps(report, indent=2, default=list) + "\n")
                a.out.with_suffix(".md").write_text(md)
            params = {"systems": a.systems, "limit": a.limit, **tracking.grader_params()}
            with tracking.run("finetune evaluate", params, {"kind": "evaluation"}, flag=a.track) as active:
                if active is not None:
                    tracking.log_report(report, [a.out, a.out.with_suffix(".md")] if a.out else [])


if __name__ == "__main__":
    main()
