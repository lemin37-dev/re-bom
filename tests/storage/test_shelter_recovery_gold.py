from rebom.storage.silver.shelter_detail_incremental import (
    prepare_shelter_detail_delta,
)
from rebom.storage.gold.shelter_serving import (
    transform_shelter,
    prepare_shelter_gold_delta,
)

ADDRESS = "\uc11c\uc6b8\ud2b9\ubcc4\uc2dc \uc911\uad6c \uc138\uc885\ub300\ub85c 110"
QUERY = "\uc11c\uc6b8 \uc911\uad6c \uc138\uc885\ub300\ub85c 110"


def test_recovery_to_gold():
    rows = [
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

    evidence = {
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

    previous_gold = [
        transform_shelter(row, 123, "before-recovery")
        for row in rows
    ]

    assert all(
        not row["map_displayable"]
        for row in previous_gold
    )

    silver = prepare_shelter_detail_delta(
        [], rows, recovery_evidence=evidence
    )

    state = {
        row["care_reg_no"]: dict(row)
        for row in rows
    }

    for row in silver["delta_rows"]:
        state[row["care_reg_no"]] = row

    gold = prepare_shelter_gold_delta(
        list(state.values()),
        previous_gold,
        124,
        "after-recovery",
    )

    assert len(gold["update_rows"]) == 2

    for row in gold["update_rows"]:
        assert row["map_displayable"] is True
        assert row["serving_latitude"] == row["latitude"]
        assert row["serving_longitude"] == row["longitude"]

    assert gold["unchanged_keys"] == ["003"]

    gold_state = {
        row["care_reg_no"]: row
        for row in previous_gold
    }

    for row in gold["delta_rows"]:
        gold_state[row["care_reg_no"]] = row

    assert gold_state["003"]["map_displayable"] is False
    assert gold_state["003"]["serving_latitude"] is None

    replay = prepare_shelter_gold_delta(
        list(state.values()),
        list(gold_state.values()),
        124,
        "replay",
    )

    assert replay["delta_rows"] == []

    revoked = prepare_shelter_detail_delta(
        [], list(state.values())
    )

    for row in revoked["delta_rows"]:
        state[row["care_reg_no"]] = row

    rollback = prepare_shelter_gold_delta(
        list(state.values()),
        list(gold_state.values()),
        125,
        "rollback",
    )

    assert len(rollback["update_rows"]) == 2

    assert all(
        not row["map_displayable"]
        and row["serving_latitude"] is None
        and row["serving_longitude"] is None
        for row in rollback["update_rows"]
    )
