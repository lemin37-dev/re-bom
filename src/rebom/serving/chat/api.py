"""POST /chat, POST /chat/event (지시서 2·3절). app.py 는 build_router() 를 include 만 한다.

한 턴: ① 세션·직전 턴 읽기 → ② LLM 1 의도 분류 + 조건 갱신 → ③ 의도별 근거 모으기(FLOWS, 코드만)
→ ④ LLM 2 답변 → ⑤ 근거 검증 → ⑥ 선택 카드 → ⑦ chat_turn 저장.
고정 문구로 끝나는 경우(턴 상한·범위 밖·아이 미선택·답 실패·근거 없음)는 fallback 으로 알린다.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from typing import Any, ClassVar, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import UUID4, Field

from rebom.common.config import DataMode
from rebom.embedding.text_card import PHONE
from rebom.serving import breeds
from rebom.serving.chat import adoption, breed_fit, breed_info, breed_talk, cat_breed_info, stats, suggest
from rebom.serving.chat.answer import Answer, Answerer, Fallback, Sentence, failed
from rebom.serving.chat.evidence import (
    AI_PHOTO, CARD_ID, NEUTER, SEX, SIZE, Evidence, EvidenceSet, Label, ai_notes, animal_evidence, asked_notes, card_prefix,
    clean, mask, match_evidence, rank_evidence,
)
from rebom.serving.chat.router import ChatRouter, Intent, Route, conditions_from
from rebom.serving.chat.store import ChatNotReady, ChatStore, SessionNotFound, TurnRecord
from rebom.serving.query_rewrite import Conditions, Rewrite, normalize
from rebom.serving.repository import AnimalQuery, AnimalRepository
from rebom.serving.schemas import AnimalSummary, RewriteConditions, Shelter, _DevOnly, _Model, to_detail, to_summary
from rebom.serving.tags import TAG_SETS, parse_tags
from rebom.tagging import tag_codes

log = logging.getLogger(__name__)

TURN_LIMIT = 30  # 세션당. 넘으면 LLM 을 부르지 않는다(11절 Q7)
CARD_LIMIT = 5  # A 의 카드 수(11절 Q2)
RECENT = 3  # LLM 1 에 넣는 최근 사용자 말
PROFILE_TURNS = 30  # 생활 정보(profile)·이미 말한 근거를 읽는 앞 턴 수(TURN_LIMIT 와 같음: 이 대화 전체)
ASK_MORE = "추가로 궁금한 점을 물어보세요."  # 품종 개요 답 끝(12-09)
SIZE_KG = {"small": (None, 10), "medium": (10, 25), "large": (25, None)}  # derive.size 와 같은 경계 (이상, 미만)

FIXED: dict[str, str] = {
    "turn_limit": "이 대화에서는 더 답하기 어려워요. 패널을 닫고 다시 열어 새 대화로 물어봐 주세요.",
    "out_of_scope": "저는 보호 중인 아이를 찾고, 추천 이유와 공고 내용, 강아지·고양이 품종 정보, 입양 절차를 알려 드려요. "
                    "그 밖의 질문은 보호소에 문의해 주세요.",
    "breed_unknown": "공개 품종 자료에 그 내용이 없어 알 수 없어요. "
                     "아이마다 다르니 보호소에 물어보세요.",
    "no_breed": "어느 품종이 궁금한지 알려 주세요. 예: '말티즈 성격', '페르시안 털 관리'. 품종 정보는 강아지 62종과 고양이 14종이 있어요. "
                "아이 공고를 열어 두고 물으면 그 아이의 품종(믹스견이면 사진으로 닮은 품종)으로 답해 드려요.",
    "adopt_unknown": "입양 안내에 그 내용이 없어요. 보호센터·지자체마다 다를 수 있으니 보호센터에 확인해 주세요.",
    "stats_unknown": "지금 보호 현황 숫자를 읽지 못했어요. 왼쪽 검색 조건 창의 품종·지역 목록에서 아이 수를 볼 수 있어요.",
    "no_focus": "어느 아이인지 골라 주세요. 왼쪽에서 공고를 열거나 패널의 카드를 누르면 그 아이 공고로 답해 드려요.",
    "answer_error": "지금은 답을 만들지 못했어요. 잠시 뒤 다시 물어봐 주세요.",
    "search_kept": "공고에서 그 내용을 찾지 못해 검색 조건은 그대로 두었어요. 보호소에 확인해 보세요.",
    # 필터 초기화만 한 턴. 패널을 처음 열 때의 인사·예시와 같은 말로 다시 묻는다(화면 ChatDock BOTS 와 맞춘다)
    "reset_dog": "조건을 모두 지웠어요. 어떤 강아지를 찾고 있는지 말로 알려 주세요.",
    "reset_cat": "조건을 모두 지웠어요. 어떤 고양이를 찾고 있는지 말로 알려 주세요.",
    "reset_dog_example": "예: 얌전한 소형견 찾아줘 · 활발한 말티즈 찾아줘.",
    "reset_cat_example": "예: 순한 아기 고양이 찾아줘",
    # 확인할 특성을 보여 준 카드의 공고에서 찾지 못했을 때. 목록은 그 말로 찾은 그대로 두고, 무엇을 뜻하는지 밝힌다
    "traits_unconfirmed": "{phrases} 같은 내용은 보여 드린 {n}마리 공고에서 찾지 못했어요. 목록은 공고 글이 그 말과 "
                          "비슷한 순서일 뿐이라 그런 아이라는 뜻은 아니에요. 보호소에 확인해 보세요.",
}
# 근거 없음 문구 뒤에, 아래 AI 판단 칸이 있을 때 붙인다. 공고 원문에 없다는 말과 AI 판단 값이 함께 보여 헷갈리지 않게
SEE_AI = " 아래 AI 판단은 공고 사진·글을 보고 AI 가 미리 정리한 것이니 참고만 해 주세요."


# ───────── 요청·응답 ─────────

class ChatIn(_Model):
    session_id: UUID4
    message: str = Field(min_length=1, max_length=300)
    entry: Literal["panel", "detail"]
    tab: Literal["dog", "cat"] | None = None
    focus_desertion_no: str | None = Field(None, max_length=20)
    suggestion_id: str | None = Field(None, max_length=40)
    # 지금 왼쪽 목록에 적용된 조건·남은 문장. 주면 저장된 직전 턴 대신 이것을 직전 조건으로 쓴다(사람이 고친 필터를 살림)
    conditions: RewriteConditions | None = None
    rest_text: str | None = Field(None, max_length=300)


class SentenceOut(_DevOnly):
    text: str
    evidence: list[str]
    label: Label
    topic: str | None = None  # 품종 자료 문장의 주제 배지. 화면은 있으면 label 대신 보인다. 없으면 키를 뺀다
    _dev_only: ClassVar[tuple[str, ...]] = ("topic",)  # 이름은 dev 용이지만 '비면 키를 뺀다'만 빌려 쓴다


class AiNoteOut(_Model):
    """챗봇 답과 떼어 보이는 'AI 판단' 한 줄. 태깅 AI 가 공고 사진·글을 보고 미리 정리한 값이다."""
    animal: int | None  # 카드 번호(1..5). 공고 하나에 대한 답이면 None
    basis: Literal["사진", "공고 글"]
    items: list[str]


class ReferenceOut(_DevOnly):
    """답에 쓴 품종 자료의 출처. 남은 문장이 단 근거에서만 모은다"""
    label: str  # 예: FCI 65 MALTESE · 국립축산과학원 · Wikidata
    url: str | None = None
    note: str | None = None  # 출처와 함께 보일 설명. 예: Darwin's Ark 설문 → 미국 조사라 국내와 다를 수 있음. 없으면 키를 뺀다
    _dev_only: ClassVar[tuple[str, ...]] = ("note",)  # SentenceOut.topic 과 같이 '비면 키를 뺀다'만 빌려 쓴다


class SuggestionOut(_DevOnly):
    id: str
    label: str
    message: str  # 카드를 누르면 화면이 이 문장을 message 로 보낸다
    href: str | None = None  # 있으면 message 대신 이 화면 주소로 간다(입양 안내 단계 /guide?step=3). 없으면 키를 뺀다
    _dev_only: ClassVar[tuple[str, ...]] = ("href",)  # SentenceOut.topic 과 같이 '비면 키를 뺀다'만 빌려 쓴다


class ChatOut(_Model):
    turn: int
    intent: Literal["search", "explain", "notice", "breed", "adopt", "stats", "out_of_scope"]
    sentences: list[SentenceOut]
    references: list[ReferenceOut] = []
    animals: list[AnimalSummary]  # search 일 때만, 최대 5. 순서 = 근거 접두어 a1..a5
    ai_notes: list[AiNoteOut]  # 챗봇 답과 별개. 근거 중 AI 판단 값
    conditions: RewriteConditions
    rest_text: str  # 조건으로 뽑고 남은 문장. 왼쪽 목록 글 검색에 쓴다
    suggestions: list[SuggestionOut]
    fallback: Fallback | None = None


class EventIn(_Model):
    session_id: UUID4
    turn: int = Field(ge=0)
    event: Literal["card_open", "suggestion_click", "tel_click", "panel_close"]
    target: str | None = Field(None, max_length=100)


# ───────── 의도별 근거 모으기 ─────────

@dataclass(frozen=True)
class Context:
    repo: AnimalRepository
    embed_text: Callable | None  # db 모드: (VectorSpec, 글) → QueryVector. sample 모드 None(단어 포함으로 거름)
    conditions: Conditions
    rest_text: str
    tab: str | None
    focus: str | None
    prev_shown: tuple[str, ...]  # 앞 턴에 카드로 보여 준 공고, 카드 순서대로
    about_breeds: tuple[str, ...] = ()  # breed 의도에서 사용자가 말한 품종 이름
    message: str = ""  # 사용자 말 원문. 고양이 유전 질환 근거는 건강을 물었을 때만 넣는다
    aspect: str = "overview"  # 품종 대화에서 물은 것(breed_talk.aspect_of)
    profile: tuple[str, ...] = ()  # 이 대화에서 말한 생활 정보(breed_talk.profile_of)
    said: frozenset[str] = frozenset()  # 앞 턴 답에서 이미 말한 근거 ID


@dataclass(frozen=True)
class Gathered:
    evidence: EvidenceSet = field(default_factory=dict)
    animals: tuple[AnimalSummary, ...] = ()
    shelter: Shelter | None = None  # 근거 없음 문구에 넣을 보호소 (공고 하나를 볼 때만)
    fallback: Fallback | None = None
    breeds: tuple[str, ...] = ()  # breed 의도에서 답한 품종. 강아지는 '비슷한 친구들 보기' 카드를 만든다
    friends: tuple[str, ...] = ()  # 그중 지금 보호 중인 아이가 있는 품종. '같은 품종 친구들 만나기' 카드를 만든다
    found: Sentence | None = None  # 검색 턴의 찾은 수 문장. 답 문장이 하나도 남지 않으면 '공고에 없음' 대신 낸다
    topics: tuple[str, ...] = ()  # 품종 대화: 이 품종에 근거가 있는 질문 카드(aspect). 카드는 이 안에서 고른다
    aspect: str | None = None  # 고양이 품종 대화에서 다시 읽은 물은 것('어떤 고양이야?'는 다른 동물 질문이 아님)


def animal_query(cond: Conditions, tab: str | None) -> AnimalQuery:
    """챗봇 조건 → 검색 질의. 화면 왼쪽 목록이 같은 조건으로 찾도록 GET /animals 의 필터와 같은 뜻으로 옮긴다."""
    species = cond.species or tab
    own = {code for c in TAG_SETS.get(species, ()) for code in c.codes} if species else None
    tags = [t for t in cond.tags if own is None or t in own]  # 앞 턴의 다른 탭 태그는 이번 축종에서 뺀다
    low, high = SIZE_KG.get(cond.size or "", (None, None))
    return AnimalQuery(
        species=species, state="protect", sex=cond.sex, neuter=cond.neuter, breeds=cond.breeds,
        similar=breeds.similar_of(cond.breeds) if cond.breed_mode == "similar" else (), colors=cond.colors,
        regions=cond.regions, tags=parse_tags(",".join(tags)), weight_min=low, weight_lt=high, size=CARD_LIMIT,
    )


def _with_text(ctx: Context, query: AnimalQuery) -> AnimalQuery:
    rest = ctx.rest_text.strip()
    if not rest:
        return query
    if ctx.embed_text is None:
        return replace(query, q=rest)
    try:
        spec = ctx.repo.vector_spec("text")
        neg = ctx.embed_text(spec, " ".join(ctx.conditions.exclude)) if ctx.conditions.exclude else None
        return replace(query, vector=ctx.embed_text(spec, rest), neg_vector=neg)
    except Exception:  # noqa: BLE001 - 임베딩을 못 해도 대화는 조건 검색으로 이어 간다
        log.exception("챗봇 질의 임베딩 실패. 조건만으로 찾는다")
        return query


def conditions_text(cond: Conditions) -> str:
    """실제로 찾은 필터 조건을 사람이 읽는 말로 (예: '지역 서울, 품종 푸들 + 닮은 믹스견, 수컷'). 없으면 ''."""
    parts = []
    if cond.regions:
        parts.append("지역 " + "·".join(cond.regions))
    if cond.breeds:
        parts.append("품종 " + "·".join(cond.breeds) + (" + 닮은 믹스견" if cond.breed_mode == "similar" else ""))
    parts += [SIZE.get(cond.size or ""), SEX.get(cond.sex or ""), NEUTER.get(cond.neuter or "")]
    if cond.colors:
        parts.append("털색 " + "·".join(cond.colors))
    if cond.tags:
        parts.append("사진 태그 " + "·".join(tag_codes.get(c).label for c in cond.tags))
    return ", ".join(p for p in parts if p)


def same_filters(a: Rewrite, b: Rewrite, tab: str | None) -> bool:
    """필터·감점이 같은지. species 처럼 검색 결과에 영향이 없는 칸이 달라도 같다고 본다."""
    return animal_query(a.conditions, tab) == animal_query(b.conditions, tab) and a.conditions.exclude == b.conditions.exclude


def total_evidence(total: int, cond: Conditions, rest_text: str, by_vector: bool) -> tuple[Evidence, Sentence]:
    """찾은 수 근거와, 답 문장이 하나도 남지 않았을 때 대신 낼 문장. 찾은 조건을 값에 함께 적는다.
    남은 문장으로도 찾았으면 그 말은 조건이 아니라 공고 글 비슷함으로 고른 것이라고 적는다
    ('순한' 조건에 맞는 51마리라고 말하면 51마리 모두 순하다는 뜻이 된다, 12-08)."""
    applied = conditions_text(cond)
    base = f"필터 조건({applied})에 맞는 보호 중인 아이" if applied else "보호 중인 아이"
    # 부정(exclude)은 필터가 아니라 순위만 내린다. 필터 조건 괄호에 넣으면 "'피부병' 조건에 맞는 910마리"가 된다(12-08)
    demoted = "·".join(f"'{w}'" for w in cond.exclude)
    note = f" {demoted}이(가) 적힌 공고는 빼지 않고 뒤로 미룸." if demoted else ""
    rest = rest_text.strip()
    if not rest:
        ev = Evidence("search.total", f"{base} {total}마리.{note}", "공고")
        return ev, Sentence(f"{base} {total}마리를 찾았어요.", (ev.id,), "공고")
    how = f"공고 글이 '{rest}'와(과) 가까운 순으로 고른" if by_vector else f"공고 글에 '{rest}' 낱말이 들어간"
    ev = Evidence("search.total", f"{base} 중 {how} {total}마리. '{rest}'은(는) 필터 조건이 아니고, 모두 그런 아이라는 "
                  f"뜻도 아님.{note}", "검색 유사도")
    return ev, Sentence(f"{base} 중 {how} {total}마리를 찾았어요. 모두 '{rest}' 그대로인 아이라는 뜻은 아니에요.",
                        (ev.id,), "검색 유사도")


def gather_search(ctx: Context) -> Gathered:
    query = _with_text(ctx, animal_query(ctx.conditions, ctx.tab))
    page = ctx.repo.search(query)
    rows = page.rows[:CARD_LIMIT]
    if query.similar:
        # 닮은 믹스견도 함께 찾는 턴: 순종이 먼저 오면 더한 믹스견이 카드에 안 보인다(12-08). 카드는 닮은 믹스견부터,
        # 남는 자리를 순종으로 채운다. 찾은 수·왼쪽 목록은 함께 찾은 전체 그대로다
        mixes = ctx.repo.search(replace(query, breeds=())).rows[:CARD_LIMIT]
        seen = {r["desertionNo"] for r in mixes}
        rows = (mixes + [r for r in page.rows if r["desertionNo"] not in seen])[:CARD_LIMIT]
    nos = [r["desertionNo"] for r in rows]
    tag_rows = ctx.repo.tag_rows(nos)
    total, found = total_evidence(page.total, ctx.conditions, ctx.rest_text, query.vector is not None)
    ev: EvidenceSet = {total.id: total}
    animals = []
    for i, raw in enumerate(rows, 1):
        tags = raw["_tags"] if "_tags" in raw else ctx.repo.tags_of(raw["desertionNo"])
        animals.append(to_summary(raw, tags))
        ev |= animal_evidence(to_detail(raw, tags), tag_rows.get(raw["desertionNo"], []), card_prefix(i), brief=True)
    return Gathered(ev, tuple(animals), found=found)


def gather_explain(ctx: Context) -> Gathered:
    """앞 턴 카드의 아이들(없으면 지금 보는 공고) + 지금 조건과의 일치 사실 + 검색 순위."""
    if not ctx.prev_shown:
        return gather_notice(ctx, with_match=True)
    tag_rows = ctx.repo.tag_rows(ctx.prev_shown)
    ev: EvidenceSet = {}
    for i, no in enumerate(ctx.prev_shown, 1):
        raw = ctx.repo.get(no)
        if raw is None:  # 그사이 공고가 내려갔다
            continue
        p, rows = card_prefix(i), tag_rows.get(no, [])
        d = to_detail(raw, raw["_tags"] if "_tags" in raw else ctx.repo.tags_of(no))
        ev |= animal_evidence(d, rows, p, brief=True) | match_evidence(d, rows, ctx.conditions, p) | rank_evidence(i, None, p)
        if no == ctx.focus:
            ev["focus"] = Evidence("focus", f"지금 왼쪽에 열린 아이는 {i}번 카드", "공고")
    return Gathered(ev)


def gather_notice(ctx: Context, with_match: bool = False) -> Gathered:
    raw = ctx.repo.get(ctx.focus) if ctx.focus else None
    if raw is None:
        return Gathered(fallback="no_focus")
    rows = ctx.repo.tag_rows([ctx.focus]).get(ctx.focus, [])
    d = to_detail(raw, raw["_tags"] if "_tags" in raw else ctx.repo.tags_of(ctx.focus))
    ev = animal_evidence(d, rows) | (match_evidence(d, rows, ctx.conditions) if with_match else {})
    return Gathered(ev, shelter=d.shelter)


def _put_breed(ev: EvidenceSet, items: dict[str, tuple]) -> None:
    """(값, label, 출처, 링크) 또는 (…, 출처 줄 설명)."""
    for eid, (value, label, source, url, *note) in items.items():
        ev[eid] = Evidence(eid, value, label, source, url, note=note[0] if note else None)  # type: ignore[arg-type]


def topic_evidence(name: str, aspect: str, profile: tuple[str, ...], p: str, message: str) -> dict[str, tuple]:
    """품종 대화(12-09): 물은 것에 맞는 품종 칸 + 생활 경향 + 안내. 역사·특정 칸 질문은 모든 칸(지금까지와 같음)."""
    full = breed_info.breed_evidence(name, p, message)
    keep = breed_talk.FIELDS.get(aspect)
    if keep is None:
        return full
    out: dict[str, tuple] = {k: v for k, v in full.items() if k.rsplit(".", 1)[-1] in keep}
    if aspect == "overview" and f"{p}breedinfo.weight" in out:  # 대표 몸무게가 있으면 보호 공고 몸무게는 빼서 한 줄로
        out.pop(f"{p}breedinfo.notice_weight", None)
    if aspect == "personality" and not out and f"{p}breedinfo.nias_summary" in full:  # 성격 칸이 없으면 품종 해설
        out[f"{p}breedinfo.nias_summary"] = full[f"{p}breedinfo.nias_summary"]
    lifestyle = aspect in breed_talk.LIFESTYLE
    if lifestyle:
        axes = [aspect, *(breed_talk.PROFILE_ASPECT[x] for x in profile if x in breed_talk.PROFILE_ASPECT)]
        out |= breed_talk.trend_evidence(name, (k for a in axes for k in breed_talk.TRENDS.get(a, ())), p)
    # 특징·성격을 물었는데 공개 자료에 그 칸이 없으면(스피츠 등) '자료에 없어요' + 보호소 질문으로 잇는다(12-09)
    empty = aspect in ("tips", "personality", "more") and all(breed_info.MISSING in v[0] for v in out.values())
    if lifestyle or aspect == "guide" or empty:
        out[f"{p}breedinfo.other"] = full[f"{p}breedinfo.other"]
        out |= breed_talk.guide_evidence(p, aspect, profile, edu=aspect == "guide" or "처음 키움" in profile)
    return out


def available_topics(name: str) -> tuple[str, ...]:
    """질문 카드로 낼 수 있는 aspect: 근거가 하나라도 있는 것만. '자료 없음'만 나올 카드는 내지 않는다."""
    fields = breed_info.table()["breeds"][name]["fields"]
    have = {"tips": ("appearance", "care", "coat", "heritage_coat"),
            "personality": ("temperament", "heritage_temperament", "nias_summary")}
    out = [a for a, keys in have.items() if any(fields.get(k) for k in keys)]
    return (*out, "guide", "history")


def cat_topic_evidence(name: str, aspect: str, profile: tuple[str, ...], p: str, message: str) -> dict[str, tuple]:
    """고양이 품종 대화(12-09): 강아지 topic_evidence 와 같은 틀. 물은 것에 맞는 칸만(CAT_FIELDS), 특징·성격·건강 자료가
    없거나 생활 궁합·보호소 질문이면 '자료 밖' + 고양이 보호소 질문. 한국 고양이·믹스묘는 안내 문구(+ 보호소 질문)."""
    health = aspect == "health" or cat_breed_info.asks_health(message)
    full = cat_breed_info.breed_evidence(name, p, health=health, message=message)
    guide = breed_talk.guide_evidence(p, aspect, profile, cat=True, edu=aspect == "guide" or "처음 키움" in profile)
    if cat_breed_info.is_policy(name):
        return full | (guide if aspect in (*breed_talk.LIFESTYLE, "guide") else {})
    keep = breed_talk.CAT_FIELDS.get(aspect)
    if keep is None:
        return full
    out: dict[str, tuple] = {k: v for k, v in full.items() if k.rsplit(".", 1)[-1] in keep}
    if aspect == "overview" and f"{p}breedinfo.build" in out:  # 체격이 있으면 몸무게 칸은 빼서 한 줄로
        out.pop(f"{p}breedinfo.weight", None)
    empty = aspect in ("tips", "personality", "more", "health") and all(
        cat_breed_info.MISSING in v[0] for v in out.values())
    if aspect in breed_talk.LIFESTYLE or aspect == "guide" or empty:
        out[f"{p}breedinfo.other"] = full[f"{p}breedinfo.other"]
        out |= guide
    return out


def cat_available_topics(name: str) -> tuple[str, ...]:
    """고양이 질문 카드로 낼 수 있는 aspect: 근거 칸이 있는 것만(건강은 OMIA 유전 질환 기록이 있을 때)."""
    if cat_breed_info.is_policy(name):
        return ("guide",)
    fields = cat_breed_info.table()["breeds"][name]["fields"]
    have = {"tips": ("coat", "care"), "personality": ("temperament",), "health": ("genetic",)}
    return (*(a for a, keys in have.items() if any(fields.get(k) for k in keys)), "guide", "history")


CAT_CODE = "422400"


def breed_friends_conditions(name: str, repo: AnimalRepository) -> Conditions | None:
    """'OO 친구들 만나기' 조건. 강아지는 62종 이름 그대로, 고양이는 그 품종으로 읽히는 보호중 공고 품종 원문들."""
    if breed_info.resolve(name) == name:
        return Conditions(species="dog", breed=name, breeds=(name,), breed_mode="exact")
    if cat_breed_info.resolve(name) == name:
        raws = tuple(sorted(r for r in repo.breed_counts("cat")[0] if cat_breed_info.resolve(r) == name))
        return Conditions(species="cat", breed=raws[0], breeds=raws, breed_mode="exact") if raws else None
    return None


def protecting_count(name: str, repo: AnimalRepository) -> int:
    """그 품종으로 지금 보호 중인 아이 수('OO 친구들 만나기'를 누르면 나오는 수와 같은 질의)."""
    cond = breed_friends_conditions(name, repo)
    return repo.search(animal_query(cond, cond.species)).total if cond else 0


def notices_evidence(name: str, n: int, prefix: str = "") -> dict[str, tuple[str, str, str | None, str | None]]:
    """공개 자료에 없는 칸(성격·수명 등)을 물었을 때 이어 줄 안내. 성격·건강은 아이마다 달라 품종 대표값으로 묶지 않고
    실제 공고로 안내한다(12-08 결정: 공고 성격 태그는 품종과 상관없이 '순함'에 몰려 품종을 대표하지 못함)."""
    return {f"{prefix}breedinfo.notices": (
        f"지금 보호 중인 {name} 아이가 {n}마리 있음. 성격·건강 같은 정보는 아이마다 달라 각 아이의 공고에서 확인할 수 있음. "
        f"아래 '{name} 친구들 만나기'를 누르면 그 아이들을 볼 수 있음",
        "품종 자료", None, None)}


def gather_cat_breed(ctx: Context, raw: dict | None) -> Gathered:
    """고양이 품종 정보(cat_breed_info). 말한 품종이 있으면 그것, 없으면 보고 있는 고양이 공고의 품종 원문.
    한국 고양이·믹스묘는 안내 문구, 자료에 없는 공고 품종은 '자료에 없음' 근거. 고양이는 '비슷한 친구들' 카드를 만들지 않는다."""
    ev: EvidenceSet = {}
    picked = list(cat_breed_info.resolve_all(ctx.about_breeds))
    if raw is not None and str(raw.get("upKindCd") or "") == CAT_CODE:
        d = to_detail(raw, raw["_tags"] if "_tags" in raw else ctx.repo.tags_of(ctx.focus))
        _put(ev, "notice.breed", d.breed)
        if not picked:
            own = cat_breed_info.resolve(d.breed)
            if own:
                picked = [own]
            elif d.breed:
                _put_breed(ev, cat_breed_info.unlisted_evidence(d.breed))
                return Gathered(ev)
    if not picked:
        return Gathered(fallback="no_breed")
    aspect = breed_talk.aspect_of(ctx.message, cat=True)
    friends = []
    for i, name in enumerate(picked, 1):
        p = f"b{i}." if len(picked) > 1 else ""
        _put_breed(ev, cat_topic_evidence(name, aspect, ctx.profile, p, ctx.message))
        if aspect != "overview" and not cat_breed_info.is_policy(name):  # 강아지와 같이 한 줄 소개에는 범위 안내를 뒤로
            _put_breed(ev, {k: v for k, v in cat_breed_info.breed_evidence(name, p).items() if k.endswith("scope")})
        if n := protecting_count(name, ctx.repo):
            _put_breed(ev, notices_evidence(name, n, p))
            friends.append(name)
    ev = unsaid(ev, ctx.said)
    topics = tuple(dict.fromkeys(t for name in picked for t in cat_available_topics(name)))
    return Gathered(ev, breeds=tuple(picked), friends=tuple(friends), topics=topics, aspect=aspect)


def gather_breed(ctx: Context) -> Gathered:
    """품종 정보. 말한 품종이 있으면 그것, 없으면 보고 있는 공고의 품종(믹스견이면 사진으로 닮은 품종 1·2위).
    품종별 접두어 b1., b2. 를 붙인다. 공고를 보고 있으면 그 아이의 품종·닮은 품종 근거도 함께 넣는다.
    고양이(말한 이름이 강아지 품종이 아니고 고양이 품종이거나, 보고 있는 공고가 고양이)는 gather_cat_breed."""
    ev: EvidenceSet = {}
    picked: list[tuple[str, bool, int | None]] = [(n, False, None) for n in breed_info.resolve_all(ctx.about_breeds)]
    raw = ctx.repo.get(ctx.focus) if ctx.focus else None
    focus_cat = raw is not None and str(raw.get("upKindCd") or "") == CAT_CODE
    if not picked and (cat_breed_info.resolve_all(ctx.about_breeds) or focus_cat
                       or (ctx.tab == "cat" and not ctx.about_breeds)):
        return gather_cat_breed(ctx, raw)
    if raw is not None:
        rows = ctx.repo.tag_rows([ctx.focus]).get(ctx.focus, [])
        d = to_detail(raw, raw["_tags"] if "_tags" in raw else ctx.repo.tags_of(ctx.focus))
        _put(ev, "notice.breed", d.breed)
        likes = sorted((r for r in rows if r.code.startswith("breed.")), key=lambda r: (r.rank is None, r.rank or 0))
        for i, r in enumerate(likes[:breed_info.MAX_BREEDS], 1):
            ev[f"breed_like.{r.rank or i}"] = Evidence(
                f"breed_like.{r.rank or i}", f"{r.rank or i}위 {r.label}", AI_PHOTO)
        if not picked:
            picked = breed_info.focus_breeds(d.breed, breeds.is_mix(None, d.breed),
                                             [(r.label, r.similarity) for r in likes])
    if not picked:
        return Gathered(fallback="no_breed")
    friends = []
    for i, (name, resembled, sim) in enumerate(picked, 1):
        p = f"b{i}." if len(picked) > 1 else ""
        _put_breed(ev, topic_evidence(name, ctx.aspect, ctx.profile, p, ctx.message))
        if ctx.aspect != "overview" or resembled:  # 한 줄 소개에는 범위 안내를 붙이지 않는다(뒤 답에서 말함)
            _put_breed(ev, breed_info.scope_evidence(name, p, resembled=resembled, similarity=sim))
        if n := protecting_count(name, ctx.repo):
            _put_breed(ev, notices_evidence(name, n, p))
            friends.append(name)
    if ctx.aspect in breed_talk.LIFESTYLE and raw is not None:  # 보고 있는 아이 공고에 적힌 생활 이야기를 인용할 수 있게
        _put(ev, "notice.special_mark", mask(d.special_mark))
        _put(ev, "notice.sociality", mask(d.sociality))
    ev = unsaid(ev, ctx.said)
    topics = tuple(dict.fromkeys(t for name, _, _ in picked for t in available_topics(name)))
    return Gathered(ev, breeds=tuple(name for name, _, _ in picked), friends=tuple(friends), topics=topics)


def fit_turn(ask: breed_fit.Ask, repo: AnimalRepository) -> tuple[Gathered, Answer, tuple[suggest.Suggestion, ...]]:
    """품종 이름 없이 묻는 '지내기 좋은·조심할 품종'(breed_fit). 문장·근거·카드를 코드가 만든다.
    같은 품종 친구들 카드는 지금 보호 중인 아이가 있는 품종만."""
    r = breed_fit.reply(ask)
    ev: EvidenceSet = {}
    _put_breed(ev, r.evidence)
    friends = tuple(n for n in r.breeds if protecting_count(n, repo))
    sentences = tuple(Sentence(text, ids, "품종 자료", topic) for text, ids, topic in r.sentences)
    return Gathered(ev, breeds=r.breeds, friends=friends), Answer(sentences, (), 0, None, None, None), r.cards


# 한 대화에서 한 번만 자세히 말하는 근거. 품종 칸·생활 경향·안내. scope('아이마다 다름')는 다시 말해도 된다
REPEATABLE = ("breedinfo.scope", "breedinfo.resembled", "breedinfo.other", "breedinfo.notices")


def unsaid(ev: EvidenceSet, said: frozenset[str]) -> EvidenceSet:
    """앞 턴에서 이미 말한 품종 근거를 뺀다. 빼고 나서 말할 품종 근거가 하나도 없으면 빼지 않는다(같은 것을 다시 물음)."""
    drop = {k for k in ev if k in said and ".breedinfo." in f".{k}" and not k.endswith(REPEATABLE)}
    rest = {k: e for k, e in ev.items() if k not in drop}
    has_breed = any(".breedinfo." in f".{k}" and not k.endswith(REPEATABLE) for k in rest)
    return rest if has_breed or not drop else ev


def breed_like_route(name: str, repo: AnimalRepository) -> tuple[Route, EvidenceSet]:
    """'OO와 비슷한 친구들 보기' 카드. LLM 없이 조건을 만들고, 기준을 근거(similar.basis)로 넣는다.
    - 사진으로 그 품종을 닮았다고 본 보호중 믹스견이 있으면: 그 품종 + 닮은 믹스견도 함께(breed_mode similar).
      품종 필터 창의 '닮은 믹스견도 함께'와 같은 조건이라 왼쪽 목록에도 같은 결과가 나온다.
    - 없으면(62종 중 40종 안팎): 그 품종의 대표 크기(몸무게 범위가 한 크기 안에 들 때만)와 대표 기질 단어로
      공고 글을 찾는다. 품종이 같거나 닮았다는 뜻이 아니라는 것을 근거에 적는다."""
    mixes = repo.breed_counts("dog")[1].get(tag_codes.breed_code(name), 0)
    if mixes:
        cond = Conditions(species="dog", breed=name, breeds=(name,), breed_mode="similar")
        basis = Evidence("similar.basis", f"기준: {name} 공고와, 사진을 보고 AI 가 {name}을(를) 닮았다고 본 보호 중인 "
                         f"믹스견 {mixes}마리를 함께 찾음. 카드는 닮은 믹스견을 먼저 보임 (닮은 품종 판정: {tag_codes.BREED_CRITERION})", AI_PHOTO)
        rest = ""
    else:
        sim = breed_info.similar_of(name)
        words = tuple(sim.get("temperament") or ())
        size = sim.get("size")
        kg = sim.get("weight_kg")
        cond = Conditions(species="dog", size=size)
        rest = " ".join(words)
        size_text = (f"보호 공고 몸무게로 본 크기 {SIZE[size]}" if size
                     else "보호 공고 몸무게가 여러 크기에 걸치거나 자료가 없어 크기 조건은 넣지 않음")
        kg_text = f"(보호 공고 성견 10~90% {kg[0]:g}~{kg[1]:g}kg)" if kg else ""
        basis = Evidence("similar.basis", f"기준: 지금 보호 중인 믹스견 중 사진으로 {name}을(를) 닮았다고 본 아이가 없어, "
                         f"{name}의 {size_text}{kg_text}와 품종 해설의 성격 단어({', '.join(words) or '자료 없음'})이 공고 글과 "
                         f"비슷한 아이를 찾음. 품종이 같거나 닮았다는 뜻은 아님 (출처 {sim.get('source') or '자료 없음'})",
                         "품종 자료", sim.get("source"), None)
    return Route("search", True, Rewrite(cond, rest, "suggestion"), "suggestion", None, None), {basis.id: basis}


def cleared_only(route: Route) -> bool:
    """필터 초기화만 한 말('조건 다 지워 줘', '처음부터 다시'): reset 이고 남은 조건·문장이 없다(축종은 탭이라 보지 않는다)."""
    cond = replace(route.rewrite.conditions, species=None)
    return route.reset and route.intent == "search" and cond == Conditions() and not route.rewrite.rest_text.strip()


def cleared_answer(species: str | None) -> Answer:
    """필터 초기화 턴의 답: 검색·카드 없이 처음 검색처럼 다시 묻는다. 답변 모델을 부르지 않는다."""
    s = "cat" if species == "cat" else "dog"
    return Answer((Sentence(FIXED[f"reset_{s}"], (), "공고"), Sentence(FIXED[f"reset_{s}_example"], (), "공고")),
                  (), 0, None, None, None)


def mix_count(names: tuple[str, ...], repo: AnimalRepository) -> int:
    """사진으로 이 품종들을 닮았다고 본 보호 중인 믹스견 수(전국, 다른 조건 없이)."""
    similar = repo.breed_counts("dog")[1]
    return sum(similar.get(tag_codes.breed_code(n), 0) for n in names)


def with_mix_card(cond: Conditions, tab: str | None, repo: AnimalRepository) -> suggest.Suggestion | None:
    """품종만(exact)으로 찾은 강아지 턴의 '닮은 믹스견도 함께 보기'. 닮은 믹스견이 없거나 이미 함께 보면 None."""
    if not cond.breeds or cond.breed_mode == "similar" or (cond.species or tab) != "dog":
        return None
    if not mix_count(cond.breeds, repo):
        return None
    return suggest.with_mix(breed_info.with_particle("·".join(cond.breeds), ("을", "를")))


def with_mix_route(previous: Rewrite) -> tuple[Route, EvidenceSet]:
    """'OO을 닮은 믹스견도 함께 보기' 카드: LLM 없이 지금 조건 그대로 닮은 믹스견만 더한다(순종은 그대로 남는다).
    무엇을 더했는지를 근거(similar.basis)로 넣어, 답이 '닮은 믹스견도 함께 찾았다'고 말하게 한다."""
    cond = replace(previous.conditions, breed_mode="similar")
    names = "·".join(cond.breeds)
    basis = Evidence("similar.basis", f"기준: 지금 조건 그대로 {names} 공고에, 사진을 보고 AI 가 {names}을(를) 닮았다고 본 "
                     f"보호 중인 믹스견도 함께 찾음. 순종 {names}도 그대로 포함하고, 카드는 닮은 믹스견을 먼저 보임 "
                     f"(닮은 품종 판정: {tag_codes.BREED_CRITERION})",
                     AI_PHOTO)
    return (Route("search", False, Rewrite(cond, previous.rest_text, "suggestion"), "suggestion", None, None),
            {basis.id: basis})


def answer_evidence(intent: Intent, rewrite: Rewrite, traits: tuple[str, ...], ev: EvidenceSet) -> EvidenceSet:
    """답변 모델에 줄 근거. 조건만 말한 검색 턴('포메라니안')은 카드 근거(a1.…)를 빼고 찾은 수·기준만 준다.
    카드마다 나이·성별·특징 글을 늘어놓으면 묻지 않은 말이 답을 채운다(12-08). 카드 값은 화면 카드가 보인다."""
    if intent != "search" or rewrite.rest_text.strip() or traits:
        return ev
    return {k: e for k, e in ev.items() if not CARD_ID.match(k)}


def trait_route(previous: Rewrite, trait: str, tag: str | None, tab: str | None) -> Route:
    """확인하지 못한 특성 뒤의 카드: LLM 없이 지금 조건에서 그 구절을 남은 문장에서 빼고, 제안 태그가 있으면 더한다.
    태그는 그 축종의 사진 태그일 때만 더한다(카드 ID 는 사용자가 보낸 값이라 다시 확인한다)."""
    rest = " ".join(previous.rest_text.replace(trait, " ").split()).strip(" ,")
    cond = previous.conditions
    species = cond.species or tab
    own = {code for c in TAG_SETS.get(species or "", ()) for code in c.codes}
    if tag in own and tag not in cond.tags:
        cond = replace(cond, tags=(*cond.tags, tag))
    return Route("search", False, Rewrite(cond, rest, "suggestion"), "suggestion", None, None)


def trait_cards(unconfirmed: tuple[str, ...], proxies: tuple[tuple[str, str], ...]) -> tuple[suggest.Suggestion, ...]:
    """확인하지 못한 특성마다 '비슷한 사진 태그로 바꿔 찾기'(있으면)와 '빼고 찾기'."""
    out = []
    for trait in unconfirmed:
        out += [suggest.trait_proxy(trait, tag, tag_codes.get(tag).label) for t, tag in proxies if t == trait][:1]
        out.append(suggest.trait_drop(trait))
    return tuple(c for c in out if c)


def breed_search_route(cond: Conditions) -> Route:
    """'OO 친구들 만나기' 카드: LLM 없이 강아지 탭, 그 품종만(exact)으로 처음부터 찾는다(앞 조건은 버림).
    화면은 응답 conditions 를 그대로 왼쪽 목록에 적용하므로 품종 필터에 이 품종이 들어간다."""
    return Route("search", True, Rewrite(cond, "", "suggestion"), "suggestion", None, None)


def _put(ev: EvidenceSet, eid: str, value: str | None) -> None:
    if value and clean(value):
        ev[eid] = Evidence(eid, value, "공고")  # Evidence 가 값을 다듬는다(clean)


def gather_adopt(ctx: Context) -> Gathered:
    """입양 절차 질문: 입양 안내 페이지 문구 중 물은 단계(없으면 6단계 개요)와 닿는 자주 묻는 질문(adoption)."""
    ev: EvidenceSet = {eid: Evidence(eid, value, adoption.LABEL)  # type: ignore[arg-type]
                       for eid, (value, _) in adoption.evidence(ctx.message).items()}
    return Gathered(ev)


def gather_stats(ctx: Context) -> Gathered:
    """보호 현황 질문: 지금 보호 중인 아이의 품종·지역별 수(stats). 숫자는 RDS 집계 그대로."""
    species = stats.species_of(ctx.message, ctx.tab, ctx.conditions.species)
    ev: EvidenceSet = {eid: Evidence(eid, value, stats.LABEL)  # type: ignore[arg-type]
                       for eid, value in stats.evidence(ctx.repo, species, ctx.message).items()}
    return Gathered(ev)


FLOWS: dict[Intent, Callable[[Context], Gathered]] = {
    "search": gather_search,
    "explain": gather_explain,
    "notice": gather_notice,
    "breed": gather_breed,
    "adopt": gather_adopt,
    "stats": gather_stats,
}


def references(sentences: tuple[Sentence, ...], ev: EvidenceSet) -> list[ReferenceOut]:
    """남은 문장이 단 품종 자료 근거의 출처(출처 이름마다 하나, 처음 나온 순).
    FCI 는 분류·원산지(품종 페이지)와 품종 표준(PDF)이 따로 나오던 것을 'FCI' 하나로 합치고, 표준을 썼으면 링크는 표준 PDF(12-09)."""
    out: dict[str, ReferenceOut] = {}
    for s in sentences:
        for i in s.evidence:
            e = ev.get(i)
            if not (e and e.source):
                continue
            if e.source not in out:
                out[e.source] = ReferenceOut(label=e.source, url=e.url, note=e.note)
            elif e.source == "FCI" and i.endswith("fci_standard") and e.url:
                out[e.source] = ReferenceOut(label="FCI", url=e.url, note=out[e.source].note)
    return list(out.values())


# ───────── 한 턴 ─────────

# 물은 것 → 이어 물을 만한 질문 카드(앞의 것부터). 품종 친구 카드 두 개는 늘 뒤에 붙는다(12-09)
NEXT_TOPICS: dict[str, tuple[str, ...]] = {
    "overview": ("tips", "personality"),
    "tips": ("personality", "health", "guide"),  # health 는 근거가 있는 품종(고양이 OMIA)만 topics 에 있다
    "personality": ("tips", "health", "guide"),
    "health": ("tips", "personality"),
    "guide": ("tips", "personality"),
    "history": ("tips", "personality"),
    "more": ("health", "guide", "history"),
    "field": ("tips", "personality"),
    **{a: ("guide", "tips", "personality") for a in breed_talk.LIFESTYLE},
}
TOPIC_CARD_MAX = 2


def breed_topic_cards(gathered: Gathered, aspect: str, history: list[TurnRecord],
                      cited: frozenset[str]) -> tuple[suggest.Suggestion, ...]:
    """품종 답 뒤 질문 카드 0~2개: 이 품종에 근거가 있고, 이 대화에서 아직 묻지(답하지) 않은 것만.
    cited: 이번 답과 앞 턴 답이 단 근거 ID. 보호소 질문을 이미 안내했으면 그 카드는 내지 않는다."""
    if not gathered.breeds:
        return ()
    asked = {aspect, *(breed_talk.aspect_of(t.user_text) for t in history if t.intent == "breed")}
    if any(i.endswith("breedinfo.guide_questions") for i in cited):
        asked.add("guide")
    told = {breed_talk.bare(i) for i in cited}
    name = gathered.breeds[0]
    of = topic_evidence if breed_info.resolve(name) else cat_topic_evidence
    for a in ("tips", "personality"):  # 그 주제의 근거를 앞에서 모두 말했으면(예: '외출 좋아함'을 돌봄에서) 카드를 내지 않는다
        keys = {breed_talk.bare(k) for k in of(name, a, (), "", "")}
        keys -= {"breedinfo.scope", "breedinfo.other"}
        if keys and keys <= told:
            asked.add(a)
    picks = [a for a in NEXT_TOPICS.get(aspect, ()) if a not in asked and a in gathered.topics][:TOPIC_CARD_MAX]
    if not picks and "guide" not in asked:  # 성격·돌봄 자료가 없는 품종(스피츠 등)은 보호소 질문으로 잇는다
        picks = ["guide"]
    return tuple(suggest.breed_topic(a, gathered.breeds[0]) for a in picks)


def fixed_sentences(reason: Fallback, gathered: Gathered, intent: Intent | None = None) -> tuple[Sentence, ...]:
    """고정 문구. 근거 없음 문구의 보호소 이름·전화는 근거 목록에 있으면 그 ID 를 단다.
    품종 질문의 근거 없음은 공고가 아니라 품종 자료에 없다는 뜻이라 따로 답한다."""
    if reason != "no_evidence":
        return (Sentence(FIXED[reason], (), "공고"),)
    if intent == "breed":
        return (Sentence(FIXED["breed_unknown"], (), "품종 자료"),)
    if intent == "adopt":
        return (Sentence(FIXED["adopt_unknown"], (), "입양 안내"),)
    if intent == "stats":
        return (Sentence(FIXED["stats_unknown"], (), stats.LABEL),)
    s = gathered.shelter
    if gathered.found is not None:  # 검색 턴: 찾은 결과는 있다. '공고에 그 내용이 없어요'는 거짓이다(12-08 '푸들')
        return (gathered.found,)
    if s is None or not s.name:
        return (Sentence("공고에 그 내용이 없어요. 보호소에 확인해 보세요.", (), "공고"),)
    where = f"{s.name}({s.tel})" if s.tel else s.name
    ids = tuple(i for i in ("notice.shelter_name", "notice.shelter_tel") if i in gathered.evidence)
    return (Sentence(f"공고에 그 내용이 없어요. {where}에 확인해 보세요.", ids, "공고"),)


def previous_of(body: ChatIn, recent: list[TurnRecord], cat_breeds) -> Rewrite:
    """직전 조건: 화면이 보낸 왼쪽 목록 조건 > 저장된 직전 턴 > 빈 조건. 화면 값은 모델 답과 같은 검사(normalize)를 거친다."""
    if body.conditions is not None:
        c = body.conditions
        answer = {"species": c.species, "regions": c.regions, "sex": c.sex, "neuter": c.neuter, "size": c.size,
                  "breeds": c.breeds or ([c.breed] if c.breed else []), "breed_mode": c.breed_mode,
                  "colors": c.colors, "tags": c.tags, "exclude": c.exclude, "rest_text": clean(body.rest_text or "")}
        return replace(normalize(answer, cat_breeds, body.tab), source="previous")
    if recent:
        return Rewrite(conditions_from(recent[-1].conditions), recent[-1].rest_text, "previous")
    return Rewrite(Conditions(), "", "previous")


def run_turn(body: ChatIn, *, repo: AnimalRepository, store: ChatStore, router: ChatRouter, answerer: Answerer,
             embed_text: Callable | None) -> ChatOut:
    t0 = time.perf_counter()
    # 전화번호를 가린 뒤 다듬는다(llm_io.clean: 특수 토큰 꼴 제거, < > → ‹ ›). 저장(user_text)도 이 값이다
    message = clean(PHONE.sub("[번호]", " ".join(body.message.split())))
    focus = body.focus_desertion_no
    turn = store.open_session(body.session_id, body.entry, focus if body.entry == "detail" else None, body.tab) + 1
    history = store.recent_turns(body.session_id, PROFILE_TURNS)
    recent = history[-RECENT:]
    aspect = breed_talk.aspect_of(message)
    profile = breed_talk.profile_of([*(t.user_text for t in history), message])
    # 같은 것(같은 aspect)을 다시 물으면 다시 듣고 싶은 것이라 되풀이를 막지 않는다(12-09 dev 확인). 다른 것을 물을 때만 뺀다
    said = frozenset(breed_talk.said_ids(t.answer for t in history if breed_talk.aspect_of(t.user_text) != aspect))
    cat_breeds = repo.breed_counts("cat")[0].keys()
    previous = previous_of(body, recent, cat_breeds)
    prev_shown = next((t.shown_desertion_nos for t in reversed(recent) if t.shown_desertion_nos), ())

    intent: Intent = "out_of_scope"
    basis: EvidenceSet = {}
    cleared: Answer | None = None
    rewrite, gathered, route_failed, calls, traits, proxies = previous, Gathered(), False, [], (), ()
    # 품종 이름 없이 다른 동물·아이와 지내기 좋은(조심할) 품종을 묻는 말은 의도 분류 전에 품종 질문으로 받는다(12-10).
    # 답은 사람이 고른 품종 자료 원문(breed_fit.FIT)만으로 코드가 만든다(답변 모델을 부르지 않음)
    sid = body.suggestion_id
    fit = breed_fit.ask_of(message, body.tab, sid) if not sid or sid.startswith(breed_fit.ID_PREFIX) else None
    fit_cards: tuple[suggest.Suggestion, ...] = ()
    if turn > TURN_LIMIT:
        ans = failed("turn_limit")
    else:
        named = suggest.breed_of(body.suggestion_id) or ""
        own = breed_info.resolve(named) or cat_breed_info.resolve(named)
        friends = breed_friends_conditions(own, repo) if own else None
        like = breed_info.resolve(suggest.breed_like_of(body.suggestion_id))
        drop, proxy = suggest.drop_of(body.suggestion_id), suggest.proxy_of(body.suggestion_id)
        if friends:
            route = breed_search_route(friends)  # 강아지 62종 또는 고양이 품종
        elif fit is not None:
            route = Route("breed", False, previous, "rule", None, None)
        elif body.suggestion_id == suggest.WITH_MIX and previous.conditions.breeds:
            route, basis = with_mix_route(previous)
        elif drop or proxy:
            route = trait_route(previous, drop or proxy[1], proxy[0] if proxy else None, body.tab)
        elif like:
            route, basis = breed_like_route(like, repo)
        else:
            route = router.route(message, tab=body.tab, previous=previous, shown=len(prev_shown), focus=focus,
                                 recent=[t.user_text for t in recent], cat_breeds=cat_breeds)
        intent, rewrite, route_failed = route.intent, route.rewrite, route.source == "fallback"
        calls += [route.llm] if route.llm else []
        traits, proxies = route.traits, route.proxies
        if intent == "out_of_scope":
            ans = failed("out_of_scope")
        elif cleared_only(route):  # 왼쪽 목록은 빈 조건으로 돌아가고, 챗봇은 아이 카드·선택 카드 없이 처음처럼 묻는다
            ans = cleared = cleared_answer(rewrite.conditions.species or body.tab)
        elif fit is not None:
            gathered, ans, fit_cards = fit_turn(fit, repo)
        else:
            ctx = Context(repo, embed_text, rewrite.conditions, rewrite.rest_text, body.tab, focus, prev_shown,
                          route.about_breeds, body.message, aspect, profile, said)
            gathered = FLOWS[intent](ctx)
            if intent == "notice" and aspect in breed_talk.LIFESTYLE and not gathered.fallback:
                # 보고 있는 아이의 생활 궁합: 공고에 적힌 말이 없으면 보호소에 물어볼 질문으로 잇는다
                extra: EvidenceSet = {}
                _put_breed(extra, breed_talk.guide_evidence("", aspect, profile, edu="처음 키움" in profile))
                gathered = replace(gathered, evidence={**gathered.evidence, **extra})
            if basis and not gathered.fallback:  # '비슷한 친구들' 기준을 근거 맨 앞에
                gathered = replace(gathered, evidence={**basis, **gathered.evidence})
            again = [k for k in gathered.evidence if k in said and not k.endswith(REPEATABLE)]
            ans = failed(gathered.fallback) if gathered.fallback else answerer.answer(
                intent, message, answer_evidence(intent, rewrite, traits, gathered.evidence), traits,
                aspect=(gathered.aspect or aspect) if intent in ("breed", "notice") else None, profile=profile,
                said=breed_talk.said_texts((t.answer for t in history), again) if intent == "breed" else ())
            calls += [ans.llm] if ans.llm else []

    # 답은 근거 없음인데 목록만 소리 없이 바뀌면 둘이 어긋난다(12-04). 그래서 필터가 그대로인 턴은 직전 목록을 둔다.
    # 필터 조건이 바뀐 턴('서울로')과 확인할 특성이 있는 턴은 바꾼 목록을 두고, 특성은 아래 문장으로 무엇인지 밝힌다
    # 남은 문장 없이 조건만 같은 턴('푸들'을 다시 보냄)은 물은 내용이 없으니 '그 내용을 찾지 못했다'가 아니라 찾은 수를 말한다
    kept = (intent == "search" and ans.fallback == "no_evidence" and not traits and rewrite.rest_text.strip() != ""
            and same_filters(rewrite, previous, body.tab))
    if kept:
        rewrite, gathered = previous, Gathered()
    # 공고 하나(notice·breed)는 그 아이의 판단 값을 다 보이고, 여러 마리(search·explain)는 사용자가 찾은 것만 보인다
    many = intent in ("search", "explain")
    notes = ai_notes(gathered.evidence, asked_notes(rewrite.conditions, rewrite.rest_text, proxies) if many else None)
    shown = tuple(a.desertion_no for a in gathered.animals)
    unconfirmed = tuple(t for t in traits if t not in ans.traits) if intent == "search" and shown else ()
    if kept:
        sentences = (Sentence(FIXED["search_kept"], (), "공고"),)
    elif unconfirmed:
        note = Sentence(FIXED["traits_unconfirmed"].format(phrases=", ".join(f"'{t}'" for t in unconfirmed),
                                                           n=len(shown)), (), "검색 유사도")
        sentences = (*ans.sentences, note)
    else:
        sentences = ans.sentences or fixed_sentences(ans.fallback or "no_evidence", gathered, intent)
        if intent == "out_of_scope" and (noted := breed_talk.profile_of([message])):
            # '강아지는 처음 키워 봐'처럼 생활만 말한 턴: 기능 밖 안내 대신 기억했다고 답한다(12-09)
            sentences = (Sentence(breed_talk.NOTED.format(items=", ".join(noted)), (), "공고"),)
        if intent == "breed" and aspect == "overview" and ans.sentences and fit is None:
            sentences = (*sentences, Sentence(ASK_MORE, (), "품종 자료"))
        if not ans.sentences and notes and (ans.fallback or "no_evidence") == "no_evidence":
            last = sentences[-1]
            sentences = (*sentences[:-1], replace(last, text=last.text + SEE_AI))
    fallback: Fallback | None = ans.fallback or ("route_error" if route_failed else None)
    picks = () if ans.fallback == "turn_limit" else suggest.pick(
        None if ans.fallback else ans.suggestion_ids, focus=bool(focus), shown=bool(shown or prev_shown),
        empty=intent == "search" and not gathered.fallback and not shown and not kept)
    if gathered.aspect:  # 고양이 품종 대화: 다시 읽은 물은 것으로 카드·마무리 문장을 고른다
        aspect = gathered.aspect
    if fit is not None and ans.fallback != "turn_limit":  # 공고로 확인하기 · 경계심이 적은 친구들 · 같은 품종 친구들
        picks = (*fit_cards, *(suggest.breed_friends(n) for n in gathered.friends))[:suggest.MAX]
    elif intent == "breed" and gathered.breeds and ans.fallback != "turn_limit":  # 품종 답 뒤에는 같은 품종 친구들 먼저
        # 같은 품종 친구들은 지금 보호 중인 아이가 있을 때만. '비슷한 친구들'은 강아지만(고양이는 사진 닮은 품종 태그 없음)
        breed_cards = tuple(c for n in gathered.breeds
                            for c in ((suggest.breed_friends(n),) if n in gathered.friends else ())
                            + ((suggest.breed_like(n, breed_info.with_particle(n)),) if breed_info.resolve(n) == n else ()))
        cited = said | {i for x in ans.sentences for i in x.evidence}
        picks = (*breed_topic_cards(gathered, aspect, history, frozenset(cited)), *breed_cards)
    if intent == "adopt" and ans.fallback != "turn_limit":  # 다음 단계 질문 + 입양 안내 페이지의 그 단계로 가는 카드
        picks = adoption.cards(adoption.step_of(body.message))
    if intent == "stats" and ans.fallback != "turn_limit":  # 많은 품종 친구들·그 지역 아이 만나기
        picks = stats.cards(repo, stats.species_of(body.message, body.tab, rewrite.conditions.species), body.message)
    if intent == "search" and shown and rewrite.conditions.breeds and rewrite.conditions.breed_mode != "similar"             and ans.fallback != "turn_limit":
        # 품종만으로 찾은 턴: '비슷한 아이 더 보기'는 무엇이 비슷한지 알 수 없어 빼고, 닮은 믹스견이 있으면
        # 'OO을 닮은 믹스견도 함께 보기'를 늘 넣는다(모델이 고르지 않아도)
        rest = tuple(p for p in picks if p.id != "search.similar")
        mix = with_mix_card(rewrite.conditions, body.tab, repo)
        picks = (*rest[:suggest.MAX - 1], mix) if mix else rest
    if unconfirmed and ans.fallback != "turn_limit":  # 확인 못 한 특성: 비슷한 조건으로 바꾸기·빼고 찾기를 먼저
        picks = (*trait_cards(unconfirmed, proxies), *picks)[:suggest.MAX]
    if cleared is not None:
        picks = ()
    answer = [{"text": s.text, "evidence": list(s.evidence), "label": s.label} | ({"topic": s.topic} if s.topic else {})
              for s in sentences]
    store.save_turn(TurnRecord(
        session_id=body.session_id, turn_no=turn, user_text=message, suggestion_id=body.suggestion_id,
        focus_desertion_no=focus, tab=body.tab, intent=intent, conditions=asdict(rewrite.conditions),
        rest_text=rewrite.rest_text, shown_desertion_nos=shown, answer=answer, dropped_sentences=ans.dropped,
        raw_answer=ans.raw, suggestions=tuple(p.id for p in picks), fallback_reason=fallback,
        llm=[asdict(c) for c in calls], latency_ms=int((time.perf_counter() - t0) * 1000),
    ))
    return ChatOut(
        turn=turn, intent=intent, sentences=[SentenceOut(**a) for a in answer],
        references=references(sentences, gathered.evidence), animals=list(gathered.animals),
        ai_notes=[AiNoteOut(animal=n.animal, basis=n.basis, items=list(n.items)) for n in notes],
        conditions=RewriteConditions(**asdict(rewrite.conditions)), rest_text=rewrite.rest_text,
        suggestions=[SuggestionOut(id=p.id, label=p.label, message=p.message, href=p.href) for p in picks],
        fallback=fallback,
    )


def build_router() -> APIRouter:
    router = APIRouter(tags=["chat"])
    not_ready = "대화 기록 표가 없습니다. 마이그레이션 012 적용이 필요합니다"

    @router.post("/chat", response_model=ChatOut, response_model_by_alias=True)
    def chat(body: ChatIn, request: Request) -> ChatOut:
        """답은 근거 목록(RDS 공고·태그, 품종 질문이면 품종 자료)에서만.
        문장마다 근거 ID 와 label(공고·AI 판단·품종 자료·검색 유사도)이 붙고, 품종 자료를 쓰면 references 에 출처가 붙는다."""
        state: Any = request.app.state
        embed_text = state.embedder.text if state.settings.data_mode == DataMode.DB else None
        try:
            return run_turn(body, repo=state.repo, store=state.chat_store, router=state.chat_router,
                            answerer=state.chat_answerer, embed_text=embed_text)
        except ChatNotReady:
            raise HTTPException(status_code=503, detail=not_ready) from None

    @router.post("/chat/event", status_code=204)
    def chat_event(body: EventIn, request: Request) -> Response:
        try:
            request.app.state.chat_store.save_event(body.session_id, body.turn, body.event, body.target)
        except SessionNotFound:
            raise HTTPException(status_code=404, detail="세션이 없습니다") from None
        except ChatNotReady:
            raise HTTPException(status_code=503, detail=not_ready) from None
        return Response(status_code=204)

    return router
