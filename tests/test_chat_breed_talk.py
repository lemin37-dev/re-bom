"""챗봇 품종 대화(12-09): 물은 것(aspect)에 맞는 근거, 생활 경향(Darwin's Ark), 안내 근거, 질문 카드, 생활 정보 기억."""
from __future__ import annotations

import json
import uuid

from rebom.serving.chat import api, breed_info, breed_talk
from rebom.serving.chat.evidence import topic_of
from tests.test_chat_api import AnswerFake, RouteFake, app, body, route_answer, wire  # noqa: F401 (app fixture)


def test_aspect_of_reads_what_was_asked():
    assert breed_talk.aspect_of("말티즈 알려줘") == "overview"
    assert breed_talk.aspect_of("말티즈 알아두면 좋은 점 알려 주세요") == "tips"  # 예전 카드 말도 특징으로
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
    assert "고양이에게 공격적으로 행동함" in value and "많은 편" in value and "(출처 Darwin's Ark 설문)" in value
    # 경향만 말하지 않고 '그래서' 무엇을 확인하면 되는지(Re:봄 안내)를 함께 준다(12-09)
    assert "그래서(Re:봄 안내): 고양이와 함께 산다면" in value
    assert label == "품종 자료" and source == "Darwin's Ark 설문" and "미국" in note
    assert topic_of(["breedinfo.trend_cat"]) == "생활 경향"
    assert breed_talk.trend_evidence("진도견", ("cat", "alone_whine")) == {}  # 자료 없는 품종은 말하지 않는다


def test_overview_gets_breed_info_and_size_and_ends_with_ask_more(app):  # noqa: F811
    answer = AnswerFake(cite="breedinfo.weight")
    out = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["말티즈"])), answer).post(
        "/chat", json=body(uuid.uuid4(), "말티즈에 대해 알려줘")).json()
    ev = answer.evidence()
    assert {"breedinfo.fci_group", "breedinfo.fci_standard", "breedinfo.weight", "breedinfo.height"} <= set(ev)
    assert "breedinfo.notice_weight" not in ev  # 대표 몸무게가 있으면 공고 몸무게는 뺀다
    assert not {"breedinfo.history", "breedinfo.origin", "breedinfo.coat", "breedinfo.appearance",
                "breedinfo.temperament"} & set(ev)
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
    # 스피츠: 특징·성격 칸이 없다 → '품종 특징'·'성격' 카드를 내지 않는다
    assert api.available_topics("스피츠") == ("guide", "history")
    # 그래서 스피츠 개요 뒤에는 보호소 질문 카드로 잇는다
    assert api.available_topics("말티즈")[:2] == ("tips", "personality")


def test_said_breed_evidence_is_not_given_again(app):  # noqa: F811
    # 다른 것을 물으면(고양이 → 손님) 앞에서 말한 생활 경향은 다시 주지 않는다
    answer = AnswerFake(cite="breedinfo.trend_cat")
    client = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["잭 러셀 테리어"])), answer)
    sid = uuid.uuid4()
    client.post("/chat", json=body(sid, "고양이를 키우는데 잭 러셀 테리어 괜찮을까?"))
    client.post("/chat", json=body(sid, "손님이 자주 오는데 잭 러셀 테리어는?"))
    assert "breedinfo.trend_cat" in answer.evidence(0) and "breedinfo.trend_cat" not in answer.evidence(1)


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
    # 진도견 성격 근거는 국가유산청 설명 하나. '추가 정보'에서 말했으면 성격 카드를 내지 않고,
    # 그래도 성격을 물으면 같은 근거를 앞 문장과 함께 넘긴다(되풀이하지 않게)
    answer = AnswerFake(cite="breedinfo.heritage_temperament")
    client = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["진도견"])), answer)
    sid = uuid.uuid4()
    client.post("/chat", json=body(sid, "진도견 추가 정보 알려줘"))
    out = client.post("/chat", json=body(sid, "진도견 알려줘")).json()
    assert "breed.ask.personality.진도견" not in [s["id"] for s in out["suggestions"]]
    client.post("/chat", json=body(sid, "진도견 성격은 어때요?"))
    assert "앞 답에서 이미 한 말: 근거 있는 문장이에요." in answer.requests[-1].prompt


def test_evidence_id_in_sentence_text_is_removed():
    from rebom.serving.chat.answer import drop_ids
    assert drop_ids("확인하기 어려워요 (breedinfo.other 근거 기준으로 자료에 없어요). 보호소에") == "확인하기 어려워요. 보호소에"
    assert drop_ids("작은 개예요 (출처 Wikidata).") == "작은 개예요 (출처 Wikidata)."


def test_same_question_again_is_answered_again(app):  # noqa: F811
    # 같은 것을 다시 물으면(새로고침 전 질문을 다시 함) 이미 말한 근거도 다시 준다(12-09 dev 확인)
    answer = AnswerFake(cite="breedinfo.trend_cat")
    client = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["잭 러셀 테리어"])), answer)
    sid = uuid.uuid4()
    for _ in range(2):
        client.post("/chat", json=body(sid, "고양이를 키우는데 잭 러셀 테리어 괜찮을까?"))
    assert "breedinfo.trend_cat" in answer.evidence(1)
    assert "앞 답에서 이미 한 말" not in answer.requests[1].prompt



def test_features_more_and_breed_info_questions_are_told_apart():
    assert breed_talk.aspect_of("말티즈의 특징에 대해 알려줘") == "tips"
    assert breed_talk.aspect_of("스피츠에 대한 특징들을 설명해줘") == "tips"
    assert breed_talk.aspect_of("말티즈에 대해 추가적인 정보들을 알려줘") == "more"
    assert breed_talk.aspect_of("말티즈 성격이나 특징 알려줘") == "more"
    assert breed_talk.aspect_of("말티즈에 대해 알려줘") == "overview"
    assert breed_talk.aspect_of("말티즈 성향은?") == "personality"


def test_feature_question_gets_looks_coat_care_not_size(app):  # noqa: F811
    answer = AnswerFake(cite="breedinfo.coat")
    wire(app, RouteFake(route_answer(intent="breed", about_breeds=["말티즈"])), answer).post(
        "/chat", json=body(uuid.uuid4(), "말티즈의 특징에 대해 알려줘"))
    ev = answer.evidence()
    assert {"breedinfo.appearance", "breedinfo.coat", "breedinfo.care"} <= set(ev)
    assert not {"breedinfo.weight", "breedinfo.height", "breedinfo.temperament"} & set(ev)
    assert not any(k.startswith("breedinfo.trend_") for k in ev)  # 생활 경향은 생활 궁합 질문에서만


def test_feature_question_without_data_gets_other_and_shelter_questions(app):  # noqa: F811
    answer = AnswerFake(cite="breedinfo.other")
    wire(app, RouteFake(route_answer(intent="breed", about_breeds=["스피츠"])), answer).post(
        "/chat", json=body(uuid.uuid4(), "스피츠에 대한 특징들을 설명해줘"))
    ev = answer.evidence()
    assert "breedinfo.other" in ev and "breedinfo.guide_questions" in ev


def test_shelter_questions_are_two_and_fit_what_was_asked():
    assert breed_talk.guide_questions("tips") == ("짖거나 하울링이 있어 아파트에서 지내기 어렵지는 않나요?",
                                                  "털갈이가 심하거나 털 손질을 자주 해야 하나요?")
    assert breed_talk.guide_questions("personality") == ("하루 산책량이나 활동량은 어떤가요?", "사람을 좋아하고 잘 따르나요?")
    assert breed_talk.guide_questions("guide", ("고양이와 함께 삶",))[0] == "다른 개·고양이와 같은 공간에서 지낸 적이 있나요?"
    assert all(len(breed_talk.guide_questions(a)) == 2 for a in (*breed_talk.LIFESTYLE, "guide", None))


def test_fci_references_are_one(app):  # noqa: F811
    answer = AnswerFake(cite="breedinfo.fci_standard")
    out = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["말티즈"])), answer).post(
        "/chat", json=body(uuid.uuid4(), "말티즈 FCI 분류 알려줘")).json()
    assert [r["label"] for r in out["references"]] == ["FCI"] and out["references"][0]["url"].endswith(".pdf")


# ───────── 고양이 품종 대화(12-09): 강아지와 같은 틀 ─────────

def test_cat_word_is_not_other_animals_in_cat_talk():
    assert breed_talk.aspect_of("페르시안은 어떤 고양이야?", cat=True) == "overview"
    assert breed_talk.aspect_of("페르시안은 어떤 고양이야?") == "animals"  # 강아지 대화에서는 그대로
    assert breed_talk.aspect_of("다른 고양이가 있는데 러시안 블루 괜찮을까?", cat=True) == "animals"
    assert breed_talk.aspect_of("스코티시폴드 건강은 괜찮아?", cat=True) == "health"


def test_cat_questions_are_cat_words():
    alone = breed_talk.guide_questions("alone", cat=True)
    assert len(alone) == 2 and not any("짖" in q or "산책" in q for q in alone)
    assert breed_talk.guide_questions("tips", cat=True)[1] == "화장실(모래)은 잘 가리나요?"


def cat_turn(app, message, cite):  # noqa: F811
    answer = AnswerFake(cite=cite)
    out = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["페르시안"])), answer).post(
        "/chat", json=body(uuid.uuid4(), message) | {"tab": "cat"}).json()
    return answer.evidence(), out


def test_cat_overview_is_recognition_and_build_with_topic_cards(app):  # noqa: F811
    ev, out = cat_turn(app, "페르시안은 어떤 고양이야?", "breedinfo.fife")
    assert {"breedinfo.fife", "breedinfo.cfa", "breedinfo.build"} <= set(ev)
    assert not {"breedinfo.origin", "breedinfo.coat", "breedinfo.temperament", "breedinfo.scope"} & set(ev)
    ids = [s["id"] for s in out["suggestions"]]
    assert "breed.ask.tips.페르시안" in ids and "breed.ask.personality.페르시안" in ids


def test_cat_features_personality_health_get_their_fields(app):  # noqa: F811
    ev, _ = cat_turn(app, "페르시안 특징 알려줘", "breedinfo.coat")
    assert {"breedinfo.coat", "breedinfo.care"} <= set(ev) and "breedinfo.temperament" not in ev
    ev, _ = cat_turn(app, "페르시안 성격은 어때?", "breedinfo.temperament")
    assert "breedinfo.temperament" in ev and "breedinfo.coat" not in ev
    ev, _ = cat_turn(app, "페르시안 건강은 괜찮아?", "breedinfo.genetic")
    assert "breedinfo.genetic" in ev and "breedinfo.coat" not in ev


def test_cat_lifestyle_and_guide_get_cat_shelter_questions(app):  # noqa: F811
    ev, _ = cat_turn(app, "야근이 잦은데 페르시안 혼자 잘 지낼까?", "breedinfo.guide_questions")
    assert "breedinfo.other" in ev and "혼자 있을 때 많이 울거나" in ev["breedinfo.guide_questions"]
    ev, _ = cat_turn(app, "페르시안 입양 전에 보호소에 뭘 물어보면 좋을까요?", "breedinfo.guide_questions")
    assert "breedinfo.guide_questions" in ev and "반려묘" in ev["breedinfo.guide_edu"]


def test_gene_name_with_ai_is_not_an_ai_claim():
    from rebom.serving.chat.answer import contradicts
    assert not contradicts("레버 선천성 흑암시(망막 질환, AIPL1)가 기록되어 있어요 (출처 OMIA).", "품종 자료")
    assert contradicts("AI가 보기에 순한 편이에요.", "품종 자료") and contradicts("AI 판단으로는 순해요.", "공고")
