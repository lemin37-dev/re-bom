"""챗봇 품종 대화(12-09): 물은 것(aspect)에 맞는 근거, 생활 경향(Darwin's Ark), 안내 근거, 질문 카드, 생활 정보 기억."""
from __future__ import annotations

import json
import uuid

from rebom.serving.chat import api, breed_info, breed_talk
from rebom.serving.chat.evidence import topic_of
from tests.test_chat_api import AnswerFake, RouteFake, app, body, route_answer, wire  # noqa: F401 (app fixture)


def test_aspect_of_reads_what_was_asked():
    assert breed_talk.aspect_of("말티즈 알려줘") == "overview"
    assert breed_talk.aspect_of("말티즈 알아두면 좋은 점 알려 주세요") == "tips"
    assert breed_talk.aspect_of("말티즈 성격은 어때요?") == "personality"
    assert breed_talk.aspect_of("야근이 잦은데 말티즈 혼자 잘 지낼까?") == "alone"
    assert breed_talk.aspect_of("고양이를 키우는데 시츄 괜찮을까?") == "animals"
    assert breed_talk.aspect_of("아파트라 짖는 게 걱정돼") == "noise"
    assert breed_talk.aspect_of("말티즈 역사와 원산지 알려 주세요") == "history"
    assert breed_talk.aspect_of("말티즈 몸무게는?") == "field"
    assert breed_talk.aspect_of("말티즈 입양 전에 보호소에 뭘 물어보면 좋을까요?") == "guide"


def test_profile_remembers_life_in_this_conversation():
    texts = ["야근이 잦아서 산책을 많이 못 할 수도 있어", "말티즈 알려줘", "고양이를 키우고 있어"]
    assert breed_talk.profile_of(texts) == ("혼자 있는 시간이 김", "산책 시간이 적음", "고양이와 함께 삶")
    assert breed_talk.profile_of(["말티즈 알려줘"]) == ()


def test_trend_data_follows_the_rule_and_has_no_akc():
    data = breed_talk.trends()
    assert data["license"] == "CC0-1.0" and data["url"].startswith("https://doi.org/10.5061/dryad")
    assert set(data["breeds"]) <= set(breed_info.names())
    for name, items in data["breeds"].items():
        for key, t in items.items():
            assert key in data["questions"] and t["dir"] in ("more", "less") and t["n"] >= 20, (name, key)
    assert "AKC" not in json.dumps(data)
    # 말티즈 '혼자 있을 때 낑낑댐'은 99% 범위가 전체 평균을 포함해 말하지 않는다(12-09 확인)
    assert "alone_whine" not in data["breeds"].get("말티즈", {})


def test_trend_evidence_says_direction_with_us_note():
    ev = breed_talk.trend_evidence("잭 러셀 테리어", ("cat",))
    value, label, source, url, note = ev["breedinfo.trend_cat"]
    assert "고양이에게 공격적으로 행동함" in value and "많은 편" in value and value.endswith("(출처 Darwin's Ark 설문)")
    assert label == "품종 자료" and source == "Darwin's Ark 설문" and "미국" in note
    assert topic_of(["breedinfo.trend_cat"]) == "생활 경향"
    assert breed_talk.trend_evidence("진도견", ("cat", "alone_whine")) == {}  # 자료 없는 품종은 말하지 않는다


def test_overview_gets_only_size_and_looks_and_ends_with_ask_more(app):  # noqa: F811
    answer = AnswerFake(cite="breedinfo.weight")
    out = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["말티즈"])), answer).post(
        "/chat", json=body(uuid.uuid4(), "말티즈 알려줘")).json()
    ev = answer.evidence()
    assert "breedinfo.weight" in ev and "breedinfo.coat" in ev
    assert not {"breedinfo.history", "breedinfo.origin", "breedinfo.fci_group", "breedinfo.temperament"} & set(ev)
    assert out["sentences"][-1]["text"] == api.ASK_MORE and out["sentences"][-1]["evidence"] == []
    assert "물은 것: 품종 개요" in answer.requests[0].prompt


def test_lifestyle_question_gets_trends_guide_and_shelter_questions(app):  # noqa: F811
    answer = AnswerFake(cite="breedinfo.trend_cat")
    out = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["잭 러셀 테리어"])), answer).post(
        "/chat", json=body(uuid.uuid4(), "고양이를 키우는데 잭 러셀 테리어 괜찮을까?")).json()
    ev = answer.evidence()
    assert "breedinfo.trend_cat" in ev and "breedinfo.guide_questions" in ev
    assert "breedinfo.guide_edu" not in ev  # 입양 전 교육은 처음 키운다고 했거나 보호소 질문을 물었을 때만
    assert "breedinfo.history" not in ev
    assert "기억한 생활 정보: 고양이와 함께 삶" in answer.requests[0].prompt
    ref = out["references"][0]
    assert ref["label"] == "Darwin's Ark 설문" and "국내 반려견과는 다를 수 있어요" in ref["note"]
    assert out["suggestions"][0]["id"].startswith("breed.ask.guide.")
    assert ANSWERED_NO_ASK_MORE(out)


def ANSWERED_NO_ASK_MORE(out: dict) -> bool:
    return all(s["text"] != api.ASK_MORE for s in out["sentences"])


def test_topic_cards_skip_what_was_already_asked(app):  # noqa: F811
    client = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["말티즈"])), AnswerFake())
    sid = uuid.uuid4()
    client.post("/chat", json=body(sid, "말티즈 알려줘"))
    client.post("/chat", json=body(sid, "말티즈 알아두면 좋은 점 알려 주세요"))
    out = client.post("/chat", json=body(sid, "말티즈 성격은 어때요?")).json()
    ids = [s["id"] for s in out["suggestions"]]
    assert "breed.ask.tips.말티즈" not in ids and "breed.ask.personality.말티즈" not in ids
    assert ids[-2:] == ["search.breed.말티즈", "search.breedlike.말티즈"]


def test_no_topic_card_without_evidence():
    # 스피츠: 성격·돌봄 칸도 생활 경향도 없다 → '알아두면 좋은 점'·'성격' 카드를 내지 않는다
    assert api.available_topics("스피츠") == ("guide", "history")
    # 그래서 스피츠 개요 뒤에는 보호소 질문 카드로 잇는다
    assert api.available_topics("말티즈")[:2] == ("tips", "personality")


def test_said_breed_evidence_is_not_given_again(app):  # noqa: F811
    answer = AnswerFake(cite="breedinfo.care")
    client = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["말티즈"])), answer)
    sid = uuid.uuid4()
    client.post("/chat", json=body(sid, "말티즈 알아두면 좋은 점 알려 주세요"))
    client.post("/chat", json=body(sid, "말티즈 관리할 때 주의할 점은?"))
    assert "breedinfo.care" in answer.evidence(0) and "breedinfo.care" not in answer.evidence(1)


def test_overview_has_no_scope_and_gap_breed_offers_guide_card(app):  # noqa: F811
    answer = AnswerFake(cite="breedinfo.height")
    out = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["스피츠"])), answer).post(
        "/chat", json=body(uuid.uuid4(), "스피츠 알려줘")).json()
    assert "breedinfo.scope" not in answer.evidence()
    assert out["suggestions"][0]["id"] == "breed.ask.guide.스피츠"


def test_first_time_owner_gets_education_guide(app):  # noqa: F811
    answer = AnswerFake(cite="breedinfo.guide_questions")
    client = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["말티즈"])), answer)
    sid = uuid.uuid4()
    client.post("/chat", json=body(sid, "강아지는 처음 키워 봐"))
    client.post("/chat", json=body(sid, "말티즈 혼자 잘 지낼까?"))
    assert "breedinfo.guide_edu" in answer.evidence()


def test_animals_aspect_and_profile_noted(app):  # noqa: F811
    assert breed_talk.aspect_of("강아지 한 마리 더 키우고 있는데 시베리안 허스키는 어때?") == "animals"
    client = wire(app, RouteFake(route_answer(intent="out_of_scope")), AnswerFake())
    out = client.post("/chat", json=body(uuid.uuid4(), "강아지는 처음 키워 봐")).json()
    assert "처음 키움" in out["sentences"][0]["text"] and "기억해 두고" in out["sentences"][0]["text"]


def test_repeated_evidence_sends_what_was_said_and_drops_spent_topic_card(app):  # noqa: F811
    answer = AnswerFake(cite="breedinfo.temperament")
    client = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["말티즈"])), answer)
    sid = uuid.uuid4()
    first = client.post("/chat", json=body(sid, "말티즈 알아두면 좋은 점 알려 주세요")).json()
    assert "breed.ask.personality.말티즈" not in [s["id"] for s in first["suggestions"]]  # 성격 근거를 이미 다 말함
    client.post("/chat", json=body(sid, "말티즈 성격은 어때요?"))
    assert "앞 답에서 이미 한 말: 근거 있는 문장이에요." in answer.requests[-1].prompt


def test_evidence_id_in_sentence_text_is_removed():
    from rebom.serving.chat.answer import drop_ids
    assert drop_ids("확인하기 어려워요 (breedinfo.other 근거 기준으로 자료에 없어요). 보호소에") == "확인하기 어려워요. 보호소에"
    assert drop_ids("작은 개예요 (출처 Wikidata).") == "작은 개예요 (출처 Wikidata)."
