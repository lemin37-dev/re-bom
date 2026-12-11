import argparse
from rebom.storage.silver.shelter_detail_state import check_run_order, save_run_state
import boto3
from contextlib import nullcontext
import json
import base64
import os
from pathlib import Path
from datetime import datetime, timezone

from rebom.ingestion.storage import S3Store
from rebom.ingestion.shelter_environment import validate_shelter_environment
from rebom.storage.silver.shelter_detail_writer_lock import shelter_detail_writer_lock
from rebom.storage.silver.aws_catalog import get_aws_catalog
from rebom.storage.silver.environment_config import get_silver_environment
from rebom.storage.silver.load_shelter_collection import prepare_shelter_details
from rebom.storage.silver.shelter_detail_incremental import (
    prepare_approved_shelter_detail_delta,
)
from rebom.storage.silver.shelter_detail_apply import (
    validate_detail_table,
    apply_shelter_detail_delta,
)


def load_recovery_evidence(path):
    if path is None:
        return {}

    data = json.loads(
        Path(path).read_text(encoding="utf-8-sig")
    )

    if not isinstance(data, dict):
        raise ValueError("INVALID_RECOVERY_EVIDENCE")

    for key, record in data.items():
        if not key or not isinstance(record, dict):
            raise ValueError("INVALID_RECOVERY_RECORD")

    return data


def load_signed_recovery_evidence(
    path, environment, public_key
):
    from rebom.storage.silver.shelter_recovery_signature import (
        verify_signed_evidence,
    )

    if not public_key:
        raise ValueError("RECOVERY_PUBLIC_KEY_MISSING")

    envelope = json.loads(
        Path(path).read_text(encoding="utf-8-sig")
    )

    key = base64.b64decode(
        public_key, validate=True
    )

    if len(key) != 32:
        raise ValueError("INVALID_RECOVERY_PUBLIC_KEY")

    return verify_signed_evidence(
        envelope, key, environment
    )


def resolve_recovery_evidence(
    store, environment, local_evidence, environ
):
    from rebom.storage.silver.shelter_recovery_store import (
        load_pinned_recovery_evidence,
    )

    enabled = environ.get(
        "REBOM_SHELTER_RECOVERY_ENABLED", "0"
    )

    if enabled not in ("0", "1"):
        raise ValueError("INVALID_RECOVERY_ENABLED")

    if enabled == "0":
        return local_evidence

    if local_evidence:
        raise ValueError("RECOVERY_EVIDENCE_SOURCE_CONFLICT")

    return load_pinned_recovery_evidence(
        store=store,
        environment=environment,
        expected_sha256=environ.get(
            "REBOM_SHELTER_RECOVERY_SHA256", ""
        ),
        public_key=environ.get(
            "REBOM_SHELTER_RECOVERY_PUBLIC_KEY", ""
        ),
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", default=None)
    parser.add_argument("--manifest-key", required=True)
    parser.add_argument("--base-run-id", default=None)
    parser.add_argument("--xcom-output", default=None)
    parser.add_argument("--environment", choices=["test", "prod"], default="test")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--recovery-evidence", default=None)
    parser.add_argument("--signed-recovery-evidence", default=None)
    args = parser.parse_args()

    if args.recovery_evidence and args.apply:
        parser.error(
            "Recovery evidence is currently dry-run only"
        )

    if args.recovery_evidence and args.signed_recovery_evidence:
        parser.error("RECOVERY_EVIDENCE_SOURCE_CONFLICT")

    if args.signed_recovery_evidence and args.apply:
        parser.error(
            "Signed recovery evidence is currently dry-run only"
        )

    if args.signed_recovery_evidence:
        recovery_evidence = load_signed_recovery_evidence(
            args.signed_recovery_evidence,
            args.environment,
            os.getenv("REBOM_SHELTER_RECOVERY_PUBLIC_KEY"),
        )
    else:
        recovery_evidence = load_recovery_evidence(
            args.recovery_evidence
        )

    bucket, prefix = validate_shelter_environment(args.environment)
    config = get_silver_environment(args.environment)

    session = boto3.Session(profile_name=args.profile)

    lock = (
        shelter_detail_writer_lock(
            session.client("s3"),
            bucket,
            args.manifest_key,
            environment=args.environment,
        )
        if args.apply
        else nullcontext()
    )

    with lock:

        got = get_aws_catalog(profile=args.profile)
        catalog = got[0] if isinstance(got, tuple) else got


        base_table = catalog.load_table(config.shelter_table)
        detail_table = catalog.load_table(config.shelter_detail_table)

        validate_detail_table(detail_table, environment=args.environment)

        from rebom.storage.silver.shelter_apply import validate_shelter_table
        from rebom.storage.silver.shelter_journal import load_completed

        validate_shelter_table(base_table, args.environment)

        if args.base_run_id:
            completed = load_completed(
                session.client("s3"),
                bucket,
                args.base_run_id,
                args.environment,
            )

            if not completed or completed.get("status") != "COMPLETED":
                raise RuntimeError("BASE_SHELTER_RUN_NOT_COMPLETED")

            if completed.get("run_id") != args.base_run_id:
                raise RuntimeError("BASE_SHELTER_RUN_MISMATCH")

            if completed.get("shelter_table") != config.shelter_table:
                raise RuntimeError("BASE_SHELTER_TABLE_MISMATCH")

            base_snapshot_id = completed["shelter_snapshot_id"]

        else:
            snapshot = base_table.current_snapshot()

            if snapshot is None:
                raise RuntimeError("BASE_SHELTER_SNAPSHOT_MISSING")

            base_snapshot_id = snapshot.snapshot_id

        if base_table.snapshot_by_id(base_snapshot_id) is None:
            raise RuntimeError("BASE_SHELTER_SNAPSHOT_NOT_FOUND")

        base_rows = base_table.scan(
            snapshot_id=base_snapshot_id
        ).to_arrow().to_pylist()

        print("BASE_SHELTER_SNAPSHOT:", base_snapshot_id)
        previous_rows = detail_table.scan().to_arrow().to_pylist()

        store = S3Store(session.client("s3"), bucket, prefix)

        if (
            os.getenv("REBOM_SHELTER_RECOVERY_ENABLED", "0") == "1"
            and (
                args.recovery_evidence
                or args.signed_recovery_evidence
            )
        ):
            raise ValueError("RECOVERY_EVIDENCE_SOURCE_CONFLICT")

        recovery_evidence = resolve_recovery_evidence(
            store,
            args.environment,
            recovery_evidence,
            os.environ,
        )

        prepared = prepare_shelter_details(
            store,
            args.manifest_key,
            base_rows,
        )

        run_order = check_run_order(store, prepared["source_run_id"])

        delta = prepare_approved_shelter_detail_delta(
            prepared["merged"],
            previous_rows,
            recovery_evidence=recovery_evidence,
            now=datetime.now(timezone.utc),
        )

        result = apply_shelter_detail_delta(
            detail_table,
            delta["delta_rows"],
            apply=args.apply,
            environment=args.environment,
        )

        if args.apply:
            snapshot = detail_table.current_snapshot()

            save_run_state(
                store,
                prepared["source_run_id"],
                snapshot.snapshot_id if snapshot else None,
            )

        snapshot = detail_table.current_snapshot()

        output = {
            "base_run_id": args.base_run_id,
            "base_snapshot_id": base_snapshot_id,
            "silver_snapshot_id": snapshot.snapshot_id if snapshot else None,
            "run_order": run_order,
            "environment": args.environment,
            "base_table": config.shelter_table,
            "detail_table": config.shelter_detail_table,
            "source_run_id": prepared["source_run_id"],
            "collection_status": prepared["collection_status"],
            "merge_summary": prepared["summary"],
            "previous_count": len(previous_rows),
            "planned_inserts": len(delta["insert_rows"]),
            "planned_updates": len(delta["update_rows"]),
            "unchanged": len(delta["unchanged_keys"]),
            "deferred": len(delta["deferred_keys"]),
            "deleted": delta["deleted_count"],
            "coordinate_recovery": delta["coordinate_recovery"],
            "recovery_approval": delta["recovery_approval"],
            "write_result": result,
        }


    if args.xcom_output:
        target = Path(args.xcom_output)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(output, ensure_ascii=False),
            encoding="utf-8",
        )

    print(json.dumps(output, ensure_ascii=False, indent=2))
    print("RESULT: PASS")


if __name__ == "__main__":
    main()
