"""검색 API 의 LLM 호출(Query Rewrite · 챗봇 의도 분류 · 챗봇 답변)이 함께 쓰는 입출력 규칙 (2026-12-08).

- clean: 밖에서 온 글(사용자 말·공고 칸)을 프롬프트에 넣기 전에 다듬는다. 프롬프트는 그 글을 구획 태그(<user_message> 등)
  안에 넣고, 지시문은 그 안의 지시를 따르지 않는다(멘토 W3 10·13절: 밖에서 온 글은 권한이 없는 데이터).
- LlmCall: 호출마다 남기는 기록 한 줄(멘토 W1 12절). 실패(error)·답을 못 읽음(bad_answer)도 남긴다.
  챗봇은 chat_turn.llm 에, Query Rewrite 는 기록 표가 없어 로그 한 줄(log_call)로 남긴다.
openrouter.py(공용)는 고치지 않는다. 캐시 토큰은 ChatResult.raw 의 usage 에서 읽는다.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import asdict, dataclass
from typing import Literal

from rebom.common.openrouter import ChatResult, OpenRouterError

# 특수 토큰처럼 보이는 꼴([|system|], <|im_start|>). 꺾쇠를 바꾸기 전 원문에서 통째로 지운다
SPECIAL_TOKEN = re.compile(r"\[\|[^|\]]{0,30}\|\]|<\|[^|>]{0,30}\|>")
ANGLE = str.maketrans({"<": "‹", ">": "›"})  # ‹ › : 글이 </evidence> 같은 닫는 태그를 흉내 내지 못하게


def clean(text: str) -> str:
    """밖에서 온 글을 프롬프트에 넣기 전에 다듬는다. 특수 토큰 꼴은 지우고, < > 는 ‹ › 로, 공백은 한 칸으로.
    다른 글자는 그대로 둔다(화면·기록과 프롬프트 값이 같아야 한다)."""
    return " ".join(SPECIAL_TOKEN.sub(" ", text).translate(ANGLE).split())


Status = Literal["ok", "bad_answer", "error"]
# 이 값으로 끝난 답은 JSON 을 읽기 전에 실패로 본다(잘림·거부). 그냥 두면 JSON 오류로 떨어져 원인이 남지 않는다
CUT_FINISH = frozenset({"length"})
CUT_NATIVE = frozenset({"max_tokens", "refusal"})


@dataclass(frozen=True)
class LlmCall:
    step: str  # route / answer / query_rewrite
    prompt_version: str
    model: str
    provider: str | None
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float | None
    latency_ms: int
    # 12-08 추가. 이름은 Gold 요청 기록(gold_model_request_log)과 맞춘다
    request_id: str | None = None  # OpenRouter 응답 ID (gen-…)
    status: Status = "ok"
    error_code: str | None = None  # error: HTTP 상태·오류 코드, bad_answer: 잘린 이유(length 등)·읽기 오류 이름
    finish_reason: str | None = None
    native_finish_reason: str | None = None  # 공급자 원래 값 (end_turn, max_tokens, refusal …)
    reasoning_tokens: int | None = None
    cached_tokens: int | None = None  # 캐시에서 읽은 입력 토큰. 응답에 없으면 null(0 = 캐시 안 됨과 구분)
    cache_write_tokens: int | None = None
    attempts: int | None = None


def _usage_detail(raw: dict, key: str) -> int | None:
    usage = raw.get("usage") if isinstance(raw, dict) else None
    details = usage.get("prompt_tokens_details") if isinstance(usage, dict) else None
    value = details.get(key) if isinstance(details, dict) else None
    return value if isinstance(value, int) else None


def llm_call(step: str, prompt_version: str, result: ChatResult, status: Status = "ok",
             error_code: str | None = None) -> LlmCall:
    """응답 한 건 → 기록 한 줄."""
    return LlmCall(step, prompt_version, result.response_model or result.requested_model, result.provider,
                   result.prompt_tokens, result.completion_tokens, result.cost_usd, result.latency_ms,
                   request_id=result.request_id, status=status, error_code=error_code,
                   finish_reason=result.finish_reason, native_finish_reason=result.native_finish_reason,
                   reasoning_tokens=result.reasoning_tokens, cached_tokens=_usage_detail(result.raw, "cached_tokens"),
                   cache_write_tokens=_usage_detail(result.raw, "cache_write_tokens"), attempts=result.attempts)


def error_call(step: str, prompt_version: str, model: str, exc: OpenRouterError, started: float) -> LlmCall:
    """호출이 실패한 기록. 응답이 없어 토큰은 0, 비용·공급자는 모름(null). 지연은 호출 시작(perf_counter)부터 예외까지."""
    code = str(exc.status) if exc.status is not None else exc.code
    return LlmCall(step, prompt_version, model, None, 0, 0, None, int((time.perf_counter() - started) * 1000),
                   status="error", error_code=code or type(exc).__name__)


def cut_reason(result: ChatResult) -> str | None:
    """잘렸거나 거부된 답이면 그 finish 값, 아니면 None."""
    if result.finish_reason in CUT_FINISH:
        return result.finish_reason
    if result.native_finish_reason in CUT_NATIVE:
        return result.native_finish_reason
    return None


def log_call(logger: logging.Logger, call: LlmCall) -> None:
    """기록 한 줄을 로그로(JSON). ok 는 INFO, 실패는 WARNING."""
    level = logging.INFO if call.status == "ok" else logging.WARNING
    logger.log(level, "llm_call %s", json.dumps(asdict(call), ensure_ascii=False))
