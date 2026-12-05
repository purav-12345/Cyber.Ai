"""Feature 12: verify answers against simulated AWS accounts (moto; no AWS account, no cost).

For every synthetic organisation, an AWS account is built in moto whose
configuration matches the organisation's true state for the controls the
built-in AWS checks can see (full = every resource compliant, partial = some
compliant, absent / omitted = none). The built-in checks then scan it and the
evidence is compared with two sets of answers:

* ``truth``: the true labels. Any flag is a false alarm of the checks or the
  check -> control mapping.
* ``prefill``: feature 2's drafts (BM25 + rules, the configuration CI runs),
  with the questions it did not draft answered truthfully. Measures how many
  wrong drafts live evidence catches, and how many correct drafts it flags.

Two natively checked controls cannot be simulated in moto and are left out:
CLOUD-04 (moto cannot enable MFA on the root user) and IAM-02 (moto cannot
backdate access-key use). Scan times are moto's, not AWS's: real API latency
adds to them.

    python -m cyberai_eval.verification_eval --split holdout --out reports/verification.json
"""

from __future__ import annotations

import argparse
import json
import os
import time
from collections import Counter, defaultdict
from pathlib import Path

from cyberai_eval import metrics as m
from cyberai_eval import synth
from cyberai_eval.run import SPLITS, SYNTH_DIR
from cyberai_eval.systems import PrefillBM25Rules
from cyberai_eval.tasks import STATE_TO_LABEL

SIMULATED = ("AUTH-01", "AUTH-02", "NET-01", "CLOUD-03", "LOG-01", "LOG-03", "NET-03", "CLOUD-01", "BCDR-01")
NOT_SIMULATED = {"CLOUD-04": "moto cannot enable root MFA", "IAM-02": "moto cannot backdate access-key use"}
REGION = "us-east-1"
BLOCK = dict.fromkeys(("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets"), True)


def _level(state: str) -> str:
    return {"full": "full", "partial": "partial"}.get(state, "absent")


def build_account(session, states: dict[str, str]) -> None:
    """Configure a moto account to match the organisation's control states."""
    level = {cid: _level(states[cid]) for cid in SIMULATED}
    iam, s3, ec2 = session.client("iam"), session.client("s3"), session.client("ec2", region_name=REGION)
    account = session.client("sts").get_caller_identity()["Account"]
    # Infrastructure buckets first: bucket-level settings below apply to every bucket.
    for b in ("trail-logs", "config-logs", "data-a", "data-b"):
        s3.create_bucket(Bucket=b)
    buckets = ["trail-logs", "config-logs", "data-a", "data-b"]

    # AUTH-01: console users with MFA
    for i, user in enumerate(("u1", "u2")):
        iam.create_user(UserName=user)
        iam.create_login_profile(UserName=user, Password="Not-a-real-passw0rd!")
        if level["AUTH-01"] == "full" or (level["AUTH-01"] == "partial" and i == 0):
            serial = iam.create_virtual_mfa_device(VirtualMFADeviceName=user)["VirtualMFADevice"]["SerialNumber"]
            iam.enable_mfa_device(
                UserName=user, SerialNumber=serial, AuthenticationCode1="123456", AuthenticationCode2="654321"
            )
    # AUTH-02: password policy
    if level["AUTH-02"] != "absent":
        iam.update_account_password_policy(MinimumPasswordLength=14 if level["AUTH-02"] == "full" else 10)
    # NET-01: public access blocks and internet-facing admin ports
    sg = ec2.create_security_group(GroupName="admin", Description="admin access")["GroupId"]
    if level["NET-01"] != "absent":
        session.client("s3control").put_public_access_block(AccountId=account, PublicAccessBlockConfiguration=BLOCK)
        for b in buckets:
            s3.put_public_access_block(Bucket=b, PublicAccessBlockConfiguration=BLOCK)
    open_port = {"full": None, "partial": 3389, "absent": 22}[level["NET-01"]]
    if open_port:
        ec2.authorize_security_group_ingress(
            GroupId=sg,
            IpPermissions=[
                {"IpProtocol": "tcp", "FromPort": open_port, "ToPort": open_port, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]}
            ],
        )
    # CLOUD-03: encryption at rest
    kms = session.client("kms", region_name=REGION)
    key = kms.create_key()["KeyMetadata"]["KeyId"]
    if level["CLOUD-03"] != "absent":
        for b in buckets:
            s3.put_bucket_encryption(
                Bucket=b,
                ServerSideEncryptionConfiguration={
                    "Rules": [
                        {"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "aws:kms", "KMSMasterKeyID": key}}
                    ]
                },
            )
        ec2.enable_ebs_encryption_by_default()
    if level["CLOUD-03"] == "full":
        kms.enable_key_rotation(KeyId=key)
    # LOG-01 / LOG-03: CloudTrail
    ct = session.client("cloudtrail", region_name=REGION)
    ct.create_trail(
        Name="main",
        S3BucketName="trail-logs",
        IsMultiRegionTrail=level["LOG-01"] == "full",
        EnableLogFileValidation=level["LOG-03"] != "absent",
    )
    ct.create_trail(Name="audit", S3BucketName="trail-logs", EnableLogFileValidation=level["LOG-03"] == "full")
    if level["LOG-01"] != "absent":
        ct.start_logging(Name="main")
    # NET-03: GuardDuty threat detection
    if level["NET-03"] != "absent":
        session.client("guardduty", region_name=REGION).create_detector(Enable=level["NET-03"] == "full")
    # CLOUD-01: configuration monitoring (AWS Config, Security Hub)
    if level["CLOUD-01"] != "absent":
        cfg = session.client("config", region_name=REGION)
        cfg.put_configuration_recorder(
            ConfigurationRecorder={"name": "default", "roleARN": f"arn:aws:iam::{account}:role/config"}
        )
        cfg.put_delivery_channel(DeliveryChannel={"name": "default", "s3BucketName": "config-logs"})
        cfg.start_configuration_recorder(ConfigurationRecorderName="default")
    if level["CLOUD-01"] == "full":
        session.client("securityhub", region_name=REGION).enable_security_hub()
    # BCDR-01: backups and versioning
    if level["BCDR-01"] != "absent":
        session.client("backup", region_name=REGION).create_backup_plan(
            BackupPlan={"BackupPlanName": "daily", "Rules": [{"RuleName": "daily", "TargetBackupVaultName": "Default"}]}
        )
    if level["BCDR-01"] == "full":
        for b in buckets:
            s3.put_bucket_versioning(Bucket=b, VersioningConfiguration={"Status": "Enabled"})


def evaluate(docs: list[dict]) -> dict:
    import boto3
    import moto

    from app.services import controls, verification

    for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        os.environ[k] = "testing"
    mapping = verification.mapping()
    native_controls = sorted({mapping[c]["control_id"] for c in verification.NATIVE_CHECKS})
    prowler_controls = sorted({c["control_id"] for c in mapping.values()})
    n_library = len(controls.controls())
    prefill = PrefillBM25Rules()

    checks_per_scan, scan_seconds, evidence_by_state = [], [], defaultdict(Counter)
    verdicts = {"truth": Counter(), "prefill": Counter()}
    drafts = Counter()  # (correct?, flagged?) for drafted simulated controls
    missed = Counter()  # (draft label, true label) of wrong drafts that were not flagged
    for doc in docs:
        states = doc["control_states"]
        truth = {cid: STATE_TO_LABEL[states[cid]] for cid in SIMULATED}
        drafted = {
            d.control_id: d.label for d in prefill.draft(doc) if d.status == "drafted" and d.control_id in SIMULATED
        }
        answers = {"truth": truth, "prefill": {**truth, **drafted}}
        with moto.mock_aws():
            session = boto3.Session(region_name=REGION)
            build_account(session, states)
            started = time.perf_counter()
            results = verification.scan_aws(session, [REGION])
            scan_seconds.append(time.perf_counter() - started)
        results = [r for r in results if mapping[r.check_id]["control_id"] in SIMULATED]
        checks_per_scan.append(len(results))
        for name, labels in answers.items():
            report = verification.compare(results, labels)
            by_control = {c["control_id"]: c for c in report["controls"]}
            for cid in SIMULATED:
                verdicts[name][by_control[cid]["verdict"] if cid in by_control else "no_evidence"] += 1
                if name == "truth" and cid in by_control:
                    evidence_by_state[_level(states[cid])][by_control[cid]["evidence"]] += 1
                if name == "prefill" and cid in drafted:
                    correct = drafted[cid] == truth[cid]
                    flagged = by_control[cid]["verdict"] in ("over_claim", "under_claim")
                    drafts[(correct, flagged)] += 1
                    if not correct and not flagged:
                        missed[f"{drafted[cid]} for {truth[cid]}"] += 1
    wrong = drafts[(False, True)] + drafts[(False, False)]
    right = drafts[(True, True)] + drafts[(True, False)]
    n_answers = len(docs) * len(SIMULATED)
    return {
        "n_docs": len(docs),
        "controls_simulated": list(SIMULATED),
        "not_simulated": NOT_SIMULATED,
        "coverage": {
            "library_controls": n_library,
            "native_aws_checks": len(verification.NATIVE_CHECKS),
            "controls_with_native_checks": native_controls,
            "share_verifiable_native": len(native_controls) / n_library,
            "prowler_checks_mapped": len(mapping),
            "controls_with_prowler_checks": len(prowler_controls),
            "share_verifiable_prowler": len(prowler_controls) / n_library,
        },
        "automated_checks_per_scan": m.mean(checks_per_scan),
        "scan_seconds_mean": m.mean(scan_seconds),
        "scan_seconds_max": max(scan_seconds) if scan_seconds else 0.0,
        "evidence_by_true_state": {s: dict(c) for s, c in evidence_by_state.items()},
        "truth_answers": {
            "verdicts": dict(verdicts["truth"]),
            "false_alarm_rate": (verdicts["truth"]["over_claim"] + verdicts["truth"]["under_claim"]) / n_answers,
        },
        "prefill_answers": {
            "verdicts": dict(verdicts["prefill"]),
            "mismatch_rate": (verdicts["prefill"]["over_claim"] + verdicts["prefill"]["under_claim"]) / n_answers,
            "drafted": wrong + right,
            "wrong_drafts": wrong,
            "wrong_drafts_flagged": drafts[(False, True)],
            "wrong_draft_recall": drafts[(False, True)] / wrong if wrong else None,
            "correct_drafts_flagged": drafts[(True, True)],
            "flag_precision": drafts[(False, True)] / (drafts[(False, True)] + drafts[(True, True)])
            if drafts[(False, True)] + drafts[(True, True)]
            else None,
            "missed_wrong_drafts": dict(missed.most_common()),
        },
    }


def to_markdown(r: dict) -> str:
    cov, t, p = r["coverage"], r["truth_answers"], r["prefill_answers"]
    pct = lambda x: "n/a" if x is None else f"{x:.1%}"  # noqa: E731
    lines = [
        "# Live system verification (simulated AWS accounts)",
        "",
        f"{r['n_docs']} organisations; one moto AWS account each, configured to match the organisation's true state "
        f"for {len(r['controls_simulated'])} controls ({', '.join(r['controls_simulated'])}).",
        "",
        "## Coverage",
        "",
        f"* Built-in AWS checks: {cov['native_aws_checks']} checks covering {len(cov['controls_with_native_checks'])} "
        f"of {cov['library_controls']} controls ({pct(cov['share_verifiable_native'])} of answers verifiable).",
        f"* Prowler reports: {cov['prowler_checks_mapped']} checks mapped to {cov['controls_with_prowler_checks']} "
        f"controls ({pct(cov['share_verifiable_prowler'])} of answers verifiable).",
        f"* {r['automated_checks_per_scan']:.1f} automated check results per simulated account; scan "
        f"{r['scan_seconds_mean']:.2f} s on average (max {r['scan_seconds_max']:.2f} s) against moto. Real AWS API "
        "latency adds to this.",
        "",
        "## Evidence vs answers",
        "",
        "| Answers | Consistent | Over-claim | Under-claim | Mismatch rate |",
        "|---|---|---|---|---|",
    ]
    for name, block, rate in (
        ("true labels", t, t["false_alarm_rate"]),
        ("feature 2 drafts (BM25 + rules)", p, p["mismatch_rate"]),
    ):
        v = block["verdicts"]
        lines.append(
            f"| {name} | {v.get('consistent', 0)} | {v.get('over_claim', 0)} | {v.get('under_claim', 0)} | {pct(rate)} |"
        )
    lines += [
        "",
        f"Pre-fill drafted {p['drafted']} answers for these controls; {p['wrong_drafts']} were wrong. Live evidence "
        f"flagged {p['wrong_drafts_flagged']} of them (recall {pct(p['wrong_draft_recall'])}) and "
        f"{p['correct_drafts_flagged']} correct drafts (flag precision {pct(p['flag_precision'])}).",
        "",
        "Wrong drafts not flagged: "
        + (", ".join(f"{k} ({v})" for k, v in p["missed_wrong_drafts"].items()) or "none")
        + ". Evidence agrees with any `partial` answer and with `no` when a check fails, so understating a "
        "partly implemented control is not caught.",
        "",
        "Not simulated: " + "; ".join(f"{k} ({v})" for k, v in r["not_simulated"].items()) + ".",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--split", default="holdout", choices=SPLITS)
    p.add_argument("--limit-docs", type=int)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    first, last, _ = SPLITS[a.split]
    docs = synth.load_corpus(SYNTH_DIR)[first:last][: a.limit_docs]
    report = evaluate(docs)
    md = to_markdown(report)
    print(md)
    if a.out:
        a.out.write_text(json.dumps(report, indent=2) + "\n")
        a.out.with_suffix(".md").write_text(md)


if __name__ == "__main__":
    main()
