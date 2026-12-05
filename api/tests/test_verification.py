"""Live system verification (feature 12): Prowler reports and built-in AWS checks (moto, no AWS account)."""

from __future__ import annotations

import json

import pytest

from app.services import controls, verification
from app.services.grading.rules import Grade

moto = pytest.importorskip("moto")
boto3 = pytest.importorskip("boto3")

TENANT = "org_test"


def _answer(cid: str, label: str, tenant: str = TENANT) -> None:
    controls.record_response(tenant, cid, f"answer for {cid}", Grade(label=label, maturity=None, confidence=0.9))


def _ocsf(check_id: str, status: str, uid: str = "arn:aws:s3:::b", muted: bool = False) -> dict:
    return {
        "metadata": {"event_code": check_id},
        "status_code": status,
        "status": "Suppressed" if muted else "New",
        "resources": [{"uid": uid, "region": "eu-west-1"}],
        "cloud": {"provider": "aws", "region": "eu-west-1"},
        "finding_info": {"title": check_id},
    }


def test_mapping_covers_native_checks():
    info = verification.mapping_info()
    assert info["checks_mapped"] > 500 and info["controls_covered"] >= 20
    missing = verification.NATIVE_CHECKS - set(verification.mapping())
    assert not missing, missing
    assert verification.mapping()["iam_root_mfa_enabled"]["control_id"] == "CLOUD-04"


def test_parse_ocsf_json_lines_and_csv():
    items = [_ocsf("iam_root_mfa_enabled", "PASS"), _ocsf("s3_bucket_object_versioning", "FAIL", muted=True)]
    as_array = verification.parse_report(json.dumps(items).encode())
    as_lines = verification.parse_report("\n".join(json.dumps(i) for i in items).encode())
    assert [(r.check_id, r.status, r.muted) for r in as_array] == [
        ("iam_root_mfa_enabled", "PASS", False),
        ("s3_bucket_object_versioning", "FAIL", True),
    ]
    assert as_lines == as_array
    csv_text = (
        "PROVIDER;CHECK_ID;STATUS;MUTED;RESOURCE_UID;REGION\naws;guardduty_is_enabled;FAIL;False;arn:x;us-east-1\n"
    )
    [r] = verification.parse_report(csv_text.encode())
    assert (r.check_id, r.status, r.provider, r.muted) == ("guardduty_is_enabled", "FAIL", "aws", False)
    for bad in (b"", b"a,b\n1,2\n", b"[]", b"{not json"):
        with pytest.raises(verification.ReportError):
            verification.parse_report(bad)


def test_compare_verdicts():
    R = verification.CheckResult
    results = [
        R("iam_root_mfa_enabled", "PASS"),  # CLOUD-04
        R("iam_no_root_access_key", "FAIL"),  # CLOUD-04 -> over-claim if answered yes
        R("guardduty_is_enabled", "PASS"),  # NET-03 -> under-claim if answered no
        R("backup_plans_exist", "FAIL"),  # BCDR-01 partial -> consistent
        R("cloudtrail_multi_region_enabled", "PASS"),  # LOG-01 unanswered
        R("securityhub_enabled", "MANUAL"),
        R("s3_bucket_object_versioning", "FAIL", muted=True),
        R("not_a_real_check", "FAIL"),
    ]
    out = verification.compare(results, {"CLOUD-04": "yes", "NET-03": "no", "BCDR-01": "partial", "AUTH-01": "yes"})
    verdicts = {c["control_id"]: c["verdict"] for c in out["controls"]}
    assert verdicts == {
        "CLOUD-04": "over_claim",
        "NET-03": "under_claim",
        "BCDR-01": "consistent",
        "LOG-01": "unanswered",
    }
    cloud = next(c for c in out["controls"] if c["control_id"] == "CLOUD-04")
    assert (cloud["passed"], cloud["failed"], cloud["suggested_label"]) == (1, 1, "partial")
    assert out["ignored_muted_or_manual"] == 2 and out["unmapped_checks"] == ["not_a_real_check"]
    s = out["summary"]
    assert (s["answers_verified"], s["over_claims"], s["under_claims"]) == (3, 1, 1)
    assert s["share_of_answers_verified"] == 0.75 and s["mismatch_rate"] == round(2 / 3, 4)


@pytest.fixture
def aws(monkeypatch):
    for k, v in {
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_SESSION_TOKEN": "testing",
        "AWS_DEFAULT_REGION": "us-east-1",
    }.items():
        monkeypatch.setenv(k, v)
    with moto.mock_aws():
        yield boto3.Session(region_name="us-east-1")


def _status(results, check_id, resource_part=""):
    return {r.status for r in results if r.check_id == check_id and resource_part in r.resource}


def test_native_checks_insecure_account(aws):
    iam = aws.client("iam")
    iam.create_user(UserName="alice")
    iam.create_login_profile(UserName="alice", Password="Passw0rd!Passw0rd!")
    aws.client("s3").create_bucket(Bucket="open-bucket")
    ec2 = aws.client("ec2")
    sg = ec2.create_security_group(GroupName="ssh-open", Description="x")["GroupId"]
    ec2.authorize_security_group_ingress(
        GroupId=sg,
        IpPermissions=[{"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]}],
    )
    results = verification.scan_aws(aws, ["us-east-1"])
    assert {r.check_id for r in results} <= verification.NATIVE_CHECKS
    assert _status(results, "iam_user_mfa_enabled_console_access", "alice") == {"FAIL"}
    assert _status(results, "iam_password_policy_minimum_length_14") == {"FAIL"}
    assert _status(results, "s3_bucket_object_versioning", "open-bucket") == {"FAIL"}
    assert _status(results, "s3_bucket_level_public_access_block", "open-bucket") == {"FAIL"}
    assert _status(results, "ec2_securitygroup_allow_ingress_from_internet_to_tcp_port_22", sg) == {"FAIL"}
    assert _status(results, "ec2_securitygroup_allow_ingress_from_internet_to_tcp_port_3389", sg) == {"PASS"}
    assert _status(results, "cloudtrail_multi_region_enabled") == {"FAIL"}
    assert _status(results, "guardduty_is_enabled") == {"FAIL"}
    assert _status(results, "ec2_ebs_default_encryption") == {"FAIL"}


def test_native_checks_hardened_account(aws):
    iam = aws.client("iam")
    iam.update_account_password_policy(MinimumPasswordLength=14)
    iam.create_user(UserName="bob")
    iam.create_login_profile(UserName="bob", Password="Passw0rd!Passw0rd!")
    serial = iam.create_virtual_mfa_device(VirtualMFADeviceName="bob")["VirtualMFADevice"]["SerialNumber"]
    iam.enable_mfa_device(
        UserName="bob", SerialNumber=serial, AuthenticationCode1="123456", AuthenticationCode2="654321"
    )
    s3 = aws.client("s3")
    s3.create_bucket(Bucket="locked")
    block = {k: True for k in ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")}
    s3.put_public_access_block(Bucket="locked", PublicAccessBlockConfiguration=block)
    s3.put_bucket_versioning(Bucket="locked", VersioningConfiguration={"Status": "Enabled"})
    s3.put_bucket_encryption(
        Bucket="locked",
        ServerSideEncryptionConfiguration={
            "Rules": [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "aws:kms"}}]
        },
    )
    s3.create_bucket(Bucket="trail-logs")
    ct = aws.client("cloudtrail")
    ct.create_trail(Name="org", S3BucketName="trail-logs", IsMultiRegionTrail=True, EnableLogFileValidation=True)
    ct.start_logging(Name="org")
    aws.client("guardduty").create_detector(Enable=True)
    aws.client("ec2").enable_ebs_encryption_by_default()
    kms = aws.client("kms")
    key = kms.create_key()["KeyMetadata"]["KeyId"]
    kms.enable_key_rotation(KeyId=key)
    aws.client("backup").create_backup_plan(
        BackupPlan={"BackupPlanName": "daily", "Rules": [{"RuleName": "d", "TargetBackupVaultName": "Default"}]}
    )
    results = verification.scan_aws(aws, ["us-east-1"])
    for check, part in [
        ("iam_user_mfa_enabled_console_access", "bob"),
        ("iam_password_policy_minimum_length_14", ""),
        ("s3_bucket_object_versioning", "locked"),
        ("s3_bucket_level_public_access_block", "locked"),
        ("s3_bucket_kms_encryption", "locked"),
        ("cloudtrail_multi_region_enabled", ""),
        ("cloudtrail_log_file_validation_enabled", ""),
        ("guardduty_is_enabled", ""),
        ("ec2_ebs_default_encryption", ""),
        ("kms_cmk_rotation_enabled", key),
        ("backup_plans_exist", ""),
    ]:
        assert _status(results, check, part) == {"PASS"}, check


def test_prowler_upload_endpoint_and_metrics(client, make_client):
    _answer("CLOUD-04", "yes")
    _answer("NET-03", "no")
    report = [_ocsf("iam_root_mfa_enabled", "FAIL"), _ocsf("guardduty_is_enabled", "PASS")]
    r = client.post(
        "/verification/prowler", files={"file": ("prowler.ocsf.json", json.dumps(report), "application/json")}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert {c["control_id"]: c["verdict"] for c in body["controls"]} == {
        "CLOUD-04": "over_claim",
        "NET-03": "under_claim",
    }
    assert body["source"] == "prowler" and body["run_id"] > 0
    latest = client.get("/verification/latest").json()
    assert latest["controls"][0]["failing"][0]["resource"] == "arn:aws:s3:::b"
    m = client.get("/verification/metrics").json()
    assert m["runs"] == 1 and m["automated_checks_total"] == 2 and m["last_run"]["mismatch_rate"] == 1.0
    other = make_client(org_id="org_other")
    assert other.get("/verification/latest").status_code == 404
    assert other.get("/verification/metrics").json() == {"runs": 0}
    bad = client.post("/verification/prowler", files={"file": ("x.json", "nonsense", "application/json")})
    assert bad.status_code == 422


def test_aws_endpoint_is_opt_in(client, monkeypatch, aws):
    assert client.post("/verification/aws", json={}).status_code == 403
    monkeypatch.setenv("ENABLE_AWS_VERIFICATION", "true")
    from app.config import get_settings

    get_settings.cache_clear()
    try:
        assert client.post("/verification/aws", json={"regions": ["not a region"]}).status_code == 422
        assert client.post("/verification/aws", json={"role_arn": "arn:aws:iam::bad"}).status_code == 422
        r = client.post("/verification/aws", json={"regions": ["us-east-1"]})
        assert r.status_code == 200, r.text
        assert r.json()["source"] == "aws" and r.json()["evaluated"] > 5
    finally:
        get_settings.cache_clear()


def test_mapping_endpoint(client):
    info = client.get("/verification/mapping").json()
    assert info["by_provider"]["aws"] > 100 and "guardduty_is_enabled" in info["native_aws_checks"]
