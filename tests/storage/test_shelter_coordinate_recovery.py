from copy import deepcopy

import pytest

from rebom.storage.silver.shelter_coordinate_recovery import (
    propose_coordinate_recovery,
)


ADDRESS = "\uc11c\uc6b8\ud2b9\ubcc4\uc2dc \uc911\uad6c \uc138\uc885\ub300\ub85c 110"
QUERY = "\uc11c\uc6b8 \uc911\uad6c \uc138\uc885\ub300\ub85c 110"


def row(key="001", lat=37.56637, lng=126.97791):
    return {
        "care_reg_no": key,
        "care_address": ADDRESS,
        "latitude": lat,
        "longitude": lng,
        "coordinate_status": "coordinate_conflict",
    }


def proof(source):
    return {
        "api_error": "",
        "match_count": 1,
        "address_check": "MATCH",
        "query_address": QUERY,
        "latitude": source["latitude"],
        "longitude": source["longitude"],
        "kakao_latitude": 37.56637,
        "kakao_longitude": 126.97791,
    }


def test_recovery_success():
    source = row()
    result = propose_coordinate_recovery(
        [source], {"001": proof(source)}
    )

    assert len(result["recovery_candidates"]) == 1
    assert result["blocked"] == []

    recovered = result["recovery_candidates"][0]

    assert recovered["proposed_status"] == "range_valid"
    assert recovered["latitude"] == source["latitude"]
    assert recovered["longitude"] == source["longitude"]


@pytest.mark.parametrize("changes,reason", [
    ({"api_error": "HTTP_401"}, "ADDRESS_NOT_VERIFIED"),
    ({"match_count": 2}, "ADDRESS_NOT_VERIFIED"),
    ({"match_count": 0}, "ADDRESS_NOT_VERIFIED"),
    ({"address_check": "REVIEW"}, "ADDRESS_NOT_VERIFIED"),
    ({"query_address": QUERY + "1"}, "ADDRESS_NOT_VERIFIED"),
    ({"latitude": 37.9}, "SOURCE_CHANGED"),
    ({"kakao_latitude": None}, "INVALID_COORDINATE"),
    ({"kakao_latitude": 0.0}, "INVALID_COORDINATE"),
    ({"kakao_latitude": 37.58}, "DISTANCE_EXCEEDED"),
])
def test_recovery_blocked(changes, reason):
    source = row()
    evidence = proof(source)
    evidence.update(changes)

    result = propose_coordinate_recovery(
        [source], {"001": evidence}
    )

    assert result["recovery_candidates"] == []
    assert result["blocked"] == [("001", reason)]


def test_missing_evidence():
    result = propose_coordinate_recovery([row()], {})

    assert result["recovery_candidates"] == []
    assert result["blocked"] == [("001", "NO_EVIDENCE")]


def test_peer_conflict():
    a = row("001", lat=37.56567)
    b = row("002", lat=37.56707)

    result = propose_coordinate_recovery(
        [a, b],
        {"001": proof(a), "002": proof(b)}
    )

    assert result["recovery_candidates"] == []
    assert sorted(result["blocked"]) == [
        ("001", "PEER_CONFLICT"),
        ("002", "PEER_CONFLICT"),
    ]


def test_original_data_preserved():
    rows = [row()]
    evidence = {"001": proof(rows[0])}

    original_rows = deepcopy(rows)
    original_evidence = deepcopy(evidence)

    propose_coordinate_recovery(rows, evidence)

    assert rows == original_rows
    assert evidence == original_evidence


def test_recovery_replay():
    rows = [row()]
    evidence = {"001": proof(rows[0])}

    first = propose_coordinate_recovery(rows, evidence)
    second = propose_coordinate_recovery(rows, evidence)

    assert first == second


def test_non_conflict_status_ignored():
    source = row()
    source["coordinate_status"] = "address_conflict"

    result = propose_coordinate_recovery(
        [source], {"001": proof(source)}
    )

    assert result["recovery_candidates"] == []
    assert result["blocked"] == []


@pytest.mark.parametrize("threshold", [0, -1, 101])
def test_invalid_threshold(threshold):
    with pytest.raises(ValueError):
        propose_coordinate_recovery([], {}, threshold)
def test_reference_conflict():
    a = row("001")
    b = row("002")

    evidence = {
        "001": proof(a),
        "002": proof(b),
    }

    evidence["002"]["kakao_latitude"] += 0.0001

    result = propose_coordinate_recovery(
        [a, b], evidence
    )

    assert result["recovery_candidates"] == []
    assert sorted(result["blocked"]) == [
        ("001", "REFERENCE_CONFLICT"),
        ("002", "REFERENCE_CONFLICT"),
    ]


def test_missing_evidence_does_not_restore_row():
    a = row("001")
    b = row("002")

    result = propose_coordinate_recovery(
        [a, b], {"001": proof(a)}
    )

    assert [
        r["care_reg_no"]
        for r in result["recovery_candidates"]
    ] == ["001"]

    assert ("002", "NO_EVIDENCE") in result["blocked"]


def test_existing_valid_peer_conflict():
    candidate = row("001")
    existing = row("002", lat=37.59000)
    existing["coordinate_status"] = "range_valid"

    result = propose_coordinate_recovery(
        [candidate, existing],
        {"001": proof(candidate)},
    )

    assert result["recovery_candidates"] == []
    assert ("001", "PEER_CONFLICT") in result["blocked"]


def test_existing_valid_peer_nearby():
    candidate = row("001")
    existing = row("002", lat=37.56638)
    existing["coordinate_status"] = "range_valid"

    result = propose_coordinate_recovery(
        [candidate, existing],
        {"001": proof(candidate)},
    )

    assert len(result["recovery_candidates"]) == 1


def test_existing_invalid_peer_blocks_recovery():
    candidate = row("001")
    existing = row("002", lat=99.0)
    existing["coordinate_status"] = "range_valid"

    result = propose_coordinate_recovery(
        [candidate, existing],
        {"001": proof(candidate)},
    )

    assert result["recovery_candidates"] == []
    assert (
        "001", "INVALID_EXISTING_PEER"
    ) in result["blocked"]
