"""챗봇 보호 현황 질문(stats, 12-09): 지금 보호 중인 아이의 품종·지역별 수를 RDS 집계 그대로 답한다."""
from __future__ import annotations

import uuid

from rebom.serving.chat import stats
from rebom.serving.chat.answer import outside_numbers, verify
from rebom.serving.chat.evidence import Evidence
from tests.test_chat_api import AnswerFake, RouteFake, app, body, route_answer, wire  # noqa: F401 (app fixture)


class CountRepo:
    """breed_counts·region_counts 만 있는 저장소."""
    kinds = {"dog": {"진도견": 410, "푸들": 200, "토이 푸들": 130, "말티즈": 173, "믹스견": 9000},
             "cat": {"한국 고양이": 1890, "믹스묘": 539, "페르시안": 51, "러시안 블루": 16, "기타": 23}}
    similar = {"dog": {"breed.진도견": 1200, "breed.푸들": 800}, "cat": {}}
    regions = {"dog": {"경기": 1785, "경남": 2134, "서울": 112, "세종": 58}, "cat": {"부산": 438, "경기": 525, "세종": 17}}

    def breed_counts(self, species):
        return self.kinds[species], self.similar[species]

    def region_counts(self, species):
        return self.regions[species]


def test_species_from_words_then_tab():
    assert stats.species_of("고양이는 무슨 품종 있어?", "dog", None) == "cat"
    assert stats.species_of("보호중인 강아지 몇 마리야?", "cat", None) == "dog"
    assert stats.species_of("어떤 품종이 제일 많아?", "cat", "dog") == "cat"
    assert stats.species_of("어떤 품종이 제일 많아?", None, None) == "dog"


def test_aspects_from_words():
    assert stats.aspects_of("지금 보호중인 품종은 어떤 게 있어?") == ("breeds",)
    assert stats.aspects_of("어느 지역에 아이들이 많아?") == ("regions",)
    assert stats.aspects_of("서울에는 몇 마리 있어?") == ("regions",)
    assert stats.aspects_of("보호 중인 아이 몇 마리야?") == ("breeds", "regions")
    assert stats.named_sido("광주에는 몇 마리야?") == "전남·광주"


def test_dog_breeds_are_filter_groups_with_mix_separately():
    ev = stats.evidence(CountRepo(), "dog", "지금 보호중인 품종은 어떤 게 있어?")
    assert ev["stats.total"] == "지금 Re:봄에서 보호 중인 강아지: 9,913마리"
    assert ev["stats.breeds"].startswith("보호소가 적은 품종 많은 순: 진도견 410마리, 푸들 330마리, 말티즈 173마리")
    assert "품종이 적힌 아이 913마리" in ev["stats.breeds"]
    assert ev["stats.mix"] == "믹스견(품종을 하나로 적지 않은 아이): 9,000마리"
    assert ev["stats.mix_like"] == "믹스견 중 사진으로 닮은 품종을 본 아이 많은 순: 진도견 닮은 아이 1,200마리, 푸들 닮은 아이 800마리"
    assert "stats.regions" not in ev and "stats.breed_scope" in ev and "stats.scope" in ev


def test_cat_breeds_are_raw_names_and_regions_rank():
    ev = stats.evidence(CountRepo(), "cat", "고양이는 어느 지역에 많아? 서울은?")
    assert ev["stats.total"].endswith("고양이: 2,519마리") and "stats.breeds" not in ev
    assert ev["stats.regions"] == "시·도 많은 순: 경기 525마리, 부산 438마리, 세종 17마리 / 적은 순: 세종 17마리, 부산 438마리"
    assert ev["stats.region_named"] == "서울: 0마리"
    cat = stats.evidence(CountRepo(), "cat", "고양이 품종 뭐 있어?")["stats.breeds"]
    assert cat.startswith("보호소가 적은 품종 많은 순: 한국 고양이 1,890마리, 믹스묘 539마리, 페르시안 51마리")


def test_cards_are_breed_friends_and_region():
    dog = stats.cards(CountRepo(), "dog", "보호 중인 아이 몇 마리야?")
    assert [c.label for c in dog] == ["진도견 친구들 만나기", "푸들 친구들 만나기", "경남 강아지 만나기"]
    assert dog[-1].id == "search.region.경남" and dog[-1].message == "경남에 있는 강아지 보여 주세요"
    cat = stats.cards(CountRepo(), "cat", "고양이 품종 뭐 있어?")  # 믹스묘·기타(품종 미기재)는 품종 카드 없음
    assert [c.label for c in cat] == ["한국 고양이 친구들 만나기", "페르시안 친구들 만나기"]
    assert [c.label for c in stats.cards(CountRepo(), "cat", "서울엔 고양이 몇 마리야?")] == ["서울 고양이 만나기"]


def test_numbers_must_be_in_evidence():
    ev = {k: Evidence(k, v, "보호 현황") for k, v in stats.evidence(CountRepo(), "dog", "몇 마리야?").items()}
    assert not outside_numbers("진도견 410마리, 푸들 330마리가 가장 많아요.", ("stats.breeds",), ev)
    assert not outside_numbers("많은 3곳은 경남, 경기, 서울이에요.", ("stats.regions",), ev)  # 순서를 세는 한 자리 수
    assert outside_numbers("진도견과 푸들을 합치면 740마리예요.", ("stats.breeds",), ev)  # 모델이 더한 수
    assert outside_numbers("전체의 4%가 진도견이에요.", ("stats.breeds",), ev) is False  # 한 자리 비율은 못 막지만
    kept, dropped = verify({"sentences": [{"text": "진도견 410마리가 가장 많아요.", "evidence": ["stats.breeds"]},
                                          {"text": "진도견과 푸들을 합치면 740마리예요.", "evidence": ["stats.breeds"]}]}, ev)
    assert dropped == 1 and kept[0].label == "보호 현황"


def test_stats_turn_answers_counts_and_cards(app):  # noqa: F811
    answer = AnswerFake(cite="stats.total")
    out = wire(app, RouteFake(route_answer(intent="stats")), answer).post(
        "/chat", json=body(uuid.uuid4(), "지금 보호중인 품종은 어떤 게 있어?")).json()
    assert out["intent"] == "stats" and {"stats.total", "stats.breeds", "stats.scope"} <= set(answer.evidence())
    assert out["sentences"][0]["label"] == "보호 현황" and out["animals"] == []
    assert all(s["id"].startswith("search.breed.") for s in out["suggestions"])
