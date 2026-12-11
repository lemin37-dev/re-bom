from copy import deepcopy

from rebom.storage.silver.shelter_detail_incremental import (
    prepare_shelter_detail_delta,
)


ADDRESS = "\uc11c\uc6b8\ud2b9\ubcc4\uc2dc \uc911\uad6c \uc138\uc885\ub300\ub85c 110"
QUERY = "\uc11c\uc6b8 \uc911\uad6c \uc138\uc885\ub300\ub85c 110"


def source_rows():
    return [
        {
            "care_reg_no": key,
            "care_address": ADDRESS,
            "latitude": lat,
            "longitude": 126.97791,
            "coordinate_status": "coordinate_conflict",
        }
        for key, lat in [
            ("001", 37.56637),
            ("002", 37.56638),
            ("003", 37.59000),
        ]
    ]


def evidence_for(rows):
    return {
        row["care_reg_no"]: {
            "api_error": "",
            "match_count": 1,
            "address_check": "MATCH",
            "query_address": QUERY,
            "latitude": row["latitude"],
            "longitude": row["longitude"],
            "kakao_latitude": 37.56637,
            "kakao_longitude": 126.97791,
        }
        for row in rows
    }


def apply_delta(rows, result):
    state = {
        row["care_reg_no"]: dict(row)
        for row in rows
    }

    for row in result["delta_rows"]:
        state[row["care_reg_no"]] = dict(row)

    return list(state.values())


def statuses(rows):
    return {
        row["care_reg_no"]: row["coordinate_status"]
        for row in rows
    }


def test_default_policy_preserved():
    rows = source_rows()
    result = prepare_shelter_detail_delta([], rows)

    assert result["delta_rows"] == []
    assert result["coordinate_recovery"]["recovery_candidates"] == []


def test_recovery_integration():
    rows = source_rows()

    result = prepare_shelter_detail_delta(
        [], rows, recovery_evidence=evidence_for(rows)
    )

    state = apply_delta(rows, result)

    assert statuses(state) == {
        "001": "range_valid",
        "002": "range_valid",
        "003": "coordinate_conflict",
    }

    assert len(result["update_rows"]) == 2


def test_recovery_replay():
    rows = source_rows()
    evidence = evidence_for(rows)

    first = prepare_shelter_detail_delta(
        [], rows, recovery_evidence=evidence
    )

    state = apply_delta(rows, first)

    second = prepare_shelter_detail_delta(
        [], state, recovery_evidence=evidence
    )

    assert second["delta_rows"] == []


def test_recovery_revoked():
    rows = source_rows()

    first = prepare_shelter_detail_delta(
        [], rows, recovery_evidence=evidence_for(rows)
    )

    state = apply_delta(rows, first)

    second = prepare_shelter_detail_delta([], state)

    restored = apply_delta(state, second)

    assert all(
        row["coordinate_status"] == "coordinate_conflict"
        for row in restored
    )


def test_source_coordinate_changed():
    rows = source_rows()
    evidence = evidence_for(rows)

    rows[0]["latitude"] = 37.56640

    result = prepare_shelter_detail_delta(
        [], rows, recovery_evidence=evidence
    )

    state = apply_delta(rows, result)

    assert statuses(state)["001"] == "coordinate_conflict"
    assert ("001", "SOURCE_CHANGED") in (
        result["coordinate_recovery"]["blocked"]
    )


def test_original_rows_preserved():
    rows = source_rows()
    original = deepcopy(rows)

    prepare_shelter_detail_delta(
        [], rows, recovery_evidence=evidence_for(rows)
    )

    assert rows == original


def approved_delta(rows, evidence):
    from datetime import datetime, timezone

    from rebom.storage.silver.shelter_detail_incremental import (
        prepare_approved_shelter_detail_delta,
    )

    return prepare_approved_shelter_detail_delta(
        [],
        rows,
        recovery_evidence=evidence,
        now=datetime(2026, 12, 8, tzinfo=timezone.utc),
    )


def approved_evidence(rows):
    evidence = evidence_for(rows)

    for record in evidence.values():
        record.update({
            "approved": True,
            "approved_by": "test-reviewer",
            "verified_at": "2026-12-07T00:00:00+00:00",
            "approved_at": "2026-12-07T01:00:00+00:00",
        })

    return evidence


def test_approved_recovery_integration():
    rows = source_rows()
    result = approved_delta(
        rows, approved_evidence(rows)
    )

    assert len(result["update_rows"]) == 2
    assert result["recovery_approval"]["rejected"] == {}


def test_unapproved_recovery_blocked():
    rows = source_rows()
    result = approved_delta(rows, evidence_for(rows))

    assert result["delta_rows"] == []
    assert len(result["recovery_approval"]["rejected"]) == 3


def test_expired_recovery_blocked():
    rows = source_rows()
    evidence = approved_evidence(rows)

    for record in evidence.values():
        record["verified_at"] = "2026-11-01T00:00:00+00:00"

    result = approved_delta(rows, evidence)

    assert result["delta_rows"] == []

    assert set(
        result["recovery_approval"]["rejected"].values()
    ) == {"EVIDENCE_EXPIRED"}


def test_approval_revocation_restores_conflict():
    rows = source_rows()
    evidence = approved_evidence(rows)

    first = approved_delta(rows, evidence)
    state = apply_delta(rows, first)

    evidence["001"]["approved"] = False

    second = approved_delta(state, evidence)
    restored = apply_delta(state, second)

    assert statuses(restored) == {
        "001": "coordinate_conflict",
        "002": "range_valid",
        "003": "coordinate_conflict",
    }


def test_approved_recovery_replay():
    rows = source_rows()
    evidence = approved_evidence(rows)

    first = approved_delta(rows, evidence)
    state = apply_delta(rows, first)

    second = approved_delta(state, evidence)

    assert second["delta_rows"] == []
