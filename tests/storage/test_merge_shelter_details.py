import pytest

from rebom.storage.silver.merge_shelter_details import (
    merge_shelter_details,
)


def existing():
    return {
        "care_reg_no": "001",
        "care_name": "보호소A",
        "care_address": "서울특별시 강동구",
        "care_tel": "02-123-4567",
        "org_name": "서울특별시 강동구",
    }


def incoming():
    return {
        "careRegNo": "001",
        "careNm": "보호소A",
        "careAddr": "서울특별시 강동구",
        "careTel": "02-123-4567",
        "orgNm": "서울특별시 강동구",
        "lat": 37.5,
        "lng": 127.1,
        "weekOprStime": "09:00",
    }


def test_matched_detail():
    result = merge_shelter_details([existing()], [incoming()])
    row = result["merged"][0]

    assert row["latitude"] == 37.5
    assert row["longitude"] == 127.1
    assert row["detail_status"] == "matched"
    assert result["summary"]["matched_count"] == 1


def test_unmatched_preserved():
    old = existing()
    result = merge_shelter_details([old], [])

    row = result["merged"][0]

    assert all(row[k] == v for k, v in old.items())
    assert row["detail_status"] == "unmatched"
    assert result["summary"]["deleted_count"] == 0


def test_new_candidate():
    raw = incoming()
    raw["careRegNo"] = "002"

    result = merge_shelter_details([existing()], [raw])

    assert len(result["merged"]) == 1
    assert result["new_candidates"][0]["care_reg_no"] == "002"


def test_fill_missing_value():
    old = existing()
    old["care_tel"] = None

    result = merge_shelter_details([old], [incoming()])

    assert result["merged"][0]["care_tel"] == "02-123-4567"


def test_conflicting_phone():
    raw = incoming()
    raw["careTel"] = "02-999-9999"

    result = merge_shelter_details([existing()], [raw])

    assert result["merged"][0]["care_tel"] == "02-123-4567"
    assert result["conflicts"][0]["field"] == "care_tel"


def test_address_conflict_blocks_coordinates():
    raw = incoming()
    raw["careAddr"] = "부산광역시"

    result = merge_shelter_details([existing()], [raw])
    row = result["merged"][0]

    assert row["care_address"] == existing()["care_address"]
    assert row["latitude"] is None
    assert row["longitude"] is None
    assert row["coordinate_status"] == "address_conflict"


def test_duplicate_source_blocked():
    result = merge_shelter_details(
        [existing()], [incoming(), incoming()]
    )

    assert result["duplicate_ids"] == ["001"]
    assert result["merged"][0]["detail_status"] == "duplicate_source"
    assert result["summary"]["matched_count"] == 0


def test_missing_source_identifier():
    result = merge_shelter_details(
        [existing()], [{"careNm": "보호소B"}]
    )

    assert result["summary"]["missing_id_count"] == 1
    assert result["summary"]["output_count"] == 1


def test_duplicate_existing_identifier():
    with pytest.raises(ValueError, match="INVALID_EXISTING_KEY"):
        merge_shelter_details([existing(), existing()], [])


def test_existing_rows_not_modified():
    old = existing()
    before = dict(old)

    merge_shelter_details([old], [incoming()])

    assert old == before


def test_placeholder_phone_replaced():
    old = existing()
    old["care_tel"] = "02-0000-0000"

    result = merge_shelter_details([old], [incoming()])

    assert result["merged"][0]["care_tel"] == "02-123-4567"
    assert result["conflicts"] == []
