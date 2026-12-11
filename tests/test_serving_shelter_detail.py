import pytest

from rebom.serving.sync.shelter_detail import (
    content_hash,
    prepare_shelter_sync,
)


def shelter():
    return {
        "care_reg_no": "001",
        "care_name": "보호소A",
        "latitude": 37.5,
        "longitude": 127.1,
        "coordinate_status": "range_valid",
    }


def test_initial_insert():
    result = prepare_shelter_sync([shelter()], {}, 123)

    assert len(result["insert_rows"]) == 1
    assert result["insert_rows"][0]["silver_snapshot_id"] == 123


def test_same_content_unchanged():
    row = shelter()
    existing = {"001": content_hash(row)}

    result = prepare_shelter_sync([row], existing, 456)

    assert result["delta_rows"] == []
    assert result["unchanged_keys"] == ["001"]


def test_changed_content_update():
    row = shelter()
    existing = {"001": content_hash(row)}

    row["latitude"] = 37.6

    result = prepare_shelter_sync([row], existing, 456)

    assert len(result["update_rows"]) == 1


def test_coordinate_status_change():
    row = shelter()
    existing = {"001": content_hash(row)}

    row["coordinate_status"] = "coordinate_conflict"

    result = prepare_shelter_sync([row], existing, 456)

    assert len(result["update_rows"]) == 1


def test_missing_shelter_not_deleted():
    result = prepare_shelter_sync(
        [], {"001": "existing_hash"}, 123
    )

    assert result["delta_rows"] == []
    assert result["deleted_count"] == 0


def test_duplicate_key_blocked():
    with pytest.raises(ValueError, match="INVALID_SHELTER_KEY"):
        prepare_shelter_sync([shelter(), shelter()], {}, 123)


def test_missing_key_blocked():
    with pytest.raises(ValueError, match="INVALID_SHELTER_KEY"):
        prepare_shelter_sync([{}], {}, 123)


def test_invalid_snapshot_blocked():
    with pytest.raises(ValueError, match="INVALID_SHELTER_SNAPSHOT"):
        prepare_shelter_sync([shelter()], {}, 0)
