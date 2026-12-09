"""고양이 품종 정보 근거 (의도 breed, 고양이). 코드만, LLM 없음.

자료는 data/cat_breed_info.json (scripts/chat/build_cat_breed_info.py 가 Wikidata·FIFe·CFA·OMIA 에서 만든다).
강아지 breed_info 와 같은 근거 ID(breedinfo.*)·같은 규칙을 쓴다:
- 묻는 칸이 자료에 없으면 '공개 자료에 없음' 근거를 넣어 모델이 '알 수 없어요'로 답하게 한다.
- 품종 자료는 그 품종의 일반 정보다. 보호 중인 이 아이의 정보가 아니라는 범위 근거를 늘 함께 넣는다.
- 한국 고양이·믹스묘·품종 미기재는 품종 자료 대신 정해진 안내 문구 하나(breedinfo.policy)만 준다.
- 고양이는 사진 닮은 품종 태그가 없어 '비슷한 친구들 보기'를 만들지 않는다.
- 공고 품종 이름이 자료에도 안내에도 없으면(예: 하일랜드 폴드) 그 사실을 근거로 준다(breedinfo.unlisted).
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable
from functools import lru_cache
from importlib import resources

from rebom.serving.chat.breed_info import MAX_BREEDS, asks_field

FIELDS: dict[str, str] = {
    "origin": "원산지",
    "fife": "FIFe(국제고양이연맹) 인정",
    "cfa": "CFA(미국 고양이애호가협회) 인정",
    "weight": "몸무게",
    "build": "체격",
    "life_span": "대표 수명",
    "temperament": "성격",
    "coat": "털",
    "care": "기를 때 알아 둘 점",
    "genetic": "유전 질환 기록",
}
ASKABLE = ("origin", "weight", "life_span", "temperament", "genetic")
MISSING = "공개 자료(Wikidata·FIFe·CFA·OMIA)에 없음"
OTHER = "위에 적힌 칸 밖의 내용(운동량, 아이와의 궁합, TICA 인정 여부 등)은 이 품종 자료에 없음"


@lru_cache(maxsize=1)
def table() -> dict:
    text = resources.files("rebom.serving.chat").joinpath("data/cat_breed_info.json").read_text(encoding="utf-8")
    return json.loads(text)


def _key(name: str) -> str:
    return "".join(name.split()).lower()


@lru_cache(maxsize=1)
def _aliases() -> dict[str, str]:
    """이름·공고 원문 → 품종 이름 또는 안내 이름."""
    out: dict[str, str] = {}
    for group in ("breeds", "policy"):
        for name, b in table()[group].items():
            for alias in (name, *b.get("aliases", ())):
                out[_key(alias)] = name
    return out


def resolve(name: str | None) -> str | None:
    """고양이 품종 이름(공고 원문 포함) → 자료의 품종 이름 또는 안내 이름(한국 고양이·믹스묘·품종 미기재). 없으면 None."""
    return _aliases().get(_key(name)) if name and name.strip() else None


def resolve_all(names: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(n for n in (resolve(x) for x in names) if n))[:MAX_BREEDS]


def is_policy(name: str) -> bool:
    return name in table()["policy"]


HEALTH = re.compile(r"건강|질환|질병|유전|병|아프|아파|주의|조심|특이|취약|약한|약해|검사")


def asks_health(message: str) -> bool:
    """건강·질환·주의할 점을 묻는 말인지. 유전 질환 기록(OMIA)은 이때만 근거에 넣는다(12-08 결정:
    기본 소개에는 질환 이름을 늘어놓지 않고, 구체적으로 물을 때 '이런 부분이 약할 수 있어 살펴 주세요'로 안내)."""
    return bool(HEALTH.search(message or ""))


def breed_evidence(name: str, prefix: str = "", health: bool = False, message: str | None = None
                   ) -> dict[str, tuple[str, str, str | None, str | None]]:
    """품종 하나 → {근거 ID: (값, label, 출처, 링크)}. 안내 대상이면 안내 문구 하나. health 가 아니면 유전 질환 칸은 뺀다."""
    if is_policy(name):
        return {f"{prefix}breedinfo.policy": (f"{name}: {table()['policy'][name]['value']}", "품종 자료", None, None)}
    fields = table()["breeds"][name]["fields"]
    out: dict[str, tuple[str, str, str | None, str | None]] = {}
    for key, word in FIELDS.items():
        if key == "genetic" and not health:
            continue
        f = fields.get(key)
        if f:
            out[f"{prefix}breedinfo.{key}"] = (f"{name} {word}: {f['value']} (출처 {f['source']})", "품종 자료",
                                              f["source"], f.get("url"))
        elif key in ASKABLE and not (key == "weight" and fields.get("build")) and asks_field(message, key):
            out[f"{prefix}breedinfo.{key}"] = (f"{name} {word}: {MISSING}", "품종 자료", None, None)
    out[f"{prefix}breedinfo.other"] = (f"{name}: {OTHER}", "품종 자료", None, None)
    out[f"{prefix}breedinfo.scope"] = (
        f"{name} 자료는 그 품종의 일반적인 대표 정보이고, 보호 중인 아이 한 마리의 성격·건강·크기를 뜻하지 않음",
        "품종 자료", None, None)
    return out


def unlisted_evidence(raw_name: str) -> dict[str, tuple[str, str, str | None, str | None]]:
    """공고 품종 이름이 자료에 없을 때(예: 하일랜드 폴드)."""
    return {"breedinfo.unlisted": (f"공고 품종 '{raw_name}'은(는) 고양이 품종 자료에 없음", "품종 자료", None, None)}
