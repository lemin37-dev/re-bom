import pyarrow as pa

from rebom.storage.silver.apply_silver_pipeline import prepare_arrow
from rebom.storage.silver.environment_config import get_silver_environment


TEST_TABLE = "rebom_silver.silver_shelter_detail_b_test"

TEST_LOCATION = get_silver_environment(
    "test"
).auxiliary_table_location(TEST_TABLE)

KEYS = ("care_reg_no",)

SCHEMA = pa.schema([
    pa.field("care_reg_no", pa.large_string(), nullable=False),
    pa.field("care_name", pa.large_string()),
    pa.field("care_address", pa.large_string()),
    pa.field("care_tel", pa.large_string()),
    pa.field("org_name", pa.large_string()),
    pa.field("latitude", pa.float64()),
    pa.field("longitude", pa.float64()),
    pa.field("facility_type", pa.large_string()),
    pa.field("weekday_open_time", pa.large_string()),
    pa.field("weekday_close_time", pa.large_string()),
    pa.field("weekend_open_time", pa.large_string()),
    pa.field("weekend_close_time", pa.large_string()),
    pa.field("closed_days", pa.large_string()),
    pa.field("source_updated_date", pa.date32()),
    pa.field("coordinate_status", pa.large_string()),
])


def validate_detail_table(table, environment="test"):
    config = get_silver_environment(environment)
    expected_table = config.shelter_detail_table
    expected_location = config.auxiliary_table_location(expected_table)

    if ".".join(table.name()) != expected_table:
        raise RuntimeError("DETAIL_TABLE_NAME_MISMATCH")

    if table.location().rstrip("/") != expected_location.rstrip("/"):
        raise RuntimeError("DETAIL_TABLE_LOCATION_MISMATCH")

    if not table.schema().as_arrow().equals(
        SCHEMA, check_metadata=False
    ):
        raise RuntimeError("DETAIL_SCHEMA_MISMATCH")


def apply_shelter_detail_delta(
    table, delta_rows, apply=False, *, environment="test"
):
    validate_detail_table(table, environment=environment)

    arrow = prepare_arrow(
        delta_rows,
        table,
        KEYS,
        require_all_fields=True,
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
            raise RuntimeError("INVALID_STORED_KEY")

        stored[key] = row

    for row in delta_rows:
        if stored.get(row["care_reg_no"]) != row:
            raise RuntimeError("DETAIL_WRITE_VERIFICATION_FAILED")

    result["inserted"] = written.rows_inserted
    result["updated"] = written.rows_updated
    result["iceberg_write"] = bool(
        written.rows_inserted or written.rows_updated
    )

    return result
