"""Validate and optionally UPSERT prepared Silver rows into isolated AWS Glue Iceberg tables.

Usage:
  python scripts/storage/rebom_run_aws_silver.py --bronze-manifest PATH --event-manifest PATH
  python scripts/storage/rebom_run_aws_silver.py --bronze-manifest PATH --event-manifest PATH --apply

Requires manifest files and their referenced data files to be readable by the existing loaders.
The local journal and prepared parquet snapshot must be kept for reliable retries.
"""

import argparse
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from rebom.storage.silver.apply_silver_pipeline import prepare_arrow, upsert_notice
from rebom.storage.silver.aws_catalog import get_aws_catalog
from rebom.storage.silver.environment_config import get_silver_environment
from rebom.storage.silver.prepare_silver_pipeline import prepare_silver_pipeline
from rebom.storage.silver.reconcile_run_journal import reconcile_run
from rebom.storage.silver.run_journal import journal_path, read_run
from rebom.storage.silver.s3_run_snapshot import save_snapshot, restore_snapshot
from rebom.storage.silver.s3_run_journal import current_stage, write_stage, ensure_run_order
from rebom.storage.silver.run_journal import STAGES
import boto3


TEST_CONFIG = get_silver_environment("test")
PREFIX = f"{TEST_CONFIG.iceberg_prefix.rstrip('/')}/"
NOTICE_NAME = TEST_CONFIG.notice_table
HISTORY_NAME = TEST_CONFIG.history_table
NOTICE_KEYS = ("desertion_no",)
HISTORY_KEYS = ("run_id", "desertion_no", "observed_on", "event_type")
DEFAULT_JOURNAL = Path(".local") / "rebom" / "aws-real-20261111-journal"


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_table(table, expected_name, environment="test"):
    config = get_silver_environment(environment)
    expected = config.table_location(expected_name)
    actual = table.location().rstrip("/")
    if actual != expected:
        raise RuntimeError(f"Unsafe Iceberg table location: {actual}; expected: {expected}")


def get_tables(environment="test"):
    config = get_silver_environment(environment)
    catalog = get_aws_catalog()
    notice = catalog.load_table(config.notice_table)
    history = catalog.load_table(config.history_table)
    validate_table(notice, config.notice_table, environment)
    validate_table(history, config.history_table, environment)
    return catalog, notice, history


def index_rows(rows, keys):
    result = {}
    for row in rows:
        key = tuple(row.get(k) for k in keys)
        if any(value is None or value == "" for value in key):
            raise ValueError(f"Missing Iceberg key {keys}: {key}")
        if key in result:
            raise ValueError(f"Duplicate Iceberg key {keys}: {key}")
        result[key] = row
    return result


def verified_stored(catalog, name, expected_arrow, keys):
    if expected_arrow.num_rows == 0:
        return True  # Explicit no-op stage: no rows to write.
    expected = index_rows(expected_arrow.to_pylist(), keys)
    actual = index_rows(catalog.load_table(name).scan().to_arrow().to_pylist(), keys)
    return all(actual.get(key) == value for key, value in expected.items())


def load_history_observation(history_rows):
    dates = [row["observed_on"] for row in history_rows if row.get("observed_on")]
    return max(dates) if dates else None


def ops_report(args, s3):
    """--apply 일 때만 운영 기록용 건수 JSON 을 S3 에 남긴다 (rebom.storage.silver.ops_stats)."""
    if not args.apply or s3 is None or not args.s3_state_bucket:
        return None
    from rebom.storage.silver.ops_stats import reporter

    return reporter(s3, args.s3_state_bucket, args.environment)


def prepare_new(
    bronze_path, event_path, notice, history,
    dry_run_baseline_rows=None, apply=False, report=None,
):
    if apply and dry_run_baseline_rows is not None:
        raise RuntimeError("DRY_RUN_BASELINE_FORBIDDEN_FOR_APPLY")
    previous_notice = notice.scan().to_arrow().to_pylist()
    previous_history = history.scan().to_arrow().to_pylist()
    prepared = prepare_silver_pipeline(
        bronze_manifest_path=str(bronze_path),
        event_manifest_path=str(event_path),
        previous_silver_rows=previous_notice,
        previous_observed_on=load_history_observation(previous_history),
        dry_run_baseline_rows=dry_run_baseline_rows,
    )
    if report is not None:
        # 운영 기록(건수·충돌 목록)은 멈추기 전에 남긴다. 실패해도 Silver 처리에는 영향 없음
        report(prepared, previous_notice)
    if not prepared.get("ready"):
        raise RuntimeError(f"Silver preparation failed: {prepared.get('stage')}; {prepared.get('conflicts')}")

    notice_arrow = prepare_arrow(
        prepared["notice_delta_rows"], notice, NOTICE_KEYS, require_all_fields=True
    )
    history_arrow = prepare_arrow(
        prepared["history_rows"], history, HISTORY_KEYS, require_all_fields=True
    )
    if any(row["run_id"] != prepared["run_id"] for row in history_arrow.to_pylist()):
        raise ValueError("History run_id mismatch")
    return prepared, notice_arrow, history_arrow


def assert_schema(arrow, table):
    if not arrow.schema.equals(table.schema().as_arrow(), check_metadata=False):
        raise RuntimeError(f"Iceberg schema changed since preparation: {table.name()}")


def persisted_snapshot(run_dir, hashes, notice, history):
    metadata = json.loads((run_dir / "inputs.json").read_text(encoding="utf-8"))
    if metadata["hashes"] != hashes:
        raise RuntimeError("Existing run_id has different manifest content; refusing to reuse")
    if metadata["locations"] != [notice.location(), history.location()]:
        raise RuntimeError("Iceberg destination changed since preparation")
    notice_arrow = pq.read_table(run_dir / "notice.parquet")
    history_arrow = pq.read_table(run_dir / "history.parquet")
    assert_schema(notice_arrow, notice)
    assert_schema(history_arrow, history)
    return metadata["run_id"], notice_arrow, history_arrow


def store_snapshot(run_dir, run_id, hashes, notice, history, notice_arrow, history_arrow):
    run_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".prepare-", dir=run_dir.parent))
    try:
        pq.write_table(notice_arrow, staging / "notice.parquet")
        pq.write_table(history_arrow, staging / "history.parquet")
        metadata = {
            "run_id": run_id,
            "hashes": hashes,
            "locations": [notice.location(), history.location()],
        }
        (staging / "inputs.json").write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if run_dir.exists():
            raise RuntimeError(f"Prepared snapshot already exists: {run_dir}")
        os.rename(staging, run_dir)
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def output(run_id, notice_rows, history_rows, mode):
    print("RUN_ID:", run_id)
    print("NOTICE_PREPARED:", notice_rows)
    print("HISTORY_PREPARED:", history_rows)
    print("MODE:", mode)


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bronze-manifest", type=Path, required=True)
    parser.add_argument("--event-manifest", type=Path, required=True)
    parser.add_argument("--environment", choices=("test", "prod"), default="test")
    parser.add_argument("--apply", action="store_true", help="Write to isolated B-test Glue tables")
    parser.add_argument("--journal-dir", type=Path, default=DEFAULT_JOURNAL)
    parser.add_argument("--s3-state-bucket")
    parser.add_argument("--s3-state-prefix", default=None)
    return parser.parse_args()


def execute(args):
    config = get_silver_environment(args.environment)
    if args.environment == "prod":
        if args.s3_state_bucket != "rebom-data-559987919299":
            raise RuntimeError("PROD_NOTICE_BUCKET_MISMATCH")
        if args.s3_state_prefix != config.s3_state_prefix:
            raise RuntimeError("PROD_NOTICE_JOURNAL_PREFIX_MISMATCH")
    notice_name = config.notice_table
    history_name = config.history_table
    for path in (args.bronze_manifest, args.event_manifest):
        if not path.is_file():
            raise FileNotFoundError(path)
    hashes = [sha256_file(args.bronze_manifest), sha256_file(args.event_manifest)]
    catalog, notice, history = get_tables(args.environment)

    # The Bronze manifest gives the stable identity before any table-dependent preparation.
    bronze_manifest = json.loads(args.bronze_manifest.read_text(encoding="utf-8-sig"))
    run_id = bronze_manifest.get("run_id")
    if not isinstance(run_id, str):
        raise ValueError("Bronze manifest must contain run_id")
    journal_path(run_id, args.journal_dir)  # Validate run_id before using it in a path.
    run_dir = args.journal_dir / "prepared" / run_id
    record = read_run(run_id, args.journal_dir)

    state_s3 = None
    if args.s3_state_bucket:
        state_s3 = boto3.client("s3", region_name="ap-northeast-2")
        if args.environment == "prod":
            from rebom.storage.silver.cutover_guard import validate_cutover_run
            validate_cutover_run(
                state_s3, args.s3_state_bucket,
                config, run_id, "notice",
            )
        if args.apply:
            order = ensure_run_order(
                state_s3,
                args.s3_state_bucket,
                args.s3_state_prefix,
                run_id,
            )
            print("SILVER_RUN_ORDER_PRECHECK:", order)

        if not run_dir.exists():
            restored = restore_snapshot(
                state_s3,
                args.s3_state_bucket,
                args.s3_state_prefix,
                run_id,
                run_dir,
            )
            if restored:
                print("S3_PREPARED_SNAPSHOT: RESTORED")

    if run_dir.exists():
        run_id, notice_arrow, history_arrow = persisted_snapshot(
            run_dir, hashes, notice, history
        )
        print("PREPARED_SNAPSHOT: REUSED")
    else:
        if record is not None:
            raise RuntimeError("Journal exists but prepared snapshot is missing; investigate")
        try:
            prepared, notice_arrow, history_arrow = prepare_new(
                args.bronze_manifest, args.event_manifest, notice, history,
                apply=args.apply,
                report=ops_report(args, state_s3),
            )
        except RuntimeError as exc:
            if (
                args.apply
                or state_s3 is None
                or "Silver preparation failed: STATUS_HISTORY;" not in str(exc)
                or not any(
                    f"'{reason}'" in str(exc)
                    for reason in ("previous_not_found", "previous_not_protecting")
                )
            ):
                raise

            from rebom.storage.silver.load_silver_events import load_silver_events
            from rebom.storage.silver.dry_run_baseline import (
                build_dry_run_baseline,
            )
            from rebom.storage.silver.dry_run_previous_bronze import (
                fetch_previous_day_bronze,
            )

            with tempfile.TemporaryDirectory(
                prefix="rebom-previous-bronze-"
            ) as previous_dir:
                previous_bronze = fetch_previous_day_bronze(
                    state_s3, args.s3_state_bucket, run_id, previous_dir
                )
                events = load_silver_events(args.event_manifest, run_id)

                baseline = build_dry_run_baseline(
                    notice.scan().to_arrow().to_pylist(),
                    previous_bronze,
                    events["rows_by_kind"]["events"],
                )

                prepared, notice_arrow, history_arrow = prepare_new(
                    args.bronze_manifest, args.event_manifest, notice, history,
                    apply=False, dry_run_baseline_rows=baseline,
                )

            print("DRY_RUN_BASELINE_RECOVERY: PASS")
        if prepared["run_id"] != run_id:
            raise RuntimeError("Run ID differs from verified Bronze manifest")
        assert_schema(notice_arrow, notice)
        assert_schema(history_arrow, history)
        if args.apply:
            store_snapshot(
                run_dir, run_id, hashes, notice, history, notice_arrow, history_arrow
            )
            print("PREPARED_SNAPSHOT: SAVED")

    if args.apply and state_s3 is not None:
        save_snapshot(
            state_s3,
            args.s3_state_bucket,
            args.s3_state_prefix,
            run_id,
            run_dir,
        )
        print("S3_PREPARED_SNAPSHOT: VERIFIED")

    output(run_id, notice_arrow.num_rows, history_arrow.num_rows,
           "APPLY" if args.apply else "DRY_RUN")
    if not args.apply:
        print("AWS_SILVER_DRY_RUN: PASS")
        print("ICEBERG_WRITE: FALSE")
        return

    def reconcile():
        nv = verified_stored(catalog, notice_name, notice_arrow, NOTICE_KEYS)
        hv = verified_stored(catalog, history_name, history_arrow, HISTORY_KEYS)
        if history_arrow.num_rows == 0 and not nv:
            hv = False  # No-op history must not precede an unverified notice stage.
        # Empty datasets are explicitly no-op stages; their successful preparation
        # is the verification evidence, rather than an Iceberg row.
        result = reconcile_run(run_id, args.journal_dir, nv, hv)

        if state_s3 is not None:
            remote_stage = current_stage(
                state_s3,
                args.s3_state_bucket,
                args.s3_state_prefix,
                run_id,
            )

            if remote_stage is not None:
                if STAGES.index(remote_stage) > STAGES.index(result["stage"]):
                    raise RuntimeError(
                        "S3 Journal is ahead of verified Iceberg state"
                    )

            start_index = (
                STAGES.index(remote_stage) + 1
                if remote_stage is not None else 0
            )

            for stage in STAGES[start_index:STAGES.index(result["stage"]) + 1]:
                if stage == "COMPLETED":
                    from rebom.storage.silver.s3_run_journal import (
                        read_notice_snapshot,
                        save_notice_snapshot,
                    )

                    completed_table = catalog.load_table(notice_name)

                    evidence = read_notice_snapshot(
                        state_s3,
                        args.s3_state_bucket,
                        args.s3_state_prefix,
                        run_id,
                    )

                    if evidence is not None:
                        if evidence["notice_table"] != notice_name:
                            raise RuntimeError("NOTICE_EVIDENCE_TABLE_MISMATCH")

                        snapshot_id = evidence["notice_snapshot_id"]

                        if completed_table.snapshot_by_id(snapshot_id) is None:
                            raise RuntimeError("NOTICE_EVIDENCE_SNAPSHOT_MISSING")
                    else:
                        snapshot = completed_table.current_snapshot()

                        if snapshot is None:
                            raise RuntimeError("NOTICE_SNAPSHOT_MISSING")

                        snapshot_id = snapshot.snapshot_id

                        save_notice_snapshot(
                            state_s3,
                            args.s3_state_bucket,
                            args.s3_state_prefix,
                            run_id,
                            notice_name,
                            snapshot_id,
                        )

                    print("COMPLETED_NOTICE_SNAPSHOT_ID:", snapshot_id)

                write_stage(
                    state_s3,
                    args.s3_state_bucket,
                    args.s3_state_prefix,
                    run_id,
                    stage,
                )

            print("S3_JOURNAL_STAGE:", result["stage"])

        return result

    if state_s3 is not None:
        order = ensure_run_order(
            state_s3,
            args.s3_state_bucket,
            args.s3_state_prefix,
            run_id,
        )

        print("SILVER_RUN_ORDER:", order)

        if order == "COMPLETED_RUN_RETRY":
            from rebom.storage.silver.publish_log import (
                find_completed_notice_snapshot_id,
            )

            snapshot_id = find_completed_notice_snapshot_id(
                state_s3,
                args.s3_state_bucket,
                args.s3_state_prefix,
                run_id,
                catalog.load_table(notice_name),
            )

            print("NOTICE_SNAPSHOT_ID:", snapshot_id)
            print("ICEBERG_WRITE: FALSE")
            print("AWS_SILVER_APPLY: REUSED_ALREADY_VERIFIED")
            return

    before = reconcile()
    if before["stage"] == "COMPLETED":
        print("AWS_SILVER_APPLY: REUSED_ALREADY_VERIFIED")
        return

    if notice_arrow.num_rows and before["stage"] == "PREPARED":
        result = upsert_notice(notice, notice_arrow, run_id=run_id)
        print("NOTICE_INSERTED:", result.rows_inserted)
        print("NOTICE_UPDATED:", result.rows_updated)

    after_notice = reconcile()
    if after_notice["stage"] not in ("NOTICE_APPLIED", "HISTORY_APPLIED", "COMPLETED"):
        raise RuntimeError("Notice stage was not verified")

    if history_arrow.num_rows and after_notice["stage"] != "COMPLETED":
        result = history.upsert(
            history_arrow,
            join_cols=list(HISTORY_KEYS),
            when_matched_update_all=True,
            when_not_matched_insert_all=True,
        )
        print("HISTORY_INSERTED:", result.rows_inserted)
        print("HISTORY_UPDATED:", result.rows_updated)

    final = reconcile()
    if final["stage"] != "COMPLETED":
        raise RuntimeError(f"Not completed; verified stage: {final['stage']}")
    print("AWS_SILVER_APPLY: PASS")
    print("JOURNAL_STAGE:", final["stage"])


def main():
    args = parse_args()
    config = get_silver_environment(args.environment)

    if args.s3_state_prefix is None:
        args.s3_state_prefix = config.s3_state_prefix

    if args.environment == "prod" and args.s3_state_prefix != config.s3_state_prefix:
        raise RuntimeError("PROD_NOTICE_JOURNAL_PREFIX_MISMATCH")
    if not args.apply:
        execute(args)
        return

    import boto3
    from rebom.storage.silver.s3_run_journal import silver_writer_lock

    if not args.s3_state_bucket:
        raise RuntimeError("S3_STATE_BUCKET_REQUIRED_FOR_APPLY")

    s3 = boto3.client("s3", region_name="ap-northeast-2")

    with silver_writer_lock(
        s3,
        args.s3_state_bucket,
        args.environment,
        "silver-notice-history",
    ):
        execute(args)


if __name__ == "__main__":
    main()
