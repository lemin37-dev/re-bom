import math


import re


aliases = {
    "서울특별시": "서울",
    "부산광역시": "부산",
    "대구광역시": "대구",
    "인천광역시": "인천",
    "광주광역시": "광주",
    "대전광역시": "대전",
    "울산광역시": "울산",
    "경기도": "경기",
    "강원특별자치도": "강원",
    "강원도": "강원",
    "충청북도": "충북",
    "충청남도": "충남",
    "전북특별자치도": "전북",
    "전라북도": "전북",
    "전라남도": "전남",
    "경상북도": "경북",
    "경상남도": "경남",
}


def normalize_region(address):
    first, sep, rest = address.partition(" ")

    if first == "전남광주통합특별시":
        district = rest.split()[0] if rest else ""
        if district in {"동구", "서구", "남구", "북구", "광산구"}:
            first = "광주"
        elif district.endswith(("시", "군")):
            first = "전남"

    return aliases.get(first, first) + sep + rest


def clean_address(address):
    text = re.sub(r"\s+", " ", address).strip()

    if re.search(r"보호소\s*주소\s*[:：]", text):
        return "", "MULTIPLE_ADDRESS_REVIEW"

    if "미고시" in text:
        return "", "UNREGISTERED_ADDRESS_REVIEW"

    text = re.sub(r"\([^)]*\)", " ", text)
    text = re.sub(r"\[[^\]]*\]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = normalize_region(text)

    # Join separated road-name suffixes.
    text = re.sub(
        r"(?<=[\ub85c\uae38])\s+(\d+\ubc88\uae38)",
        r"\1",
        text,
    )

    # Restore the separator before a building number.
    text = re.sub(
        r"(?<=[\ub85c\uae38])(?=\d+(?:-\d+)?(?:\s|$))",
        " ",
        text,
    )

    road = re.search(
        r"(?:^|\s)[가-힣A-Za-z0-9·]+(?:대로|로|길)\s+\d+(?:-\d+)?",
        text,
    )

    lot = re.search(
        r"(?:^|\s)[가-힣0-9]+(?:동|리|가)\s+(?:산\s*)?\d+(?:-\d+)?",
        text,
    )

    match = road or lot

    if not match:
        return "", "ADDRESS_PATTERN_REVIEW"

    return text[:match.end()].strip(), ""


def canonical(address):
    address = normalize_region(address.strip())
    return re.sub(r"\s+", "", address)


def distance_m(lat1, lng1, lat2, lng2):
    p1, p2 = map(math.radians, (lat1, lat2))
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)

    a = (
        math.sin(dp / 2) ** 2
        + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    )

    return 6371000 * 2 * math.asin(math.sqrt(min(1.0, a)))


def valid(lat, lng):
    return (
        math.isfinite(lat)
        and math.isfinite(lng)
        and 33.0 <= lat <= 38.7
        and 124.5 <= lng <= 132.0
    )


def classify_coordinate(source_status, address_match, kakao_valid, distance):
    if not address_match:
        return "ADDRESS_MATCH_REVIEW"

    if not kakao_valid:
        return "KAKAO_OUT_OF_RANGE"

    if distance is None:
        return "COORDINATE_RECOVERY_CANDIDATE"

    if source_status != "range_valid":
        return "BLOCKED_SOURCE_REVIEW"

    if distance <= 100:
        return "MATCH_CANDIDATE"

    if distance <= 500:
        return "NEAR_MATCH"

    if distance <= 1000:
        return "REVIEW_REQUIRED"

    return "MISMATCH_SUSPECT"


def policy_proposal(source_status, validation_result):
    if source_status != "range_valid":
        return "KEEP_BLOCKED"

    if validation_result in {"MATCH_CANDIDATE", "NEAR_MATCH"}:
        return "KEEP_CANDIDATE"

    if validation_result == "MISMATCH_SUSPECT":
        return "BLOCK_REVIEW"

    return "MANUAL_REVIEW"
