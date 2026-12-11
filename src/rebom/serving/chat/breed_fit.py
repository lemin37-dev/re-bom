"""품종 이름 없이 '다른 동물·아이와 지내기 좋은 품종'을 묻는 말에 품종 자료 원문으로 답한다(12-10). 코드만, LLM 없음.

예: '강아지와 합사하기 좋은 고양이들은 어떤게 있어?', '아이와 키우기 좋은 강아지 추천해 줘',
    '고양이랑 같이 키울 때 조심해야 할 강아지 품종은?'

원칙(12-10 결정)
- 품종 자료(breed_info·cat_breed_info)의 성격·돌봄 칸에 실제로 적힌 문장만 쓴다. 문장은 사람이 읽고 골라 아래 표(FIT)에
  적었고, 답에는 원문 구절을 그대로 따옴표로 보인다. '다른 동물'을 '강아지'로 바꿔 말하지 않는다. 판단은 사용자가 보호소에
  확인해서 한다.
- 낱말만 겹치는 문장은 넣지 않는다(닥스훈트 '크기가 다른 개와 교배를 시켜서도 안된다', 샤페이 '다른 개가 물어도 별 영향을
  받지 않는다'는 함께 사는 이야기가 아니다). 그래서 답할 때 낱말로 찾지 않고 이 표만 본다.
- 자료가 없으면 '현재 가지고 있는 품종 정보로는 확인이 어렵습니다. 공고에서 확인해 주세요.' + [공고로 확인하기].
- 답 = 잘 지내는 편으로 소개된 품종(근거·출처) 또는 자료 없음 + 보호소에 물어볼 질문. 조심할 품종은 사용자가 조심·주의를
  물었을 때만 답한다. 경계심이 적은 편(웰시 코기 펨브로크)은 '잘 지냄'과 나눠 버튼으로 따로 보여 준다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from rebom.serving.chat import breed_info, breed_talk, cat_breed_info, suggest

Species = Literal["dog", "cat"]
Axis = Literal["animals", "kids"]  # 다른 동물과 함께 살기 · 아이와 함께 살기
Grade = Literal["good", "mild", "caution"]  # 잘 지내는 편 · 경계심이 적은 편 · 조심할 점


@dataclass(frozen=True)
class Fit:
    species: Species
    breed: str  # 품종 자료의 이름 그대로
    field: str  # 품종 자료 칸(이 칸 값 안에 quote 가 그대로 있어야 한다: 테스트가 본다)
    quote: str  # 답에 보일 원문 구절
    axis: Axis
    grade: Grade
    partners: frozenset[Species] = frozenset({"dog", "cat"})  # 원문이 말하는 상대. '다른 동물'이면 둘 다


# 사람이 품종 자료(강아지 62종·고양이 14종) 문장을 모두 읽고 고른 것(12-10). 새 문장을 넣을 때도 사람이 읽고 넣는다
FIT: tuple[Fit, ...] = (
    Fit("cat", "브리티시 쇼트헤어", "temperament", "아이·다른 동물과도 잘 지내는 편", "animals", "good"),
    Fit("cat", "브리티시 쇼트헤어", "temperament", "아이·다른 동물과도 잘 지내는 편", "kids", "good"),
    Fit("cat", "브리티시 롱헤어", "temperament", "아이·다른 동물과도 잘 지내는 편", "animals", "good"),
    Fit("cat", "브리티시 롱헤어", "temperament", "아이·다른 동물과도 잘 지내는 편", "kids", "good"),
    Fit("dog", "라브라도 리트리버", "temperament", "어린이나 다른 동물 에게도 잘 대해 준다", "animals", "good"),
    Fit("dog", "라브라도 리트리버", "temperament", "어린이나 다른 동물 에게도 잘 대해 준다", "kids", "good"),
    Fit("dog", "골든 리트리버", "temperament", "어린이와 잘 놀며 불필요하게 짖지도 않는다", "kids", "good"),
    Fit("dog", "웰시 코기 펨브로크", "temperament", "우호적이어서 다른 개나 잘 모르는 사람에게는 별로 경계심을 나타내지 않으나",
        "animals", "mild", frozenset({"dog"})),
    Fit("dog", "휘펫", "temperament", "고양이나, 쥐 및 새가 옆으로 지나가면 쫓아 가는 습성이 있다", "animals", "caution",
        frozenset({"cat"})),
    Fit("dog", "세인트 버나드", "temperament", "어린이를 좋아하는 이미지가 있으나 강아지 때부터 교류가 있을 때만이 해당됨",
        "kids", "caution"),
)

WORD = {"dog": "강아지", "cat": "고양이"}
AXIS_WORD = {"animals": "다른 동물과 함께 지내기", "kids": "아이와 함께 지내기"}
GRADE_HEAD = {
    "good": "잘 지내는 편으로 소개된 품종이에요.",
    "mild": "잘 지낸다기보다 다른 개에게 경계심이 적은 편으로 소개된 품종이에요.",
    "caution": "함께 키울 때 조심할 점이 소개된 품종이에요.",
}
NONE = "현재 가지고 있는 품종 정보로는 확인이 어렵습니다. 공고에서 확인해 주세요."
SCOPE = "품종 자료에 적힌 경향이라 같은 품종이라도 아이마다 달라요. 함께 지낼 수 있을지는 보호소에 꼭 확인해 주세요."

# ───────── 묻는 말 읽기 ─────────

# '개'는 낱말 첫 글자일 때만('소개'·'개월'의 개가 아님)
_SPECIES = re.compile(r"고양이|냥이|강아지|(?<![가-힣])개(?=[가-힣]{0,2}(\s|$|[?.!,]))")
_KIDS = re.compile(r"아이(가|들|랑|와|과|하고|도|를|\s?있)|아기|어린이|어린 ?(아이|자녀)|자녀|애들|유아")
_ANIMALS = re.compile(r"합사|둘째|다른 (개|강아지|고양이|냥이|동물|반려)")
_RECO = re.compile(r"좋은|잘 맞는|잘 지내는|추천|어떤 ?(품종|고양이|강아지|종|애|게|것)|어떤게|무슨 품종|어느 품종|품종")
_CAUTION = re.compile(r"조심|주의|피해야|피하는|안 맞는|맞지 않|위험|안 좋은")
_SHOW = re.compile(r"보여|찾아 ?(줘|주)|만나")  # 아이(공고)를 보여 달라는 말은 공고 검색
_THIS = re.compile(r"이 (아이|친구|애|강아지|고양이)|얘|\d+ ?번")  # 보고 있는 아이 이야기는 공고 질문


def _kind(word: str) -> Species:
    return "cat" if word in ("고양이", "냥이") else "dog"


# 별칭 표에 있지만 품종 이름이 아닌 말(공고 품종 원문의 '고양이'·'믹스' 등)
_NOT_NAMES = frozenset({"고양이", "기타", "믹스", "혼합", "믹스묘", "믹스고양이"})


def _named_breed(message: str) -> bool:
    """품종 이름을 말했으면 기존 품종 대화가 그 품종으로 답한다(예: '고양이 키우는데 시츄 괜찮아?')."""
    key = "".join(message.split()).lower()
    names = (*breed_info._aliases(), *cat_breed_info._aliases())  # noqa: SLF001 - 같은 패키지의 별칭 표
    return any(len(n) >= 2 and n not in _NOT_NAMES and n in key for n in names)


@dataclass(frozen=True)
class Ask:
    species: Species  # 고르려는 동물
    axes: tuple[Axis, ...]
    want: Grade  # good(좋은 품종) · mild(경계심이 적은 품종) · caution(조심할 품종)
    partner: Species | None = None  # 함께 살 동물(말했으면)


ID_PREFIX = "breedfit."  # 선택 카드 ID: breedfit.<species>.<axis>.<grade>.<partner|any>


def ask_of(message: str, tab: str | None, suggestion_id: str | None = None) -> Ask | None:
    """품종 이름 없이 다른 동물·아이와 지내기 좋은(또는 조심할) 품종을 묻는 말이면 Ask, 아니면 None(지금처럼 의도 분류)."""
    if suggestion_id and suggestion_id.startswith(ID_PREFIX):
        try:
            sp, axis, grade, partner = suggestion_id[len(ID_PREFIX):].split(".")
        except ValueError:
            return None
        if sp in WORD and axis in AXIS_WORD and grade in GRADE_HEAD:
            return Ask(sp, (axis,), grade, partner if partner in WORD else None)  # type: ignore[arg-type]
        return None
    if _THIS.search(message) or _SHOW.search(message) or _named_breed(message):
        return None
    caution = bool(_CAUTION.search(message))
    if not (caution or _RECO.search(message)):
        return None
    words = [m.group() for m in _SPECIES.finditer(message)]
    species: Species = _kind(words[-1]) if words else ("cat" if tab == "cat" else "dog")
    others = [_kind(w) for w in words[:-1] if _kind(w) != species]
    partner: Species | None = others[0] if others else None
    if m := re.search(r"다른 (개|강아지|고양이|냥이)", message):
        partner = _kind(m.group(1))
    axes: list[Axis] = []
    if partner or _ANIMALS.search(message):
        axes.append("animals")
    if _KIDS.search(message):
        axes.append("kids")
    if not axes:
        return None
    return Ask(species, tuple(axes), "caution" if caution else "good", partner)


# ───────── 답 ─────────

def _table(species: Species) -> dict:
    return (cat_breed_info if species == "cat" else breed_info).table()["breeds"]


def picks(ask: Ask, axis: Axis, grade: Grade | None = None) -> tuple[Fit, ...]:
    grade = grade or ask.want
    return tuple(f for f in FIT if f.species == ask.species and f.axis == axis and f.grade == grade
                 and (ask.partner is None or ask.partner in f.partners))


Item = tuple[str, str, str | None, str | None]  # (값, label, 출처, 링크)


def matched(ask: Ask) -> tuple[tuple[str, tuple[Fit, ...]], ...]:
    """(품종, 그 품종의 문장들). 함께 물은 것(예: '강아지와 아이들')은 그리고(AND)라 좋은·경계심이 적은 품종은 물은 축
    모두에 문장이 있는 품종만. 조심할 품종은 하나라도 조심할 점이 있으면 알려야 해 어느 축이든(OR). 품종은 표 순서대로 한 번."""
    by: dict[str, list[Fit]] = {}
    for axis in ask.axes:
        for f in picks(ask, axis):
            by.setdefault(f.breed, []).append(f)
    need = 1 if ask.want == "caution" else len(ask.axes)
    return tuple((b, tuple(fs)) for b, fs in by.items() if len({f.axis for f in fs}) >= need)


def _quotes(fits: tuple[Fit, ...]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(f.quote for f in fits))  # 두 축이 같은 원문이면 한 번만


def evidence(ask: Ask) -> dict[str, Item]:
    """근거 ID(breedfit.<품종>) → (값, label, 출처, 링크). 원문 구절과 그 칸의 출처를 그대로 쓴다."""
    out: dict[str, Item] = {}
    for breed, fits in matched(ask):
        field = _table(ask.species)[breed]["fields"][fits[0].field]
        quotes = " / ".join(f"'{q}'" for q in _quotes(fits))
        out[f"breedfit.{breed}"] = (f"{breed} 품종 자료 원문: {quotes} (출처 {field['source']})", "품종 자료",
                                    field["source"], field.get("url"))
    return out


@dataclass(frozen=True)
class Reply:
    sentences: tuple[tuple[str, tuple[str, ...], str], ...]  # (문장, 근거 ID, 주제 배지)
    evidence: dict[str, Item]
    breeds: tuple[str, ...]  # 근거가 있는 품종(같은 품종 친구들 카드)
    cards: tuple[suggest.Suggestion, ...]  # 공고로 확인하기 · 경계심이 적은 친구들 확인하기


def _with(ask: Ask) -> str:
    """'강아지·아이와', '다른 동물과', '아이와' (강아지·고양이·아이 모두 모음으로 끝나 '와')."""
    words = []
    if "animals" in ask.axes:
        words.append(WORD[ask.partner] if ask.partner else "다른 동물")
    if "kids" in ask.axes:
        words.append("아이")
    return "·".join(words) + ("과" if words == ["다른 동물"] else "와")


def reply(ask: Ask) -> Reply:
    ev = evidence(ask)
    found = matched(ask)
    topic = f"{_with(ask)} 함께 지내기"
    lines: list[tuple[str, tuple[str, ...], str]] = []
    if not found:
        lines.append((f"{topic}: {NONE}", (), "안내"))
    else:
        lines.append((f"{topic}: {GRADE_HEAD[ask.want]}", (), "품종 성격"))
        for breed, fits in found:
            eid = f"breedfit.{breed}"
            quotes = " / ".join(f"“{q}”" for q in _quotes(fits))  # 원문 그대로, 바꿔 말하지 않음
            lines.append((f"{breed}: {quotes} (출처 {ev[eid][2]})", (eid,), "품종 성격"))
        lines.append((SCOPE, (), "안내"))
    cat = ask.species == "cat"
    if len(ask.axes) > 1:  # 함께 물었으면 축마다 첫 질문
        q = tuple(breed_talk.guide_questions(a, cat=cat)[0] for a in ("animals", "people"))
    else:
        q = breed_talk.guide_questions("animals" if "animals" in ask.axes else "people", cat=cat)
    lines.append(("보호소에 물어보면 좋은 질문: " + " / ".join(q), (), "안내"))
    return Reply(tuple(lines), ev, tuple(b for b, _ in found), cards(ask))


def cards(ask: Ask) -> tuple[suggest.Suggestion, ...]:
    """[공고로 확인하기]는 늘. '좋은 품종'을 물었고 경계심이 적은 편 품종이 있으면 [경계심이 적은 친구들도 확인하기]."""
    animal = WORD[ask.species]
    text = f"{_with(ask)} 잘 지낸다고 공고에 적힌 {animal} 보여 줘"
    out = [suggest.Suggestion("search.fit_notice", "공고로 확인하기", text)]
    if ask.want == "good" and "animals" in ask.axes:
        mild = Ask(ask.species, ("animals",), "mild", ask.partner)
        if picks(mild, "animals"):
            sid = f"{ID_PREFIX}{ask.species}.animals.mild.{ask.partner or 'any'}"
            out.append(suggest.Suggestion(sid, "경계심이 적은 친구들도 확인하기",
                                          f"다른 개에게 경계심이 적은 편인 {animal} 품종도 알려 줘"))
    return tuple(out)
