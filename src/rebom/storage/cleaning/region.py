VALID_SIDOS = frozenset({
    "서울특별시",
    "부산광역시",
    "대구광역시",
    "인천광역시",
    "대전광역시",
    "울산광역시",
    "세종특별자치시",
    "경기도",
    "강원특별자치도",
    "충청북도",
    "충청남도",
    "전북특별자치도",
    "전남광주통합특별시",
    "경상북도",
    "경상남도",
    "제주특별자치도",
})

SIDO_ALIASES = {
    "강원도": "강원특별자치도",
    "전라북도": "전북특별자치도",
    "전라남도": "전남광주통합특별시",
    "광주광역시": "전남광주통합특별시",
    "충남": "충청남도",
}


def normalize_sido(address: str | None) -> str | None:
    parts = (address or "").split()

    if not parts:
        return None

    region = SIDO_ALIASES.get(parts[0], parts[0])

    return region if region in VALID_SIDOS else None

def region_search_token(token: str) -> str:
    token = token.strip()

    if token in (
        "\uac15\uc6d0",
        "\uac15\uc6d0\ub3c4",
        "\uac15\uc6d0\ud2b9\ubcc4\uc790\uce58\ub3c4",
    ):
        return "\uac15\uc6d0"

    if token in (
        "\uc804\ubd81",
        "\uc804\ub77c\ubd81\ub3c4",
        "\uc804\ubd81\ud2b9\ubcc4\uc790\uce58\ub3c4",
    ):
        return "\uc804\ubd81"

    return token
