import hashlib
import json
from datetime import datetime, timezone

import pyarrow as pa

from rebom.storage.cleaning.region import normalize_sido
from rebom.storage.cleaning.shelter_coordinate_quality import valid
from rebom.storage.silver.shelter_detail_apply import SCHEMA as SILVER_SCHEMA


TABLE = "gold_shelter_serving"
KEYS = ("care_reg_no",)
POLICY_VERSION = "shelter-serving-v1"


SCHEMA = pa.schema([
    *SILVER_SCHEMA,
    pa.field("care_sido", pa.large_string()),
    pa.field("serving_latitude", pa.float64()),
    pa.field("serving_longitude", pa.float64()),
    pa.field("map_displayable", pa.bool_(), nullable=False),
    pa.field("validation_status", pa.large_string(), nullable=False),
    pa.field("policy_version", pa.large_string(), nullable=False),
    pa.field("source_hash", pa.large_string(), nullable=False),
    pa.field("silver_snapshot_id", pa.int64(), nullable=False),
    pa.field("gold_run_id", pa.large_string(), nullable=False),
    pa.field("gold_updated_at", pa.timestamp("us", tz="UTC"), nullable=False),
])


def source_hash(row):
    body = {
        field.name: row.get(field.name)
        for field in SILVER_SCHEMA
    }

    encoded = json.dumps(
        body,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")

    return hashlib.sha256(encoded).hexdigest()


def transform_shelter(row, snapshot_id, run_id, updated_at=None):
    if not row.get("care_reg_no"):
        raise ValueError("INVALID_SHELTER_KEY")

    if not isinstance(snapshot_id, int) or snapshot_id <= 0:
        raise ValueError("INVALID_SILVER_SNAPSHOT")

    if not run_id:
        raise ValueError("INVALID_GOLD_RUN_ID")

    result = {
        field.name: row.get(field.name)
        for field in SILVER_SCHEMA
    }

    lat = result["latitude"]
    lng = result["longitude"]

    displayable = (
        result["coordinate_status"] == "range_valid"
        and lat is not None
        and lng is not None
        and valid(lat, lng)
    )

    result.update({
        "care_sido": normalize_sido(result["care_address"]),
        "serving_latitude": lat if displayable else None,
        "serving_longitude": lng if displayable else None,
        "map_displayable": displayable,
        "validation_status": (
            "RANGE_VALID_ONLY" if displayable else "SOURCE_BLOCKED"
        ),
        "policy_version": POLICY_VERSION,
        "source_hash": source_hash(row),
        "silver_snapshot_id": snapshot_id,
        "gold_run_id": run_id,
        "gold_updated_at": updated_at or datetime.now(timezone.utc),
    })

    return result


def prepare_shelter_gold_delta(rows, previous_rows, snapshot_id, run_id):
    if not isinstance(snapshot_id, int) or snapshot_id <= 0:
        raise ValueError("INVALID_SILVER_SNAPSHOT")

    if not run_id:
        raise ValueError("INVALID_GOLD_RUN_ID")

    if not rows:
        raise ValueError("EMPTY_SILVER_INPUT")

    previous = {}

    for row in previous_rows:
        key = row.get("care_reg_no")

        if not key or key in previous:
            raise ValueError("INVALID_PREVIOUS_KEY")

        previous[key] = row

    inserts = []
    updates = []
    unchanged = []
    seen = set()

    updated_at = datetime.now(timezone.utc)

    for row in rows:
        key = row.get("care_reg_no")

        if not key or key in seen:
            raise ValueError("INVALID_SOURCE_KEY")

        seen.add(key)

        old = previous.get(key)
        current_hash = source_hash(row)

        if (
            old is not None
            and old.get("source_hash") == current_hash
            and old.get("policy_version") == POLICY_VERSION
        ):
            unchanged.append(key)
            continue

        candidate = transform_shelter(
            row, snapshot_id, run_id, updated_at
        )

        if old is None:
            inserts.append(candidate)
        else:
            updates.append(candidate)

    return {
        "insert_rows": inserts,
        "update_rows": updates,
        "delta_rows": inserts + updates,
        "unchanged_keys": unchanged,
        "retained_keys": sorted(set(previous) - seen),
        "deleted_count": 0,
    }


def validate_gold_table(table, environment="test"):
    from rebom.common.gold_catalog import get_gold_environment
    from rebom.storage.silver.environment_config import get_silver_environment

    get_silver_environment(environment)
    config = get_gold_environment(environment)

    if ".".join(table.name()) != config.table(TABLE):
        raise RuntimeError("GOLD_TABLE_NAME_MISMATCH")

    if table.location().rstrip("/") != config.location(TABLE).rstrip("/"):
        raise RuntimeError("GOLD_TABLE_LOCATION_MISMATCH")

    if not table.schema().as_arrow().equals(
        SCHEMA, check_metadata=False
    ):
        raise RuntimeError("GOLD_SCHEMA_MISMATCH")


def apply_shelter_gold_delta(
    table, delta_rows, apply=False, *, environment="test"
):
    from rebom.storage.silver.apply_silver_pipeline import prepare_arrow

    validate_gold_table(table, environment)

    arrow = prepare_arrow(
        delta_rows, table, KEYS, require_all_fields=True
    )

    result = {
        "mode": "APPLY" if apply else "DRY_RUN",
        "prepared_count": len(delta_rows),
        "inserted": 0,
        "updated": 0,
        "iceberg_write": False,
    }

    if not apply or not delta_rows:
        return result

    written = table.upsert(
        arrow,
        join_cols=list(KEYS),
        when_matched_update_all=True,
        when_not_matched_insert_all=True,
    )

    table.refresh()

    stored = {}

    for row in table.scan().to_arrow().to_pylist():
        key = row["care_reg_no"]

        if not key or key in stored:
            raise RuntimeError("INVALID_GOLD_STORED_KEY")

        stored[key] = row

    for row in arrow.to_pylist():
        if stored.get(row["care_reg_no"]) != row:
            raise RuntimeError("GOLD_WRITE_VERIFICATION_FAILED")

    result["inserted"] = written.rows_inserted
    result["updated"] = written.rows_updated
    result["iceberg_write"] = bool(
        written.rows_inserted or written.rows_updated
    )

    return result
