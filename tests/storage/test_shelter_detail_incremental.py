from datetime import date

from rebom.storage.silver.shelter_detail_incremental import (
    prepare_shelter_detail_delta,
)


def incoming():
    return {
        "care_reg_no": "001",
        "care_name": "보호소A",
        "care_address": "서울특별시 강동구",
        "latitude": 37.5,
        "longitude": 127.1,
        "coordinate_status": "range_valid",
        "source_updated_date": date(2026, 12, 2),
        "weekday_open_time": "09:00",
        "detail_status": "matched",
    }


def previous():
    return prepare_shelter_detail_delta(
        [incoming()], []
    )["insert_rows"][0]


def test_initial_insert():
    result = prepare_shelter_detail_delta([incoming()], [])

    assert len(result["insert_rows"]) == 1
    assert result["update_rows"] == []
    assert result["deleted_count"] == 0


def test_changed_value():
    row = incoming()
    row["weekday_open_time"] = "10:00"

    result = prepare_shelter_detail_delta([row], [previous()])

    assert len(result["update_rows"]) == 1
    assert result["update_rows"][0]["weekday_open_time"] == "10:00"


def test_same_input_idempotent():
    result = prepare_shelter_detail_delta(
        [incoming()], [previous()]
    )

    assert result["delta_rows"] == []
    assert result["unchanged_keys"] == ["001"]


def test_unmatched_preserved():
    row = incoming()
    row["detail_status"] = "unmatched"

    result = prepare_shelter_detail_delta([row], [previous()])

    assert result["delta_rows"] == []
    assert result["deferred_keys"] == ["001"]
    assert result["deleted_count"] == 0


def test_stale_source_blocked():
    row = incoming()
    row["source_updated_date"] = date(2025, 1, 1)

    result = prepare_shelter_detail_delta([row], [previous()])

    assert result["delta_rows"] == []
    assert result["deferred_keys"] == ["001"]


def test_missing_coordinates_preserved():
    row = incoming()
    row["latitude"] = None
    row["longitude"] = None
    row["coordinate_status"] = "missing"

    result = prepare_shelter_detail_delta([row], [previous()])

    assert result["delta_rows"] == []
    assert result["unchanged_keys"] == ["001"]


def test_address_change_invalidates_coordinates():
    row = incoming()
    row["care_address"] = "경기도 남양주시"
    row["latitude"] = None
    row["longitude"] = None
    row["coordinate_status"] = "missing"

    result = prepare_shelter_detail_delta([row], [previous()])
    updated = result["update_rows"][0]

    assert updated["latitude"] is None
    assert updated["longitude"] is None


def test_address_conflict_invalidates_coordinates():
    row = incoming()
    row["latitude"] = None
    row["longitude"] = None
    row["coordinate_status"] = "address_conflict"

    result = prepare_shelter_detail_delta([row], [previous()])
    updated = result["update_rows"][0]

    assert updated["latitude"] is None
    assert updated["coordinate_status"] == "address_conflict"


def test_missing_optional_value_preserved():
    row = incoming()
    row["weekday_open_time"] = None

    result = prepare_shelter_detail_delta([row], [previous()])

    assert result["delta_rows"] == []


def test_empty_input_does_not_delete():
    result = prepare_shelter_detail_delta([], [previous()])

    assert result["delta_rows"] == []
    assert result["deleted_count"] == 0


def test_unmatched_changed_address_invalidates_coordinates():
    row = incoming()
    row["detail_status"] = "unmatched"
    row["care_address"] = "경기도 남양주시"

    result = prepare_shelter_detail_delta([row], [previous()])
    updated = result["update_rows"][0]

    assert updated["latitude"] is None
    assert updated["longitude"] is None
    assert updated["coordinate_status"] == "address_changed"

    replay = prepare_shelter_detail_delta([row], [updated])
    assert replay["delta_rows"] == []
