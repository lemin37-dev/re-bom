import pytest

from rebom.storage.gold.shelter_serving import (
    SCHEMA,
    POLICY_VERSION,
    transform_shelter,
    prepare_shelter_gold_delta,
)


@pytest.fixture
def row():
    return {
        "care_reg_no": "TEST-001",
        "care_address": "\uac15\uc6d0\ub3c4",
        "latitude": 37.8,
        "longitude": 128.2,
        "coordinate_status": "range_valid",
    }


def test_schema_and_transform(row):
    result = transform_shelter(row, 100, "run-1")

    assert len(SCHEMA) == 25
    assert len(result) == 25
    assert result["map_displayable"] is True
    assert result["serving_latitude"] == row["latitude"]
    assert result["policy_version"] == POLICY_VERSION
    assert result["silver_snapshot_id"] == 100


@pytest.mark.parametrize("status", [
    "coordinate_conflict",
    "missing",
    "out_of_range",
    "address_changed",
])
def test_blocked_coordinates(row, status):
    result = transform_shelter(
        {**row, "coordinate_status": status}, 100, "run-1"
    )

    assert result["map_displayable"] is False
    assert result["serving_latitude"] is None
    assert result["serving_longitude"] is None
    assert result["latitude"] == row["latitude"]


def test_invalid_range(row):
    result = transform_shelter(
        {**row, "latitude": 90.0}, 100, "run-1"
    )
    assert result["map_displayable"] is False


def test_first_insert(row):
    plan = prepare_shelter_gold_delta([row], [], 100, "run-1")

    assert len(plan["insert_rows"]) == 1
    assert not plan["update_rows"]


def test_idempotent_retry(row):
    old = transform_shelter(row, 100, "run-1")
    plan = prepare_shelter_gold_delta([row], [old], 101, "run-2")

    assert not plan["delta_rows"]
    assert plan["unchanged_keys"] == ["TEST-001"]


def test_changed_address(row):
    old = transform_shelter(row, 100, "run-1")
    changed = {**row, "care_address": "changed"}

    plan = prepare_shelter_gold_delta(
        [changed], [old], 101, "run-2"
    )

    assert len(plan["update_rows"]) == 1
    assert plan["update_rows"][0]["silver_snapshot_id"] == 101


def test_policy_version_change(row):
    old = transform_shelter(row, 100, "run-1")
    old["policy_version"] = "legacy"

    plan = prepare_shelter_gold_delta([row], [old], 101, "run-2")

    assert len(plan["update_rows"]) == 1


def test_coordinate_becomes_blocked(row):
    old = transform_shelter(row, 100, "run-1")
    changed = {**row, "coordinate_status": "coordinate_conflict"}

    plan = prepare_shelter_gold_delta(
        [changed], [old], 101, "run-2"
    )

    updated = plan["update_rows"][0]
    assert updated["map_displayable"] is False
    assert updated["serving_latitude"] is None


def test_missing_source_retained(row):
    old = transform_shelter(row, 100, "run-1")
    new = {**row, "care_reg_no": "TEST-002"}

    plan = prepare_shelter_gold_delta([new], [old], 101, "run-2")

    assert plan["retained_keys"] == ["TEST-001"]
    assert plan["deleted_count"] == 0


def test_duplicate_source_blocked(row):
    with pytest.raises(ValueError, match="INVALID_SOURCE_KEY"):
        prepare_shelter_gold_delta([row, row], [], 100, "run-1")


def test_duplicate_previous_blocked(row):
    old = transform_shelter(row, 100, "run-1")

    with pytest.raises(ValueError, match="INVALID_PREVIOUS_KEY"):
        prepare_shelter_gold_delta([row], [old, old], 100, "run-1")


def test_empty_source_blocked():
    with pytest.raises(ValueError, match="EMPTY_SILVER_INPUT"):
        prepare_shelter_gold_delta([], [], 100, "run-1")
