import importlib.util
from pathlib import Path

import pytest

path = (
    Path(__file__).resolve().parents[1]
    / "scripts/shelter/validate_shelter_coords.py"
)

spec = importlib.util.spec_from_file_location("shelter_validator", path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


@pytest.fixture
def row():
    return {
        "care_reg_no": "TEST001",
        "care_name": "테스트 보호소",
        "care_address": "서울특별시 중구 세종대로 110",
        "latitude": 37.56637,
        "longitude": 126.97791,
        "coordinate_status": "range_valid",
    }


@pytest.mark.parametrize("response,expected,policy", [
    (
        (0, [], "HTTP_401"),
        "API_ERROR",
        "MANUAL_REVIEW",
    ),
    (
        (0, [], "HTTP_429"),
        "API_ERROR",
        "MANUAL_REVIEW",
    ),
    (
        (0, [], "TimeoutError"),
        "API_ERROR",
        "MANUAL_REVIEW",
    ),
    (
        (0, [], ""),
        "NO_MATCH",
        "MANUAL_REVIEW",
    ),
    (
        (2, [{}, {}], ""),
        "AMBIGUOUS",
        "MANUAL_REVIEW",
    ),
    (
        (1, [{
            "address_name": "서울 중구 세종대로 110",
            "y": "37.56637",
            "x": "126.97791",
        }], ""),
        "MATCH_CANDIDATE",
        "KEEP_CANDIDATE",
    ),
    (
        (1, [{
            "address_name": "서울 중구 세종대로 120",
            "y": "37.56637",
            "x": "126.97791",
        }], ""),
        "ADDRESS_MATCH_REVIEW",
        "MANUAL_REVIEW",
    ),
])
def test_validate_row(monkeypatch, row, response, expected, policy):
    monkeypatch.setattr(module, "lookup", lambda *args: response)

    original = row.copy()
    result = module.validate_row(row, "test-key", {})

    assert result["validation_result"] == expected
    assert result["policy_proposal"] == policy
    assert row == original


def test_blocked_source_preserved(monkeypatch, row):
    row["coordinate_status"] = "coordinate_conflict"

    monkeypatch.setattr(module, "lookup", lambda *args: (
        1,
        [{
            "address_name": "서울 중구 세종대로 110",
            "y": "37.56637",
            "x": "126.97791",
        }],
        "",
    ))

    result = module.validate_row(row, "test-key", {})

    assert result["validation_result"] == "BLOCKED_SOURCE_REVIEW"
    assert result["policy_proposal"] == "KEEP_BLOCKED"


def test_cache_reuse(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Unexpected network request")

    monkeypatch.setattr(module.urllib.request, "urlopen", forbidden)

    cached = (0, [], "")
    cache = {"서울 중구 세종대로 110": cached}

    assert module.lookup(
        "서울 중구 세종대로 110", "test-key", cache
    ) == cached
