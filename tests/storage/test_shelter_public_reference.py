import pytest

from rebom.storage.cleaning.shelter_coordinate_quality import (
    clean_address,
    canonical,
)

from rebom.storage.silver.shelter_coordinate_recovery import (
    propose_coordinate_recovery,
)


ADDRESS = (
    "\ubd80\uc0b0 \ud574\uc6b4\ub300\uad6c "
    "\uc1a1\uc8152\ub85c13\ubc88\uae38 46"
)


@pytest.mark.parametrize("raw,expected", [
    (
        "\ubd80\uc0b0 \ud574\uc6b4\ub300\uad6c "
        "\uc1a1\uc8152\ub85c 13\ubc88\uae38 46",
        ADDRESS,
    ),
    (
        "\ubd80\uc0b0 \uac15\uc11c\uad6c "
        "\uac00\ub77d\ub300\ub85c1283\ubc88\uae3825-2",
        "\ubd80\uc0b0 \uac15\uc11c\uad6c "
        "\uac00\ub77d\ub300\ub85c1283\ubc88\uae38 25-2",
    ),
    (ADDRESS, ADDRESS),
])
def test_road_spacing(raw, expected):
    assert clean_address(raw) == (expected, "")


def test_different_building_numbers():
    assert canonical(ADDRESS) != canonical(
        ADDRESS.replace("46", "47")
    )


def make_row():
    return {
        "care_reg_no": "001",
        "care_address": ADDRESS,
        "latitude": 35.19481,
        "longitude": 129.20631,
        "coordinate_status": "coordinate_conflict",
    }


def make_proof(row):
    return {
        "reference_source": "public_data",
        "reference_latitude": 35.19480798,
        "reference_longitude": 129.2063205,
        "latitude": row["latitude"],
        "longitude": row["longitude"],
        "api_error": "",
        "match_count": 1,
        "address_check": "MATCH",
        "query_address": row["care_address"],
    }


def test_public_reference_recovery():
    row = make_row()

    result = propose_coordinate_recovery(
        [row], {"001": make_proof(row)}
    )

    assert len(result["recovery_candidates"]) == 1
    assert result["blocked"] == []


def test_public_reference_outlier():
    row = make_row()
    row["latitude"] = 35.181606
    row["longitude"] = 129.19846

    result = propose_coordinate_recovery(
        [row], {"001": make_proof(row)}
    )

    assert result["recovery_candidates"] == []
    assert ("001", "DISTANCE_EXCEEDED") in result["blocked"]


def test_unknown_reference_source():
    row = make_row()
    proof = make_proof(row)
    proof["reference_source"] = "unknown"

    result = propose_coordinate_recovery(
        [row], {"001": proof}
    )

    assert result["recovery_candidates"] == []
    assert ("001", "INVALID_COORDINATE") in result["blocked"]


def test_public_reference_address_mismatch():
    row = make_row()
    proof = make_proof(row)
    proof["query_address"] = ADDRESS.replace("46", "47")

    result = propose_coordinate_recovery(
        [row], {"001": proof}
    )

    assert result["recovery_candidates"] == []
    assert ("001", "ADDRESS_NOT_VERIFIED") in result["blocked"]


def test_source_coordinate_changed():
    row = make_row()
    proof = make_proof(row)
    row["latitude"] += 0.00001

    result = propose_coordinate_recovery(
        [row], {"001": proof}
    )

    assert result["recovery_candidates"] == []
    assert ("001", "SOURCE_CHANGED") in result["blocked"]
