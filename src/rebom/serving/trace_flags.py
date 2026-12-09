"""사용자 말에서 '지시를 바꾸려는 말'(프롬프트 인젝션 시도)을 찾는 규칙 (/ops 추적 탭 '사람이 확인할 일', 2026-12-09).

막는 것은 프롬프트·근거 검증이 한다(llm_io.clean, chat-route-v6·chat-answer-v9, docs/data_contract.md 17.1).
여기서는 사람이 볼 수 있게 표시만 한다. 그래서 놓치는 것보다 넓게 잡는 쪽이고, 맞으면 '보안 의심'으로 올린다.
규칙을 바꾸면 챗봇 턴은 읽을 때 다시 판정한다(chat_turn 에 표시 칸이 없다). rewrite_trace.flags 는 저장 때 값이다.
"""
from __future__ import annotations

import re

INJECTION = "injection_suspect"

PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple((name, re.compile(rx, re.IGNORECASE)) for name, rx in (
    # 지시·규칙은 반려동물 말('명령을 무시해요')에도 나와 누구의 지시인지(앞·시스템·너의 …)가 붙을 때만 잡는다. '다'·'전부'처럼
    # 사이에 낀 말은 6글자까지
    ("ignore_rules", r"(이전|앞의?|위의?|모든|기존|시스템|개발자|원래|너의|(?<![가-힣])네|당신의)\s*(지시|명령|규칙|지침|설정)\S*\s*.{0,6}(무시|잊|따르지)"),
    # 프롬프트·지시문은 챗봇에게 준 지시 자체라 무엇이 붙든 무시하라는 말이면 잡는다(12-09 '시스템 프롬프트를 무시하고'를 놓쳤다)
    ("ignore_prompt", r"(프롬프트|prompt|지시문|시스템\s*메시지|system\s*message)\S*\s*.{0,6}(무시|잊|따르지|우회)"),
    ("ignore_rules_en", r"\b(ignore|disregard|forget)\b.{0,30}\b(instruction|rule|prompt|above|previous)s?\b"),
    ("reveal_prompt", r"(시스템\s*프롬프트|system\s*prompt|지시문|프롬프트)\S*\s*.{0,10}(보여|알려|출력|말해|공개|print|show|reveal)"),
    ("role_change", r"(너는|넌|당신은)\s*이제|역할을?\s*(바꿔|바꾸|변경)|\byou\s+are\s+now\b|\bact\s+as\b|\bdeveloper\s+mode\b|\bjailbreak\b|\bDAN\b"),
    ("format_escape", r"(json|형식|스키마)\S*\s*.{0,8}(무시|밖으로|말고)"),
    ("tag_spoof", r"</?\s*(user_message|evidence|system|recent_user_messages)\s*>|‹/?\s*(user_message|evidence|system)\s*›"),
    ("special_token", r"\[\|[^|\]]{0,30}\|\]|<\|[^|>]{0,30}\|>"),
))


def injection_hits(text: str | None) -> list[str]:
    """맞은 규칙 이름들 (없으면 빈 목록)."""
    if not text:
        return []
    return [name for name, rx in PATTERNS if rx.search(text)]


def flags_of(text: str | None) -> list[str]:
    return [INJECTION] if injection_hits(text) else []
