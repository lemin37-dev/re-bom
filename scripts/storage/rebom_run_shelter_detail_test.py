import argparse
from rebom.storage.silver.shelter_detail_state import check_run_order, save_run_state
import boto3
from contextlib import nullcontext
import json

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

        base_rows = base_table.scan().to_arrow().to_pylist()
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

        output = {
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


    print(json.dumps(output, ensure_ascii=False, indent=2))
    print("RESULT: PASS")


if __name__ == "__main__":
    main()
