import json
import re
from datetime import datetime


STATE_KEY = "state/shelter_detail_state.json"


def parse_run_time(run_id):
    if not re.fullmatch(r"\d{8}T\d{6}-[a-f0-9]{8}", run_id):
        raise ValueError("INVALID_DETAIL_RUN_ID")

    return datetime.strptime(run_id[:15], "%Y%m%dT%H%M%S")


def check_run_order(store, run_id):
    current = parse_run_time(run_id)
    raw = store.get_bytes(STATE_KEY)

    if raw is None:
        return "FIRST_RUN"

    state = json.loads(raw)
    previous_id = state["last_successful_run_id"]
    previous = parse_run_time(previous_id)

    if run_id == previous_id:
        return "RETRY"

    if current < previous:
        raise RuntimeError("STALE_DETAIL_RUN")

    if current == previous:
        raise RuntimeError("DETAIL_RUN_TIME_CONFLICT")

    return "ALLOWED"


def save_run_state(store, run_id, snapshot_id):
    parse_run_time(run_id)

    state = {
        "last_successful_run_id": run_id,
        "snapshot_id": snapshot_id,
    }

    store.put_bytes(
        STATE_KEY,
        json.dumps(state, indent=2).encode("utf-8"),
    )

    return state
