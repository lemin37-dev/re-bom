"""품종 정보 근거 (의도 breed). 코드만, LLM 없음.

자료는 data/breed_info.json 하나다(scripts/chat/build_breed_info.py 가 FCI 품종 목록·국립축산과학원 품종해설·국가유산청·
Re:봄 보호 공고 몸무게에서 만든다. The Dog API 는 데이터 라이선스 조건(2026-09-20) 때문에 12-08 뺐다).
칸마다 출처와 링크가 붙고, 모델은 이 근거에 있는 값만 말한다(answer.verify 가 근거 ID 로 강제).

- 묻는 칸이 자료에 없으면 '공개 자료에 없음' 근거를 따로 넣는다. 모델이 지어내지 않고 이 근거를 달아
  '알 수 없어요'라고 답하게 하려는 것이다(근거 없는 문장은 verify 가 버린다).
- 품종 자료는 그 품종의 일반적인 대표 정보다. 보호 중인 이 아이의 성격·건강이 아니라는 범위 근거를 늘 함께 넣는다.
- 믹스견은 공고 품종이 없으므로, 사진으로 AI 가 닮았다고 본 품종(breed_like, AI 판단)의 자료를 주되 그 사실을 근거로 밝힌다.
- 강아지 62종(품종 필터와 같은 목록)만 있다. 고양이는 cat_breed_info(12-08).
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from functools import lru_cache
from importlib import resources

from rebom.serving import breeds
from rebom.serving.chat.evidence import AI_PHOTO

# 근거로 넣는 칸과 순서. 이름은 프롬프트·근거 값에 쓰는 말
FIELDS: dict[str, str] = {
    "origin": "원산지",
    "fci_group": "FCI 분류",
    "fci_standard": "FCI 품종 표준",
    "heritage": "국가유산 지정",
    "weight": "대표 몸무게",
    "notice_weight": "보호 공고에 적힌 몸무게(품종 대표값 아님)",
    "height": "대표 키(어깨 높이)",
    "heritage_height": "키(국가유산청 설명)",
    "life_span": "대표 수명",
    "temperament": "성격",
    "heritage_temperament": "성격(국가유산청 설명)",
    "nias_summary": "품종 해설",
    "history": "역사와 용도",
    "purpose": "용도 분류",
    "appearance": "외모",
    "coat": "털",
    "heritage_coat": "털·생김새(국가유산청 설명)",
    "care": "기를 때 알아 둘 점",
    "name_origin": "이름의 유래",
}
# 자료가 없을 때 '없음' 근거를 넣는 칸. 국가유산청 칸은 국내 품종에만 있으므로 넣지 않는다
ASKABLE = ("origin", "weight", "height", "life_span", "temperament")
MISSING = "공개 자료(FCI·국립축산과학원·국가유산청·Wikidata)에 없음"
# 이 칸이 비어도 다른 칸이 같은 질문에 답하면 '없음'을 내지 않는다(진돗개: 성격은 국가유산청 설명·국립축산과학원 해설에 있음)
COVERED_BY = {"temperament": ("heritage_temperament", "nias_summary"), "height": ("heritage_height",)}
NOT_FCI = "FCI 품종 목록에 없음 (FCI 공인 품종이 아님)"
FCI_LIST_URL = "https://www.fci.be/en/nomenclature/"
# 표에 없는 질문(털 빠짐·훈련·질병·운동량 등)을 물었을 때 모델이 달 근거. 지어내지 않고 '알 수 없음'으로 답하게 한다
OTHER = "위에 적힌 칸 밖의 내용(질병, 운동량, 아이와의 궁합 등)은 이 품종 자료에 없음"
MAX_BREEDS = 2  # 한 턴에 근거로 넣는 품종 수 (닮은 품종 1·2위까지)


@lru_cache(maxsize=1)
def table() -> dict:
    text = resources.files("rebom.serving.chat").joinpath("data/breed_info.json").read_text(encoding="utf-8")
    return json.loads(text)


# 사람들이 흔히 부르는 이름 → 62종 이름. 공고 품종 원문(kind_names)에 없어 '진돗개 성격'이 품종을 못 찾던 것(12-08).
# 두 품종에 걸치는 이름(웰시코기·리트리버)은 넣지 않는다
COMMON_NAMES = {
    "진돗개": "진도견", "진도개": "진도견", "시바견": "시바", "시바이누": "시바", "허스키": "시베리안 허스키",
    "포메": "포메라니안", "비숑": "비숑 프리제", "풍산개": "풍산견", "동경이": "동경견", "삽사리": "삽살개",
    "요키": "요크셔 테리어", "말라뮤트": "말라뮤트", "도베르만 핀셔": "도베르만", "달마티안": "달마시안", "치와와": "치와와",
}


@lru_cache(maxsize=1)
def _aliases() -> dict[str, str]:
    """공고 품종 원문·띄어쓰기 없는 이름·흔한 이름 → 62종 이름 (예: '토이 푸들' → 푸들, '진돗개' → 진도견)."""
    out: dict[str, str] = {_key(k): v for k, v in COMMON_NAMES.items()}
    for name in table()["breeds"]:
        for alias in (name, *breeds.kind_names((name,))):
            out[_key(alias)] = name
    return out


def _key(name: str) -> str:
    return "".join(name.split()).replace("져", "저").replace("쳐", "처").lower()


def resolve(name: str | None) -> str | None:
    """품종 이름(62종 이름·공고 품종 원문) → 자료에 있는 품종 이름. 없으면 None."""
    return _aliases().get(_key(name)) if name and name.strip() else None


def resolve_all(names: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(n for n in (resolve(x) for x in names) if n))[:MAX_BREEDS]


def similar_of(name: str) -> dict:
    """'비슷한 친구들 보기'용 대표 크기·기질 {size, weight_kg, temperament, source}. 닮은 믹스견이 없을 때 쓴다."""
    return table()["breeds"][name].get("similar") or {}


def with_particle(name: str, pair: tuple[str, str] = ("과", "와")) -> str:
    """'요크셔 테리어와' / '진도견과'. pair=(받침 있을 때, 없을 때), 예 ('을', '를') → '포메라니안을'.
    괄호 이름은 괄호 앞 마지막 한글로 받침을 본다."""
    hangul = [c for c in name.split("(")[0] if "가" <= c <= "힣"]
    if not hangul:
        return f"{name}{pair[1]}({pair[0]})"
    return f"{name}{pair[0] if (ord(hangul[-1]) - 0xAC00) % 28 else pair[1]}"


def names() -> tuple[str, ...]:
    return tuple(table()["breeds"])


# '공개 자료에 없음' 근거는 사용자가 그 칸을 물었을 때만 넣는다. 품종을 통째로 물었는데 '수명은 알 수 없어요'가
# 끼어드는 일이 있어서(12-08). 패턴이 없는 칸은 늘 넣는다
ASKED_WORDS: dict[str, str] = {
    "origin": r"원산지|어디서|어디 출신|고향|출신",
    "weight": r"몸무게|무게|kg|킬로|크기|커|큰|작은|작아|덩치|체격|체중",
    "height": r"키는|키가|키도|키 |키\?|키$|크기|커|큰|작은|작아|체고|높이",
    "life_span": r"수명|몇 ?살|오래 ?살|얼마나 ?살",
    "temperament": r"성격|성질|기질|순해|순한|온순|사나|공격|활발|얌전|짖|친화|사람 ?좋아|시끄",
}


def asks_field(message: str | None, key: str) -> bool:
    """사용자 말이 그 칸을 묻는지. message 가 None 이면(말을 모를 때) 늘 True."""
    if message is None or key not in ASKED_WORDS:
        return True
    return bool(re.search(ASKED_WORDS[key], message))


def breed_evidence(name: str, prefix: str = "", message: str | None = None
                   ) -> dict[str, tuple[str, str, str | None, str | None]]:
    """품종 하나 → {근거 ID: (값, label, 출처, 링크)}. 값 앞에 품종 이름을 붙여 여러 품종이어도 헷갈리지 않게 한다.
    '공개 자료에 없음' 칸은 message 가 그 칸을 물을 때만(asks_field)."""
    fields = table()["breeds"][name]["fields"]
    out: dict[str, tuple[str, str, str | None, str | None]] = {}
    for key, word in FIELDS.items():
        f = fields.get(key)
        if f:
            out[f"{prefix}breedinfo.{key}"] = (f"{name} {word}: {f['value']} (출처 {f['source']})", "품종 자료",
                                              f["source"], f.get("url"))
        elif key in ASKABLE and not any(fields.get(k) for k in COVERED_BY.get(key, ())) and asks_field(message, key):
            out[f"{prefix}breedinfo.{key}"] = (f"{name} {word}: {MISSING}", "품종 자료", None, None)
    if "fci_group" not in fields and "fci_standard" not in fields:
        out[f"{prefix}breedinfo.fci_group"] = (f"{name} FCI 분류: {NOT_FCI}", "품종 자료", "FCI", FCI_LIST_URL)
    out[f"{prefix}breedinfo.other"] = (f"{name}: {OTHER}", "품종 자료", None, None)
    return out


def scope_evidence(name: str, prefix: str = "", *, resembled: bool = False,
                   similarity: int | None = None) -> dict[str, tuple[str, str, str | None, str | None]]:
    """범위 근거. 품종 자료가 이 아이 개체의 정보가 아니라는 것(+ 닮은 품종이면 AI 판단이라는 것)."""
    out = {f"{prefix}breedinfo.scope": (
        f"{name} 자료는 그 품종의 일반적인 대표 정보이고, 보호 중인 아이 한 마리의 성격·건강·크기를 뜻하지 않음",
        "품종 자료", None, None)}
    if resembled:
        sim = f", 닮은 정도 {similarity}/100" if similarity is not None else ""
        out[f"{prefix}breedinfo.resembled"] = (
            f"이 아이는 공고 품종이 믹스견이고, 사진을 보고 AI 가 {name}을(를) 닮았다고 판단함{sim}. "
            f"{name} 자료가 이 아이에게 그대로 맞지 않을 수 있음", AI_PHOTO, None, None)
    return out


def focus_breeds(breed: str | None, is_mix: bool, likes: Sequence[tuple[str, int | None]]) -> list[tuple[str, bool, int | None]]:
    """보고 있는 공고 → [(품종, 닮은 품종인지, 닮은 정도)]. 공고 품종이 자료에 있으면 그것, 믹스견이면 닮은 품종 1·2위."""
    own = None if is_mix else resolve(breed)
    if own:
        return [(own, False, None)]
    out: list[tuple[str, bool, int | None]] = []
    for label, sim in likes:
        name = resolve(label)
        if name and name not in [o[0] for o in out]:
            out.append((name, True, sim))
        if len(out) >= MAX_BREEDS:
            break
    return out
