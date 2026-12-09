"""입양 절차 질문(adopt 의도, 12-09): 입양 안내 페이지(/guide '01 입양 절차 안내')와 같은 문구로 답하고 그 단계로 잇는다.

- 문구는 data/adoption_guide.json. 화면 frontend/src/data/adoption-guide.json 의 사본이라 둘이 같아야 한다
  (tests/test_chat_adoption.py). 페이지 문구는 국가동물보호정보시스템 '입양 안내'를 참고해 Re:봄이 새로 쓴 것이다.
- 물은 단계(step_of)의 설명·준비할 것·안내와, 말이 닿는 자주 묻는 질문만 근거로 준다. 단계를 집지 못하면 6단계 개요.
- 답 아래 카드: [입양 절차 0N단계 보기](누르면 화면이 /guide?step=N 으로 가서 그 단계를 연다)와 다음 단계 질문.
"""
from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path

from rebom.serving.chat.suggest import Suggestion

PATH = Path(__file__).with_name("data") / "adoption_guide.json"
GUIDE_URL = "/guide"
LABEL = "입양 안내"
PREFIX = "adopt."  # 근거 ID 머리: adopt.overview · adopt.step3 · adopt.faq2 · adopt.checklist
CARD_PREFIX = "adopt.page."  # 페이지로 가는 카드 ID (adopt.page.3)
ASK_PREFIX = "adopt.ask."  # 단계를 묻는 카드 ID (adopt.ask.4)

# 단계(1부터) → 그 단계를 묻는 말. 위에서부터 먼저 맞는 단계. 단계 제목은 페이지 adoption-guide.json 순서와 같다
STEP_WORDS: tuple[tuple[int, str], ...] = (
    (3, r"교육|배움터|수료"),
    (5, r"동물 ?등록|등록|내장형|마이크로 ?칩|외장형"),
    (6, r"지원|입양비|혜택|영수증|보험|청구|비용"),
    (1, r"공고 ?(기간|중|끝|확인)|10일|열흘|바로 입양|언제부터 입양"),
    (2, r"상담|방문|전화|준비물|신청서|설문지|체크리스트|신분증|이동장|보러 가"),
    (4, r"데려|데리고|약속|서류|인계|용품|가족 동의|입양할 때|입양 당일"),
)
# 자주 묻는 질문(순서 = adoption_guide.json faqs) → 그 질문에 닿는 말
FAQ_WORDS: tuple[str, ...] = (
    r"공고 ?중|공고 기간|바로 입양",
    r"1인 ?가구|혼자 ?(살|사는)|자취",
    r"교육|배움터",
    r"적응|힘들|어려우면|파양|돌려",
    r"지원|입양비|혜택",
)
CHECKLIST_WORDS = r"준비물|체크리스트|챙겨|가져가|신분증|이동장|방문 전"


@cache
def guide() -> dict:
    return json.loads(PATH.read_text(encoding="utf-8"))


def steps() -> list[dict]:
    return guide()["steps"]


def step_name(n: int) -> str:
    return f"입양 절차 {n:02d} {steps()[n - 1]['title']}"


def step_of(message: str) -> int | None:
    """사용자 말 → 물은 단계(1부터). '03단계'처럼 번호를 말하면 그 단계. 단계 말이 없으면(절차 전체를 물음) None."""
    if (m := re.search(r"(\d{1,2})\s*단계", message)) and 1 <= int(m.group(1)) <= len(steps()):
        return int(m.group(1))
    return next((n for n, pattern in STEP_WORDS if re.search(pattern, message)), None)


def _step_value(n: int) -> str:
    s = steps()[n - 1]
    parts = [f"{step_name(n)}: {s['text']}", s["detail"], f"준비할 것: {s['tip']}"]
    if s.get("note"):
        parts.append(s["note"])
    if s.get("list"):
        parts.append(f"{s['list']['title']}: " + " / ".join(s["list"]["items"]))
    if s.get("links"):
        parts.append("페이지 버튼: " + ", ".join(link["label"] for link in s["links"]))
    return " ".join(parts)


def evidence(message: str) -> dict[str, tuple[str, int | None]]:
    """근거 ID → (값, 단계). 값에 출처 괄호가 없다(페이지 문구라 화면 출처 줄에 따로 보이지 않는다)."""
    n = step_of(message)
    out: dict[str, tuple[str, int | None]] = {}
    if n is None:
        line = " → ".join(f"{i:02d} {s['title']}({s['text']})" for i, s in enumerate(steps(), 1))
        out[f"{PREFIX}overview"] = (f"입양 절차 {len(steps())}단계: {line}", None)
    else:
        out[f"{PREFIX}step{n}"] = (_step_value(n), n)
    if n in (None, 2) and re.search(CHECKLIST_WORDS, message):
        out[f"{PREFIX}checklist"] = ("방문 전 체크리스트: " + ", ".join(guide()["visitChecklist"]), 2)
    for i, (faq, pattern) in enumerate(zip(guide()["faqs"], FAQ_WORDS, strict=True), 1):
        if re.search(pattern, message):
            out[f"{PREFIX}faq{i}"] = (f"{faq['question']} → {faq['answer']}", n)
    out[f"{PREFIX}scope"] = ("보호센터·지자체마다 절차·서류·지원이 다를 수 있어 보호센터에 확인이 필요함", n)
    return out


def step_in(ids) -> int | None:
    """문장이 단 근거 ID 중 단계 근거의 단계 번호(adopt.step3 → 3). 방문 전 체크리스트는 02단계."""
    found = next((int(m.group(1)) for i in ids if (m := re.fullmatch(rf"{re.escape(PREFIX)}step(\d+)", i))), None)
    return found or (2 if f"{PREFIX}checklist" in ids else None)


def page_card(n: int | None) -> Suggestion:
    """입양 안내 페이지로 가는 카드. 단계가 없으면 절차 처음."""
    if n is None:
        return Suggestion(f"{CARD_PREFIX}0", "입양 절차 안내 페이지 보기", "", href=GUIDE_URL)
    return Suggestion(f"{CARD_PREFIX}{n}", f"입양 절차 {n:02d}단계 보기", "", href=f"{GUIDE_URL}?step={n}")


def ask_card(n: int) -> Suggestion:
    title = steps()[n - 1]["title"]
    return Suggestion(f"{ASK_PREFIX}{n}", f"{'다음 단계: ' if n > 1 else ''}{title}", f"입양 절차 {n:02d}단계({title}) 알려 주세요")


def cards(n: int | None) -> tuple[Suggestion, ...]:
    """질문 카드(다음 단계 1개) + 페이지 카드. 개요를 물었으면 첫 단계를 묻는 카드."""
    nxt = 1 if n is None else n + 1
    ask = (ask_card(nxt),) if nxt <= len(steps()) else ()
    return (*ask, page_card(n))
