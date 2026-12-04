"""Backfill normalized shelter regions from existing Silver addresses."""

import argparse
from collections import Counter
from datetime import datetime, timezone
from uuid import uuid4

import boto3

from rebom.storage.cleaning.region import normalize_sido
from rebom.storage.silver.aws_catalog import get_aws_catalog
from rebom.storage.silver.environment_config import get_silver_environment
from rebom.storage.silver.shelter_apply import (
    apply_shelter_delta,
    validate_shelter_table,
)
from rebom.storage.silver.shelter_journal import (
    list_run_ids,
    load_completed,
    shelter_writer_lock,
)


BUCKET = "rebom-data-559987919299"


def index_shelters(rows):
    indexed = {}

    for row in rows:
        key = row.get("care_reg_no")

        if not key or key in indexed:
            raise RuntimeError("INVALID_OR_DUPLICATE_SHELTER_KEY")

        indexed[key] = row

    return indexed


def prepare_backfill(rows):
    updates = []
    regions = Counter()

    for row in rows:
        sido = normalize_sido(row.get("care_address"))
        regions[sido] += 1

        if row.get("sido") != sido:
            candidate = dict(row)
            candidate["sido"] = sido
            updates.append(candidate)

    return updates, regions


def execute(args, catalog, s3):
    config = get_silver_environment(args.environment)

    table = catalog.load_table(config.shelter_table)
    validate_shelter_table(table, args.environment)

    pending = [
        run_id
        for run_id in list_run_ids(s3, BUCKET, args.environment)
        if load_completed(
            s3, BUCKET, run_id, args.environment
        ) is None
    ]

    if pending:
        raise RuntimeError(f"UNFINISHED_SHELTER_RUNS: {pending}")

    if "sido" not in {f.name for f in table.schema().fields}:
        raise RuntimeError("SIDO_COLUMN_MISSING")

    snapshot = table.current_snapshot()

    if snapshot is None:
        raise RuntimeError("SHELTER_SNAPSHOT_MISSING")

    before_snapshot = snapshot.snapshot_id

    rows = table.scan().to_arrow().to_pylist()
    before = index_shelters(rows)

    updates, regions = prepare_backfill(rows)

    print("MODE:", "APPLY" if args.apply else "DRY_RUN")
    print("TABLE:", config.shelter_table)
    print("BEFORE_SNAPSHOT:", before_snapshot)
    print("TOTAL:", len(rows))
    print("UNIQUE:", len(before))
    print("EXPECTED_UPDATE:", len(updates))
    print("REGION_COUNT:", len(set(regions) - {None}))
    print("UNCLASSIFIED:", regions.get(None, 0))

    for region, count in regions.most_common():
        print(region, count)

    if not args.apply:
        print("ICEBERG_WRITE: False")
        return

    if args.expected_snapshot != before_snapshot:
        raise RuntimeError("SHELTER_BASE_SNAPSHOT_CHANGED")

    if regions.get(None, 0):
        raise RuntimeError("UNCLASSIFIED_SHELTER_REGION")

    table.refresh()

    if table.current_snapshot().snapshot_id != before_snapshot:
        raise RuntimeError("SHELTER_BASE_SNAPSHOT_CHANGED")

    result = apply_shelter_delta(
        table,
        updates,
        environment=args.environment,
    )

    table.refresh()

    stored = table.scan().to_arrow().to_pylist()
    after = index_shelters(stored)

    if set(before) != set(after):
        raise RuntimeError("SHELTER_KEYS_CHANGED")

    for key, old in before.items():
        expected = dict(old)
        expected["sido"] = normalize_sido(old.get("care_address"))

        if after[key] != expected:
            raise RuntimeError(f"SHELTER_DATA_MISMATCH: {key}")

    if result["inserted"] != 0 or result["updated"] != len(updates):
        raise RuntimeError("SHELTER_WRITE_COUNT_MISMATCH")

    after_snapshot = table.current_snapshot().snapshot_id

    if not updates and (
        result["iceberg_write"] or after_snapshot != before_snapshot
    ):
        raise RuntimeError("UNEXPECTED_ICEBERG_WRITE")

    print("APPLY_RESULT:", result)
    print("AFTER_SNAPSHOT:", after_snapshot)
    print("ORIGINAL_FIELDS_PRESERVED: PASS")
    print("VERIFICATION: PASS")


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--profile")
    parser.add_argument("--environment", choices=("test",), default="test")
    parser.add_argument("--expected-snapshot", type=int)
    parser.add_argument("--apply", action="store_true")

    args = parser.parse_args()

    if args.apply and args.expected_snapshot is None:
        parser.error("--apply requires --expected-snapshot")

    session = boto3.Session(
        profile_name=args.profile,
        region_name="ap-northeast-2",
    )

    s3 = session.client("s3")
    catalog = get_aws_catalog(profile=args.profile)

    if args.apply:
        run_id = (
            datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
            + "-"
            + uuid4().hex[:6]
        )

        with shelter_writer_lock(
            s3, BUCKET, run_id, args.environment
        ):
            execute(args, catalog, s3)
    else:
        execute(args, catalog, s3)


if __name__ == "__main__":
    main()