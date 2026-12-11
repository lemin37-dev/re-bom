"""고양이 사진 질문지(cat-v4): 답 읽기, 2회 일치 판정, 질문 문구. 실제 호출 없음."""
import pytest

from rebom.tagging import cat_trait_tags as ct


def ans(fur="장모", eyes="둥근 눈", kitten="아니오"):
    return ct.parse_answer({"fur": {"evidence": "e", "value": fur}, "eyes": {"evidence": "e", "value": eyes},
                            "kitten": kitten})


def test_parse_answer_reads_json_text_and_trims():
    a = ct.parse_answer('{"fur": {"evidence": " 길다 ", "value": "단모 "}, '
                        '"eyes": {"evidence": "크다", "value": "아몬드형"}, "kitten": "예"}')
    assert a.to_dict() == {"fur": "단모", "fur_evidence": "길다", "eyes": "아몬드형", "eyes_evidence": "크다",
                           "kitten": "예"}


@pytest.mark.parametrize("over", [{"fur": "중장모"}, {"eyes": "둥글함"}, {"kitten": "아마"}, {"fur": ""}])
def test_parse_answer_rejects_values_outside_options(over):
    with pytest.raises(ValueError):
        ans(**over)


@pytest.mark.parametrize("fur, eyes, expected", [
    ("장모", "둥근 눈", ["cat_fur.long", "cat_eye.round"]),
    ("단모", "아몬드형", ["cat_fur.short", "cat_eye.almond"]),
    ("애매함", "애매함", []),
    ("판단 어려움", "안 보임", []),
])
def test_two_agreeing_runs_tag_only_the_four_values(fur, eyes, expected):
    assert ct.decide_tags([ans(fur, eyes), ans(fur, eyes)]) == expected


def test_disagreement_drops_only_that_axis():
    assert ct.decide_tags([ans("장모", "둥근 눈"), ans("단모", "둥근 눈")]) == ["cat_eye.round"]
    assert ct.decide_tags([ans("장모", "둥근 눈"), ans("장모", "아몬드형")]) == ["cat_fur.long"]


def test_kitten_is_never_a_tag_and_one_run_is_not_enough():
    assert ct.decide_tags([ans("애매함", "안 보임", "예"), ans("애매함", "안 보임", "예")]) == []
    assert ct.decide_tags([ans("장모", "둥근 눈", "예"), ans("장모", "둥근 눈", "아니오")]) == [
        "cat_fur.long", "cat_eye.round"]
    assert ct.decide_tags([ans()]) == []


def test_prompt_is_cat_v4_and_never_the_dog_questionnaire():
    assert "1단계 (가장 중요) 눈이 얼마나 열려 있는가" in ct.USER_PROMPT
    assert "새끼 고양이의 부스스한 솜털은 장모가 아닙니다." in ct.USER_PROMPT
    assert "유기묘" in ct.SYSTEM_PROMPT and "유기견" not in ct.SYSTEM_PROMPT
    schema = ct.response_schema()
    assert schema["propertyOrdering"] == ["fur", "eyes", "kitten"]
    assert schema["properties"]["fur"]["propertyOrdering"] == ["evidence", "value"]
    assert schema["properties"]["eyes"]["properties"]["value"]["enum"] == ["둥근 눈", "아몬드형", "애매함", "안 보임"]
