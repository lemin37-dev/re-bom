import argparse
from rebom.storage.silver.shelter_detail_state import check_run_order, save_run_state
import boto3
from contextlib import nullcontext
import json
from pathlib import Path

from rebom.ingestion.storage import S3Store
from rebom.ingestion.shelter_environment import validate_shelter_environment
from rebom.storage.silver.shelter_detail_writer_lock import shelter_detail_writer_lock
from rebom.storage.silver.aws_catalog import get_aws_catalog
from rebom.storage.silver.environment_config import get_silver_environment
from rebom.storage.silver.load_shelter_collection import prepare_shelter_details
from rebom.storage.silver.shelter_detail_incremental import prepare_shelter_detail_delta
from rebom.storage.silver.shelter_detail_apply import (
    validate_detail_table,
    apply_shelter_detail_delta,
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", default=None)
    parser.add_argument("--manifest-key", required=True)
    parser.add_argument("--base-run-id", default=None)
    parser.add_argument("--xcom-output", default=None)
    parser.add_argument("--environment", choices=["test", "prod"], default="test")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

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

        prepared = prepare_shelter_details(
            store,
            args.manifest_key,
            base_rows,
        )

        run_order = check_run_order(store, prepared["source_run_id"])

        delta = prepare_shelter_detail_delta(
            prepared["merged"],
            previous_rows,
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
