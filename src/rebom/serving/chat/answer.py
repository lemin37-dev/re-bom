"""LLM 2 — 답변 생성 (chat-answer-v5) 과 근거 검증 (지시서 6절).

모델 지식은 어떤 경우에도 쓰지 않는다. 그래서 모델 답을 그대로 내보내지 않고 코드가 다시 거른다(verify):
- 근거 ID 가 비었거나, 하나라도 이번 근거 목록에 없으면 그 문장을 버린다.
- label 은 모델이 아니라 근거 ID 로 코드가 정한다(AI 판단 > 검색 유사도 > 공고). 모델이 고지를 빠뜨려도 배지는 남는다.
- 선택 카드는 표(suggest.REGISTRY) 안의 ID 만 남긴다.
- AI 판단 근거(사진·공고 글 태그, 닮은 품종)는 모델에 주지 않는다. 화면이 챗봇 답과 떼어 'AI 판단' 칸에 값 그대로
  보인다(12-04 결정: 챗봇의 말과 태깅 AI 의 판단을 섞으면 헷갈린다). 그래서 답 문장은 공고·검색 근거만 단다.
- 출처(AI·사진)는 배지로만 알린다. 문장이 배지와 다른 출처를 말하면('사진'인데 배지에 사진이 없음, 'AI'인데 공고 배지)
  그 문장을 버린다. 질문지로 막아도 모델이 출처를 바꿔 말한 적이 있어 코드가 막는다.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Literal

from rebom.common.openrouter import OpenRouterError
from rebom.serving.chat import suggest
from rebom.serving.chat.evidence import EvidenceSet, Label, is_ai, label_of, lines
from rebom.serving.chat.router import (
    EFFORT, MODEL, PROVIDER, CachedRequest, Chat, Intent, LazyChat, LlmCall, llm_call,
)

log = logging.getLogger(__name__)

PROMPT_VERSION = "chat-answer-v5"  # v4: 출처는 배지로만. v5: AI 판단은 빼고, 적용 조건·뺀 말을 주고, 사용자 말을 끝에(입력 캐시)
Fallback = Literal["route_error", "answer_error", "no_evidence", "out_of_scope", "no_focus", "turn_limit"]


@dataclass(frozen=True)
class Sentence:
    text: str
    evidence: tuple[str, ...]
    label: Label


@dataclass(frozen=True)
class Answer:
    sentences: tuple[Sentence, ...]
    suggestion_ids: tuple[str, ...]
    dropped: int
    raw: dict | None
    fallback: Fallback | None
    llm: LlmCall | None


SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sentences", "suggestion_ids"],
    "properties": {
        "sentences": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["text", "evidence"],
            "properties": {"text": {"type": "string"}, "evidence": {"type": "array", "items": {"type": "string"}}}}},
        "suggestion_ids": {"type": "array", "items": {"type": "string", "enum": list(suggest.REGISTRY)}},
    },
}

INTENT_WORD = {"search": "조건으로 찾기", "explain": "추천 이유 묻기", "notice": "보고 있는 공고에 대한 질문"}

SYSTEM = """유기동물 입양 상담 챗봇의 답을 쓴다. 아래 '근거 목록'에 있는 사실만 쓴다.
- 근거 목록에 없는 내용은 말하지 않는다. 일반 상식, 품종 특성, 추측, 알고 있는 지식을 쓰지 않는다.
  근거가 없는 질문이면 sentences 를 빈 목록으로 낸다.
- 사진이나 AI 가 판단한 내용(털·귀·눈매·닮은 품종·성격 태그)은 화면이 답 아래에 따로 보인다. 문장에 그 내용을
  짐작해 쓰지 않고, 'AI', '사진' 이라는 말도 쓰지 않는다. 공고 원문은 '공고에 적혀 있다'고 말해도 된다.
- '적용한 검색 조건'은 실제로 찾은 조건이다. 사용자 말을 조건처럼 말하지 않는다(예: 조건에 없는 말을 넣어
  '털이 안 날리는 조건에 맞는 아이'라고 하지 않는다).
- '검색에서 뺀 말'은 공고에 없는 특성이다. 화면이 따로 알리므로 그 말에 대한 문장은 쓰지 않는다.
- 물은 특성과 같은 근거만 쓴다. 다른 특성으로 대신하지 않는다(예: 털 빠짐을 물었는데 털 길이·털 모양으로 답하지 않는다).
- 문장마다 evidence 에 근거 ID 를 1개 이상 단다. ID 는 근거 목록에 적힌 그대로 쓴다.
- 닮은 품종(breed_like)은 'OO 를 닮았다'까지만 말한다. 그 품종의 성격·특성은 말하지 않는다.
- 건강은 공고 문구 그대로 전한다. 진단하거나 권고하지 않는다.
- [검색 유사도] 근거는 검색 결과에서 가까운 순서라는 뜻으로만 말한다.
- a1, a2 … 로 시작하는 ID 는 카드 번호다. 그 아이를 '1번 아이', '2번 아이'로 부른다.
- 3~5문장, 존댓말. 근거가 적으면 더 짧아도 된다.
- suggestion_ids: 다음에 누를 만한 선택 카드를 아래 목록에서 0~3개 고른다.
""" + "\n".join(f"  - {s.id}: {s.label}" for s in suggest.REGISTRY.values())


def prompt_of(intent: Intent, message: str, evidence: EvidenceSet, applied: str = "",
              dropped: tuple[str, ...] = ()) -> str:
    """잘 안 바뀌는 것부터 쓰고 사용자 말을 끝에 둔다(입력 캐시가 앞부분에서 맞도록)."""
    out = ["근거 목록:", lines(evidence), ""]
    if applied:
        out.append(f"적용한 검색 조건: {applied}")
    if dropped:
        out.append("검색에서 뺀 말: " + ", ".join(dropped))
    out += [f"의도: {INTENT_WORD.get(intent, intent)}", f"사용자 말: {message.strip()}"]
    return "\n".join(out)


def contradicts(text: str, label: Label) -> bool:
    """문장이 배지와 다른 출처를 말하는지."""
    return ("사진" in text and "사진" not in label) or ("AI" in text and not label.startswith("AI"))


def verify(raw: dict, evidence: EvidenceSet) -> tuple[tuple[Sentence, ...], int]:
    """모델 답 → (남은 문장, 버린 문장 수). 모양이 틀리면 ValueError."""
    items = raw.get("sentences") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        raise ValueError("sentences 없음")
    kept = []
    for s in items:
        text = " ".join(str(s.get("text") or "").split()) if isinstance(s, dict) else ""
        ids = tuple(dict.fromkeys(i for i in (s.get("evidence") or ()) if isinstance(i, str))) if text else ()
        if ids and all(i in evidence for i in ids):
            label = label_of(ids, evidence)
            if not contradicts(text, label):
                kept.append(Sentence(text, ids, label))
    return tuple(kept), len(items) - len(kept)


def failed(reason: Fallback, llm: LlmCall | None = None, raw: dict | None = None) -> Answer:
    return Answer((), (), 0, raw, reason, llm)


class Answerer:
    def __init__(self, chat: Chat | None = None):
        self._chat = LazyChat(chat)

    def answer(self, intent: Intent, message: str, evidence: EvidenceSet, applied: str = "",
               dropped: tuple[str, ...] = ()) -> Answer:
        """AI 판단 근거는 빼고 묻는다. 근거가 없으면 모델을 부르지 않는다(no_evidence). 남은 문장이 없어도 no_evidence."""
        evidence = {k: e for k, e in evidence.items() if not is_ai(e)}
        if not evidence:
            return failed("no_evidence")
        chat = self._chat.get()
        if chat is None:
            return failed("answer_error")
        prompt = prompt_of(intent, message, evidence, applied, dropped)
        # 같은 공고에 이어 묻는 턴은 근거 목록이 같다. 검색 턴은 매번 근거가 달라 캐시를 쓰면 쓰기 값만 더 낸다
        prefix = prompt.index("\n\n") + 2 if intent == "notice" else 0
        req = CachedRequest(model=MODEL, provider=PROVIDER, system=SYSTEM, prompt=prompt, schema=SCHEMA,
                            schema_name="chat_answer", reasoning_effort=EFFORT, cache_prefix=prefix)
        try:
            result = chat(req)
        except OpenRouterError as exc:
            log.warning("챗봇 답변 호출 실패(%s): %s", type(exc).__name__, exc)
            return failed("answer_error")
        call = llm_call("answer", PROMPT_VERSION, result)
        try:
            raw = result.json()
            sentences, dropped = verify(raw, evidence)
        except (ValueError, TypeError) as exc:
            log.warning("챗봇 답을 읽지 못함: %s", type(exc).__name__)
            return failed("answer_error", call)
        ids = tuple(i for i in (raw.get("suggestion_ids") or ()) if isinstance(i, str))
        return Answer(sentences, ids, dropped, raw, None if sentences else "no_evidence", call)
