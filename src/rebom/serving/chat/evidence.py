"""근거 모으기 (지시서 5절). 코드만, LLM 없음.

근거는 지금 RDS 에 있는 공고 칸과 태그 행, 그리고 품종 질문(의도 breed)일 때만 품종 자료(breed_info.py, FCI·
국립축산과학원·국가유산청, 출처 칸 포함)다. 글 카드(card_text)·모델 지식은 넣지 않는다(11절 Q1).
공고 칸은 schemas.to_detail 이 만든 AnimalDetail 에서 읽는다. 화면과 같은 허용 목록이라 보호자 실명(careOwnerNm)·
동물등록번호(rfidCd)가 들어올 길이 없고, 나이·크기도 화면과 같은 규칙으로 나온다.
값이 빈 칸은 근거를 만들지 않는다(빈 근거를 인용하지 못하게).
근거 값은 모두 clean() 을 거친다(Evidence 가 만들어질 때). 공고 글은 보호소 담당자가 자유롭게 쓴 글이라 프롬프트의
구획 태그(<evidence>)를 흉내 내거나 특수 토큰을 섞을 수 있다(12-08 인젝션 지시서 A).
"""
from __future__ import annotations

import re

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from rebom.embedding.text_card import PHONE
from rebom.serving import breeds, regions
from rebom.serving.llm_io import clean
from rebom.serving.query_rewrite import Conditions
from rebom.serving.repository import TagRow
from rebom.serving.schemas import AnimalDetail
from rebom.tagging import breed_tags, tag_codes

# 출처는 모델 문장이 아니라 이 배지로만 알린다. 모델은 성격(공고 글에서 뽑은 태그)을 '사진을 보고'라고 말하는 등
# 출처를 자주 바꿔 말했다(12-04 운영 화면·실측). AI 판단은 무엇을 보고 판단했는지까지 배지에 담는다
AI_PHOTO, AI_TEXT, AI_BOTH = "AI 판단(사진)", "AI 판단(공고 글)", "AI 판단(사진·공고 글)"
Label = Literal["공고", "AI 판단(사진)", "AI 판단(공고 글)", "AI 판단(사진·공고 글)", "품종 자료", "검색 유사도", "입양 안내", "보호 현황"]
AI_LABEL: dict[str, Label] = {"photo": AI_PHOTO, "text": AI_TEXT}  # service_notice_tag.source → 배지


@dataclass(frozen=True)
class Evidence:
    id: str  # notice.sex, a1.notice.sex, tag.ear.drop, a2.breed_like.1, match.region, rank.similarity, breedinfo.weight
    value: str
    label: Label
    source: str | None = None  # 품종 자료의 출처 이름 (FCI·국립축산과학원·국가유산청·Wikidata·Re:봄 보호 공고). 화면 '출처' 줄에 쓴다
    url: str | None = None
    name: str | None = None  # 닮은 품종(breed_like)의 품종 이름. 여러 마리 턴의 'AI 판단' 칸이 'OO 닮음'으로만 보인다
    note: str | None = None  # 화면 출처 줄에 출처와 함께 보일 설명(생활 경향: 미국 조사라 국내와 다를 수 있음)

    def __post_init__(self) -> None:
        # 근거를 만드는 길(_put·api·품종 자료)이 여럿이라 여기서 한 번에 다듬는다. 우리가 만든 값은 바뀌는 게 없다
        object.__setattr__(self, "value", clean(self.value))


EvidenceSet = dict[str, Evidence]

SEX = {"M": "수컷", "F": "암컷"}
NEUTER = {"Y": "중성화함", "N": "중성화 안 함"}
SIZE = {"small": "소형(10kg 미만)", "medium": "중형(10~25kg)", "large": "대형(25kg 이상)"}


def mask(text: str | None) -> str | None:
    """원문 안 전화번호는 [번호]. 연락처 근거는 shelter_tel 하나뿐이다."""
    return PHONE.sub("[번호]", text) if text else text


def _ymd(s: str | None) -> str | None:
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if s and len(s) == 8 and s.isdigit() else s


def notice_values(d: AnimalDetail) -> dict[str, str | None]:
    """근거 ID(notice.<칸>) → 사람이 읽는 값. 순서가 프롬프트 순서다."""
    return {
        "age": d.age_label,
        "weight": f"{d.weight_kg:g}kg" if d.weight_kg is not None else None,
        "size": SIZE.get(d.size or ""),
        "sex": SEX.get(d.sex or ""),
        "neuter": NEUTER.get(d.neutered or ""),
        "color": d.color,
        "breed": d.breed,
        "special_mark": mask(d.special_mark),
        "sociality": mask(d.sociality),
        "health_note": mask(d.health_note),
        "health_check": mask(d.health_check),
        "vaccination": mask(d.vaccination_check),
        "happen_place": d.happen_place,
        "notice_end": _ymd(d.notice_end),
        "shelter_name": d.shelter.name,
        "shelter_tel": d.shelter.tel,
        "shelter_address": d.shelter.addr,
    }


def _put(out: EvidenceSet, eid: str, value: str | None, label: Label) -> None:
    value = clean(str(value)) if value is not None else ""
    if value:
        out[eid] = Evidence(eid, value, label)


def tag_label(row: TagRow) -> Label:
    return AI_LABEL.get(row.source, "공고")


# 여러 마리를 견주는 턴(검색·설명)에는 빼는 칸. 질문과 닿지 않는 줄이 많으면 모델이 엉뚱한 근거로 끌려간다
CARD_SKIP = frozenset({"happen_place", "notice_end", "shelter_tel", "shelter_address"})


def animal_evidence(d: AnimalDetail, rows: Sequence[TagRow], prefix: str = "", brief: bool = False) -> EvidenceSet:
    """공고 칸 + 태그 + 닮은 품종. prefix 는 여러 마리일 때 카드 번호(a1. …). brief 면 CARD_SKIP 칸을 뺀다."""
    out: EvidenceSet = {}
    for key, value in notice_values(d).items():
        if not (brief and key in CARD_SKIP):
            _put(out, f"{prefix}notice.{key}", value, "공고")
    likes = sorted((r for r in rows if r.task == breed_tags.TASK or r.code.startswith(tag_codes.BREED_PREFIX)),
                   key=lambda r: (r.rank is None, r.rank or 0))
    for r in rows:
        if r not in likes:
            _put(out, f"{prefix}tag.{r.code}", r.label, tag_label(r))
    for i, r in enumerate(likes, 1):
        rank = r.rank or i
        sim = f" (닮은 정도 {r.similarity}/100)" if r.similarity is not None else ""
        eid = f"{prefix}breed_like.{rank}"
        out[eid] = Evidence(eid, f"{rank}위 {r.label}{sim}", AI_PHOTO, name=r.label)
    return out


def match_evidence(d: AnimalDetail, rows: Sequence[TagRow], cond: Conditions, prefix: str = "") -> EvidenceSet:
    """지금 조건과 이 공고 값의 일치(B 용). 조건이 있는 항목만. 태그·닮은 품종으로 맞으면 AI 판단."""
    out: EvidenceSet = {}

    def put(key: str, want: str, have: str | None, ok: bool, label: Label = "공고") -> None:
        _put(out, f"{prefix}match.{key}", f"조건 {want} / 이 아이 {have or '정보 없음'}: {'맞음' if ok else '다름'}", label)

    if cond.regions:
        put("region", ", ".join(cond.regions), d.shelter.addr or d.org_name or "",
            regions.sido_of(d.shelter.sido, d.shelter.addr) in cond.regions)
    if cond.sex:
        put("sex", SEX[cond.sex], SEX.get(d.sex or ""), d.sex == cond.sex)
    if cond.neuter:
        put("neuter", NEUTER[cond.neuter], NEUTER.get(d.neutered or ""), d.neutered == cond.neuter)
    if cond.size:
        put("size", SIZE[cond.size], SIZE.get(d.size or ""), d.size == cond.size)
    if cond.colors:
        have = set(d.color_groups)
        put("color", "·".join(cond.colors), d.color, bool(have & set(cond.colors)))
    if cond.breeds:
        if d.breed in breeds.kind_names(cond.breeds):
            put("breed", "·".join(cond.breeds), d.breed, True)
        else:
            similar = set(breeds.similar_codes(cond.breeds)) if cond.breed_mode == "similar" else set()
            liked = [r.label for r in rows if r.code in similar]
            if liked:
                put("breed", "·".join(cond.breeds), f"{d.breed}, 사진으로 {'·'.join(liked)} 닮음", True, AI_PHOTO)
            else:
                put("breed", "·".join(cond.breeds), d.breed, False)
    if cond.tags:
        have = {r.code: r for r in rows}
        names = [tag_codes.get(c).label for c in cond.tags]
        hit = [have[c].label for c in cond.tags if c in have]
        put("tags", "·".join(names), "·".join(hit) if hit else None, bool(hit), AI_PHOTO)
    return out


def rank_evidence(position: int, similarity: float | None, prefix: str = "") -> EvidenceSet:
    sim = f", 유사도 {similarity:.3f}" if similarity is not None else ""
    out: EvidenceSet = {}
    _put(out, f"{prefix}rank.similarity", f"직전 검색 결과 {position}번째{sim}", "검색 유사도")
    return out


def card_prefix(i: int) -> str:
    """카드 번호 접두어. 응답 animals 순서와 같다(1부터)."""
    return f"a{i}."


def merge(sets: Iterable[EvidenceSet]) -> EvidenceSet:
    out: EvidenceSet = {}
    for s in sets:
        out.update(s)
    return out


def lines(ev: EvidenceSet) -> str:
    """프롬프트용 'ID [label]: 값' 줄."""
    return "\n".join(f"{e.id} [{e.label}]: {e.value}" for e in ev.values())


def is_ai(e: Evidence) -> bool:
    return e.label.startswith("AI")


@dataclass(frozen=True)
class AiNote:
    """화면의 'AI 판단' 칸 한 줄: 카드 번호(공고 하나면 None), 무엇을 보고, 판단 값들."""
    animal: int | None
    basis: Literal["사진", "공고 글"]
    items: tuple[str, ...]


CARD_ID = re.compile(r"^a(\d+)\.")
# 판단 값 칸(태그·닮은 품종)만. 조건 일치(match.*)·찾은 기준(similar.basis)·품종 자료 범위(breedinfo.*)는 판단 값이 아니다
_NOTE_ID = re.compile(r"(^|\.)(tag|breed_like)\.")
_TAG_CODE = re.compile(r"(?:^|\.)tag\.(.+)$")
LIKE = "breed_like"  # 닮은 품종 값의 코드 자리 (note_code)
# 공고 글에서 뽑은 태그(성격·건강정보)는 조건 표에 없어, 남은 문장에 이 말이 있을 때 그 묶음을 보인다
TEXT_TAG_WORDS: dict[str, tuple[str, ...]] = {
    "personality.": ("성격", "순하", "순한", "순함", "순둥", "온순", "얌전", "차분", "조용", "착하", "착한", "친화",
                     "사람을 좋아", "사람을 잘 따", "애교", "활발", "호기심", "겁", "소심", "경계", "사나", "공격",
                     "입질", "예민", "까칠"),
    "health.": ("건강", "아프", "아픈", "질병", "병력", "피부", "접종", "검진", "치료"),
}


def is_note(e: Evidence) -> bool:
    """화면 'AI 판단' 칸에 따로 보이는 판단 값인지. 답변 모델에는 주지 않는다."""
    return is_ai(e) and bool(_NOTE_ID.search(e.id))


def note_code(e: Evidence) -> str:
    """판단 값의 태그 코드(ear.prick·personality.gentle). 닮은 품종은 LIKE."""
    m = _TAG_CODE.search(e.id)
    return m.group(1) if m else LIKE


NoteView = Callable[[Evidence], str | None]  # 판단 값 → 'AI 판단' 칸에 보일 말. None 이면 보이지 않는다


def asked_notes(cond: Conditions, rest_text: str, proxies: Iterable[tuple[str, str]] = ()) -> NoteView:
    """여러 마리를 견주는 턴(검색·설명)에서 'AI 판단' 칸에 보일 값: 사용자가 찾은 것만.
    고른 사진 태그와 확인할 특성의 대신 태그, 남은 문장이 말한 성격·건강정보 묶음, '닮은' 품종으로 찾았을 때의 닮은 품종.
    '포메라니안'처럼 조건만 말한 턴은 아무것도 보이지 않는다(카드마다 모든 태그를 늘어놓으면 답보다 길고 근거처럼 보였다, 12-08).
    닮은 품종은 찾은 품종 하나만 'OO 닮음'으로 보인다. 닮은 믹스견 검색에는 강신호(BREED_CRITERION)만 걸리므로
    순위·닮은 정도·다른 품종 순위까지 늘어놓을 까닭이 없다(12-08)."""
    codes = {*cond.tags, *(tag for _, tag in proxies)}
    groups = tuple(g for g, words in TEXT_TAG_WORDS.items() if any(w in rest_text for w in words))
    wanted = set(cond.breeds) if cond.breed_mode == "similar" else set()

    def view(e: Evidence) -> str | None:
        code = note_code(e)
        if code == LIKE:
            return f"{e.name} 닮음" if e.name in wanted else None
        return e.value if code in codes or code.startswith(groups) else None
    return view


def ai_notes(ev: EvidenceSet, view: NoteView | None = None) -> tuple[AiNote, ...]:
    """근거 중 AI 판단 값(태그·닮은 품종)을 카드·출처별로 묶는다. view 가 있으면 그 말로, None 이 된 값은 빼고(asked_notes)."""
    groups: dict[tuple[int | None, str], list[str]] = {}
    for e in ev.values():
        shown = (view(e) if view is not None else e.value) if is_note(e) else None
        if not shown:
            continue
        m = CARD_ID.match(e.id)
        basis = "공고 글" if e.label == AI_TEXT else "사진"
        items = groups.setdefault((int(m.group(1)) if m else None, basis), [])
        if shown not in items:
            items.append(shown)
    order = sorted(groups, key=lambda k: (k[0] or 0, k[1] != "사진"))
    return tuple(AiNote(no, basis, tuple(groups[(no, basis)])) for no, basis in order)


# 품종 자료 문장의 주제(화면 배지). 칸 이름 → 주제. 개(breed_info)·고양이(cat_breed_info) 칸을 함께 둔다(12-08).
# 같은 주제는 출처가 달라도 한 문장으로 합쳐 쓰게 한다(answer.py 지시문). 범위·안내 근거(scope·other·notices·policy·
# unlisted)는 '안내'.
TOPIC_ORDER = ("원산지", "품종 정보", "품종 크기", "품종 성격", "품종 특징", "생활 경향", "품종 역사", "품종 건강", "안내")
TOPICS: dict[str, str] = {
    "origin": "원산지",
    "fci_group": "품종 정보", "fci_standard": "품종 정보", "heritage": "품종 정보", "purpose": "품종 정보",
    "fife": "품종 정보", "cfa": "품종 정보", "life_span": "품종 정보",
    "weight": "품종 크기", "notice_weight": "품종 크기", "height": "품종 크기", "heritage_height": "품종 크기",
    "build": "품종 크기",
    "temperament": "품종 성격", "heritage_temperament": "품종 성격",
    "appearance": "품종 특징", "coat": "품종 특징", "heritage_coat": "품종 특징", "care": "품종 특징",
    "nias_summary": "품종 특징",
    "history": "품종 역사", "name_origin": "품종 역사",
    "genetic": "품종 건강",
    "scope": "안내", "other": "안내", "notices": "안내", "policy": "안내", "unlisted": "안내",
    "guide_questions": "안내", "guide_edu": "안내",
}
BREED_FIELD = re.compile(r"(?:^|\.)breedinfo\.([a-z_]+)$")


def topic_of(ids: Iterable[str]) -> str | None:
    """품종 자료 문장의 주제. 칸 주제가 여럿이면 '안내'가 아닌 것 중 가장 많은 것(같으면 TOPIC_ORDER 앞). 품종 칸이 없으면 None."""
    found = [TOPICS.get(m.group(1)) or ("생활 경향" if m.group(1).startswith("trend_") else None)
             for i in ids if (m := BREED_FIELD.search(i))]
    found = [t for t in found if t]
    real = [t for t in found if t != "안내"] or found
    return min(set(real), key=lambda t: (-real.count(t), TOPIC_ORDER.index(t))) if real else None


def label_of(ids: Iterable[str], ev: EvidenceSet) -> Label:
    """문장 배지: AI 판단(무엇을 보고) > 품종 자료 > 입양 안내 > 보호 현황 > 검색 유사도 > 공고."""
    have = {ev[i].label for i in ids if i in ev}
    photo, text = bool(have & {AI_PHOTO, AI_BOTH}), bool(have & {AI_TEXT, AI_BOTH})
    if photo or text:
        return AI_BOTH if photo and text else AI_PHOTO if photo else AI_TEXT
    return next((label for label in ("품종 자료", "입양 안내", "보호 현황", "검색 유사도") if label in have), "공고")
