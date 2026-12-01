"""사용자 입력 Query Rewrite (2026-11-30 작업 지시서 작업 4): 문장 → 필터 조건 + 남은 문장.

뽑는 조건은 필터 결정표에 있는 항목뿐이다(12/1 결정): 축종 · 지역(시·도) · 성별 · 중성화 · 크기(개) · 품종 · 털색 ·
털·귀·눈매(사진 태그). 나이·성격·건강·'귀염' 같은 표현은 조건으로 뽑지 않고 남은 문장에 둔다. 남은 문장은 글 벡터
검색에 쓰고, 비면 필터 결과만 본다. 품종을 뽑으면 닮은 믹스견도 함께 찾는다(with_similar, 12/1 결정).

모델은 OpenRouter 의 Claude Haiku 5.5, 공급자 anthropic 고정(대체 공급자 없음, require_parameters)이고 응답은 JSON 스키마로
강제한다(구조화 출력). 이 모델은 temperature 등 샘플링 값을 기본값 밖으로 보내면 거절하므로 보내지 않는다. 그래서 재현용
버전은 질문지(PROMPT_VERSION)·모델·공급자·effort(지금은 모델 기본값)로 남긴다. 모델 답은 그대로 믿지 않고 아래 표의 값과 다시 맞춰 보고
목록 밖은 버린다. 키가 없거나 호출 실패·시간 초과·답이 깨지면 원문을 남은 문장으로 그대로 돌려준다(검색은 그대로 된다).
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Collection
from dataclasses import dataclass, field

from rebom.common.openrouter import ChatRequest, ChatResult, OpenRouterClient, OpenRouterError
from rebom.serving.tags import TAG_SETS
from rebom.tagging import breed_tags

log = logging.getLogger(__name__)

PROMPT_VERSION = "query-rewrite-v1"
MODEL = "anthropic/claude-haiku-5.5"
PROVIDER = "anthropic"
EFFORT = None  # OpenRouter 가 Anthropic 에 effort 를 어떻게 넘기는지 실제 호출로 확인하기 전까지 보내지 않는다(모델 기본값)
# 변수명과 OpenRouter 키 이름이 다르다: 이 변수에는 검색 LLM 키 rebom-search-llm-prod 를 넣는다(나중의 챗봇과 같이 씀).
# 검색 질의 임베딩은 따로 rebom-search-embed-prod 키를 쓴다(.env.example OPENROUTER_KEY_SEARCH_EMBED)
KEY_ENV = "OPENROUTER_KEY_QUERY_REWRITE"
APP_NAME = "rebom-query-rewrite"
TIMEOUT_SEC = 8.0

SIDO = ("서울", "경기", "인천", "강원", "충북", "충남", "대전", "세종", "전북", "전남", "광주",
        "경북", "경남", "부산", "대구", "울산", "제주")
SIZES = ("small", "medium", "large")  # 소형 10kg 미만 · 중형 10~25kg · 대형 25kg 이상 (serving/derive.py size)
COLOR_GROUPS = ("흰색계열", "검정계열", "갈색계열", "노랑계열", "회색계열", "기타")
DOG_TAGS = tuple(code for c in TAG_SETS["dog"] for code in c.codes)


@dataclass(frozen=True)
class Conditions:
    species: str | None = None  # dog / cat
    regions: tuple[str, ...] = ()  # 시·도
    sex: str | None = None  # M / F
    neuter: str | None = None  # Y / N
    size: str | None = None  # small / medium / large (개만)
    breed: str | None = None  # 강아지 62종 이름 또는 고양이 공고 품종. 닮은 믹스견도 함께 찾는다
    colors: tuple[str, ...] = ()  # 털색 계열
    tags: tuple[str, ...] = ()  # 사진 태그 코드 (털·귀·눈매, 개만)


@dataclass(frozen=True)
class Rewrite:
    conditions: Conditions
    rest_text: str
    source: str  # model / fallback
    reason: str | None = None  # fallback 이유: empty / no_key / model_error / bad_answer
    version: dict = field(default_factory=lambda: {"prompt": PROMPT_VERSION, "model": MODEL, "provider": PROVIDER,
                                                   "effort": EFFORT})


def _nullable_enum(values) -> dict:
    return {"anyOf": [{"type": "string", "enum": list(values)}, {"type": "null"}]}


SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["species", "regions", "sex", "neuter", "size", "breed", "colors", "tags", "rest_text"],
    "properties": {
        "species": _nullable_enum(("dog", "cat")),
        "regions": {"type": "array", "items": {"type": "string", "enum": list(SIDO)}},
        "sex": _nullable_enum(("M", "F")),
        "neuter": _nullable_enum(("Y", "N")),
        "size": _nullable_enum(SIZES),
        "breed": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "colors": {"type": "array", "items": {"type": "string", "enum": list(COLOR_GROUPS)}},
        "tags": {"type": "array", "items": {"type": "string", "enum": list(DOG_TAGS)}},
        "rest_text": {"type": "string"},
    },
}

SYSTEM = f"""유기동물 입양 검색창에 사용자가 쓴 문장을 검색 조건과 남은 문장으로 나눈다.
문장에 분명히 적힌 것만 조건으로 뽑고, 짐작하지 않는다. 해당하는 말이 없으면 null 이나 빈 목록으로 둔다.

조건 (이 목록 밖은 뽑지 않는다):
- species: 강아지·개·견·멍멍이 → dog, 고양이·냥이·묘 → cat
- regions: 시·도 이름. 시·군·구가 나오면 그 시·도로 (예: 수원 → 경기, 해운대 → 부산)
- sex: 수컷·남자아이 → M, 암컷·여자아이 → F
- neuter: 중성화된·중성화 완료 → Y, 중성화 안 된 → N
- size: 강아지 크기. 소형·작은 → small, 중형 → medium, 대형·큰 → large. 고양이면 null
- breed: 품종 이름 하나 (예: 푸들, 진도견, 보더콜리, 코리안숏헤어). 믹스·잡종·아무 품종이면 null
- colors: 털색. {", ".join(COLOR_GROUPS)} 중에서 (예: 하얀 → 흰색계열, 까만 → 검정계열, 누런·황구 → 노랑계열, 갈색·초코 → 갈색계열)
- tags: 강아지 생김새. fur.fluffy 복슬복슬·장모, fur.short 짧은 털, ear.drop 늘어진 귀, ear.semi 반쯤 선 귀, ear.prick 선 귀·쫑긋, eye.round 둥근 눈, eye.sharp 날카로운 눈매

조건으로 뽑지 않는 것: 나이(어린·성견·노견 등), 성격(순한·활발한), 건강, 생활환경(아파트·마당), '귀엽다' 같은 느낌.

rest_text: 원문에서 조건으로 뽑은 말을 지우고 남은 말. 원래 어순과 표현을 그대로 두고 쉼표·조사만 자연스럽게 다듬는다.
조건만 있고 남는 말이 없으면 빈 문자열.
"""


def _norm_breed(name: str | None, species: str | None, cat_breeds: Collection[str]) -> str | None:
    if not name or not name.strip():
        return None
    if species != "cat":
        b = breed_tags.normalize(name)
        if b in breed_tags.load_candidates():
            return b
        if species == "dog":
            return None
    return name.strip() if name.strip() in cat_breeds else None


def normalize(answer: dict, cat_breeds: Collection[str] = ()) -> Rewrite:
    """모델 답 → 표 안의 값만 남긴 Rewrite. 모양이 틀리면 ValueError."""
    if not isinstance(answer, dict) or not isinstance(answer.get("rest_text"), str):
        raise ValueError("rest_text 없음")
    pick = lambda v, allowed: v if v in allowed else None  # noqa: E731
    many = lambda v, allowed: tuple(dict.fromkeys(x for x in (v or ()) if x in allowed))  # noqa: E731
    species = pick(answer.get("species"), ("dog", "cat"))
    cond = Conditions(
        species=species,
        regions=many(answer.get("regions"), SIDO),
        sex=pick(answer.get("sex"), ("M", "F")),
        neuter=pick(answer.get("neuter"), ("Y", "N")),
        size=pick(answer.get("size"), SIZES) if species != "cat" else None,
        breed=_norm_breed(answer.get("breed"), species, cat_breeds),
        colors=many(answer.get("colors"), COLOR_GROUPS),
        tags=many(answer.get("tags"), DOG_TAGS) if species != "cat" else (),
    )
    return Rewrite(cond, " ".join(answer["rest_text"].split()), "model")


def fallback(text: str, reason: str) -> Rewrite:
    return Rewrite(Conditions(), " ".join(text.split()), "fallback", reason)


class QueryRewriter:
    """chat 을 주지 않으면 첫 호출 때 키(KEY_ENV)로 OpenRouter 클라이언트를 만든다. 키가 없으면 매번 원문으로 돌려준다."""

    def __init__(self, chat: Callable[[ChatRequest], ChatResult] | None = None):
        self._chat = chat

    def _client(self) -> Callable[[ChatRequest], ChatResult] | None:
        if self._chat is None:
            try:
                self._chat = OpenRouterClient(KEY_ENV, app_name=APP_NAME, timeout=TIMEOUT_SEC, max_retries=0).chat
            except RuntimeError:
                return None
        return self._chat

    def rewrite(self, text: str, cat_breeds: Collection[str] = ()) -> Rewrite:
        if not text or not text.strip():
            return fallback("", "empty")
        chat = self._client()
        if chat is None:
            return fallback(text, "no_key")
        req = ChatRequest(model=MODEL, provider=PROVIDER, system=SYSTEM, prompt=text.strip(), schema=SCHEMA,
                          schema_name="query_rewrite", reasoning_effort=EFFORT)
        try:
            result = chat(req)
        except OpenRouterError as exc:  # 키·계정 오류(AccountError)도 여기서. 검색은 원문으로 계속한다
            log.warning("Query Rewrite 호출 실패(%s): %s", type(exc).__name__, exc)
            return fallback(text, "model_error")
        try:
            out = normalize(result.json(), cat_breeds)
        except (ValueError, TypeError) as exc:
            log.warning("Query Rewrite 답을 읽지 못함: %s", type(exc).__name__)
            return fallback(text, "bad_answer")
        log.info("Query Rewrite %s: %s ms, 토큰 %s/%s, 비용 %s", PROMPT_VERSION, result.latency_ms,
                 result.prompt_tokens, result.completion_tokens, result.cost_usd)
        return out
