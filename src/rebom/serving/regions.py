"""지역(시·도) 표. 검색 화면·챗봇·질의 리라이트가 같은 16개 짧은 이름을 쓴다.

공고의 시·도는 보호소 데이터와 같은 규칙으로 정한다: Silver 가 정한 care_sido, 없으면 보호소 주소 첫 단어를
storage/cleaning/region.py normalize_sido 로 정식 이름에 맞춘 값. 동물 카드의 보호소 시·도(schemas.shelter_of)도 같은 값이라
필터로 고른 시·도와 카드에 보이는 시·도가 어긋나지 않는다. 전남·광주는 보호소 데이터처럼 전남광주통합특별시 하나다.
"""
from __future__ import annotations

from collections.abc import Iterable

from rebom.storage.cleaning.region import SIDO_ALIASES, VALID_SIDOS, normalize_sido

# 짧은 이름 → 정식 이름(care_sido 값). 순서가 화면·챗봇 목록 순서다
SIDO_NAMES: dict[str, str] = {
    "서울": "서울특별시",
    "경기": "경기도",
    "인천": "인천광역시",
    "강원": "강원특별자치도",
    "충북": "충청북도",
    "충남": "충청남도",
    "대전": "대전광역시",
    "세종": "세종특별자치시",
    "전북": "전북특별자치도",
    "전남·광주": "전남광주통합특별시",
    "경북": "경상북도",
    "경남": "경상남도",
    "부산": "부산광역시",
    "대구": "대구광역시",
    "울산": "울산광역시",
    "제주": "제주특별자치도",
}
SIDO: tuple[str, ...] = tuple(SIDO_NAMES)
_SHORT = {official: short for short, official in SIDO_NAMES.items()}
assert set(_SHORT) == VALID_SIDOS, "storage/cleaning/region.py VALID_SIDOS 와 이름이 다릅니다"
# 짧은 이름 목록에서 하나로 합쳐진 옛 짧은 이름
_OLD_SHORT = {"전남": "전남·광주", "광주": "전남·광주"}


def short_name(name: str) -> str | None:
    """사용자가 쓴 시·도 이름(짧은·정식·옛 이름) → 짧은 이름. 시·도가 아니면 None. 예: 강원도 → 강원, 광주 → 전남·광주."""
    name = name.strip()
    if name in SIDO_NAMES or name in _OLD_SHORT:
        return _OLD_SHORT.get(name, name)
    return _SHORT.get(normalize_sido(name) or "")


def sido_of(care_sido: str | None, care_address: str | None) -> str | None:
    """공고 하나의 짧은 시·도 이름. care_sido 가 있으면 그것, 없으면 보호소 주소로. 못 읽으면 None."""
    return _SHORT.get(normalize_sido(care_sido or care_address) or "")


def address_words(sido: Iterable[str]) -> list[str]:
    """시·도 이름들(short_name 이 읽는 것) → normalize_sido 가 그 시·도로 읽는 주소 첫 단어 전부 (정식 이름 + 옛 이름). DB 조건용."""
    officials = {SIDO_NAMES[short] for s in sido if (short := short_name(s))}
    return sorted(officials | {old for old, new in SIDO_ALIASES.items() if new in officials})
