"""챗봇 입양 절차 질문(adopt, 12-09): 입양 안내 페이지와 같은 문구로 답하고 그 단계로 가는 카드를 붙인다."""
from __future__ import annotations

import json
import uuid
from pathlib import Path

from rebom.serving.chat import adoption
from rebom.serving.chat.answer import verify
from rebom.serving.chat.evidence import Evidence
from tests.test_chat_api import AnswerFake, RouteFake, app, body, route_answer, wire  # noqa: F401 (app fixture)

ROOT = Path(__file__).resolve().parents[1]


def test_server_copy_is_same_as_page_text():
    page = json.loads((ROOT / "frontend/src/data/adoption-guide.json").read_text(encoding="utf-8"))
    assert adoption.guide() == page  # 페이지 문구를 고치면 서버 사본도 같이 고친다
    assert len(page["faqs"]) == len(adoption.FAQ_WORDS)


def test_step_of_message():
    assert adoption.step_of("입양 전 교육은 어디서 받아?") == 3
    assert adoption.step_of("동물등록은 언제까지 해야 해?") == 5
    assert adoption.step_of("입양비 지원 받을 수 있어?") == 6
    assert adoption.step_of("보호소 방문할 때 뭘 챙겨가?") == 2
    assert adoption.step_of("공고 중인 아이도 입양할 수 있어?") == 1
    assert adoption.step_of("입양 절차 04단계(입양) 알려 주세요") == 4
    assert adoption.step_of("입양하려면 어떻게 해?") is None


def test_evidence_is_the_asked_step_with_faq_and_scope():
    ev = adoption.evidence("입양 전 교육은 어디서 받아?")
    assert {"adopt.step3", "adopt.faq3", "adopt.scope"} <= set(ev)
    assert "동물사랑배움터" in ev["adopt.step3"][0] and "adopt.overview" not in ev
    whole = adoption.evidence("입양하려면 어떻게 해?")
    assert "adopt.overview" in whole and all(s["title"] in whole["adopt.overview"][0] for s in adoption.steps())


def test_cards_go_to_that_step_on_the_page():
    ask, page = adoption.cards(3)
    assert ask.id == "adopt.ask.4" and ask.label == "다음 단계: 입양" and adoption.step_of(ask.message) == 4
    assert page.href == "/guide?step=3" and page.label == "입양 절차 03단계 보기"
    assert [c.href for c in adoption.cards(None)] == [None, "/guide"]
    assert [c.href for c in adoption.cards(6)] == ["/guide?step=6"]  # 마지막 단계는 다음 단계 카드 없음
    assert all(len(c.id) <= 40 for n in (None, 1, 6) for c in adoption.cards(n))


def test_adopt_sentence_badge_is_step_name():
    ev = {k: Evidence(k, v, "입양 안내")
          for k, (v, _) in adoption.evidence("입양 전 교육").items()}
    kept, dropped = verify({"sentences": [{"text": "동물사랑배움터에서 입양 전 교육을 들어요.", "evidence": ["adopt.step3"]},
                                          {"text": "보호센터마다 다를 수 있어요.", "evidence": ["adopt.scope"]}]}, ev)
    assert dropped == 0 and [s.topic for s in kept] == ["입양 절차 03 입양 전 교육", "입양 절차"]
    assert {s.label for s in kept} == {"입양 안내"}
    assert adoption.step_in(("adopt.checklist",)) == 2


def test_evidence_id_in_sentence_is_removed():
    from rebom.serving.chat.answer import drop_ids
    assert drop_ids("보호센터와 충분히 상의해 주세요 (adopt.faq2).") == "보호센터와 충분히 상의해 주세요."


def test_adopt_turn_answers_from_guide_and_links_the_page(app):  # noqa: F811
    answer = AnswerFake(cite="adopt.step5")
    out = wire(app, RouteFake(route_answer(intent="adopt")), answer).post(
        "/chat", json=body(uuid.uuid4(), "동물등록은 언제까지 해야 해?")).json()
    assert out["intent"] == "adopt" and "adopt.step5" in answer.evidence()
    assert out["sentences"][0]["label"] == "입양 안내" and out["sentences"][0]["topic"] == "입양 절차 05 동물등록"
    assert out["suggestions"] == [
        {"id": "adopt.ask.6", "label": "다음 단계: 입양비 지원 신청", "message": "입양 절차 06단계(입양비 지원 신청) 알려 주세요"},
        {"id": "adopt.page.5", "label": "입양 절차 05단계 보기", "message": "", "href": "/guide?step=5"},
    ]
    assert out["references"] == []  # 페이지 문구라 출처 줄 없음(카드로 페이지에 감)
