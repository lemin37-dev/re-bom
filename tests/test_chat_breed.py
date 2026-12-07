"""챗봇 품종 정보 (의도 breed): 품종 자료 표, 이름 맞추기, 근거·출처, '자료 없음' 근거, 믹스견은 닮은 품종."""
from __future__ import annotations

import json
import uuid
from importlib import resources

from rebom.serving.chat import api, breed_info
from rebom.serving.chat.answer import SYSTEM, verify
from rebom.serving.chat.evidence import Evidence, label_of
from rebom.serving.chat.router import ChatRouter
from rebom.serving.repository import TagRow
from tests.test_chat_api import AnswerFake, RouteFake, app, body, route_answer, wire  # noqa: F401 (app fixture)

SOURCES = {"FCI", "The Dog API", "국가유산청"}


def candidates() -> list[str]:
    text = resources.files("rebom.tagging").joinpath("data/breed_candidates_3y.json").read_text(encoding="utf-8")
    return [b["name"] for b in json.loads(text)["breeds"]]


def test_table_covers_the_62_breeds_and_every_value_has_a_source():
    table = breed_info.table()
    assert list(table["breeds"]) == candidates() and len(table["breeds"]) == 62
    assert set(table["sources"]) == SOURCES
    for name, b in table["breeds"].items():
        assert set(b["fields"]) <= set(breed_info.FIELDS), name
        for key, f in b["fields"].items():
            assert f["value"].strip() and f["source"] in SOURCES, (name, key)
    # 미국애견협회(AKC) 분류는 넣지 않는다
    assert not any("breed_group" in b["fields"] for b in table["breeds"].values())


def test_english_values_come_as_korean_with_original_in_parentheses():
    import re
    for name, b in breed_info.table()["breeds"].items():
        for key in ("temperament", "origin", "fci_group"):
            f = b["fields"].get(key)
            if f:
                assert not re.match(r"^[A-Za-z]", f["value"]), (name, key, f["value"])
    maltese = breed_info.table()["breeds"]["말티즈"]["fields"]
    assert maltese["origin"]["value"] == "지중해 중부(CENTRAL MEDITERRANEAN BASIN)"
    assert maltese["fci_group"]["value"].startswith("9그룹 반려견·토이견(Companion and Toy Dogs)")


def test_korean_breeds_use_heritage_facts_and_no_fci():
    jindo = breed_info.table()["breeds"]["진도견"]["fields"]
    assert jindo["heritage"]["source"] == "국가유산청" and "53" in jindo["heritage"]["value"]
    assert jindo["origin"]["source"] == "국가유산청" and jindo["fci_standard"]["value"].startswith("FCI 334")
    sapsal = breed_info.table()["breeds"]["삽살개"]["fields"]
    assert "fci_group" not in sapsal and sapsal["heritage"]["value"].endswith("(지정번호 368)")


def test_resolve_matches_notice_names_and_spacing():
    assert breed_info.resolve("토이 푸들") == "푸들"
    assert breed_info.resolve("비숑프리제") == "비숑 프리제"
    assert breed_info.resolve("슈나우저") == "슈나우져"
    assert breed_info.resolve("미니어처 핀셔") == "미니어쳐 핀셔"
    assert breed_info.resolve("코리안 숏헤어") is None and breed_info.resolve("") is None
    assert breed_info.resolve_all(["말티즈", "말티즈", "없는개", "진도견", "푸들"]) == ("말티즈", "진도견")


def test_missing_fields_become_explicit_no_data_evidence():
    name = next(n for n, b in breed_info.table()["breeds"].items() if "life_span" not in b["fields"])
    ev = breed_info.breed_evidence(name)
    value, label, source, url = ev["breedinfo.life_span"]
    assert value == f"{name} 대표 수명: {breed_info.MISSING}" and label == "품종 자료" and source is None
    weight = ev["breedinfo.weight"]
    assert weight[2] == "The Dog API" and "(출처 The Dog API)" in weight[0]


def test_mix_uses_resembled_breeds_and_says_it_is_ai_judgement():
    assert breed_info.focus_breeds("말티즈", False, [("푸들", 95)]) == [("말티즈", False, None)]
    picked = breed_info.focus_breeds("믹스견", True, [("진도견", 93), ("없는개", 90), ("시바", 91), ("푸들", 90)])
    assert picked == [("진도견", True, 93), ("시바", True, 91)]
    scope = breed_info.scope_evidence("진도견", resembled=True, similarity=93)
    assert scope["breedinfo.resembled"][1] == "AI 판단(사진)" and "93/100" in scope["breedinfo.resembled"][0]
    assert scope["breedinfo.scope"][1] == "품종 자료"


def test_label_priority_puts_breed_data_after_ai():
    ev = {"a": Evidence("a", "x", "공고"), "b": Evidence("b", "x", "품종 자료"), "c": Evidence("c", "x", "AI 판단(사진)")}
    assert label_of(["a", "b"], ev) == "품종 자료" and label_of(["b", "c"], ev) == "AI 판단(사진)"


def test_verify_drops_breed_claims_without_evidence():
    ev = {"breedinfo.weight": Evidence("breedinfo.weight", "말티즈 대표 몸무게: 1.8-3.2kg", "품종 자료", "The Dog API")}
    kept, dropped = verify({"sentences": [{"text": "1.8~3.2kg 예요 (The Dog API).", "evidence": ["breedinfo.weight"]},
                                          {"text": "털이 잘 안 빠져요.", "evidence": []}]}, ev)
    assert [s.label for s in kept] == ["품종 자료"] and dropped == 1


def test_answer_prompt_requires_sources_and_unknown():
    assert "출처 이름(FCI, The Dog API, 국가유산청)" in SYSTEM and "알 수 없어요" in SYSTEM


def test_breed_question_by_name_returns_sources(app):  # noqa: F811
    answer = AnswerFake(cite="breedinfo.fci_standard")
    client = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["말티즈"])), answer)
    out = client.post("/chat", json=body(uuid.uuid4(), "말티즈는 어떤 성격이야?")).json()
    assert out["intent"] == "breed" and out["fallback"] is None and out["animals"] == []
    ev = answer.evidence()
    assert ev["breedinfo.temperament"].startswith("말티즈 대표 기질: 장난기가 많음(Playful), 온화함(Gentle)")
    assert "breedinfo.scope" in ev and "breedinfo.resembled" not in ev
    assert out["sentences"][0]["label"] == "품종 자료"
    assert out["references"] == [{"label": "FCI 65 MALTESE", "url": breed_info.table()["breeds"]["말티즈"]["fields"]
                                  ["fci_standard"]["url"]}]


def test_two_named_breeds_get_prefixes(app):  # noqa: F811
    answer = AnswerFake()
    client = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["진도견", "시바"])), answer)
    client.post("/chat", json=body(uuid.uuid4(), "진도견이랑 시바 차이?"))
    ev = answer.evidence()
    assert ev["b1.breedinfo.heritage"].startswith("진도견 국가유산 지정") and ev["b2.breedinfo.origin"].startswith("시바")


def test_breed_question_without_name_or_focus_asks_which_breed(app):  # noqa: F811
    answer = AnswerFake()
    out = wire(app, RouteFake(route_answer(intent="breed")), answer).post(
        "/chat", json=body(uuid.uuid4(), "이 품종 특징 알려줘")).json()
    assert out["fallback"] == "no_breed" and answer.requests == []
    assert out["sentences"][0]["text"].startswith("어느 품종이 궁금한지") and out["references"] == []


def test_focus_mix_dog_uses_photo_resembled_breed(app):  # noqa: F811
    repo = app.state.repo
    focus = next(r["desertionNo"] for r in repo.search(api.animal_query(api.Conditions(species="dog"), "dog")).rows
                 if "믹스" in (r.get("breed") or r.get("kindNm") or ""))
    rows = [TagRow("breed.진도견", "진도견", "photo", "photo_breed", 1, 94)]
    repo.tag_rows = lambda nos: {focus: rows}
    answer = AnswerFake(cite="breedinfo.resembled")
    client = wire(app, RouteFake(route_answer(intent="breed")), answer)
    out = client.post("/chat", json=body(uuid.uuid4(), "이 아이 품종 특징은?", focusDesertionNo=focus)).json()
    ev = answer.evidence()
    assert "breed_like.1" not in ev  # 닮은 품종 값은 답변 모델에 주지 않고 화면 AI 판단 칸에 보인다
    assert out["aiNotes"] == [{"animal": None, "basis": "사진", "items": ["1위 진도견"]}]
    assert "94/100" in ev["breedinfo.resembled"] and out["sentences"][0]["label"] == "AI 판단(사진)"
    assert out["references"] == []  # AI 판단 근거는 품종 자료 출처가 아니다


def test_router_keeps_about_breeds_only_for_breed_intent():
    fake = RouteFake(route_answer(intent="breed", about_breeds=["말티즈", " "]))
    route = ChatRouter(fake).route("말티즈 성격", tab="dog", previous=api.Rewrite(api.Conditions(), "", "previous"))
    assert route.intent == "breed" and route.about_breeds == ("말티즈",)
    fake = RouteFake(route_answer(intent="notice", about_breeds=["말티즈"]))
    route = ChatRouter(fake).route("이 아이 성격", tab="dog", previous=api.Rewrite(api.Conditions(), "", "previous"))
    assert route.about_breeds == ()


def test_non_fci_breed_and_unlisted_questions_have_explicit_evidence():
    ev = breed_info.breed_evidence("핏불테리어")
    assert ev["breedinfo.fci_group"][0] == f"핏불테리어 FCI 분류: {breed_info.NOT_FCI}"
    assert "breedinfo.other" in ev and "털 빠짐" in ev["breedinfo.other"][0]
    assert "FCI 품종 목록에 없음" not in breed_info.breed_evidence("말티즈")["breedinfo.fci_group"][0]


def test_breed_no_evidence_says_breed_data_not_notice(app):  # noqa: F811
    class Empty(AnswerFake):
        def __call__(self, req):
            self.requests.append(req)
            from tests.test_chat_api import result
            return result({"sentences": [], "suggestion_ids": []})

    out = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["진도견"])), Empty()).post(
        "/chat", json=body(uuid.uuid4(), "진도견 털 많이 빠져?")).json()
    assert out["fallback"] == "no_evidence"
    assert out["sentences"][0]["text"].startswith("공개 품종 자료") and out["sentences"][0]["label"] == "품종 자료"


def test_breed_answer_offers_same_breed_friends_first(app):  # noqa: F811
    client = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["말티즈"])), AnswerFake())
    out = client.post("/chat", json=body(uuid.uuid4(), "말티즈 성격?")).json()
    assert out["suggestions"][0] == {"id": "search.breed.말티즈", "label": "말티즈 친구들 만나기",
                                     "message": "말티즈 친구들 보여 주세요"}
    assert len(out["suggestions"]) <= 3


def test_friends_card_searches_that_breed_without_route_model(app):  # noqa: F811
    route = RouteFake(route_answer(intent="out_of_scope"))  # 불리면 범위 밖이 되므로, 안 불려야 한다
    client = wire(app, route, AnswerFake())
    sid = uuid.uuid4()
    out = client.post("/chat", json=body(sid, "말티즈 친구들 보여 주세요", regions=None,
                                         suggestionId="search.breed.말티즈")).json()
    assert route.requests == [] and out["intent"] == "search"
    c = out["conditions"]
    assert c["species"] == "dog" and c["breeds"] == ["말티즈"] and c["breedMode"] == "exact" and c["regions"] == []
    assert out["animals"] and {a["breed"] for a in out["animals"]} == {"말티즈"}
    assert app.state.chat_store.turns[sid][0].suggestion_id == "search.breed.말티즈"


def test_unknown_friends_card_falls_back_to_router(app):  # noqa: F811
    route = RouteFake(route_answer(intent="out_of_scope"))
    out = wire(app, route, AnswerFake()).post(
        "/chat", json=body(uuid.uuid4(), "없는개 친구들", suggestionId="search.breed.없는개")).json()
    assert len(route.requests) == 1 and out["intent"] == "out_of_scope"


def test_verify_accepts_whole_evidence_line_but_still_checks_id():
    ev = {"b1.breedinfo.origin": Evidence("b1.breedinfo.origin", "진도견 원산지: …", "품종 자료", "국가유산청")}
    kept, dropped = verify({"sentences": [
        {"text": "진도군 일대 품종이에요.", "evidence": ["b1.breedinfo.origin [품종 자료]: 진도견 원산지: … (출처 국가유산청)"]},
        {"text": "지어낸 말", "evidence": ["b1.breedinfo.coat [품종 자료]: 털이 짧음"]}]}, ev)
    assert [s.evidence for s in kept] == [("b1.breedinfo.origin",)] and dropped == 1


def test_particle_follows_last_hangul():
    assert breed_info.with_particle("요크셔 테리어") == "요크셔 테리어와"
    assert breed_info.with_particle("진도견") == "진도견과"
    assert breed_info.with_particle("빠삐용(콘티넨탈 토이 스파니엘)") == "빠삐용(콘티넨탈 토이 스파니엘)과"


def test_breed_answer_offers_friends_then_similar(app):  # noqa: F811
    client = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["요크셔 테리어"])), AnswerFake())
    out = client.post("/chat", json=body(uuid.uuid4(), "요크셔 테리어에 대해 알려줘")).json()
    assert [s["id"] for s in out["suggestions"]][:2] == ["search.breed.요크셔 테리어", "search.breedlike.요크셔 테리어"]
    assert out["suggestions"][1]["label"] == "요크셔 테리어와 비슷한 친구들 보기"
    assert out["suggestions"][1]["message"] == "요크셔 테리어와 비슷한 친구들을 찾아 주세요"


def test_similar_with_resembling_mixes_uses_breed_similar_mode(app):  # noqa: F811
    app.state.repo.breed_counts = lambda species: ({}, {"breed.진도견": 77})
    route, answer = RouteFake(route_answer(intent="out_of_scope")), AnswerFake(cite="similar.basis")
    out = wire(app, route, answer).post("/chat", json=body(
        uuid.uuid4(), "진도견과 비슷한 친구들을 찾아 주세요", suggestionId="search.breedlike.진도견")).json()
    assert route.requests == [] and out["intent"] == "search"
    c = out["conditions"]
    assert c["breeds"] == ["진도견"] and c["breedMode"] == "similar" and out["restText"] == ""
    assert "믹스견 77마리" in answer.evidence()["similar.basis"] and out["sentences"][0]["label"] == "AI 판단(사진)"


def test_similar_without_mixes_uses_breed_size_and_temperament(app):  # noqa: F811
    app.state.repo.breed_counts = lambda species: ({}, {})
    answer = AnswerFake(cite="similar.basis")
    out = wire(app, RouteFake(route_answer(intent="out_of_scope")), answer).post("/chat", json=body(
        uuid.uuid4(), "요크셔 테리어와 비슷한 친구들을 찾아 주세요", suggestionId="search.breedlike.요크셔 테리어")).json()
    c = out["conditions"]
    assert c["breeds"] == [] and c["size"] == "small" and c["species"] == "dog"
    assert out["restText"] == " ".join(breed_info.similar_of("요크셔 테리어")["temperament"])
    basis = answer.evidence()["similar.basis"]
    assert "닮았다는 뜻은 아님" in basis and "1.8~3.2kg" in basis
    assert out["sentences"][0]["label"] == "품종 자료" and out["references"] == [{"label": "The Dog API", "url": "https://thedogapi.com"}]


def test_similar_size_is_left_out_when_breed_spans_sizes(app):  # noqa: F811
    app.state.repo.breed_counts = lambda species: ({}, {})
    out = wire(app, RouteFake(route_answer(intent="out_of_scope")), AnswerFake()).post("/chat", json=body(
        uuid.uuid4(), "푸들과 비슷한 친구들", suggestionId="search.breedlike.푸들")).json()
    assert out["conditions"]["size"] is None and out["restText"]
