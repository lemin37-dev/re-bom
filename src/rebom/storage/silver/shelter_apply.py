"""??? Iceberg ?? ?? ? ?? ?? ??."""

import re
from datetime import datetime

from pyiceberg.expressions import In
from pyiceberg.table import DataScan, UpsertResult

from rebom.storage.silver.apply_silver_pipeline import index_rows, prepare_arrow
from rebom.storage.silver.environment_config import get_silver_environment

TEST_CONFIG = get_silver_environment("test")
SHELTER_TABLE = TEST_CONFIG.shelter_table
SHELTER_LOCATION = TEST_CONFIG.auxiliary_table_location(SHELTER_TABLE)

SHELTER_KEYS = ("care_reg_no",)
BOOTSTRAP_RUN_ID = TEST_CONFIG.shelter_bootstrap_run_id


def run_time(run_id):
    if not isinstance(run_id, str) or not re.fullmatch(
        r"[0-9]{8}T[0-9]{6}-[a-f0-9]{6}", run_id
    ):
        raise ValueError("INVALID_SHELTER_RUN_ID")

    return datetime.strptime(run_id[:15], "%Y%m%dT%H%M%S")


def check_run_order(run_id, previous_run_id):
    current = run_time(run_id)
    previous = run_time(previous_run_id)

    if run_id == previous_run_id:
        return "RETRY"

    if current < previous:
        raise RuntimeError("STALE_SHELTER_RUN")

    if current == previous:
        raise RuntimeError("SHELTER_RUN_TIME_CONFLICT")

    return "ALLOWED"


def validate_shelter_table(table, environment="test"):
    config = get_silver_environment(environment)

    if ".".join(table.name()) != config.shelter_table:
        raise RuntimeError("SHELTER_TABLE_NAME_MISMATCH")

    if table.location().rstrip("/") != config.auxiliary_table_location(config.shelter_table):
        raise RuntimeError("SHELTER_TABLE_LOCATION_MISMATCH")


def upsert_shelter(table, arrow):
    snapshot = table.current_snapshot()
    schema = table.schema()

    if snapshot is None or snapshot.schema_id in (None, schema.schema_id):
        return table.upsert(
            arrow,
            join_cols=list(SHELTER_KEYS),
            when_matched_update_all=True,
            when_not_matched_insert_all=True,
        )

    if not arrow.schema.equals(schema.as_arrow(), check_metadata=False):
        raise ValueError("Shelter upsert requires the current table schema")

    incoming = index_rows(arrow.to_pylist(), SHELTER_KEYS)

    if not incoming:
        return UpsertResult(rows_updated=0, rows_inserted=0)

    key_column, = SHELTER_KEYS

    with table.transaction() as tx:
        scan = DataScan(
            table_metadata=tx.table_metadata,
            io=table.io,
            row_filter=In(key_column, [key for key, in incoming]),
        )

        existing = index_rows(
            scan.to_arrow().to_pylist(),
            SHELTER_KEYS,
        )

        inserts = []
        updates = []

        for position, (key, row) in enumerate(incoming.items()):
            if key not in existing:
                inserts.append(position)
            elif existing[key] != row:
                updates.append(position)

        if updates:
            tx.overwrite(
                arrow.take(updates),
                overwrite_filter=In(
                    key_column,
                    arrow[key_column].take(updates).to_pylist(),
                ),
            )

        if inserts:
            tx.append(arrow.take(inserts))

    return UpsertResult(
        rows_updated=len(updates),
        rows_inserted=len(inserts),
    )


def apply_shelter_delta(table, delta_rows, environment="test"):
    validate_shelter_table(table, environment)

    if not delta_rows:
        return {
            "inserted": 0,
            "updated": 0,
            "iceberg_write": False,
        }

    arrow = prepare_arrow(
        delta_rows,
        table,
        SHELTER_KEYS,
        require_all_fields=True,
    )

    result = upsert_shelter(table, arrow)

    table.refresh()

    stored = {
        row["care_reg_no"]: row
        for row in table.scan().to_arrow().to_pylist()
    }

    for row in delta_rows:
        if stored.get(row["care_reg_no"]) != row:
            raise RuntimeError("SHELTER_WRITE_VERIFICATION_FAILED")

    return {
        "inserted": result.rows_inserted,
        "updated": result.rows_updated,
        "iceberg_write": bool(
            result.rows_inserted or result.rows_updated
        ),
    }
