import json
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

from botocore.exceptions import ClientError

from rebom.ingestion.shelter_environment import SHELTER_BUCKET
from rebom.storage.gold.shelter_environment import (
    get_shelter_gold_environment,
)
from rebom.storage.silver.shelter_detail_state import parse_run_time


@contextmanager
def gold_writer_lock(s3, bucket, run_id, environment="test"):
    config = get_shelter_gold_environment(environment)

    if bucket != SHELTER_BUCKET:
        raise RuntimeError("GOLD_BUCKET_MISMATCH")

    record = {
        "run_id": run_id,
        "owner": uuid4().hex,
        "acquired_at": datetime.now(timezone.utc).isoformat(),
    }

    try:
        response = s3.put_object(
            Bucket=bucket,
            Key=config.lock_key,
            Body=json.dumps(record).encode("utf-8"),
            ContentType="application/json",
            IfNoneMatch="*",
        )
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")

        if code in {
            "PreconditionFailed",
            "412",
            "ConditionalRequestConflict",
            "409",
        }:
            raise RuntimeError("SHELTER_GOLD_WRITER_LOCKED") from exc

        raise

    etag = response["ETag"]

    print("SHELTER_GOLD_LOCK: ACQUIRED", flush=True)

    try:
        yield
    finally:
        s3.delete_object(
            Bucket=bucket,
            Key=config.lock_key,
            IfMatch=etag,
        )

        print("SHELTER_GOLD_LOCK: RELEASED", flush=True)


def check_gold_order(store, silver_run_id, snapshot_id, environment="test"):
    config = get_shelter_gold_environment(environment)
    current = parse_run_time(silver_run_id)

    if not isinstance(snapshot_id, int) or snapshot_id <= 0:
        raise ValueError("INVALID_SILVER_SNAPSHOT")

    raw = store.get_bytes(config.state_key)

    if raw is None:
        return "FIRST_RUN"

    state = json.loads(raw)

    previous_id = state["silver_run_id"]
    previous = parse_run_time(previous_id)

    if current < previous:
        raise RuntimeError("STALE_GOLD_INPUT")

    if silver_run_id == previous_id:
        if snapshot_id != state["silver_snapshot_id"]:
            raise RuntimeError("GOLD_INPUT_SNAPSHOT_CONFLICT")

        return "RETRY"

    if current == previous:
        raise RuntimeError("GOLD_INPUT_RUN_CONFLICT")

    return "ALLOWED"


def save_gold_state(
    store,
    silver_run_id,
    silver_snapshot_id,
    gold_run_id,
    gold_snapshot_id,
    policy_version,
    environment="test",
):
    config = get_shelter_gold_environment(environment)

    parse_run_time(silver_run_id)

    for snapshot in (silver_snapshot_id, gold_snapshot_id):
        if not isinstance(snapshot, int) or snapshot <= 0:
            raise ValueError("INVALID_SNAPSHOT")

    if not gold_run_id or not policy_version:
        raise ValueError("INVALID_GOLD_METADATA")

    state = {
        "environment": environment,
        "silver_run_id": silver_run_id,
        "silver_snapshot_id": silver_snapshot_id,
        "gold_run_id": gold_run_id,
        "gold_snapshot_id": gold_snapshot_id,
        "policy_version": policy_version,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }

    store.put_bytes(
        config.state_key,
        json.dumps(state, indent=2).encode("utf-8"),
    )

    return state
