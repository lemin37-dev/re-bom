"""챗봇 고양이 품종 정보 (12-08): Wikidata·FIFe·CFA·OMIA 표, 한국 고양이·믹스묘 안내, 고양이 공고 품종."""
from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path

from rebom.serving.chat import api, cat_breed_info
from tests.test_chat_api import AnswerFake, RouteFake, app, body, route_answer, wire  # noqa: F401 (app fixture)

SOURCES = {"Wikidata", "FIFe", "CFA", "CFA·FIFe", "OMIA"}


def _builder():
    spec = importlib.util.spec_from_file_location(
        "bcbi", Path(__file__).resolve().parents[1] / "scripts/chat/build_cat_breed_info.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_table_matches_builder_and_every_value_has_a_source():
    table = cat_breed_info.table()
    built = _builder().build()
    assert {k: v for k, v in built.items() if k != "built"} == {k: v for k, v in table.items() if k != "built"}
    assert len(table["breeds"]) == 14 and set(table["policy"]) == {"한국 고양이", "믹스묘", "품종 미기재"}
    for name, b in table["breeds"].items():
        assert set(b["fields"]) <= set(cat_breed_info.FIELDS), name
        for key, f in b["fields"].items():
            assert f["value"].strip() and f["source"] in SOURCES and f["url"].startswith("https://"), (name, key)
        assert "life_span" not in b["fields"]  # 믿을 만한 공개 수명 자료가 없음
    text = Path(cat_breed_info.__file__).with_name("data").joinpath("cat_breed_info.json").read_text(encoding="utf-8")
    assert "thecatapi" not in text.lower() and "Cat API" not in text


def test_notice_names_resolve_to_breeds_or_policy():
    r = cat_breed_info.resolve
    assert r("페르시안-페르시안 친칠라") == "페르시안" and r("브리티쉬롱헤어") == "브리티시 롱헤어"
    assert r("스코티시 폴드") == "스코티시폴드" and r("노르웨이숲") == "노르웨이 숲" and r("랙돌") == "레그돌"
    assert r("한국 고양이") == "한국 고양이" and r("코숏") == "한국 고양이" and r("믹스묘") == "믹스묘"
    assert r("기타") == "품종 미기재" and r("하일랜드 폴드") is None and r("말티즈") is None


def test_evidence_has_sources_missing_fields_and_scope():
    ev = cat_breed_info.breed_evidence("먼치킨")
    assert ev["breedinfo.temperament"][0] == f"먼치킨 성격: {cat_breed_info.MISSING}"
    assert ev["breedinfo.life_span"][0] == f"먼치킨 대표 수명: {cat_breed_info.MISSING}"
    assert ev["breedinfo.fife"][0].startswith("먼치킨 FIFe(국제고양이연맹) 인정: FIFe 인정 품종 목록에 없음")
    assert "breedinfo.scope" in ev and "breedinfo.other" in ev
    fold = cat_breed_info.breed_evidence("스코티시폴드", health=True)["breedinfo.genetic"]
    assert "골연골이형성증" in fold[0] and "모두 이 질환이 있다는 뜻은 아니지만" in fold[0] and fold[2] == "OMIA"
    blue = cat_breed_info.breed_evidence("러시안 블루", health=True)
    assert "찾지 못함" in blue["breedinfo.genetic"][0] and "kg" in blue["breedinfo.weight"][0]
    assert "breedinfo.weight" not in cat_breed_info.breed_evidence("페르시안")  # 체격(중형~대형)이 대신 답한다


def test_cat_health_question_brings_genetic_records(app):  # noqa: F811
    answer = AnswerFake(cite="breedinfo.genetic")
    client = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["스코티시폴드"])), answer)
    client.post("/chat", json=body(uuid.uuid4(), "스코티시폴드는 건강 괜찮아?", tab="cat"))
    assert "골연골이형성증" in answer.evidence()["breedinfo.genetic"]


def test_policy_breeds_get_only_the_guidance_text():
    ev = cat_breed_info.breed_evidence("한국 고양이")
    assert list(ev) == ["breedinfo.policy"] and "국제 고양이 단체가 인정한 품종이 아니고" in ev["breedinfo.policy"][0]


def test_cat_breed_question_by_name(app):  # noqa: F811
    answer = AnswerFake(cite="breedinfo.temperament")
    client = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["러시안 블루"])), answer)
    out = client.post("/chat", json=body(uuid.uuid4(), "러시안 블루 성격은?", tab="cat")).json()
    assert out["intent"] == "breed" and out["fallback"] is None
    ev = answer.evidence()
    assert ev["breedinfo.temperament"].endswith("(출처 CFA)") and "breedinfo.genetic" not in ev  # 건강을 묻지 않음
    assert out["references"] == [{"label": "CFA", "url": "https://cfa.org/breed/russian-blue/"}]
    ids = [x["id"] for x in out["suggestions"]]
    assert "search.breed.러시안 블루" in ids and not any(s.startswith("search.breedlike.") for s in ids)


def test_cat_focus_uses_notice_breed_or_guidance(app):  # noqa: F811
    repo = app.state.repo
    cat = next(r for r in repo.search(api.animal_query(api.Conditions(species="cat"), "cat")).rows)
    answer = AnswerFake(cite="breedinfo.policy")
    client = wire(app, RouteFake(route_answer(intent="breed")), answer)
    out = client.post("/chat", json=body(uuid.uuid4(), "이 아이 품종 특징은?", tab="cat",
                                         focusDesertionNo=cat["desertionNo"])).json()
    ev = answer.evidence()
    name = cat_breed_info.resolve(ev["notice.breed"].split(": ", 1)[-1]) if "notice.breed" in ev else None
    assert out["fallback"] is None
    assert ("breedinfo.policy" in ev) or ("breedinfo.unlisted" in ev) or (name and f"breedinfo.origin" in ev)


def test_unlisted_cat_breed_says_so():
    ev = cat_breed_info.unlisted_evidence("하일랜드 폴드")
    assert "고양이 품종 자료에 없음" in ev["breedinfo.unlisted"][0]


def test_verify_removes_source_note_its_evidence_does_not_have():
    from rebom.serving.chat.answer import fix_source
    from rebom.serving.chat.evidence import Evidence
    ev = {"breedinfo.policy": Evidence("breedinfo.policy", "한국 고양이: 품종 기준 없음", "품종 자료"),
          "breedinfo.temperament": Evidence("breedinfo.temperament", "샴 성격: 활발 (출처 CFA)", "품종 자료", "CFA")}
    assert fix_source("정해진 기준이 없어요 (출처 Re:봄 보호 공고).", ("breedinfo.policy",), ev) == "정해진 기준이 없어요."
    assert fix_source("활발한 편이에요 (출처 CFA).", ("breedinfo.temperament",), ev) == "활발한 편이에요 (출처 CFA)."
    assert fix_source("활발한 편이에요 (출처 FIFe).", ("breedinfo.temperament",), ev) == "활발한 편이에요."


def test_common_dog_names_resolve():
    from rebom.serving.chat import breed_info
    assert breed_info.resolve("진돗개") == "진도견" and breed_info.resolve("허스키") == "시베리안 허스키"
    assert breed_info.resolve("웰시코기") is None  # 두 품종에 걸쳐 넣지 않음


def test_genetic_records_only_when_health_is_asked():
    from rebom.serving.chat import cat_breed_info as cb
    assert "breedinfo.genetic" not in cb.breed_evidence("스코티시폴드")
    ev = cb.breed_evidence("스코티시폴드", health=True)
    assert "골연골이형성증" in ev["breedinfo.genetic"][0] and "주의 깊게 살피고 보살펴" in ev["breedinfo.genetic"][0]
    assert cb.asks_health("스코티시폴드는 건강 괜찮아?") and cb.asks_health("메인쿤 유전병 있어?")
    assert cb.asks_health("먼치킨 키울 때 조심할 특이사항은?")
    assert not cb.asks_health("페르시안은 어떤 고양이야?")


def test_breed_answer_brings_notice_guide_and_cat_friends_card(app):  # noqa: F811
    """공개 자료에 없는 칸을 물으면 실제 공고로 안내할 근거(보호 중 n마리)와 '같은 품종 친구들' 카드. 고양이도(12-08)."""
    answer = AnswerFake(cite="breedinfo.life_span")
    client = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["러시안 블루"])), answer)
    out = client.post("/chat", json=body(uuid.uuid4(), "러시안 블루 수명은?", tab="cat")).json()
    ev = answer.evidence()
    assert "보호 중인 러시안 블루 아이가 1마리" in ev["breedinfo.notices"]
    assert "러시안 블루 친구들 만나기" in ev["breedinfo.notices"]
    assert "search.breed.러시안 블루" in [x["id"] for x in out["suggestions"]]
    assert not any(s.startswith("search.breedlike.") for s in [x["id"] for x in out["suggestions"]])  # 고양이는 닮은 품종 태그 없음


def test_no_notice_guide_when_no_protecting_cat_of_that_breed(app):  # noqa: F811
    answer = AnswerFake(cite="breedinfo.temperament")
    client = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["페르시안"])), answer)
    out = client.post("/chat", json=body(uuid.uuid4(), "페르시안 성격은?", tab="cat")).json()
    assert "breedinfo.notices" not in answer.evidence()
    assert not any(s.startswith("search.breed") for s in [x["id"] for x in out["suggestions"]])


def test_cat_friends_card_searches_notice_breed_names(app):  # noqa: F811
    route = RouteFake(route_answer(intent="out_of_scope"))  # 불리면 범위 밖이 되므로, 안 불려야 한다
    out = wire(app, route, AnswerFake()).post("/chat", json=body(
        uuid.uuid4(), "브리티시 롱헤어 친구들 보여 주세요", tab="cat", suggestionId="search.breed.브리티시 롱헤어")).json()
    assert route.requests == [] and out["intent"] == "search"
    c = out["conditions"]
    assert c["species"] == "cat" and c["breeds"] == ["브리티쉬롱헤어"] and c["breedMode"] == "exact"
    assert [a["breed"] for a in out["animals"]] == ["브리티쉬롱헤어"]


def test_dog_breed_answer_has_notice_guide(app):  # noqa: F811
    answer = AnswerFake(cite="breedinfo.temperament")
    wire(app, RouteFake(route_answer(intent="breed", about_breeds=["말티즈"])), answer).post(
        "/chat", json=body(uuid.uuid4(), "말티즈 성격은?"))
    assert "보호 중인 말티즈 아이가 1마리" in answer.evidence()["breedinfo.notices"]


def test_notice_guide_sentence_only_kept_with_a_missing_field_answer():
    from rebom.serving.chat.answer import verify
    from rebom.serving.chat.evidence import Evidence
    ev = {"breedinfo.temperament": Evidence("breedinfo.temperament", "말티즈 성격: 온순 (출처 국립축산과학원)", "품종 자료",
                                            "국립축산과학원"),
          "breedinfo.life_span": Evidence("breedinfo.life_span", "말티즈 대표 수명: 공개 자료(FCI)에 없음", "품종 자료"),
          "breedinfo.notices": Evidence("breedinfo.notices", "지금 보호 중인 말티즈 아이가 3마리 있음", "품종 자료")}
    guide = {"text": "보호 중인 말티즈가 3마리 있어요.", "evidence": ["breedinfo.notices"]}
    kept, _ = verify({"sentences": [{"text": "온순한 편이에요 (출처 국립축산과학원).", "evidence": ["breedinfo.temperament"]},
                                    guide]}, ev)
    assert [s.text for s in kept] == ["온순한 편이에요 (출처 국립축산과학원)."]  # 자료가 있는 칸에는 안내를 안 붙임
    kept, _ = verify({"sentences": [{"text": "수명은 공개 자료에 없어 알 수 없어요.", "evidence": ["breedinfo.life_span"]},
                                    guide]}, ev)
    assert len(kept) == 2


def test_breed_sentences_get_topic_badges_and_merged_sources():
    """품종 자료 문장마다 주제 배지(12-08). 같은 주제의 두 출처를 한 문장에 합치면 출처 둘 다 남는다."""
    from rebom.serving.chat.answer import verify
    from rebom.serving.chat.evidence import Evidence, topic_of
    ev = {"breedinfo.fife": Evidence("breedinfo.fife", "페르시안 FIFe 인정: 인정 (출처 FIFe)", "품종 자료", "FIFe"),
          "breedinfo.cfa": Evidence("breedinfo.cfa", "페르시안 CFA 인정: 목록에 있음 (출처 CFA)", "품종 자료", "CFA"),
          "breedinfo.scope": Evidence("breedinfo.scope", "페르시안 자료는 품종 일반 정보", "품종 자료")}
    kept, _ = verify({"sentences": [
        {"text": "FIFe 와 CFA 모두 인정한 품종이에요 (출처 FIFe, CFA).", "evidence": ["breedinfo.fife", "breedinfo.cfa"]},
        {"text": "품종 일반 정보예요.", "evidence": ["breedinfo.scope"]}]}, ev)
    assert [(s.text, s.topic) for s in kept] == [("FIFe 와 CFA 모두 인정한 품종이에요 (출처 FIFe, CFA).", "품종 정보"),
                                                 ("품종 일반 정보예요.", "안내")]
    assert topic_of(["b1.breedinfo.coat", "b1.breedinfo.care"]) == "품종 특징"
    assert topic_of(["breedinfo.weight", "breedinfo.scope"]) == "품종 크기"
    assert topic_of(["notice.breed"]) is None


def test_api_sends_topic_only_for_breed_sentences(app):  # noqa: F811
    answer = AnswerFake(cite="breedinfo.temperament")
    out = wire(app, RouteFake(route_answer(intent="breed", about_breeds=["러시안 블루"])), answer).post(
        "/chat", json=body(uuid.uuid4(), "러시안 블루 성격은?", tab="cat")).json()
    assert out["sentences"][0]["label"] == "품종 자료" and out["sentences"][0]["topic"] == "품종 성격"


def test_same_topic_sentences_are_merged_into_one_row_in_topic_order():
    from rebom.serving.chat.answer import verify
    from rebom.serving.chat.evidence import Evidence
    ev = {"breedinfo.coat": Evidence("breedinfo.coat", "페르시안 털: 장모 (출처 FIFe)", "품종 자료", "FIFe"),
          "breedinfo.care": Evidence("breedinfo.care", "페르시안 손질: 빗질 (출처 CFA)", "품종 자료", "CFA"),
          "breedinfo.origin": Evidence("breedinfo.origin", "페르시안 원산지: 이란 (출처 Wikidata)", "품종 자료", "Wikidata")}
    kept, dropped = verify({"sentences": [
        {"text": "털은 길고 부드러운 장모예요 (출처 FIFe).", "evidence": ["breedinfo.coat"]},
        {"text": "이란이 원산지예요 (출처 Wikidata).", "evidence": ["breedinfo.origin"]},
        {"text": "꾸준히 빗질해 줘야 해요 (출처 CFA).", "evidence": ["breedinfo.care"]}]}, ev)
    assert [(s.topic, s.text) for s in kept] == [
        ("원산지", "이란이 원산지예요 (출처 Wikidata)."),
        ("품종 특징", "털은 길고 부드러운 장모예요. 꾸준히 빗질해 줘야 해요 (출처 FIFe, CFA).")]
    assert kept[1].evidence == ("breedinfo.coat", "breedinfo.care") and dropped == 0
