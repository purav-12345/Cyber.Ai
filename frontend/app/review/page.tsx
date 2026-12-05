"use client";

import { useCallback, useEffect, useState } from "react";
import { UserButton } from "@clerk/nextjs";
import { isAxiosError } from "axios";
import { Download } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useApi } from "@/lib/api";

type Evidence = {
  chunk_id: string;
  document: string;
  page: number | null;
  section: string;
  quote: string;
};
type Item = {
  control_id: string;
  title: string;
  question: string;
  answer: string;
  label: string;
  confidence: number;
  method: string;
  reasoning: string[];
  evidence: Evidence[];
  reviewed: boolean;
  needs_review: boolean;
  review: {
    decision: string;
    ai_label: string;
    reviewer: string;
    comment: string | null;
  } | null;
};
type Metrics = {
  decisions: number;
  acceptance_rate: number | null;
  override_rate: number | null;
  labelled_examples: number;
  low_confidence_grades: number;
  low_confidence_reviewed: number;
};

const LABELS = ["yes", "partial", "no", "unknown"];
const LABEL_STYLE: Record<string, string> = {
  yes: "bg-emerald-100 text-emerald-800",
  partial: "bg-amber-100 text-amber-800",
  no: "bg-red-100 text-red-800",
  unknown: "bg-slate-100 text-slate-700",
};

function errorText(e: unknown): string {
  const detail = isAxiosError(e) ? e.response?.data?.detail : null;
  return typeof detail === "string"
    ? detail
    : "Something went wrong. Please try again.";
}

function pct(x: number | null): string {
  return x === null ? "–" : `${Math.round(x * 100)}%`;
}

function ReviewCard({
  item,
  onDecide,
}: {
  item: Item;
  onDecide: (decision: string, label?: string, comment?: string) => void;
}) {
  const [label, setLabel] = useState(item.label);
  const [comment, setComment] = useState("");
  return (
    <li
      className={`space-y-2 rounded-lg border bg-white p-4 text-sm ${item.needs_review ? "border-amber-300" : ""}`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-xs text-slate-500">
          {item.control_id}
        </span>
        <span className="font-medium">{item.title}</span>
        <span
          className={`rounded px-1.5 py-0.5 text-xs ${LABEL_STYLE[item.label]}`}
        >
          {item.label}
        </span>
        <span className="text-xs text-slate-500">
          {Math.round(item.confidence * 100)}% confidence · {item.method}
        </span>
        {item.needs_review && (
          <span className="text-xs font-medium text-amber-700">
            needs review
          </span>
        )}
      </div>
      <p className="text-slate-600">{item.question}</p>
      <blockquote className="border-l-2 pl-3 text-slate-800">
        {item.answer}
      </blockquote>
      {item.reasoning.length > 0 && (
        <p className="text-xs text-slate-600">
          Why: {item.reasoning.join("; ")}
        </p>
      )}
      {item.evidence.map((e) => (
        <p key={e.chunk_id} className="text-xs text-slate-600">
          Evidence ({e.document}
          {e.section ? `, ${e.section}` : ""}
          {e.page ? `, p. ${e.page}` : ""}): “{e.quote}”
        </p>
      ))}
      {item.reviewed ? (
        <p className="text-xs text-slate-500">
          {item.review?.decision === "overridden"
            ? `Overridden (AI said ${item.review.ai_label})`
            : "Accepted"}{" "}
          by {item.review?.reviewer ?? "a reviewer"}
          {item.review?.comment ? `: ${item.review.comment}` : ""}
        </p>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" onClick={() => onDecide("accepted")}>
            Accept
          </Button>
          <select
            aria-label={`Label for ${item.control_id}`}
            className="rounded border px-2 py-1 text-xs"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
          >
            {LABELS.map((l) => (
              <option key={l}>{l}</option>
            ))}
          </select>
          <input
            aria-label={`Comment for ${item.control_id}`}
            className="min-w-48 flex-1 rounded border px-2 py-1 text-xs"
            placeholder="Comment (why you changed it)"
            maxLength={2000}
            value={comment}
            onChange={(e) => setComment(e.target.value)}
          />
          <Button
            size="sm"
            variant="outline"
            disabled={label === item.label}
            onClick={() => onDecide("overridden", label, comment || undefined)}
          >
            Override
          </Button>
        </div>
      )}
    </li>
  );
}

export default function ReviewPage() {
  const api = useApi();
  const [items, setItems] = useState<Item[]>([]);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    Promise.all([
      api.get<Item[]>("/review"),
      api.get<Metrics>("/review/metrics"),
    ])
      .then(([q, m]) => {
        setItems(q.data);
        setMetrics(m.data);
      })
      .catch((e: unknown) => setError(errorText(e)));
  }, [api]);

  useEffect(load, [load]);

  async function decide(
    item: Item,
    decision: string,
    label?: string,
    comment?: string,
  ) {
    setError(null);
    try {
      await api.post(`/review/${item.control_id}`, {
        decision,
        label,
        comment,
      });
      load();
    } catch (e) {
      setError(errorText(e));
    }
  }

  async function exportLabels() {
    try {
      const { data } = await api.get<Blob>("/review/labelled.jsonl", {
        responseType: "blob",
      });
      const url = URL.createObjectURL(data);
      const a = document.createElement("a");
      a.href = url;
      a.download = "cyberai-reviewed-answers.jsonl";
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(errorText(e));
    }
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="flex items-center justify-between border-b bg-white px-6 py-4">
        <h1 className="text-xl font-semibold">Review AI grades</h1>
        <UserButton />
      </header>
      <main className="mx-auto max-w-4xl space-y-6 px-6 py-8">
        {error && (
          <p
            role="alert"
            className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-700"
          >
            {error}
          </p>
        )}
        {metrics && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border bg-white p-4 text-sm">
            <span>
              {metrics.low_confidence_reviewed} of{" "}
              {metrics.low_confidence_grades} low-confidence grades reviewed ·
              accepted {pct(metrics.acceptance_rate)} · overridden{" "}
              {pct(metrics.override_rate)}
            </span>
            <Button
              size="sm"
              variant="outline"
              onClick={exportLabels}
              disabled={metrics.labelled_examples === 0}
            >
              <Download className="mr-2 h-4 w-4" />
              {metrics.labelled_examples} labelled examples
            </Button>
          </div>
        )}
        {items.length === 0 && (
          <p className="text-sm text-slate-600">
            No graded answers yet. Answer the questionnaire first.
          </p>
        )}
        <ul className="space-y-3">
          {items.map((item) => (
            <ReviewCard
              key={`${item.control_id}-${item.label}-${item.reviewed}`}
              item={item}
              onDecide={(d, l, c) => decide(item, d, l, c)}
            />
          ))}
        </ul>
      </main>
    </div>
  );
}
