"""Silver snapshots publication readiness policy."""


def assess_publish_readiness(
    *,
    notice_completed,
    photo_completed,
    notice_snapshot_id,
    photo_snapshot_id,
    same_bronze_run,
    photo_needs_review,
):
    """Return (status, reasons). Does not write or publish data."""
    reasons = []

    if notice_completed is not True:
        reasons.append("NOTICE_NOT_COMPLETED")

    if photo_completed is not True:
        reasons.append("PHOTO_NOT_COMPLETED")

    if type(notice_snapshot_id) is not int or notice_snapshot_id <= 0:
        reasons.append("NOTICE_SNAPSHOT_MISSING")

    if type(photo_snapshot_id) is not int or photo_snapshot_id <= 0:
        reasons.append("PHOTO_SNAPSHOT_MISSING")

    if same_bronze_run is not True:
        reasons.append("BRONZE_RUN_MISMATCH")

    if photo_needs_review is not False:
        reasons.append("PHOTO_REVIEW_REQUIRED")

    return ("BLOCKED", reasons) if reasons else ("READY", [])


def build_publish_record(
    *,
    publish_id,
    bronze_run_id,
    notice_run_id,
    photo_run_id,
    notice_table,
    photo_table,
    notice_snapshot_id,
    photo_snapshot_id,
    status,
    notice_completed,
    photo_completed,
    same_bronze_run,
    photo_needs_review,
    source_fetched_at=None,
):
    """Build a Gold input record after readiness checks. No AWS writes."""
    assessed_status, reasons = assess_publish_readiness(
        notice_completed=notice_completed,
        photo_completed=photo_completed,
        notice_snapshot_id=notice_snapshot_id,
        photo_snapshot_id=photo_snapshot_id,
        same_bronze_run=same_bronze_run,
        photo_needs_review=photo_needs_review,
    )
    if status != "READY" or assessed_status != "READY":
        raise ValueError(f"PUBLISH_NOT_READY: {reasons}")

    for name, value in {
        "publish_id": publish_id,
        "bronze_run_id": bronze_run_id,
        "notice_run_id": notice_run_id,
        "photo_run_id": photo_run_id,
        "notice_table": notice_table,
        "photo_table": photo_table,
    }.items():
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"INVALID_{name.upper()}")

    for value in (notice_snapshot_id, photo_snapshot_id):
        if type(value) is not int or value <= 0:
            raise ValueError("INVALID_SNAPSHOT_ID")

    return {
        "publish_id": publish_id,
        "bronze_run_id": bronze_run_id,
        "notice_run_id": notice_run_id,
        "photo_run_id": photo_run_id,
        "notice_table": notice_table,
        "photo_table": photo_table,
        "notice_snapshot_id": notice_snapshot_id,
        "photo_snapshot_id": photo_snapshot_id,
        "status": "READY",
        **(
            {"source_fetched_at": source_fetched_at}
            if source_fetched_at is not None
            else {}
        ),
    }


def save_publish_record_s3(s3, bucket, prefix, record):
    """Save an immutable READY record to S3."""
    import json
    import re
    from botocore.exceptions import ClientError

    publish_id = record["publish_id"]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", publish_id):
        raise ValueError("INVALID_PUBLISH_ID")
    if record.get("status") != "READY":
        raise ValueError("PUBLISH_NOT_READY")
    if not prefix or prefix.startswith("/"):
        raise ValueError("INVALID_PUBLISH_PREFIX")

    key = f"{prefix.rstrip('/')}/{publish_id}.json"
    from datetime import datetime, timezone

    if "published_at" in record:
        raise ValueError("PUBLISHED_AT_MUST_BE_SERVER_GENERATED")

    first_record = {
        **record,
        "published_at": datetime.now(timezone.utc).isoformat(),
    }
    body = json.dumps(
        first_record, ensure_ascii=False, sort_keys=True
    ).encode("utf-8")

    try:
        s3.put_object(
            Bucket=bucket,
            Key=key,
            Body=body,
            ContentType="application/json",
            IfNoneMatch="*",
        )
        return "CREATED"

    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        if code not in {"PreconditionFailed", "412"}:
            raise

    existing = json.loads(
        s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    )

    if not isinstance(existing.get("published_at"), str):
        raise RuntimeError("PUBLISH_RECORD_MISSING_PUBLISHED_AT")

    comparable = {
        key: value
        for key, value in existing.items()
        if key != "published_at"
    }

    if comparable != record:
        raise RuntimeError("PUBLISH_RECORD_CONFLICT")

    return "ALREADY_EXISTS"



def load_publish_journals(
    s3, bucket, notice_prefix, photo_prefix,
    bronze_run_id, photo_run_id,
):
    """Read Silver completion evidence without modifying AWS."""
    import json

    notice_key = (
        f"{notice_prefix.rstrip('/')}/run_id={bronze_run_id}/"
        "stages/03_COMPLETED.json"
    )
    photo_key = f"{photo_prefix.rstrip('/')}/{photo_run_id}.json"

    notice = json.loads(
        s3.get_object(Bucket=bucket, Key=notice_key)["Body"].read()
    )
    photo = json.loads(
        s3.get_object(Bucket=bucket, Key=photo_key)["Body"].read()
    )

    if notice != {"run_id": bronze_run_id, "stage": "COMPLETED"}:
        raise RuntimeError("NOTICE_JOURNAL_MISMATCH")

    if photo.get("run_id") != photo_run_id:
        raise RuntimeError("PHOTO_JOURNAL_MISMATCH")

    return notice, photo



def verify_photo_bronze_run(s3, bucket, photo_journal, bronze_run_id):
    """Verify the photo Manifest belongs to the selected Bronze run."""
    import json

    manifest_key = photo_journal["manifest_key"]

    if not (
        manifest_key.startswith("bronze/rescue/image_runs/")
        and manifest_key.endswith(
            f"/run_id={photo_journal['run_id']}/manifest.json"
        )
    ):
        raise RuntimeError("PHOTO_MANIFEST_PATH_MISMATCH")

    manifest = json.loads(
        s3.get_object(Bucket=bucket, Key=manifest_key)["Body"].read()
    )

    if (
        manifest.get("run_id") != photo_journal["run_id"]
        or manifest.get("bronze_run_id") != bronze_run_id
    ):
        raise RuntimeError("PHOTO_BRONZE_RUN_MISMATCH")

    return True



def build_notice_snapshot_evidence(
    *, bronze_run_id, notice_table, notice_snapshot_id,
    source_fetched_at=None,
):
    """Build a notice snapshot evidence record without writing to S3."""
    if not isinstance(bronze_run_id, str) or not bronze_run_id.strip():
        raise ValueError("INVALID_BRONZE_RUN_ID")
    if not isinstance(notice_table, str) or not notice_table.strip():
        raise ValueError("INVALID_NOTICE_TABLE")
    if type(notice_snapshot_id) is not int or notice_snapshot_id <= 0:
        raise ValueError("INVALID_NOTICE_SNAPSHOT_ID")

    return {
        "bronze_run_id": bronze_run_id,
        "notice_table": notice_table,
        "notice_snapshot_id": notice_snapshot_id,
        **(
            {"source_fetched_at": source_fetched_at}
            if source_fetched_at is not None
            else {}
        ),
    }



def find_run_final_snapshot_id(table, bronze_run_id):
    """Find a run's final snapshot in a contiguous Iceberg snapshot chain."""
    if not isinstance(bronze_run_id, str) or not bronze_run_id.strip():
        raise ValueError("INVALID_BRONZE_RUN_ID")

    snapshots = table.metadata.snapshots or []
    by_id = {snapshot.snapshot_id: snapshot for snapshot in snapshots}
    current = table.current_snapshot()
    if current is None:
        raise RuntimeError("NOTICE_SNAPSHOT_NOT_FOUND")

    chain = []
    seen = set()
    snapshot = current

    while snapshot is not None:
        if snapshot.snapshot_id in seen:
            raise RuntimeError("SNAPSHOT_LINEAGE_CYCLE")
        seen.add(snapshot.snapshot_id)
        chain.append(snapshot)

        parent_id = snapshot.parent_snapshot_id
        if parent_id is None:
            break
        if parent_id not in by_id:
            raise RuntimeError("SNAPSHOT_LINEAGE_INCOMPLETE")
        snapshot = by_id[parent_id]

    matches = [
        index for index, snapshot in enumerate(chain)
        if snapshot.summary is not None
        and snapshot.summary.additional_properties.get(
            "bronze_run_id"
        ) == bronze_run_id
    ]

    if not matches:
        raise RuntimeError("NOTICE_RUN_SNAPSHOT_NOT_FOUND")

    if matches != list(range(matches[0], matches[-1] + 1)):
        raise RuntimeError("NOTICE_RUN_SNAPSHOTS_NOT_CONTIGUOUS")

    return chain[matches[0]].snapshot_id



def find_completed_notice_snapshot_id(
    s3, bucket, notice_prefix, bronze_run_id, notice_table,
):
    """Recover the fixed snapshot for a completed Silver run."""
    from rebom.storage.silver.s3_run_journal import (
        read_stage,
        read_notice_snapshot,
    )

    completed = read_stage(
        s3, bucket, notice_prefix, bronze_run_id, "COMPLETED"
    )

    if completed is None:
        raise RuntimeError("NOTICE_RUN_NOT_COMPLETED")

    evidence = read_notice_snapshot(
        s3, bucket, notice_prefix, bronze_run_id
    )

    if evidence is not None:
        table_name = ".".join(notice_table.name())

        if evidence["notice_table"] != table_name:
            raise RuntimeError("NOTICE_EVIDENCE_TABLE_MISMATCH")

        snapshot_id = evidence["notice_snapshot_id"]

        if notice_table.snapshot_by_id(snapshot_id) is None:
            raise RuntimeError("NOTICE_EVIDENCE_SNAPSHOT_MISSING")

        return snapshot_id

    return find_run_final_snapshot_id(
        notice_table, bronze_run_id
    )


def save_notice_completion_s3(s3, bucket, prefix, record):
    """Save immutable notice-only completion evidence."""
    import json
    import re
    from botocore.exceptions import ClientError

    run_id = record["bronze_run_id"]

    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", run_id):
        raise ValueError("INVALID_NOTICE_RUN_ID")

    if record.get("status") != "COMPLETED":
        raise ValueError("NOTICE_NOT_COMPLETED")

    if not record.get("source_fetched_at"):
        raise ValueError("NOTICE_SOURCE_TIME_MISSING")

    snapshot_id = record.get("notice_snapshot_id")

    if type(snapshot_id) is not int or snapshot_id <= 0:
        raise ValueError("INVALID_NOTICE_SNAPSHOT_ID")

    if not prefix or prefix.startswith("/"):
        raise ValueError("INVALID_NOTICE_COMPLETION_PREFIX")

    key = f"{prefix.rstrip('/')}/{run_id}.json"
    body = json.dumps(
        record, ensure_ascii=False, sort_keys=True
    ).encode("utf-8")

    try:
        s3.put_object(
            Bucket=bucket,
            Key=key,
            Body=body,
            ContentType="application/json",
            IfNoneMatch="*",
        )
        return "CREATED"

    except ClientError as exc:
        if exc.response["Error"]["Code"] not in {
            "PreconditionFailed", "412"
        }:
            raise

    existing = json.loads(
        s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    )

    if existing != record:
        raise RuntimeError("NOTICE_COMPLETION_CONFLICT")

    return "ALREADY_EXISTS"



def reserve_publish_seq(s3, bucket, prefix, publish_id, *, sequence_floor=0):
    """Reserve a unique publication sequence using S3 conditional writes."""
    import json
    import re
    from botocore.exceptions import ClientError

    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", publish_id):
        raise ValueError("INVALID_PUBLISH_ID")

    if not prefix or prefix.startswith("/"):
        raise ValueError("INVALID_PUBLISH_PREFIX")

    if type(sequence_floor) is not int or sequence_floor < 0:
        raise ValueError("INVALID_SEQUENCE_FLOOR")

    base = f"{prefix.rstrip('/')}/_sequence/"
    mapping_key = f"{base}by_id/{publish_id}.json"

    def read(key):
        try:
            response = s3.get_object(Bucket=bucket, Key=key)
            return json.loads(response["Body"].read())
        except ClientError as exc:
            if exc.response["Error"]["Code"] in {"NoSuchKey", "404"}:
                return None
            raise

    def create(key, record):
        try:
            s3.put_object(
                Bucket=bucket,
                Key=key,
                Body=json.dumps(record, sort_keys=True).encode("utf-8"),
                ContentType="application/json",
                IfNoneMatch="*",
            )
            return True
        except ClientError as exc:
            if exc.response["Error"]["Code"] in {
                "PreconditionFailed", "412", "ConditionalRequestConflict", "409"
            }:
                return False
            raise

    def validate_mapping(record):
        seq = record.get("publish_seq")

        if record.get("publish_id") != publish_id:
            raise RuntimeError("PUBLISH_SEQUENCE_ID_MISMATCH")

        if type(seq) is not int or seq <= 0:
            raise RuntimeError("INVALID_PUBLISH_SEQUENCE")

        if seq <= sequence_floor:
            raise RuntimeError("PUBLISH_SEQUENCE_BELOW_FLOOR")

        owner = read(f"{base}slots/{seq:020d}.json")

        if owner != record:
            raise RuntimeError("PUBLISH_SEQUENCE_OWNER_MISMATCH")

        return seq

    for _ in range(20):
        existing = read(mapping_key)

        if existing is not None:
            return validate_mapping(existing)

        highest = sequence_floor
        owned = []

        for page in s3.get_paginator("list_objects_v2").paginate(
            Bucket=bucket,
            Prefix=f"{base}slots/",
        ):
            for obj in page.get("Contents", []):
                key = obj["Key"]
                name = key.rsplit("/", 1)[-1]

                if not re.fullmatch(r"[0-9]{20}[.]json", name):
                    raise RuntimeError("INVALID_SEQUENCE_SLOT")

                seq = int(name[:-5])
                highest = max(highest, seq)

                slot = read(key)

                if slot and slot.get("publish_id") == publish_id:
                    owned.append(seq)

        if owned:
            seq = min(owned)
            if seq <= sequence_floor:
                raise RuntimeError("PUBLISH_SEQUENCE_BELOW_FLOOR")
        else:
            seq = highest + 1
            record = {
                "publish_id": publish_id,
                "publish_seq": seq,
            }

            if not create(f"{base}slots/{seq:020d}.json", record):
                continue

        record = {
            "publish_id": publish_id,
            "publish_seq": seq,
        }

        create(mapping_key, record)

        existing = read(mapping_key)

        if existing is not None:
            return validate_mapping(existing)

    raise RuntimeError("PUBLISH_SEQUENCE_RETRY_EXHAUSTED")
