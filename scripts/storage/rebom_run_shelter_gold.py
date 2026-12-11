import argparse
import json
from pathlib import Path
from contextlib import nullcontext
from datetime import datetime, timezone
from uuid import uuid4

import boto3

from rebom.common.gold_catalog import get_gold_environment
from rebom.ingestion.shelter_environment import validate_shelter_environment
from rebom.ingestion.storage import S3Store
from rebom.storage.silver.aws_catalog import get_aws_catalog
from rebom.storage.silver.environment_config import get_silver_environment
from rebom.storage.silver.shelter_detail_state import STATE_KEY
from rebom.storage.silver.shelter_detail_apply import validate_detail_table
from rebom.storage.gold.shelter_serving import (
    TABLE,
    POLICY_VERSION,
    validate_gold_table,
    prepare_shelter_gold_delta,
    apply_shelter_gold_delta,
)
from rebom.storage.gold.shelter_execution import (
    gold_writer_lock,
    check_gold_order,
    save_gold_state,
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", default=None)
    parser.add_argument(
        "--environment", choices=["test", "prod"], default="test"
    )
    parser.add_argument("--expected-silver-run-id")
    parser.add_argument("--expected-silver-snapshot-id", type=int)
    parser.add_argument("--xcom-output")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    environment = args.environment

    bucket, prefix = validate_shelter_environment(environment)

    silver_config = get_silver_environment(environment)
    gold_config = get_gold_environment(environment)

    session = boto3.Session(profile_name=args.profile)
    s3 = session.client("s3")

    silver_store = S3Store(s3, bucket, prefix)
    gold_store = S3Store(s3, bucket)

    gold_run_id = (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        + "-" + uuid4().hex[:8]
    )

    lock = (
        gold_writer_lock(s3, bucket, gold_run_id, environment)
        if args.apply else nullcontext()
    )

    with lock:
        raw_state = silver_store.get_bytes(STATE_KEY)

        if raw_state is None:
            raise RuntimeError("SILVER_STATE_NOT_FOUND")

        state = json.loads(raw_state)

        silver_run_id = state["last_successful_run_id"]
        silver_snapshot_id = state["snapshot_id"]

        if (
            args.expected_silver_run_id is not None
            and silver_run_id != args.expected_silver_run_id
        ):
            raise RuntimeError("EXPECTED_SILVER_RUN_MISMATCH")

        if (
            args.expected_silver_snapshot_id is not None
            and silver_snapshot_id != args.expected_silver_snapshot_id
        ):
            raise RuntimeError("EXPECTED_SILVER_SNAPSHOT_MISMATCH")

        run_order = check_gold_order(
            gold_store,
            silver_run_id,
            silver_snapshot_id,
            environment,
        )

        catalog = get_aws_catalog(profile=args.profile)

        silver_table = catalog.load_table(
            silver_config.shelter_detail_table
        )
        gold_table = catalog.load_table(
            gold_config.table(TABLE)
        )

        validate_detail_table(silver_table, environment)
        validate_gold_table(gold_table, environment)

        if silver_table.snapshot_by_id(silver_snapshot_id) is None:
            raise RuntimeError("SILVER_SNAPSHOT_NOT_FOUND")

        rows = silver_table.scan(
            snapshot_id=silver_snapshot_id
        ).to_arrow().to_pylist()

        previous = gold_table.scan().to_arrow().to_pylist()

        plan = prepare_shelter_gold_delta(
            rows,
            previous,
            silver_snapshot_id,
            gold_run_id,
        )

        write_result = apply_shelter_gold_delta(
            gold_table,
            plan["delta_rows"],
            apply=args.apply,
            environment=environment,
        )

        gold_snapshot = gold_table.current_snapshot()
        gold_snapshot_id = (
            gold_snapshot.snapshot_id if gold_snapshot else None
        )

        projected = {
            row["care_reg_no"]: row for row in previous
        }

        projected.update({
            row["care_reg_no"]: row
            for row in plan["delta_rows"]
        })

        displayable = sum(
            bool(row["map_displayable"])
            for row in projected.values()
        )

        if args.apply:
            if gold_snapshot_id is None:
                raise RuntimeError("GOLD_SNAPSHOT_NOT_FOUND")

            save_gold_state(
                gold_store,
                silver_run_id,
                silver_snapshot_id,
                gold_run_id,
                gold_snapshot_id,
                POLICY_VERSION,
                environment,
            )

        result = {
            "environment": environment,
            "run_order": run_order,
            "silver_table": silver_config.shelter_detail_table,
            "gold_table": gold_config.table(TABLE),
            "silver_run_id": silver_run_id,
            "silver_snapshot_id": silver_snapshot_id,
            "gold_run_id": gold_run_id,
            "gold_snapshot_id": gold_snapshot_id,
            "policy_version": POLICY_VERSION,
            "source_count": len(rows),
            "previous_count": len(previous),
            "planned_inserts": len(plan["insert_rows"]),
            "planned_updates": len(plan["update_rows"]),
            "unchanged": len(plan["unchanged_keys"]),
            "retained": len(plan["retained_keys"]),
            "deleted": 0,
            "projected_count": len(projected),
            "map_displayable": displayable,
            "map_blocked": len(projected) - displayable,
            "write_result": write_result,
        }

        if args.xcom_output:
            target = Path(args.xcom_output)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(result),
                encoding="utf-8",
            )

        print(json.dumps(result, indent=2))
        print("RESULT: PASS")


if __name__ == "__main__":
    main()
