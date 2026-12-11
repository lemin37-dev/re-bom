import pytest

from rebom.storage.cleaning.shelter_coordinate_quality import (
    normalize_region,
    clean_address,
    canonical,
    distance_m,
    valid,
    classify_coordinate,
    policy_proposal,
)


@pytest.mark.parametrize("raw,expected", [
    (
        "서울특별시 구로구 경인로 472 (구로동) 구로댕냥이네",
        "서울 구로구 경인로 472",
    ),
    (
        "경기도 파주시 광탄면 혜음로 345  1층,2층",
        "경기 파주시 광탄면 혜음로 345",
    ),
    (
        "서울특별시 용산구 한남동 653-26",
        "서울 용산구 한남동 653-26",
    ),
    (
        "전남광주통합특별시 북구 본촌마을길 25-1 (본촌동)",
        "광주 북구 본촌마을길 25-1",
    ),
    (
        "전남광주통합특별시 여수시 여수산단로 292-62",
        "전남 여수시 여수산단로 292-62",
    ),
    (
        "강원도 춘천시 신북읍 영서로 3282 (신북읍)",
        "강원 춘천시 신북읍 영서로 3282",
    ),
])
def test_clean_address(raw, expected):
    assert clean_address(raw) == (expected, "")


@pytest.mark.parametrize("raw,reason", [
    (
        "전라남도 곡성군 곡성읍 군청로 50 보호소 주소 : 구원리 888",
        "MULTIPLE_ADDRESS_REVIEW",
    ),
    (
        "전라남도 나주시 산포면 내기3길 71-43 [*미고시]",
        "UNREGISTERED_ADDRESS_REVIEW",
    ),
    ("", "ADDRESS_PATTERN_REVIEW"),
    ("주소 확인 불가", "ADDRESS_PATTERN_REVIEW"),
])
def test_address_review(raw, reason):
    assert clean_address(raw) == ("", reason)


def test_region_alias():
    assert normalize_region("강원도 춘천시") == "강원 춘천시"


def test_canonical_address_match():
    assert canonical("서울특별시 중구 세종대로 110") == canonical(
        "서울 중구 세종대로 110"
    )


def test_different_address():
    assert canonical("전북특별자치도 남원시 왕정동 67") != canonical(
        "전북특별자치도 남원시 화정동 67"
    )


@pytest.mark.parametrize("lat,lng,expected", [
    (37.5, 127.0, True),
    (33.5, 126.5, True),
    (33.0, 124.5, True),
    (38.7, 132.0, True),
    (0.0, 0.0, False),
    (127.0, 37.5, False),
    (float("nan"), 127.0, False),
    (37.5, float("inf"), False),
])
def test_coordinate_range(lat, lng, expected):
    assert valid(lat, lng) is expected


def test_same_coordinate_distance():
    assert distance_m(37.5, 127.0, 37.5, 127.0) == 0


def test_jangsu_coordinate_difference():
    distance = distance_m(
        36.687443, 127.534120,
        35.687443, 127.534116,
    )
    assert distance == pytest.approx(111194.93, abs=1)


def test_distance_symmetry():
    a = distance_m(37.5, 127.0, 35.5, 128.0)
    b = distance_m(35.5, 128.0, 37.5, 127.0)
    assert a == pytest.approx(b)


@pytest.mark.parametrize("distance,expected", [
    (0, "MATCH_CANDIDATE"),
    (100, "MATCH_CANDIDATE"),
    (100.01, "NEAR_MATCH"),
    (500, "NEAR_MATCH"),
    (500.01, "REVIEW_REQUIRED"),
    (1000, "REVIEW_REQUIRED"),
    (1000.01, "MISMATCH_SUSPECT"),
])
def test_distance_boundary(distance, expected):
    assert classify_coordinate(
        "range_valid", True, True, distance
    ) == expected


@pytest.mark.parametrize("source,matched,kakao_valid,distance,expected", [
    ("range_valid", False, True, 1, "ADDRESS_MATCH_REVIEW"),
    ("range_valid", True, False, None, "KAKAO_OUT_OF_RANGE"),
    ("missing", True, True, None, "COORDINATE_RECOVERY_CANDIDATE"),
    ("coordinate_conflict", True, True, 1, "BLOCKED_SOURCE_REVIEW"),
])
def test_exception_classification(
    source, matched, kakao_valid, distance, expected
):
    assert classify_coordinate(
        source, matched, kakao_valid, distance
    ) == expected


@pytest.mark.parametrize("source,result,expected", [
    ("range_valid", "MATCH_CANDIDATE", "KEEP_CANDIDATE"),
    ("range_valid", "NEAR_MATCH", "KEEP_CANDIDATE"),
    ("range_valid", "MISMATCH_SUSPECT", "BLOCK_REVIEW"),
    ("range_valid", "NO_MATCH", "MANUAL_REVIEW"),
    ("range_valid", "ADDRESS_MATCH_REVIEW", "MANUAL_REVIEW"),
    ("range_valid", "REVIEW_REQUIRED", "MANUAL_REVIEW"),
    ("coordinate_conflict", "MATCH_CANDIDATE", "KEEP_BLOCKED"),
    ("missing", "COORDINATE_RECOVERY_CANDIDATE", "KEEP_BLOCKED"),
    ("out_of_range", "COORDINATE_RECOVERY_CANDIDATE", "KEEP_BLOCKED"),
])
def test_policy_proposal(source, result, expected):
    assert policy_proposal(source, result) == expected
