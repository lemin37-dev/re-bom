from rebom.storage.silver.shelter_coordinate_quality import (
    mark_coordinate_conflicts,
)


def row(key, latitude, longitude=127.1):
    return {
        "care_reg_no": key,
        "care_address": "동일 보호소 주소",
        "latitude": latitude,
        "longitude": longitude,
        "coordinate_status": "range_valid",
    }


def test_coordinate_conflict():
    rows = [row("001", 37.5), row("002", 37.52)]

    result, conflicts = mark_coordinate_conflicts(rows)

    assert len(conflicts) == 1
    assert all(
        r["coordinate_status"] == "coordinate_conflict"
        for r in result
    )
    assert result[0]["latitude"] == 37.5


def test_nearby_coordinates():
    rows = [row("001", 37.5), row("002", 37.5001)]

    result, conflicts = mark_coordinate_conflicts(rows)

    assert conflicts == []
    assert all(
        r["coordinate_status"] == "range_valid"
        for r in result
    )


def test_conflict_replay():
    rows = [row("001", 37.5), row("002", 37.52)]

    first, _ = mark_coordinate_conflicts(rows)
    second, _ = mark_coordinate_conflicts(first)

    assert first == second


def test_conflict_resolved():
    rows = [row("001", 37.5), row("002", 37.52)]
    first, _ = mark_coordinate_conflicts(rows)

    first[1]["latitude"] = 37.5001

    result, conflicts = mark_coordinate_conflicts(first)

    assert conflicts == []
    assert all(
        r["coordinate_status"] == "range_valid"
        for r in result
    )
