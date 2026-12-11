"""Prepare and verify Silver TEST to PROD migration."""

import argparse
import hashlib
import json

TABLE_KEYS = {
    "notice_table": ("desertion_no",),
    "history_table": (
        "run_id",
        "desertion_no",
        "observed_on",
        "event_type",
    ),
    "image_table": ("desertion_no", "image_slot"),
    "image_history_table": (
        "desertion_no",
        "image_slot",
        "version",
    ),
    "shelter_table": ("care_reg_no",),
}


def index_rows(rows, keys):
    indexed = {}

    for row in rows:
        key = tuple(row.get(field) for field in keys)

        if any(value is None or value == "" for value in key):
            raise RuntimeError(f"MISSING_KEY: {key}")

        if key in indexed:
            raise RuntimeError(f"DUPLICATE_KEY: {key}")

        indexed[key] = row

    return indexed


def content_checksum(rows, keys):
    indexed = index_rows(rows, keys)
    digest = hashlib.sha256()

    for key in sorted(indexed):
        encoded = json.dumps(
            indexed[key],
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            default=str,
            allow_nan=False,
        ).encode("utf-8")

        digest.update(encoded + b"\n")

    return digest.hexdigest()


def verify_migration(source_rows, target_rows, keys):
    source = index_rows(source_rows, keys)
    target = index_rows(target_rows, keys)

    if len(source) != len(target):
        raise RuntimeError("ROW_COUNT_MISMATCH")

    if source.keys() != target.keys():
        raise RuntimeError("KEY_SET_MISMATCH")

    if source != target:
        raise RuntimeError("ROW_CONTENT_MISMATCH")

    source_checksum = content_checksum(source_rows, keys)
    target_checksum = content_checksum(target_rows, keys)

    if source_checksum != target_checksum:
        raise RuntimeError("CHECKSUM_MISMATCH")

    return {
        "source_count": len(source),
        "target_count": len(target),
        "duplicate_count": 0,
        "checksum": source_checksum,
        "status": "PASS",
    }


def migrate_table(source, target, snapshot_id, keys):
    if source.name() == target.name():
        raise RuntimeError("SOURCE_TARGET_TABLE_COLLISION")

    if source.location().rstrip("/") == target.location().rstrip("/"):
        raise RuntimeError("SOURCE_TARGET_LOCATION_COLLISION")

    if type(snapshot_id) is not int or snapshot_id <= 0:
        raise RuntimeError("INVALID_SOURCE_SNAPSHOT_ID")

    if source.snapshot_by_id(snapshot_id) is None:
        raise RuntimeError("SOURCE_SNAPSHOT_NOT_FOUND")

    source_schema = source.schema().as_arrow()
    target_schema = target.schema().as_arrow()

    if not source_schema.equals(
        target_schema,
        check_metadata=False,
    ):
        raise RuntimeError("MIGRATION_SCHEMA_MISMATCH")

    source_arrow = source.scan(
        snapshot_id=snapshot_id
    ).to_arrow()

    source_rows = source_arrow.to_pylist()

    source_checksum = content_checksum(source_rows, keys)

    target.refresh()

    existing_rows = target.scan().to_arrow().to_pylist()

    if existing_rows:
        result = verify_migration(
            source_rows, existing_rows, keys
        )
        result["action"] = "REUSED"
    else:
        if source_arrow.num_rows:
            target.append(source_arrow.cast(target_schema))

        target.refresh()

        target_rows = target.scan().to_arrow().to_pylist()

        result = verify_migration(
            source_rows, target_rows, keys
        )
        result["action"] = (
            "COPIED" if source_arrow.num_rows else "EMPTY"
        )

    if result["checksum"] != source_checksum:
        raise RuntimeError("SOURCE_CHECKSUM_CHANGED")

    snapshot = target.current_snapshot()

    result["source_snapshot_id"] = snapshot_id
    result["target_snapshot_id"] = (
        snapshot.snapshot_id if snapshot else None
    )

    return result


def build_snapshot_plan(catalog, table_plan):
    expected_kinds = set(TABLE_KEYS)
    actual_kinds = {row["kind"] for row in table_plan}

    if len(table_plan) != 5 or actual_kinds != expected_kinds:
        raise RuntimeError("INVALID_MIGRATION_TABLE_PLAN")

    result = []

    for row in table_plan:
        source = catalog.load_table(row["source_table"])

        if source.location().rstrip("/") != row["source_location"]:
            raise RuntimeError("SOURCE_LOCATION_MISMATCH")

        source.refresh()
        snapshot = source.current_snapshot()

        if snapshot is None:
            raise RuntimeError("SOURCE_SNAPSHOT_MISSING")

        rows = source.scan(
            snapshot_id=snapshot.snapshot_id
        ).to_arrow().to_pylist()

        keys = TABLE_KEYS[row["kind"]]

        checksum = content_checksum(rows, keys)

        result.append({
            **row,
            "source_snapshot_id": snapshot.snapshot_id,
            "source_count": len(rows),
            "source_checksum": checksum,
            "keys": list(keys),
        })

    return result


def save_migration_plan(path, plan):
    from pathlib import Path

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    payload = json.dumps(
        plan,
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    )

    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))

        if existing != plan:
            raise RuntimeError("MIGRATION_PLAN_CONFLICT")

        return "REUSED"

    with path.open("x", encoding="utf-8") as stream:
        stream.write(payload)

    return "CREATED"


def load_migration_plan(path):
    from pathlib import Path

    plan = json.loads(
        Path(path).read_text(encoding="utf-8")
    )

    if not isinstance(plan, list) or len(plan) != 5:
        raise RuntimeError("INVALID_SAVED_MIGRATION_PLAN")

    if {row["kind"] for row in plan} != set(TABLE_KEYS):
        raise RuntimeError("INVALID_SAVED_TABLE_KINDS")

    for row in plan:
        if row["keys"] != list(TABLE_KEYS[row["kind"]]):
            raise RuntimeError("MIGRATION_PLAN_KEY_MISMATCH")

        snapshot_id = row["source_snapshot_id"]

        if type(snapshot_id) is not int or snapshot_id <= 0:
            raise RuntimeError("INVALID_SAVED_SNAPSHOT_ID")

        count = row["source_count"]

        if type(count) is not int or count < 0:
            raise RuntimeError("INVALID_SAVED_ROW_COUNT")

        checksum = row["source_checksum"]

        if (
            not isinstance(checksum, str)
            or len(checksum) != 64
            or any(c not in "0123456789abcdef" for c in checksum)
        ):
            raise RuntimeError("INVALID_SAVED_CHECKSUM")

    return plan


def validate_saved_plan(catalog, plan, expected_plan):
    expected = {
        row["kind"]: row
        for row in expected_plan
    }

    if len(plan) != 5 or set(expected) != set(TABLE_KEYS):
        raise RuntimeError("INVALID_MIGRATION_PLAN")

    if {row["kind"] for row in plan} != set(expected):
        raise RuntimeError("MIGRATION_PLAN_KIND_MISMATCH")

    for row in plan:
        kind = row["kind"]

        for field in (
            "source_table",
            "source_location",
            "target_table",
            "target_location",
        ):
            if row[field] != expected[kind][field]:
                raise RuntimeError(
                    f"MIGRATION_PLAN_MAPPING_MISMATCH: {kind}: {field}"
                )

        if row["keys"] != list(TABLE_KEYS[kind]):
            raise RuntimeError("MIGRATION_PLAN_KEY_MISMATCH")

    for row in plan:
        source = catalog.load_table(row["source_table"])
        source.refresh()

        if source.location().rstrip("/") != row["source_location"]:
            raise RuntimeError("SOURCE_LOCATION_MISMATCH")

        snapshot_id = row["source_snapshot_id"]

        if source.snapshot_by_id(snapshot_id) is None:
            raise RuntimeError("SOURCE_SNAPSHOT_NOT_FOUND")

        rows = source.scan(
            snapshot_id=snapshot_id
        ).to_arrow().to_pylist()

        if len(rows) != row["source_count"]:
            raise RuntimeError("SOURCE_COUNT_CHANGED")

        checksum = content_checksum(
            rows, TABLE_KEYS[row["kind"]]
        )

        if checksum != row["source_checksum"]:
            raise RuntimeError("SOURCE_CHECKSUM_MISMATCH")

    return True


def migrate_all_tables(catalog, plan, expected_plan, create_empty_table):
    validate_saved_plan(catalog, plan, expected_plan)

    for row in plan:
        source = catalog.load_table(row["source_table"])

        if source.metadata.format_version != 2:
            raise RuntimeError("UNSUPPORTED_FORMAT_VERSION")

        if source.spec().fields or source.sort_order().fields:
            raise RuntimeError("SOURCE_LAYOUT_REQUIRES_REVIEW")

        if catalog.table_exists(row["target_table"]):
            target = catalog.load_table(row["target_table"])
            target.refresh()

            if target.location().rstrip("/") != row["target_location"]:
                raise RuntimeError("TARGET_LOCATION_MISMATCH")

            if not source.schema().as_arrow().equals(
                target.schema().as_arrow(),
                check_metadata=False,
            ):
                raise RuntimeError("TARGET_SCHEMA_MISMATCH")

            if target.metadata.format_version != 2:
                raise RuntimeError("TARGET_FORMAT_VERSION_MISMATCH")

            if target.spec().fields or target.sort_order().fields:
                raise RuntimeError("TARGET_LAYOUT_MISMATCH")

            existing = target.scan().to_arrow().to_pylist()

            if existing:
                original = source.scan(
                    snapshot_id=row["source_snapshot_id"]
                ).to_arrow().to_pylist()

                verify_migration(
                    original, existing, TABLE_KEYS[row["kind"]]
                )

    results = []

    for row in plan:
        source = catalog.load_table(row["source_table"])

        if catalog.table_exists(row["target_table"]):
            target = catalog.load_table(row["target_table"])
        else:
            target = create_empty_table(
                catalog,
                source,
                row["target_table"],
                row["target_location"],
            )

        if target.location().rstrip("/") != row["target_location"]:
            raise RuntimeError("TARGET_LOCATION_MISMATCH")

        result = migrate_table(
            source,
            target,
            row["source_snapshot_id"],
            TABLE_KEYS[row["kind"]],
        )

        if result["source_count"] != row["source_count"]:
            raise RuntimeError("MIGRATED_COUNT_MISMATCH")

        if result["checksum"] != row["source_checksum"]:
            raise RuntimeError("MIGRATED_CHECKSUM_MISMATCH")

        results.append({
            "kind": row["kind"],
            "target_table": row["target_table"],
            **result,
        })

    return results


from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

from botocore.exceptions import ClientError


MIGRATION_BUCKET = "rebom-data-559987919299"
MIGRATION_LOCK_KEY = "silver/rescue/locks/migration.lock.json"


@contextmanager
def migration_lock(s3, bucket, migration_id):
    if bucket != MIGRATION_BUCKET:
        raise RuntimeError("MIGRATION_BUCKET_MISMATCH")

    if not isinstance(migration_id, str) or not migration_id.strip():
        raise RuntimeError("INVALID_MIGRATION_ID")

    record = {
        "migration_id": migration_id,
        "owner": uuid4().hex,
        "acquired_at": datetime.now(timezone.utc).isoformat(),
    }

    try:
        response = s3.put_object(
            Bucket=bucket,
            Key=MIGRATION_LOCK_KEY,
            Body=json.dumps(record).encode("utf-8"),
            ContentType="application/json",
            IfNoneMatch="*",
        )

    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")

        if code in {
            "PreconditionFailed", "412",
            "ConditionalRequestConflict", "409",
        }:
            raise RuntimeError("PROD_MIGRATION_LOCKED") from exc

        raise

    etag = response["ETag"]

    print("MIGRATION_LOCK: ACQUIRED")

    try:
        yield
    finally:
        s3.delete_object(
            Bucket=bucket,
            Key=MIGRATION_LOCK_KEY,
            IfMatch=etag,
        )

        print("MIGRATION_LOCK: RELEASED")


def validate_target_storage(s3, catalog, plan):
    for row in plan:
        location = row["target_location"].rstrip("/")

        expected_prefix = (
            f"s3://{MIGRATION_BUCKET}/silver/rescue/iceberg/"
        )

        if not location.startswith(expected_prefix):
            raise RuntimeError("INVALID_MIGRATION_TARGET_LOCATION")

        if catalog.table_exists(row["target_table"]):
            table = catalog.load_table(row["target_table"])

            if table.location().rstrip("/") != location:
                raise RuntimeError("TARGET_LOCATION_MISMATCH")

            continue

        prefix = location.removeprefix(
            f"s3://{MIGRATION_BUCKET}/"
        ) + "/"

        result = s3.list_objects_v2(
            Bucket=MIGRATION_BUCKET,
            Prefix=prefix,
            MaxKeys=1,
        )

        if result.get("KeyCount", 0) or result.get("Contents"):
            raise RuntimeError(
                f"TARGET_STORAGE_NOT_EMPTY: {location}"
            )

    return True


def validate_target_ownership(catalog, plan, migration_id):
    if not isinstance(migration_id, str) or not migration_id.strip():
        raise RuntimeError("INVALID_MIGRATION_ID")

    for row in plan:
        if not catalog.table_exists(row["target_table"]):
            continue

        target = catalog.load_table(row["target_table"])
        target.refresh()

        owner = target.properties.get("rebom.migration.id")

        if owner != migration_id:
            raise RuntimeError(
                f"TARGET_MIGRATION_OWNER_MISMATCH: {row['target_table']}"
            )

    return True


def validate_source_snapshots_current(catalog, plan):
    for row in plan:
        source = catalog.load_table(row["source_table"])
        source.refresh()
        snapshot = source.current_snapshot()

        if (
            snapshot is None
            or snapshot.snapshot_id != row["source_snapshot_id"]
        ):
            raise RuntimeError(
                f"SOURCE_SNAPSHOT_CHANGED: {row['kind']}"
            )

    return True


def execute_migration(
    s3,
    catalog,
    plan_path,
    migration_id,
    create_empty_table,
    expected_plan,
    *,
    baseline_evidence,
):
    plan = load_migration_plan(plan_path)

    with migration_lock(
        s3,
        MIGRATION_BUCKET,
        migration_id,
    ):
        validate_source_snapshots_current(catalog, plan)
        validate_saved_plan(
            catalog, plan, expected_plan
        )

        print("MIGRATION_SOURCE_PREFLIGHT: PASS")

        validate_target_storage(
            s3, catalog, plan
        )

        validate_target_ownership(catalog, plan, migration_id)

        print("MIGRATION_TARGET_PREFLIGHT: PASS")

        evidence = (
            baseline_evidence()
            if callable(baseline_evidence)
            else baseline_evidence
        )

        baseline = build_cutover_baseline(
            plan, **evidence
        )

        print("CUTOVER_BASELINE_PREFLIGHT: PASS")

        validate_source_snapshots_current(catalog, plan)

        def create_owned_table(catalog, source, name, location):
            target = create_empty_table(
                catalog, source, name, location,
                migration_id=migration_id,
            )
            target.refresh()
            if target.properties.get("rebom.migration.id") != migration_id:
                raise RuntimeError("TARGET_MIGRATION_OWNER_MISMATCH")
            return target

        validate_target_ownership(catalog, plan, migration_id)

        results = migrate_all_tables(
            catalog,
            plan,
            expected_plan,
            create_owned_table,
        )

        validate_target_ownership(catalog, plan, migration_id)

        validate_source_snapshots_current(catalog, plan)

        if len(results) != 5:
            raise RuntimeError("INCOMPLETE_MIGRATION")

        if any(row["status"] != "PASS" for row in results):
            raise RuntimeError("MIGRATION_VERIFICATION_FAILED")

        result = {
            "migration_id": migration_id,
            "table_count": len(results),
            "source_count": sum(
                row["source_count"] for row in results
            ),
            "target_count": sum(
                row["target_count"] for row in results
            ),
            "tables": results,
            "status": "PASS",
        }

        record = build_migration_record(plan, result)

        record = attach_cutover_baseline(
            record, baseline
        )

        saved = save_migration_record(
            s3, MIGRATION_BUCKET, record
        )

        result["record_status"] = saved
        result["activation_status"] = "BLOCKED"

        print("MIGRATION_COMPLETION_RECORD:", saved)

        return result


def build_migration_record(plan, result):
    if result["status"] != "PASS":
        raise RuntimeError("MIGRATION_NOT_VERIFIED")

    if len(plan) != 5 or len(result["tables"]) != 5:
        raise RuntimeError("INCOMPLETE_MIGRATION_RECORD")

    planned = {row["kind"]: row for row in plan}
    completed = {
        row["kind"]: row
        for row in result["tables"]
    }

    if set(planned) != set(TABLE_KEYS):
        raise RuntimeError("INVALID_PLANNED_TABLES")

    if set(completed) != set(planned):
        raise RuntimeError("MIGRATION_RECORD_KIND_MISMATCH")

    tables = []

    for kind in TABLE_KEYS:
        original = planned[kind]
        migrated = completed[kind]

        checks = (
            migrated["status"] == "PASS",
            migrated["target_table"] == original["target_table"],
            migrated["source_snapshot_id"] == original["source_snapshot_id"],
            migrated["source_count"] == original["source_count"],
            migrated["target_count"] == original["source_count"],
            migrated["checksum"] == original["source_checksum"],
            migrated["duplicate_count"] == 0,
        )

        if not all(checks):
            raise RuntimeError(
                f"MIGRATION_RECORD_EVIDENCE_MISMATCH: {kind}"
            )

        snapshot_id = migrated["target_snapshot_id"]

        if original["source_count"] > 0 and (
            type(snapshot_id) is not int or snapshot_id <= 0
        ):
            raise RuntimeError("TARGET_SNAPSHOT_REQUIRED")

        tables.append({
            "kind": kind,
            "source_table": original["source_table"],
            "target_table": original["target_table"],
            "source_snapshot_id": original["source_snapshot_id"],
            "target_snapshot_id": snapshot_id,
            "row_count": original["source_count"],
            "checksum": original["source_checksum"],
        })

    return {
        "migration_id": result["migration_id"],
        "source_environment": "test",
        "target_environment": "prod",
        "table_count": len(tables),
        "total_row_count": sum(
            row["row_count"] for row in tables
        ),
        "tables": tables,
        "status": "MIGRATION_VERIFIED",
        "activation_status": "BLOCKED",
    }


def save_migration_record(s3, bucket, record):
    import re

    if bucket != MIGRATION_BUCKET:
        raise RuntimeError("MIGRATION_BUCKET_MISMATCH")

    migration_id = record.get("migration_id")

    if not isinstance(migration_id, str) or not re.fullmatch(
        r"[A-Za-z0-9_-]{1,128}", migration_id
    ):
        raise RuntimeError("INVALID_MIGRATION_ID")

    if (
        record.get("status") != "MIGRATION_VERIFIED"
        or record.get("activation_status") != "BLOCKED"
        or record.get("source_environment") != "test"
        or record.get("target_environment") != "prod"
        or record.get("table_count") != 5
    ):
        raise RuntimeError("INVALID_MIGRATION_RECORD")

    key = f"silver/rescue/migration/{migration_id}/completed.json"

    payload = json.dumps(
        record,
        ensure_ascii=False,
        sort_keys=True,
        indent=2,
    ).encode("utf-8")

    try:
        s3.put_object(
            Bucket=bucket,
            Key=key,
            Body=payload,
            ContentType="application/json",
            IfNoneMatch="*",
        )

    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")

        if code not in {"PreconditionFailed", "412"}:
            raise

        existing = json.loads(
            s3.get_object(
                Bucket=bucket,
                Key=key,
            )["Body"].read()
        )

        if existing != record:
            raise RuntimeError("MIGRATION_RECORD_CONFLICT") from exc

        return "REUSED"

    return "CREATED"


def build_cutover_baseline(
    plan,
    notice,
    photo,
    shelter,
    ready,
    notice_stage,
    photo_manifest,
):
    import re

    planned = {row["kind"]: row for row in plan}

    if len(plan) != 5 or set(planned) != set(TABLE_KEYS):
        raise RuntimeError("INVALID_CUTOVER_PLAN")

    bronze_run_id = ready.get("bronze_run_id")
    photo_run_id = ready.get("photo_run_id")

    for run_id in (bronze_run_id, photo_run_id):
        if not isinstance(run_id, str) or not re.fullmatch(
            r"\d{8}T\d{6}-[0-9a-f]{6}", run_id
        ):
            raise RuntimeError("INVALID_CUTOVER_RUN_ID")

    if notice_stage != "COMPLETED":
        raise RuntimeError("CUTOVER_NOTICE_NOT_COMPLETED")

    if (
        ready.get("status") != "READY"
        or ready.get("notice_run_id") != bronze_run_id
        or notice.get("run_id") != bronze_run_id
        or shelter.get("run_id") != bronze_run_id
        or photo.get("run_id") != photo_run_id
        or photo_manifest.get("run_id") != photo_run_id
        or photo_manifest.get("bronze_run_id") != bronze_run_id
        or photo_manifest.get("status") != "ok"
    ):
        raise RuntimeError("CUTOVER_RUN_MISMATCH")

    if (
        photo.get("manifest_status") != "ok"
        or photo.get("processing_status") != "APPLIED"
        or shelter.get("status") != "COMPLETED"
    ):
        raise RuntimeError("CUTOVER_NOT_COMPLETED")

    for kind, snapshot_id in (
        ("notice_table", notice.get("notice_snapshot_id")),
        ("image_table", photo.get("current_snapshot_id")),
        ("shelter_table", shelter.get("shelter_snapshot_id")),
    ):
        if snapshot_id != planned[kind]["source_snapshot_id"]:
            raise RuntimeError(
                f"CUTOVER_SNAPSHOT_MISMATCH: {kind}"
            )

    if (
        ready.get("notice_table") != planned["notice_table"]["source_table"]
        or notice.get("notice_table") != planned["notice_table"]["source_table"]
        or ready.get("photo_table") != planned["image_table"]["source_table"]
        or shelter.get("shelter_table") != planned["shelter_table"]["source_table"]
        or ready.get("notice_snapshot_id") != notice.get("notice_snapshot_id")
        or ready.get("photo_snapshot_id") != photo.get("current_snapshot_id")
        or not photo.get("snapshot_checksum")
        or ready.get("photo_snapshot_checksum") != photo.get("snapshot_checksum")
    ):
        raise RuntimeError("CUTOVER_READY_EVIDENCE_MISMATCH")

    publish_seq = ready.get("publish_seq")

    if type(publish_seq) is not int or publish_seq <= 0:
        raise RuntimeError("INVALID_CUTOVER_PUBLISH_SEQ")

    return {
        "bronze_run_id": bronze_run_id,
        "notice_run_id": bronze_run_id,
        "photo_run_id": photo_run_id,
        "shelter_run_id": bronze_run_id,
        "previous_publish_id": ready.get("publish_id"),
        "previous_publish_seq": publish_seq,
        "photo_failed_count": photo.get("failed_count"),
        "photo_needs_review": photo.get("needs_review"),
        "shelter_conflict_count": shelter.get("conflict_count"),
        "status": "BASELINE_CANDIDATE",
        "activation_status": "BLOCKED",
    }


def attach_cutover_baseline(record, baseline):
    from rebom.storage.silver.cutover_guard import parse_run_time

    if (
        record.get("status") != "MIGRATION_VERIFIED"
        or record.get("activation_status") != "BLOCKED"
    ):
        raise RuntimeError("INVALID_MIGRATION_RECORD")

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

    existing = record.get("cutover_baseline")

    if existing is not None and existing != baseline:
        raise RuntimeError("CUTOVER_BASELINE_CONFLICT")

    return {
        **record,
        "cutover_baseline": dict(baseline),
        "activation_status": "BLOCKED",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    if args.apply:
        raise RuntimeError("PROD_MIGRATION_DISABLED")

    print(json.dumps(TABLE_KEYS, indent=2))
    print("MODE: PLAN")
    print("AWS_ACCESS: FALSE")
    print("PROD_MIGRATION_PLAN: PASS")


if __name__ == "__main__":
    main()
