"""LLM 1 — 의도 분류 + 조건 갱신 (chat-route-v1, 지시서 4절).

모델·호출 방식은 Query Rewrite 와 같다(Haiku 5.5, 공급자 anthropic 고정, JSON 스키마 강제, temperature 안 보냄).
출력은 Query Rewrite v5 스키마에 intent·reset 을 더한 것이고, 조건은 직전 조건에 이번 말을 합친 전체 값이다.
조건 값은 query_rewrite.normalize() 로 다시 맞춘다(목록 밖 값 버림). /query/rewrite 와 v5 질문지는 그대로다.
실패(키 없음·호출 실패·답이 깨짐)하면 직전 조건을 그대로 두고 원문을 남은 문장으로 하는 검색(A)으로 처리한다.

OpenRouter 키는 검색 LLM 키를 같이 쓰고(KEY_ENV), 앱 이름·주소는 rebom-chat 으로 따로 둬 비용을 나눠 본다.
"""
from __future__ import annotations

import json
import logging
from collections.abc import Callable, Collection, Sequence
from dataclasses import asdict, dataclass
from typing import Literal

from rebom.common.openrouter import ChatRequest, ChatResult, OpenRouterClient, OpenRouterError
from rebom.serving import query_rewrite as qr
from rebom.serving.query_rewrite import Conditions, Rewrite

log = logging.getLogger(__name__)

PROMPT_VERSION = "chat-route-v2"  # v2: 품종 질문(breed)과 물은 품종 이름(about_breeds)
MODEL, PROVIDER, EFFORT, KEY_ENV, TIMEOUT_SEC = qr.MODEL, qr.PROVIDER, qr.EFFORT, qr.KEY_ENV, qr.TIMEOUT_SEC
APP_NAME = "rebom-chat"
# OpenRouter 는 앱을 HTTP-Referer 로 나누므로 주소도 역할마다 다르게 둔다(common/openrouter.py 머리말)
APP_URL = "https://github.com/lemin37-dev/re-bom/tree/develop/src/rebom/serving/chat"

Intent = Literal["search", "explain", "notice", "breed", "out_of_scope"]
INTENTS: tuple[Intent, ...] = ("search", "explain", "notice", "breed", "out_of_scope")
Chat = Callable[[ChatRequest], ChatResult]


@dataclass(frozen=True)
class LlmCall:
    step: str  # route / answer
    prompt_version: str
    model: str
    provider: str | None
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float | None
    latency_ms: int


def llm_call(step: str, prompt_version: str, result: ChatResult) -> LlmCall:
    return LlmCall(step, prompt_version, result.response_model or result.requested_model, result.provider,
                   result.prompt_tokens, result.completion_tokens, result.cost_usd, result.latency_ms)


class LazyChat:
    """chat 을 주지 않으면 첫 호출 때 키로 클라이언트를 만든다. 키가 없으면 None (부르는 쪽이 고정 흐름으로)."""

    def __init__(self, chat: Chat | None = None):
        self._chat = chat

    def get(self) -> Chat | None:
        if self._chat is None:
            try:
                self._chat = OpenRouterClient(KEY_ENV, app_name=APP_NAME, app_url=APP_URL, timeout=TIMEOUT_SEC,
                                              max_retries=0).chat
            except RuntimeError:
                return None
        return self._chat


@dataclass(frozen=True)
class Route:
    intent: Intent
    reset: bool
    rewrite: Rewrite
    source: str  # model / fallback
    reason: str | None  # fallback 이유: empty / no_key / model_error / bad_answer
    llm: LlmCall | None
    about_breeds: tuple[str, ...] = ()  # breed 의도에서 사용자가 이름을 말한 품종 (모델이 적은 그대로, 코드가 자료와 맞춤)


SCHEMA = {
    **qr.SCHEMA,
    "required": ["intent", "reset", "about_breeds", *qr.SCHEMA["required"]],
    "properties": {
        "intent": {"type": "string", "enum": list(INTENTS)},
        "reset": {"type": "boolean"},
        "about_breeds": {"type": "array", "items": {"type": "string"}},
        **qr.SCHEMA["properties"],
    },
}

SYSTEM = f"""유기동물 입양 상담 챗봇에서 사용자 말의 의도를 고르고, 검색 조건을 갱신한다.

intent (하나만):
- search: 조건을 말하거나 바꿈 (예: '서울에 있는 중형견', '털 짧은 애로', '아까 조건에서 수컷만', '다른 아이 보여줘')
- explain: 보여 준 결과가 왜 나왔는지 (예: '왜 이 아이가 나왔어?', '1번이랑 2번 차이가 뭐야?')
- notice: 특정 아이의 공고 내용에 대한 질문 (예: '이 아이 산책 잘해?', '접종했어?', '보호소 연락처 알려줘')
- breed: 강아지 품종의 일반 정보 질문 (예: '말티즈는 어떤 성격이야?', '진도견 수명은?', '이 아이 품종 특징 알려줘',
  '닮은 품종은 어떤 개야?', '푸들은 얼마나 커?'). 품종의 원산지·크기·몸무게·키·수명·기질·원래 용도를 물으면 breed.
  '이 아이 성격은?'처럼 품종 없이 아이 자체를 물으면 notice.
- out_of_scope: 입양 절차, 품종이 아닌 일반 상식, 다른 동물 정보, 잡담

about_breeds: intent 가 breed 이고 사용자가 품종 이름을 말했으면 그 이름들(한국어, 최대 2개). '이 아이 품종'처럼
이름을 말하지 않았거나 intent 가 breed 가 아니면 빈 목록.

reset: 조건을 처음부터 다시 잡는 말('다른 아이 보여줘', '처음부터 다시', '조건 다 지우고')이면 true, 아니면 false.

조건과 rest_text 는 '직전 조건'에 이번 말을 합친 전체 값으로 낸다(바뀐 칸만 내지 않는다).
- 이번 말이 조건을 바꾸면 그 칸만 바꾸고 나머지 직전 값은 그대로 둔다 (예: 직전 서울·중형 + '수컷만' → 서울·중형·수컷).
- reset 이 true 면 직전 조건과 직전 rest_text 를 버리고 이번 말만으로 채운다.
- intent 가 search 가 아니면 직전 조건과 직전 rest_text 를 그대로 낸다.
- changes 는 이번 말에서 바꾼 것만.
아래 규칙은 검색창 규칙과 같다. 규칙의 '문장'은 이번 사용자 말이다.

""" + qr.CONDITION_RULES

# 직전 조건 줄에 넣는 칸 (스키마 출력과 같은 이름. breed 는 breeds 의 첫 값이라 뺀다)
_PREV_KEYS = ("species", "regions", "sex", "neuter", "size", "breeds", "breed_mode", "colors", "tags", "exclude")


def prompt_of(text: str, tab: str | None, previous: Rewrite, shown: int, focus: str | None,
              recent: Sequence[str]) -> str:
    cond = asdict(previous.conditions)
    prev = {k: list(cond[k]) if isinstance(cond[k], tuple) else cond[k] for k in _PREV_KEYS}
    prev["rest_text"] = previous.rest_text
    out = [f"[검색 탭: {qr.TAB_WORD[tab]}]"] if tab in qr.TAB_WORD else []
    out += [
        f"직전 조건: {json.dumps(prev, ensure_ascii=False)}",
        f"직전에 보여 준 아이: {shown}마리",
        f"지금 보고 있는 공고: {'있음 (' + focus + ')' if focus else '없음'}",
        "최근 사용자 말:" + "".join(f"\n- {t}" for t in recent[-3:]) if recent else "최근 사용자 말: 없음",
        f"이번 말: {text.strip()}",
    ]
    return "\n".join(out)


def fallback(text: str, previous: Rewrite, reason: str, llm: LlmCall | None = None) -> Route:
    """직전 조건은 두고 원문을 남은 문장으로 검색한다(query_rewrite.fallback 과 같은 방식)."""
    rw = Rewrite(previous.conditions, " ".join(text.split()), "fallback", reason)
    return Route("search", False, rw, "fallback", reason, llm)


def about_breeds(answer: dict) -> tuple[str, ...]:
    names = answer.get("about_breeds") if isinstance(answer, dict) else None
    return tuple(str(n).strip() for n in names if str(n).strip())[:5] if isinstance(names, list) else ()


def read(answer: dict, previous: Rewrite, cat_breeds: Collection[str], tab: str | None) -> tuple[Intent, bool, Rewrite]:
    """모델 답 → (의도, reset, 조건). 모양이 틀리면 ValueError.
    search 가 아닌 의도에서는 모델이 조건을 바꿔 내도 직전 조건을 그대로 쓴다(설명·공고 질문이 검색 목록을 바꾸지 않게)."""
    if not isinstance(answer, dict):
        raise ValueError("답이 객체가 아님")
    intent = answer.get("intent")
    if intent not in INTENTS:
        raise ValueError("intent 없음")
    rewrite = qr.normalize(answer, cat_breeds, tab)
    if intent != "search":
        rewrite = Rewrite(previous.conditions, previous.rest_text, "model")
    return intent, answer.get("reset") is True, rewrite


class ChatRouter:
    def __init__(self, chat: Chat | None = None):
        self._chat = LazyChat(chat)

    def route(self, text: str, *, tab: str | None, previous: Rewrite, shown: int = 0, focus: str | None = None,
              recent: Sequence[str] = (), cat_breeds: Collection[str] = ()) -> Route:
        if not text.strip():
            return fallback(text, previous, "empty")
        chat = self._chat.get()
        if chat is None:
            return fallback(text, previous, "no_key")
        req = ChatRequest(model=MODEL, provider=PROVIDER, system=SYSTEM,
                          prompt=prompt_of(text, tab, previous, shown, focus, recent), schema=SCHEMA,
                          schema_name="chat_route", reasoning_effort=EFFORT)
        try:
            result = chat(req)
        except OpenRouterError as exc:
            log.warning("챗봇 의도 분류 호출 실패(%s): %s", type(exc).__name__, exc)
            return fallback(text, previous, "model_error")
        call = llm_call("route", PROMPT_VERSION, result)
        try:
            intent, reset, rewrite = read(result.json(), previous, cat_breeds, tab)
        except (ValueError, TypeError) as exc:
            log.warning("챗봇 의도 분류 답을 읽지 못함: %s", type(exc).__name__)
            return fallback(text, previous, "bad_answer", call)
        return Route(intent, reset, rewrite, "model", None, call,
                     about_breeds(result.json()) if intent == "breed" else ())


def conditions_from(d: dict | None) -> Conditions:
    """chat_turn.conditions(asdict 결과 JSON) → Conditions. 모르는 칸은 버린다."""
    names = Conditions.__dataclass_fields__
    return Conditions(**{k: tuple(v) if isinstance(v, list) else v for k, v in (d or {}).items() if k in names})
