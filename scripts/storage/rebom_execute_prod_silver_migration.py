"""Execute the verified Silver production migration."""

import argparse
import json
import runpy
import tempfile
from pathlib import Path

import boto3

from rebom.storage.silver.aws_catalog import get_aws_catalog


PROFILE = "rebom-seoul"
REGION = "ap-northeast-2"
ACCOUNT = "559987919299"
BUCKET = "rebom-data-559987919299"

MIGRATION_ID = "silver-prod-20261201"
RUN_ID = "20261201T030013-a7fbd2"
PHOTO_RUN_ID = "20261201T030653-96ce32"

SCRIPT_DIR = Path(__file__).resolve().parent

PLAN_PATH = (
    Path(tempfile.gettempdir())
    / "rebom-migration"
    / "silver-prod-20261201-plan.json"
)


def read_json(s3, key):
    return json.loads(
        s3.get_object(
            Bucket=BUCKET,
            Key=key,
        )["Body"].read()
    )


def load_baseline_evidence(s3):
    for key in (
        "state/rescue_state.json",
        "state/rescue_events_state.json",
    ):
        state = read_json(s3, key)

        if state.get("last_run_id") != RUN_ID:
            raise RuntimeError("BRONZE_EVENT_STATE_CHANGED")

    base = "bench_tmp/b-storage-test"

    notice_prefix = (
        f"{base}/journal-recovery-20261111/run_id={RUN_ID}"
    )

    stage = read_json(
        s3, f"{notice_prefix}/stages/03_COMPLETED.json"
    )

    if stage.get("run_id") != RUN_ID:
        raise RuntimeError("NOTICE_STAGE_RUN_MISMATCH")

    return {
        "notice": read_json(
            s3, f"{notice_prefix}/notice_snapshot.json"
        ),
        "notice_stage": stage.get("stage"),
        "photo": read_json(
            s3, f"{base}/journals/photo_auto_runs/{PHOTO_RUN_ID}.json"
        ),
        "shelter": read_json(
            s3, f"{base}/shelter-journal/run_id={RUN_ID}/completed.json"
        ),
        "ready": read_json(
            s3, f"{base}/publish/silver_{RUN_ID}.json"
        ),
        "photo_manifest": read_json(
            s3,
            f"bronze/rescue/image_runs/dt=2026-12-01/run_id={PHOTO_RUN_ID}/manifest.json",
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--confirm-migration-id")
    parser.add_argument("--confirm-writers-stopped", action="store_true")
    args = parser.parse_args()

    if args.apply:
        if args.confirm_migration_id != MIGRATION_ID:
            raise RuntimeError("MIGRATION_CONFIRMATION_REQUIRED")
        if not args.confirm_writers_stopped:
            raise RuntimeError("WRITER_STOP_CONFIRMATION_REQUIRED")

    session = boto3.Session(
        profile_name=PROFILE,
        region_name=REGION,
    )

    identity = session.client("sts").get_caller_identity()

    if identity["Account"] != ACCOUNT:
        raise RuntimeError("AWS_ACCOUNT_MISMATCH")

    if session.region_name != REGION:
        raise RuntimeError("AWS_REGION_MISMATCH")

    print("AWS_ACCOUNT: PASS")
    print("AWS_REGION: PASS")

    s3 = session.client("s3")
    catalog = get_aws_catalog(profile=PROFILE, region=REGION)

    creator = runpy.run_path(str(
        SCRIPT_DIR / "rebom_create_prod_silver_tables.py"
    ))

    migration = runpy.run_path(str(
        SCRIPT_DIR / "rebom_migrate_prod_silver.py"
    ))

    expected = creator["build_plan"]()
    plan = migration["load_migration_plan"](PLAN_PATH)

    migration["validate_saved_plan"](catalog, plan, expected)
    migration["validate_source_snapshots_current"](catalog, plan)

    print("SOURCE_PREFLIGHT: PASS")

    migration["validate_target_storage"](s3, catalog, plan)
    migration["validate_target_ownership"](
        catalog, plan, MIGRATION_ID
    )

    print("TARGET_PREFLIGHT: PASS")

    evidence = load_baseline_evidence(s3)

    baseline = migration["build_cutover_baseline"](
        plan, **evidence
    )

    for key in (
        "state/rescue_state.json",
        "state/rescue_events_state.json",
    ):
        state = read_json(s3, key)

        if state.get("last_run_id") != RUN_ID:
            raise RuntimeError("BRONZE_EVENT_STATE_CHANGED")

    migration["validate_source_snapshots_current"](catalog, plan)

    print("STATE_PREFLIGHT: PASS")
    print(json.dumps(baseline, indent=2))
    print("MIGRATION_ID:", MIGRATION_ID)
    print("TOTAL_TABLES:", len(plan))
    print("TOTAL_ROWS:", sum(row["source_count"] for row in plan))
    if args.apply:
        print("MODE: APPLY")
        result = migration["execute_migration"](
            s3=s3,
            catalog=catalog,
            plan_path=PLAN_PATH,
            migration_id=MIGRATION_ID,
            create_empty_table=creator["create_empty_table"],
            expected_plan=expected,
            baseline_evidence=lambda: load_baseline_evidence(s3),
        )
        print(json.dumps(result, indent=2, default=str))
        print("PROD_MIGRATION_APPLY: PASS")
        return

    print("MODE: DRY_RUN")
    print("AWS_WRITE: FALSE")
    print("PROD_MIGRATION_DRY_RUN: PASS")


if __name__ == "__main__":
    main()
