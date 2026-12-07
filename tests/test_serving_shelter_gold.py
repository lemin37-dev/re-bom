import pytest

from rebom.serving.sync.shelter_gold import (
    project_gold_row,
    prepare_gold_shelter_sync,
)


def shelter():
    return {
        "care_reg_no": "001",
        "care_name": "Test shelter",
        "latitude": 37.5,
        "longitude": 127.1,
        "serving_latitude": 37.5,
        "serving_longitude": 127.1,
        "coordinate_status": "range_valid",
        "map_displayable": True,
        "silver_snapshot_id": 123,
        "policy_version": "shelter-serving-v1",
    }


def test_gold_projection():
    row = project_gold_row(shelter(), 456)

    assert row["latitude"] == 37.5
    assert row["longitude"] == 127.1
    assert row["silver_snapshot_id"] == 123
    assert row["gold_snapshot_id"] == 456


def test_blocked_coordinates_are_null():
    source = shelter()
    source.update(
        coordinate_status="coordinate_conflict",
        map_displayable=False,
        serving_latitude=None,
        serving_longitude=None,
    )

    row = project_gold_row(source, 456)

    assert row["latitude"] is None
    assert row["longitude"] is None


def test_blocked_coordinates_cannot_be_exposed():
    source = shelter()
    source["map_displayable"] = False

    with pytest.raises(ValueError, match="BLOCKED_COORDINATE_EXPOSED"):
        project_gold_row(source, 456)


def test_invalid_coordinate_rejected():
    source = shelter()
    source["serving_latitude"] = 99.0

    with pytest.raises(ValueError, match="INVALID_SERVING_COORDINATE"):
        project_gold_row(source, 456)


def test_initial_insert():
    plan = prepare_gold_shelter_sync([shelter()], {}, 456)

    assert len(plan["insert_rows"]) == 1
    assert plan["deleted_count"] == 0


def test_same_content_unchanged():
    source = shelter()
    previous = project_gold_row(source, 456)

    plan = prepare_gold_shelter_sync(
        [source],
        {"001": previous["content_hash"]},
        789,
    )

    assert plan["delta_rows"] == []
    assert plan["unchanged_keys"] == ["001"]


def test_changed_content_updated():
    source = shelter()
    previous = project_gold_row(source, 456)
    source["care_name"] = "Updated shelter"

    plan = prepare_gold_shelter_sync(
        [source],
        {"001": previous["content_hash"]},
        789,
    )

    assert len(plan["update_rows"]) == 1


def test_duplicate_key_rejected():
    with pytest.raises(ValueError, match="DUPLICATE_SHELTER_KEY"):
        prepare_gold_shelter_sync([shelter(), shelter()], {}, 456)


def test_empty_snapshot_rejected():
    with pytest.raises(ValueError, match="EMPTY_GOLD_SNAPSHOT"):
        prepare_gold_shelter_sync([], {}, 456)


def test_missing_key_retained():
    plan = prepare_gold_shelter_sync(
        [shelter()],
        {"002": "existing_hash"},
        456,
    )

    assert plan["retained_keys"] == ["002"]
    assert plan["deleted_count"] == 0


def test_invalid_snapshot_rejected():
    with pytest.raises(ValueError, match="INVALID_SNAPSHOT_ID"):
        project_gold_row(shelter(), 0)


def test_invalid_policy_rejected():
    source = shelter()
    source["policy_version"] = "unknown"

    with pytest.raises(ValueError, match="INVALID_POLICY_VERSION"):
        project_gold_row(source, 456)
