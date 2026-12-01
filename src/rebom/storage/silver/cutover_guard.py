import re
from datetime import datetime


def parse_run_time(run_id):
    if not isinstance(run_id, str) or not re.fullmatch(
        r"[0-9]{8}T[0-9]{6}-[a-f0-9]{6}", run_id
    ):
        raise ValueError("INVALID_CUTOVER_RUN_ID")

    return datetime.strptime(run_id[:15], "%Y%m%dT%H%M%S")


def ensure_after_cutover(run_id, baseline_run_id):
    current = parse_run_time(run_id)
    baseline = parse_run_time(baseline_run_id)

    if run_id == baseline_run_id:
        raise RuntimeError("ALREADY_MIGRATED_RUN")

    if current < baseline:
        raise RuntimeError("STALE_CUTOVER_RUN")

    if current == baseline:
        raise RuntimeError("CUTOVER_RUN_TIME_CONFLICT")

    return "ALLOWED"


def load_cutover_baseline(s3, bucket, record_key):
    import json

    if bucket != "rebom-data-559987919299":
        raise RuntimeError("CUTOVER_BUCKET_MISMATCH")

    if not isinstance(record_key, str) or not re.fullmatch(
        r"silver/rescue/migration/[A-Za-z0-9_-]{1,128}/completed\.json",
        record_key,
    ):
        raise RuntimeError("INVALID_CUTOVER_RECORD_KEY")

    response = s3.get_object(
        Bucket=bucket,
        Key=record_key,
    )

    record = json.loads(response["Body"].read())

    migration_id = record_key.split("/")[-2]

    if (
        record.get("migration_id") != migration_id
        or record.get("status") != "MIGRATION_VERIFIED"
        or record.get("source_environment") != "test"
        or record.get("target_environment") != "prod"
        or record.get("table_count") != 5
        or record.get("activation_status") != "BLOCKED"
    ):
        raise RuntimeError("INVALID_CUTOVER_RECORD")

    baseline = record.get("cutover_baseline")

    if not isinstance(baseline, dict):
        raise RuntimeError("CUTOVER_BASELINE_MISSING")

    if (
        baseline.get("status") != "BASELINE_CANDIDATE"
        or baseline.get("activation_status") != "BLOCKED"
    ):
        raise RuntimeError("INVALID_CUTOVER_BASELINE")

    for field in (
        "bronze_run_id",
        "notice_run_id",
        "photo_run_id",
        "shelter_run_id",
    ):
        parse_run_time(baseline.get(field))

    if not (
        baseline["bronze_run_id"]
        == baseline["notice_run_id"]
        == baseline["shelter_run_id"]
    ):
        raise RuntimeError("BASELINE_RUN_MISMATCH")

    seq = baseline.get("previous_publish_seq")

    if type(seq) is not int or seq <= 0:
        raise RuntimeError("INVALID_BASELINE_PUBLISH_SEQ")

    return baseline


def validate_cutover_run(s3, bucket, config, run_id, stage):
    fields = {
        "notice": "notice_run_id",
        "photo": "photo_run_id",
        "photo_bronze": "bronze_run_id",
        "shelter": "shelter_run_id",
    }

    if stage not in fields:
        raise ValueError("INVALID_CUTOVER_STAGE")

    if config.name == "test":
        return "TEST_UNCHANGED"

    if config.name != "prod":
        raise RuntimeError("INVALID_CUTOVER_ENVIRONMENT")

    baseline = load_cutover_baseline(
        s3, bucket, config.migration_record_key
    )

    return ensure_after_cutover(
        run_id, baseline[fields[stage]]
    )
