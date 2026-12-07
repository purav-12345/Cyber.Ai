"""Verify questionnaire answers against live system configuration (feature 12).

Two evidence sources, both free:

* **Prowler reports.** Prowler (Apache-2.0, https://github.com/prowler-cloud/prowler)
  scans AWS, Azure, GCP, Microsoft 365, GitHub and Okta. Upload its OCSF JSON or
  CSV output; each check is mapped to a library control by
  ``data/prowler_mapping.json`` (built by ``scripts/build_prowler_mapping.py``).
* **Built-in AWS checks.** A small set of read-only checks run with boto3 against
  the account the API's own credentials (or a role it assumes) can read. They use
  Prowler's check ids, so both sources map the same way. Only ``List*``,
  ``Get*`` and ``Describe*`` calls are made; AWS does not charge for them.

Each control with evidence gets a verdict against the organisation's answer:

* ``over_claim``: answered yes, but at least one check failed
* ``under_claim``: answered no, but every check passed
* ``consistent``: the evidence agrees with the answer (partial agrees with any evidence)
* ``unanswered``: the control has evidence but no answer yet

A passing cloud check covers only the cloud part of a control (multi-factor
authentication on AWS console users says nothing about the VPN), so
``under_claim`` is a prompt to review the answer, not proof it is wrong. Muted
and manual Prowler results are ignored.
"""

from __future__ import annotations

import csv
import io
import json
import time
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path

MAPPING = Path(__file__).resolve().parents[1] / "data" / "prowler_mapping.json"
STATUSES = {"PASS", "FAIL"}


class ReportError(ValueError):
    pass


@dataclass
class CheckResult:
    check_id: str
    status: str  # PASS | FAIL | MANUAL
    resource: str = ""
    provider: str = ""
    region: str = ""
    title: str = ""
    muted: bool = False


@lru_cache(maxsize=1)
def mapping() -> dict[str, dict]:
    return json.loads(MAPPING.read_text())["checks"]


def mapping_info() -> dict:
    data = json.loads(MAPPING.read_text())
    checks = data["checks"]
    by_provider: dict[str, int] = defaultdict(int)
    for c in checks.values():
        by_provider[c["provider"]] += 1
    return {
        "prowler_version": data.get("prowler_version"),
        "checks_mapped": len(checks),
        "controls_covered": len({c["control_id"] for c in checks.values()}),
        "by_provider": dict(sorted(by_provider.items())),
        "native_aws_checks": sorted(NATIVE_CHECKS),
    }


# ---------------------------------------------------------------- Prowler reports


def _ocsf(items: list) -> list[CheckResult]:
    out = []
    for f in items:
        if not isinstance(f, dict):
            continue
        meta = f.get("metadata") or {}
        check_id = meta.get("event_code") or (f.get("finding_info") or {}).get("uid", "")
        resources = f.get("resources") or [{}]
        cloud = f.get("cloud") or {}
        out.append(
            CheckResult(
                check_id=str(check_id),
                status=str(f.get("status_code", "")).upper(),
                resource=str((resources[0] or {}).get("uid", "")),
                provider=str(cloud.get("provider", "")).lower(),
                region=str(cloud.get("region", "") or (resources[0] or {}).get("region", "")),
                title=str((f.get("finding_info") or {}).get("title", "")),
                muted=str(f.get("status", "")).lower() == "suppressed",
            )
        )
    return out


def _csv(text: str) -> list[CheckResult]:
    reader = csv.DictReader(io.StringIO(text), delimiter=";")
    if not reader.fieldnames or "CHECK_ID" not in reader.fieldnames:
        raise ReportError("CSV report must be Prowler's semicolon-separated output with a CHECK_ID column")
    return [
        CheckResult(
            check_id=r.get("CHECK_ID", ""),
            status=(r.get("STATUS") or "").upper(),
            resource=r.get("RESOURCE_UID", "") or "",
            provider=(r.get("PROVIDER") or "").lower(),
            region=r.get("REGION", "") or "",
            title=r.get("CHECK_TITLE", "") or "",
            muted=(r.get("MUTED") or "").strip().lower() == "true",
        )
        for r in reader
    ]


def parse_report(raw: bytes) -> list[CheckResult]:
    """Parse a Prowler OCSF JSON (array or JSON lines) or CSV report."""
    text = raw.decode("utf-8-sig", errors="replace").strip()
    if not text:
        raise ReportError("empty report")
    if text[0] in "[{":
        try:
            data = json.loads(text)
            items = data if isinstance(data, list) else [data]
        except json.JSONDecodeError:
            try:
                items = [json.loads(line) for line in text.splitlines() if line.strip()]
            except json.JSONDecodeError as exc:
                raise ReportError(f"not valid JSON: {exc}") from exc
        results = _ocsf(items)
    else:
        results = _csv(text)
    if not results:
        raise ReportError("no findings in report")
    return results


# ---------------------------------------------------------------- built-in AWS checks


def _r(check_id: str, ok: bool, resource: str, region: str = "") -> CheckResult:
    return CheckResult(
        check_id, "PASS" if ok else "FAIL", resource, "aws", region, mapping().get(check_id, {}).get("title", "")
    )


def _code(exc: Exception) -> str:
    return getattr(exc, "response", {}).get("Error", {}).get("Code", "")


def _iam(session, account: str) -> list[CheckResult]:
    iam = session.client("iam")
    out = []
    summary = iam.get_account_summary()["SummaryMap"]
    root = f"arn:aws:iam::{account}:root"
    out.append(_r("iam_root_mfa_enabled", summary.get("AccountMFAEnabled") == 1, root))
    out.append(_r("iam_no_root_access_key", summary.get("AccountAccessKeysPresent", 0) == 0, root))
    try:
        policy = iam.get_account_password_policy()["PasswordPolicy"]
        length_ok = policy.get("MinimumPasswordLength", 0) >= 14
    except Exception as exc:  # NoSuchEntity: no password policy at all
        if _code(exc) != "NoSuchEntity":
            raise
        length_ok = False
    out.append(_r("iam_password_policy_minimum_length_14", length_ok, f"arn:aws:iam::{account}:account"))
    stale = datetime.now(UTC) - timedelta(days=90)
    for page in iam.get_paginator("list_users").paginate():
        for user in page["Users"]:
            name, arn = user["UserName"], user["Arn"]
            try:
                iam.get_login_profile(UserName=name)
                has_console = True
            except Exception as exc:
                if _code(exc) != "NoSuchEntity":
                    raise
                has_console = False
            if has_console:
                mfa = iam.list_mfa_devices(UserName=name)["MFADevices"]
                out.append(_r("iam_user_mfa_enabled_console_access", bool(mfa), arn))
            for key in iam.list_access_keys(UserName=name)["AccessKeyMetadata"]:
                if key.get("Status") != "Active":
                    continue
                last = iam.get_access_key_last_used(AccessKeyId=key["AccessKeyId"])["AccessKeyLastUsed"]
                used = last.get("LastUsedDate") or key.get("CreateDate")
                out.append(
                    _r("iam_user_accesskey_unused", used is not None and used >= stale, f"{arn}/{key['AccessKeyId']}")
                )
    return out


def _s3(session, account: str) -> list[CheckResult]:
    s3 = session.client("s3")
    out = []
    try:
        block = session.client("s3control").get_public_access_block(AccountId=account)["PublicAccessBlockConfiguration"]
        account_ok = all(
            block.get(k) for k in ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")
        )
    except Exception as exc:
        if _code(exc) != "NoSuchPublicAccessBlockConfiguration":
            raise
        account_ok = False
    out.append(_r("s3_account_level_public_access_blocks", account_ok, f"arn:aws:s3:::{account}"))
    for bucket in s3.list_buckets().get("Buckets", []):
        name = bucket["Name"]
        arn = f"arn:aws:s3:::{name}"
        try:
            cfg = s3.get_public_access_block(Bucket=name)["PublicAccessBlockConfiguration"]
            bucket_ok = all(
                cfg.get(k)
                for k in ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")
            )
        except Exception as exc:
            if _code(exc) != "NoSuchPublicAccessBlockConfiguration":
                raise
            bucket_ok = False
        out.append(_r("s3_bucket_level_public_access_block", bucket_ok or account_ok, arn))
        try:
            rules = s3.get_bucket_encryption(Bucket=name)["ServerSideEncryptionConfiguration"]["Rules"]
            algos = {r["ApplyServerSideEncryptionByDefault"]["SSEAlgorithm"] for r in rules}
        except Exception as exc:
            if _code(exc) != "ServerSideEncryptionConfigurationNotFoundError":
                raise
            algos = set()
        out.append(_r("s3_bucket_kms_encryption", bool(algos) and all(a.startswith("aws:kms") for a in algos), arn))
        versioning = s3.get_bucket_versioning(Bucket=name).get("Status")
        out.append(_r("s3_bucket_object_versioning", versioning == "Enabled", arn))
    return out


def _cloudtrail(session, account: str, regions: list[str]) -> list[CheckResult]:
    ct = session.client("cloudtrail", region_name=regions[0])
    trails = ct.describe_trails(includeShadowTrails=True)["trailList"]
    out = []
    logging_multi = False
    for t in trails:
        home = t.get("HomeRegion", regions[0])
        status = session.client("cloudtrail", region_name=home).get_trail_status(Name=t["TrailARN"])
        if t.get("IsMultiRegionTrail") and status.get("IsLogging"):
            logging_multi = True
        out.append(
            _r("cloudtrail_log_file_validation_enabled", bool(t.get("LogFileValidationEnabled")), t["TrailARN"], home)
        )
    out.append(_r("cloudtrail_multi_region_enabled", logging_multi, f"arn:aws:cloudtrail:{regions[0]}:{account}:trail"))
    return out


def _regional(session, account: str, region: str) -> list[CheckResult]:
    out = []
    ec2 = session.client("ec2", region_name=region)
    out.append(
        _r(
            "ec2_ebs_default_encryption",
            bool(ec2.get_ebs_encryption_by_default().get("EbsEncryptionByDefault")),
            f"arn:aws:ec2:{region}:{account}:account",
            region,
        )
    )
    for page in ec2.get_paginator("describe_security_groups").paginate():
        for sg in page["SecurityGroups"]:
            arn = f"arn:aws:ec2:{region}:{account}:security-group/{sg['GroupId']}"
            for port, check in (
                (22, "ec2_securitygroup_allow_ingress_from_internet_to_tcp_port_22"),
                (3389, "ec2_securitygroup_allow_ingress_from_internet_to_tcp_port_3389"),
            ):
                out.append(_r(check, not _open_to_internet(sg, port), arn, region))
    gd = session.client("guardduty", region_name=region)
    detectors = gd.list_detectors().get("DetectorIds", [])
    enabled = any(gd.get_detector(DetectorId=d).get("Status") == "ENABLED" for d in detectors)
    out.append(_r("guardduty_is_enabled", enabled, f"arn:aws:guardduty:{region}:{account}:detector", region))
    cfg = session.client("config", region_name=region)
    recorders = cfg.describe_configuration_recorder_status().get("ConfigurationRecordersStatus", [])
    out.append(
        _r(
            "config_recorder_all_regions_enabled",
            any(r.get("recording") for r in recorders),
            f"arn:aws:config:{region}:{account}:recorder",
            region,
        )
    )
    rds = session.client("rds", region_name=region)
    for page in rds.get_paginator("describe_db_instances").paginate():
        for db in page["DBInstances"]:
            out.append(
                _r("rds_instance_storage_encrypted", bool(db.get("StorageEncrypted")), db["DBInstanceArn"], region)
            )
    kms = session.client("kms", region_name=region)
    for page in kms.get_paginator("list_keys").paginate():
        for key in page["Keys"]:
            meta = kms.describe_key(KeyId=key["KeyId"])["KeyMetadata"]
            if (
                meta.get("KeyManager") != "CUSTOMER"
                or meta.get("KeyState") != "Enabled"
                or meta.get("KeySpec", "SYMMETRIC_DEFAULT") != "SYMMETRIC_DEFAULT"
            ):
                continue
            rotated = kms.get_key_rotation_status(KeyId=key["KeyId"]).get("KeyRotationEnabled", False)
            out.append(_r("kms_cmk_rotation_enabled", bool(rotated), meta["Arn"], region))
    backup = session.client("backup", region_name=region)
    plans = backup.list_backup_plans().get("BackupPlansList", [])
    out.append(_r("backup_plans_exist", bool(plans), f"arn:aws:backup:{region}:{account}:backup-plan", region))
    try:
        hub = session.client("securityhub", region_name=region).describe_hub()
        hub_ok = bool(hub.get("HubArn"))
    except Exception as exc:
        if _code(exc) not in ("InvalidAccessException", "ResourceNotFoundException"):
            raise
        hub_ok = False
    out.append(_r("securityhub_enabled", hub_ok, f"arn:aws:securityhub:{region}:{account}:hub/default", region))
    return out


def _open_to_internet(sg: dict, port: int) -> bool:
    for perm in sg.get("IpPermissions", []):
        proto = perm.get("IpProtocol")
        if proto not in ("tcp", "-1"):
            continue
        if proto == "tcp" and not (perm.get("FromPort", 0) <= port <= perm.get("ToPort", 65535)):
            continue
        cidrs = [r.get("CidrIp") for r in perm.get("IpRanges", [])] + [
            r.get("CidrIpv6") for r in perm.get("Ipv6Ranges", [])
        ]
        if any(c in ("0.0.0.0/0", "::/0") for c in cidrs):
            return True
    return False


NATIVE_CHECKS = {
    "iam_root_mfa_enabled",
    "iam_no_root_access_key",
    "iam_password_policy_minimum_length_14",
    "iam_user_mfa_enabled_console_access",
    "iam_user_accesskey_unused",
    "s3_account_level_public_access_blocks",
    "s3_bucket_level_public_access_block",
    "s3_bucket_kms_encryption",
    "s3_bucket_object_versioning",
    "cloudtrail_multi_region_enabled",
    "cloudtrail_log_file_validation_enabled",
    "ec2_ebs_default_encryption",
    "ec2_securitygroup_allow_ingress_from_internet_to_tcp_port_22",
    "ec2_securitygroup_allow_ingress_from_internet_to_tcp_port_3389",
    "guardduty_is_enabled",
    "config_recorder_all_regions_enabled",
    "rds_instance_storage_encrypted",
    "kms_cmk_rotation_enabled",
    "backup_plans_exist",
    "securityhub_enabled",
}


def aws_session(role_arn: str | None = None, external_id: str | None = None, region: str = "us-east-1"):
    """A boto3 session from the server's own credential chain, optionally assuming a read-only role.

    Credentials are never accepted from the client or stored: grant the API's
    instance role (or environment credentials) ``sts:AssumeRole`` on a role with
    the AWS-managed ``SecurityAudit`` policy in the account to scan.
    """
    import boto3

    session = boto3.Session(region_name=region)
    if role_arn:
        params = {"RoleArn": role_arn, "RoleSessionName": "cyberai-verification", "DurationSeconds": 900}
        if external_id:
            params["ExternalId"] = external_id
        creds = session.client("sts").assume_role(**params)["Credentials"]
        session = boto3.Session(
            aws_access_key_id=creds["AccessKeyId"],
            aws_secret_access_key=creds["SecretAccessKey"],
            aws_session_token=creds["SessionToken"],
            region_name=region,
        )
    return session


def scan_aws(session, regions: list[str]) -> list[CheckResult]:
    """Run the built-in read-only checks. Global services once, regional ones per region."""
    if not regions:
        raise ValueError("at least one region")
    account = session.client("sts").get_caller_identity()["Account"]
    results = _iam(session, account) + _s3(session, account) + _cloudtrail(session, account, regions)
    for region in regions:
        results += _regional(session, account, region)
    return results


# ---------------------------------------------------------------- answers vs evidence


def compare(results: list[CheckResult], labels: dict[str, str]) -> dict:
    """Per-control evidence and its verdict against the organisation's answers."""
    checks = mapping()
    by_control: dict[str, list[CheckResult]] = defaultdict(list)
    unmapped, ignored = set(), 0
    for r in results:
        if r.muted or r.status not in STATUSES:
            ignored += 1
            continue
        info = checks.get(r.check_id)
        if info is None:
            unmapped.add(r.check_id)
            continue
        by_control[info["control_id"]].append(r)
    controls = []
    for cid in sorted(by_control):
        rs = by_control[cid]
        failed = [r for r in rs if r.status == "FAIL"]
        evidence = "fail" if failed else "pass"
        label = labels.get(cid)
        if label is None:
            verdict = "unanswered"
        elif label == "yes" and failed:
            verdict = "over_claim"
        elif label in ("no", "unknown") and not failed:
            verdict = "under_claim"
        else:
            verdict = "consistent"
        controls.append(
            {
                "control_id": cid,
                "answer": label,
                "evidence": evidence,
                "verdict": verdict,
                "checks": len(rs),
                "passed": len(rs) - len(failed),
                "failed": len(failed),
                "failing": [asdict(r) for r in failed[:25]],
                "suggested_label": "partial" if failed and len(failed) < len(rs) else ("no" if failed else "yes"),
            }
        )
    answered = [c for c in controls if c["answer"] is not None]
    mismatches = [c for c in answered if c["verdict"] in ("over_claim", "under_claim")]
    return {
        "results": len(results),
        "evaluated": sum(len(v) for v in by_control.values()),
        "ignored_muted_or_manual": ignored,
        "unmapped_checks": sorted(unmapped)[:100],
        "controls": controls,
        "summary": {
            "controls_with_evidence": len(controls),
            "answered_controls": len(labels),
            "answers_verified": len(answered),
            "share_of_answers_verified": round(len(answered) / len(labels), 4) if labels else None,
            "over_claims": sum(c["verdict"] == "over_claim" for c in answered),
            "under_claims": sum(c["verdict"] == "under_claim" for c in answered),
            "mismatch_rate": round(len(mismatches) / len(answered), 4) if answered else None,
        },
    }


def verify(tenant_id: str, source: str, results: list[CheckResult], labels: dict[str, str], started: float) -> dict:
    report = compare(results, labels)
    report["source"] = source
    report["seconds"] = round(time.perf_counter() - started, 3)
    report["run_id"] = record(tenant_id, source, report)
    return report


def record(tenant_id: str, source: str, report: dict) -> int:
    from app.db import session_scope
    from app.models import VerificationRun
    from app.services import crypto

    s = report["summary"]
    with session_scope() as session:
        row = VerificationRun(
            tenant_id=tenant_id,
            source=source,
            checks=report["evaluated"],
            controls=s["controls_with_evidence"],
            answers_verified=s["answers_verified"],
            mismatches=s["over_claims"] + s["under_claims"],
            seconds=report["seconds"],
            report_encrypted=crypto.encrypt(json.dumps(report["controls"]).encode()),
        )
        session.add(row)
        session.flush()
        return row.id


def latest(tenant_id: str) -> dict | None:
    from sqlalchemy import select

    from app.db import session_scope
    from app.models import VerificationRun
    from app.services import crypto

    with session_scope() as session:
        row = session.scalars(
            select(VerificationRun).where(VerificationRun.tenant_id == tenant_id).order_by(VerificationRun.id.desc())
        ).first()
        if row is None:
            return None
        return {
            "run_id": row.id,
            "source": row.source,
            "created_at": row.created_at.isoformat(timespec="seconds"),
            "controls": json.loads(crypto.decrypt(row.report_encrypted)),
        }


def metrics(tenant_id: str) -> dict:
    """Automated checks run, answers verified, mismatch rate and evidence collection time, per tenant."""
    from sqlalchemy import select

    from app.db import session_scope
    from app.models import VerificationRun

    with session_scope() as session:
        rows = session.scalars(select(VerificationRun).where(VerificationRun.tenant_id == tenant_id)).all()
        if not rows:
            return {"runs": 0}
        last = max(rows, key=lambda r: r.id)
        return {
            "runs": len(rows),
            "automated_checks_total": sum(r.checks for r in rows),
            "last_run": {
                "source": last.source,
                "checks": last.checks,
                "controls_with_evidence": last.controls,
                "answers_verified": last.answers_verified,
                "mismatches": last.mismatches,
                "mismatch_rate": round(last.mismatches / last.answers_verified, 4) if last.answers_verified else None,
                "seconds": last.seconds,
            },
            "mean_seconds": round(sum(r.seconds for r in rows) / len(rows), 3),
        }


def reset() -> None:
    mapping.cache_clear()
