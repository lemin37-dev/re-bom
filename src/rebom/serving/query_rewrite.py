"""사용자 입력 Query Rewrite v2 (2026-12-01): 문장 → 필터 조건 + 제외할 것 + 남은 문장.

뽑는 조건은 필터 결정표에 있는 항목뿐이다(12/1 결정): 축종 · 지역(시·도) · 성별 · 중성화 · 크기(개) · 품종 · 털색 ·
털·귀·눈매(사진 태그). 나이·성격·건강·'귀염' 같은 표현은 조건으로 뽑지 않고 남은 문장에 둔다. 남은 문장은 글 벡터
검색에 쓰고, 비면 필터 결과만 본다.

v1(query-rewrite-v1) 에서 바꾼 것 (12-01 실측, docs/search_threshold_v0.2_20261201.md):
- 구체 색(크림·베이지·초코·치즈 …)은 계열 필터와 함께 남은 문장에도 둔다. v1 은 '크림색'을 '기타' 계열로 뽑고 글에서 지워
  흰색 크림 아이가 필터에서 빠졌다(후보 9,617 → 721).
- 품종: 여러 개(breeds), breed_mode = exact(그 품종만) / similar('같은·처럼·닮은'·믹스견이 붙으면 닮은 믹스견까지).
  v1 은 품종 하나, 늘 닮은 믹스견까지였고 '허스키 같은 아이' → 남은 문장 '같은 아이' 가 됐다. breed 는 첫 품종(화면 호환).
- 부정: '~없이·~없는·~하지 않는' 대상은 exclude 로 뽑고 남은 문장에서 뺀다. 검색 API 가 exclude 말의 유사도로 순위를 내린다
  (serving/ranking.py NEG_ALPHA). 임베딩 유사도는 '없이'를 읽지 못해 '피부병 없이' 에 피부병 공고를 올렸다.
- 뽑은 조건의 말은 남은 문장에서 반드시 지운다.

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

PROMPT_VERSION = "query-rewrite-v2"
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
# 구체 색: 계열 필터로 옮기고 남은 문장에도 둔다(공고 털색 원문과 글로 맞춤)
COLOR_SHADES = {
    "흰색계열": ("크림", "아이보리", "미색"),
    "갈색계열": ("베이지", "초코", "쵸코", "초콜릿", "고동"),
    "노랑계열": ("살구", "치즈", "골드", "금색", "인절미", "호피", "브린들", "겨자", "레몬"),
    "회색계열": ("실버",),
}
SHADE_FAMILY = {w: fam for fam, words in COLOR_SHADES.items() for w in words}


@dataclass(frozen=True)
class Conditions:
    species: str | None = None  # dog / cat
    regions: tuple[str, ...] = ()  # 시·도
    sex: str | None = None  # M / F
    neuter: str | None = None  # Y / N
    size: str | None = None  # small / medium / large (개만)
    breed: str | None = None  # 첫 품종 (화면 호환: 조건 창은 품종 하나)
    colors: tuple[str, ...] = ()  # 털색 계열
    tags: tuple[str, ...] = ()  # 사진 태그 코드 (털·귀·눈매, 개만)
    breeds: tuple[str, ...] = ()  # 강아지 62종 이름 또는 고양이 공고 품종
    breed_mode: str | None = None  # exact(그 품종만) / similar(닮은 믹스견까지). 품종이 없으면 None
    exclude: tuple[str, ...] = ()  # 원하지 않는 것 (부정: '피부병 없이' → 피부병). 검색이 순위를 내린다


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
    "required": ["species", "regions", "sex", "neuter", "size", "breeds", "breed_mode", "colors", "tags", "exclude",
                 "rest_text"],
    "properties": {
        "species": _nullable_enum(("dog", "cat")),
        "regions": {"type": "array", "items": {"type": "string", "enum": list(SIDO)}},
        "sex": _nullable_enum(("M", "F")),
        "neuter": _nullable_enum(("Y", "N")),
        "size": _nullable_enum(SIZES),
        "breeds": {"type": "array", "items": {"type": "string"}},
        "breed_mode": _nullable_enum(("exact", "similar")),
        "colors": {"type": "array", "items": {"type": "string", "enum": list(COLOR_GROUPS)}},
        "tags": {"type": "array", "items": {"type": "string", "enum": list(DOG_TAGS)}},
        "exclude": {"type": "array", "items": {"type": "string"}},
        "rest_text": {"type": "string"},
    },
}

SYSTEM = f"""유기동물 입양 검색창에 사용자가 쓴 문장을 검색 조건, 제외할 것, 남은 문장으로 나눈다.
문장에 분명히 적힌 것만 뽑고, 짐작하지 않는다. 해당하는 말이 없으면 null 이나 빈 목록으로 둔다.

조건 (이 목록 밖은 뽑지 않는다):
- species: 강아지·개·견·멍멍이 → dog, 고양이·냥이·묘 → cat
- regions: 시·도 이름. 시·군·구가 나오면 그 시·도로 (예: 수원 → 경기, 해운대 → 부산)
- sex: 수컷·남자아이 → M, 암컷·여자아이 → F
- neuter: 중성화된·중성화 완료 → Y, 중성화 안 된 → N
- size: 강아지 크기. 소형·작은 → small, 중형 → medium, 대형·큰 → large. 고양이면 null
- breeds: 품종 이름 목록 (예: 푸들, 진도견, 시베리안 허스키, 코리안숏헤어). 믹스·잡종·아무 품종이면 빈 목록
- breed_mode: 품종이 있을 때만. 품종 이름만 쓰면 exact(그 품종만). '같은·처럼·닮은·비슷한·~처럼 생긴'이나 믹스견이 함께 있으면
  similar(그 품종을 닮은 아이까지). 품종이 없으면 null
- colors: 털색 계열. {", ".join(COLOR_GROUPS)} 중에서 (예: 하얀 → 흰색계열, 까만 → 검정계열, 누런·황구 → 노랑계열, 갈색 → 갈색계열)
  구체 색은 아래 계열로 넣는다(기타로 넣지 않는다):
  - 흰색계열: 크림, 아이보리, 미색
  - 갈색계열: 베이지, 초코, 쵸코, 초콜릿, 고동
  - 노랑계열: 살구, 치즈, 골드, 금색, 인절미, 호피, 브린들, 겨자, 레몬
  - 회색계열: 실버
- tags: 강아지 생김새. fur.fluffy 복슬복슬·장모, fur.short 짧은 털, ear.drop 늘어진 귀, ear.semi 반쯤 선 귀, ear.prick 선 귀·쫑긋,
  eye.round 둥근 눈, eye.sharp 날카로운 눈매
- exclude: 사용자가 원하지 않는다고 한 것(부정). '~없이·~없는·~안 아픈·~하지 않는' 앞의 대상을 짧은 명사로.
  (예: '피부병 없이' → 피부병, '아프지 않은·질병이 없는' → 질병, '짖지 않는' → 짖음). 없으면 빈 목록

조건으로 뽑지 않는 것: 나이(어린·성견·노견 등), 성격(순한·활발한), 생활환경(아파트·마당), '귀엽다' 같은 느낌.

rest_text: 원문에서 조건으로 뽑은 말과 exclude 로 뽑은 부정 표현(대상 + '없이·없는' 등)을 모두 지우고 남은 말.
- 단, 구체 색 말(위 목록의 크림·베이지·초코 등)은 계열로 뽑았더라도 rest_text 에 그대로 남긴다 (예: '크림색').
- '같은·처럼·닮은'처럼 품종에 붙은 말도 함께 지운다.
- 지역은 시·군·구 이름과 '~에 사는·~에 있는·~ 근처' 같은 말까지 함께 지운다 (예: '경기도 수원에 사는' → 지움).
- 원래 어순과 표현을 그대로 두고 쉼표·조사만 자연스럽게 다듬는다. 남는 말이 없으면 빈 문자열.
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
    names = answer.get("breeds") or ()
    breeds = tuple(dict.fromkeys(b for b in (_norm_breed(n, species, cat_breeds) for n in names if isinstance(n, str)) if b))
    rest = " ".join(answer["rest_text"].split())
    colors = list(many(answer.get("colors"), COLOR_GROUPS))
    for word, family in SHADE_FAMILY.items():  # 남은 문장의 구체 색: 계열이 빠졌거나 '기타'로 잡혔으면 표대로 고친다
        if word in rest and family not in colors:
            colors = [c for c in colors if c != "기타"] + [family]
    cond = Conditions(
        species=species,
        regions=many(answer.get("regions"), SIDO),
        sex=pick(answer.get("sex"), ("M", "F")),
        neuter=pick(answer.get("neuter"), ("Y", "N")),
        size=pick(answer.get("size"), SIZES) if species != "cat" else None,
        breed=breeds[0] if breeds else None,
        colors=tuple(colors),
        tags=many(answer.get("tags"), DOG_TAGS) if species != "cat" else (),
        breeds=breeds,
        breed_mode=(pick(answer.get("breed_mode"), ("exact", "similar")) or "similar") if breeds else None,
        exclude=tuple(dict.fromkeys(str(x).strip() for x in (answer.get("exclude") or ()) if str(x).strip()))[:5],
    )
    return Rewrite(cond, rest, "model")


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
