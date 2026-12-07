import pytest
from datetime import date

from rebom.storage.silver.transform_shelter_detail import (
    transform_shelter_detail,
    parse_coordinates,
    clean_time,
)


def test_normal_record():
    raw = {
        "careRegNo": "348535202400001",
        "careNm": "(사)동물보호관리협회",
        "careAddr": "부산광역시 강서구 가락대로1283번길 25-2 ",
        "careTel": "051-971-6208",
        "orgNm": "경상남도 김해시",
        "lat": 35.178925,
        "lng": 128.89975,
        "divisionNm": "법인",
        "weekOprStime": "09:00",
        "weekOprEtime": "17:00",
        "closeDay": "토요일+일요일",
        "dataStdDt": "2026-01-02",
    }

    row = transform_shelter_detail(raw)

    assert len(row) == 15
    assert row["care_reg_no"] == "348535202400001"
    assert row["latitude"] == 35.178925
    assert row["longitude"] == 128.89975
    assert row["coordinate_status"] == "range_valid"
    assert row["source_updated_date"] == date(2026, 1, 2)
    assert row["care_address"] == raw["careAddr"].strip()


@pytest.mark.parametrize("lat,lng,status", [
    (None, 127, "missing"),
    (37, None, "missing"),
    ("", "", "missing"),
    ("abc", 127, "invalid"),
    ("NaN", 127, "invalid"),
    ("inf", 127, "invalid"),
    (0, 0, "out_of_range"),
    (127, 37, "out_of_range"),
])
def test_invalid_coordinates(lat, lng, status):
    assert parse_coordinates(lat, lng) == (None, None, status)


def test_string_coordinates():
    assert parse_coordinates("37.5", "127.1") == (
        37.5, 127.1, "range_valid"
    )


def test_masked_phone():
    row = transform_shelter_detail({
        "careRegNo": "001",
        "careTel": "***********",
    })

    assert row["care_tel"] is None


@pytest.mark.parametrize("value,expected", [
    ("00:00", "00:00"),
    ("09:30", "09:30"),
    ("24:00", "24:00"),
    ("24:30", None),
    ("25:00", None),
    ("09:60", None),
    (None, None),
])
def test_time_values(value, expected):
    assert clean_time(value) == expected


def test_unknown_closed_days():
    row = transform_shelter_detail({
        "careRegNo": "001",
        "closeDay": "0",
    })

    assert row["closed_days"] is None


def test_invalid_date():
    row = transform_shelter_detail({
        "careRegNo": "001",
        "dataStdDt": "2026-02-30",
    })

    assert row["source_updated_date"] is None


def test_missing_identifier():
    assert transform_shelter_detail({}) is None
    assert transform_shelter_detail({"careRegNo": " "}) is None


def test_missing_optional_fields():
    row = transform_shelter_detail({"careRegNo": "001"})

    assert row["weekday_open_time"] is None
    assert row["coordinate_status"] == "missing"
    assert row["care_tel"] is None
