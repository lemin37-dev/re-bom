"""품종 이름 없이 '다른 동물·아이와 지내기 좋은(조심할) 품종'을 묻는 말(breed_fit, 12-10)."""
from __future__ import annotations

import uuid

import pytest

from rebom.serving.chat import breed_fit, breed_info, cat_breed_info
from tests.test_chat_api import AnswerFake, RouteFake, app, body, route_answer, wire  # noqa: F401 (app fixture)


def test_every_quote_is_in_the_breed_data_as_written():
    """표의 구절은 품종 자료 칸 값 안에 글자 그대로 있어야 한다(바꿔 말하지 않음)."""
    for f in breed_fit.FIT:
        table = (cat_breed_info if f.species == "cat" else breed_info).table()["breeds"]
        value = table[f.breed]["fields"][f.field]["value"]
        assert f.quote in value, (f.breed, f.quote)


def test_word_only_matches_are_not_in_the_table():
    """'다른 개'라는 낱말만 겹치는 문장(교배·주름)은 함께 사는 이야기가 아니라 넣지 않는다."""
    breeds = {f.breed for f in breed_fit.FIT}
    assert not {"닥스훈트", "샤페이"} & breeds


@pytest.mark.parametrize("message, tab, want", [
    ("강아지와 합사하기 좋은 고양이들은 어떤게 있어?", "dog", ("cat", ("animals",), "good", "dog")),
    ("아이와 함께 키우기 좋은 강아지 추천해줘", "dog", ("dog", ("kids",), "good", None)),
    ("고양이랑 같이 키울 때 조심해야 할 강아지 품종은?", "dog", ("dog", ("animals",), "caution", "cat")),
    ("합사하기 좋은 품종은?", "cat", ("cat", ("animals",), "good", None)),
    ("아이가 있는 집에 좋은 고양이는?", "dog", ("cat", ("kids",), "good", None)),
])
def test_ask_of_reads_target_axis_and_partner(message, tab, want):
    a = breed_fit.ask_of(message, tab)
    assert a is not None and (a.species, a.axes, a.want, a.partner) == want


@pytest.mark.parametrize("message", [
    "합사 가능한 고양이 보여줘",  # 아이(공고)를 보여 달라는 말은 공고 검색
    "고양이를 키우는데 시츄 괜찮을까?",  # 품종 이름을 말하면 기존 품종 대화
    "이 아이는 고양이랑 잘 지내는 편이야?",  # 보고 있는 아이는 공고 질문
    "조용한 고양이 추천해줘",  # 다른 동물·아이 이야기가 없으면 지금처럼
    "서울 강아지",
    "공고에 소개된 내용 알려줘",  # '소개'의 개는 강아지가 아님
])
def test_ask_of_leaves_other_questions_alone(message):
    assert breed_fit.ask_of(message, "dog") is None


def test_good_cats_with_dogs_quote_source_and_guide(app):  # noqa: F811
    answer = AnswerFake()
    route = RouteFake(route_answer())
    out = wire(app, route, answer).post("/chat", json=body(uuid.uuid4(), "강아지와 합사하기 좋은 고양이들은 어떤게 있어?")).json()
    assert out["intent"] == "breed" and not route.requests and not answer.requests  # 모델을 부르지 않는다
    texts = [s["text"] for s in out["sentences"]]
    assert texts[0].startswith("강아지와 함께 지내기: 잘 지내는 편으로 소개된 품종")
    assert "브리티시 쇼트헤어: “아이·다른 동물과도 잘 지내는 편” (출처 FIFe)" in texts
    assert not any("강아지와 잘 지내" in t for t in texts)  # '다른 동물'을 '강아지'로 바꿔 말하지 않는다
    assert texts[-1].startswith("보호소에 물어보면 좋은 질문:") and "다른 고양이·개" in texts[-1]
    assert [r["label"] for r in out["references"]] == ["FIFe"]
    ids = [s["id"] for s in out["suggestions"]]
    assert ids[0] == "search.fit_notice" and "보여 줘" in out["suggestions"][0]["message"]
    assert not any(i.startswith(breed_fit.ID_PREFIX) for i in ids)  # 고양이에는 경계심이 적은 편 품종이 없다


def test_no_data_says_so_and_offers_notices(app):  # noqa: F811
    out = wire(app, RouteFake(route_answer()), AnswerFake()).post(
        "/chat", json=body(uuid.uuid4(), "강아지랑 키울 때 조심해야 할 고양이 품종은?")).json()
    texts = [s["text"] for s in out["sentences"]]
    assert texts[0] == f"강아지와 함께 지내기: {breed_fit.NONE}"
    assert out["references"] == [] and out["suggestions"][0]["label"] == "공고로 확인하기"


def test_caution_only_when_asked(app):  # noqa: F811
    client = wire(app, RouteFake(route_answer()), AnswerFake())
    good = client.post("/chat", json=body(uuid.uuid4(), "고양이랑 같이 키우기 좋은 강아지는?")).json()
    assert not any("휘펫" in s["text"] for s in good["sentences"])
    bad = client.post("/chat", json=body(uuid.uuid4(), "고양이랑 같이 키울 때 조심해야 할 강아지 품종은?")).json()
    assert any(s["text"].startswith("휘펫: “고양이나, 쥐 및 새가") for s in bad["sentences"])
    assert not any("라브라도" in s["text"] for s in bad["sentences"])


def test_mild_breed_is_a_separate_card(app):  # noqa: F811
    client = wire(app, RouteFake(route_answer()), AnswerFake())
    out = client.post("/chat", json=body(uuid.uuid4(), "다른 개랑 합사하기 좋은 강아지는?")).json()
    assert not any("웰시 코기" in s["text"] for s in out["sentences"])  # '잘 지냄'과 나눈다
    card = next(s for s in out["suggestions"] if s["id"].startswith(breed_fit.ID_PREFIX))
    assert card["label"] == "경계심이 적은 친구들도 확인하기"
    mild = client.post("/chat", json=body(uuid.uuid4(), card["message"], suggestionId=card["id"])).json()
    texts = [s["text"] for s in mild["sentences"]]
    assert "경계심이 적은 편" in texts[0] and any(t.startswith("웰시 코기 펨브로크:") for t in texts)


def test_kids_and_named_breed_paths(app):  # noqa: F811
    out = wire(app, RouteFake(route_answer()), AnswerFake()).post(
        "/chat", json=body(uuid.uuid4(), "아이와 함께 키우기 좋은 강아지 추천해줘")).json()
    texts = [s["text"] for s in out["sentences"]]
    assert texts[0].startswith("아이와 함께 지내기: 잘 지내는 편으로 소개된 품종")
    assert "골든 리트리버: “어린이와 잘 놀며 불필요하게 짖지도 않는다” (출처 국립축산과학원)" in texts
    assert "처음 보는 사람이나 아이" in texts[-1]
    # 품종 이름이 있으면 지금처럼 의도 분류(모델)로 간다
    route = RouteFake(route_answer(intent="breed", about_breeds=["시츄"]))
    wire(app, route, AnswerFake(cite="breedinfo.guide_questions")).post(
        "/chat", json=body(uuid.uuid4(), "고양이를 키우는데 시츄 괜찮을까?"))
    assert route.requests


def test_two_things_together_are_and_and_one_answer(app):  # noqa: F811
    """'강아지와 아이들과 잘 지내는'은 그리고(AND): 둘 다 소개된 품종만, 품종마다 한 줄, 같은 원문은 한 번(12-10)."""
    client = wire(app, RouteFake(route_answer()), AnswerFake())
    out = client.post("/chat", json=body(uuid.uuid4(), "강아지와 아이들과 잘 지내는 고양이들이 궁금해") | {"tab": "cat"}).json()
    texts = [s["text"] for s in out["sentences"]]
    assert texts[0] == "강아지·아이와 함께 지내기: 잘 지내는 편으로 소개된 품종이에요."
    assert texts[1:3] == ["브리티시 쇼트헤어: “아이·다른 동물과도 잘 지내는 편” (출처 FIFe)",
                          "브리티시 롱헤어: “아이·다른 동물과도 잘 지내는 편” (출처 FIFe)"]
    assert sum("함께 지내기:" in t for t in texts) == 1
    assert "다른 고양이·개와" in texts[-1] and "처음 보는 사람이나 아이" in texts[-1]
    assert "강아지·아이와 잘 지낸다고" in out["suggestions"][0]["message"]
    # 강아지: 다른 개 + 아이 둘 다 소개된 품종은 라브라도뿐(골든 리트리버는 아이만이라 빠짐)
    dog = client.post("/chat", json=body(uuid.uuid4(), "다른 개랑 아이들과 잘 지내는 강아지 추천해줘")).json()
    names = [s["text"].split(":")[0] for s in dog["sentences"][1:-2]]
    assert names == ["라브라도 리트리버"]


def test_caution_together_is_or():
    """조심할 품종은 하나라도 조심할 점이 있으면 알린다."""
    a = breed_fit.ask_of("고양이랑 아이가 있는 집에서 조심해야 할 강아지 품종은?", "dog")
    assert a is not None and set(a.axes) == {"animals", "kids"} and a.want == "caution"
    assert [b for b, _ in breed_fit.matched(a)] == ["휘펫", "세인트 버나드"]
