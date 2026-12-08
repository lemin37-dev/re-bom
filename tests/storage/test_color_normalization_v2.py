import pytest

from rebom.storage.cleaning.color import parse_color_tags


@pytest.mark.parametrize("species", ["개", "고양이"])
@pytest.mark.parametrize(
    "raw, expected",
    [
        ("갈검흰", ["갈색계열", "검정계열", "흰색계열"]),
        ("흑백", ["검정계열", "흰색계열"]),
        ("갈흰", ["갈색계열", "흰색계열"]),
        ("검흰", ["검정계열", "흰색계열"]),
        ("블랙", ["검정계열"]),
        ("초코", ["갈색계열"]),
        ("브라운", ["갈색계열"]),
        ("실버", ["회색계열"]),
        ("골드", ["노랑계열"]),
        ("황색", ["노랑계열"]),
        ("백색", ["흰색계열"]),
        ("기타(갈/검/흰)", ["갈색계열", "검정계열", "흰색계열"]),
    ],
)
def test_common_color_aliases(species, raw, expected):
    tags, pattern = parse_color_tags(raw, species)

    assert set(tags or []) == set(expected)
    assert pattern is None


@pytest.mark.parametrize(
    "species, raw, expected, pattern",
    [
        ("개", "삼색", ["기타"], "삼색"),
        ("고양이", "삼색", ["흰색계열", "검정계열", "노랑계열"], "삼색"),
        ("고양이", "고등어", ["기타"], "줄무늬"),
        ("고양이", "치즈태비", ["노랑계열"], "줄무늬"),
        ("개", "호피", ["노랑계열"], "호피"),
        ("개", "믹스", ["기타"], None),
        ("개", "갈기", ["기타"], None),
        ("개", "백구", ["기타"], None),
        ("고양이", None, None, None),
        ("개", "", None, None),
    ],
)
def test_species_color_rules(species, raw, expected, pattern):
    tags, actual_pattern = parse_color_tags(raw, species)

    if expected is None:
        assert tags is None
    else:
        assert set(tags or []) == set(expected)

    assert actual_pattern == pattern

@pytest.mark.parametrize(
    "raw, expected, pattern",
    [
        ("하얀바탕에 한가지색 또는 두가지색의 명확한 반점",
         ["흰색계열"], "반점"),
        ("연갈", ["갈색계열"], None),
        ("갈검색", ["갈색계열", "검정계열"], None),
        ("황검색", ["노랑계열", "검정계열"], None),
        ("밤색", ["갈색계열"], None),
        ("은색", ["회색계열"], None),
        ("흐린 쥐색", ["회색계열"], None),
        ("재색", ["회색계열"], None),
        ("우윳빛깔", ["흰색계열"], None),
        ("햐양", ["흰색계열"], None),
        ("베잊색", ["갈색계열"], None),
        ("이이보리", ["흰색계열"], None),
        ("점박이", ["기타"], "반점"),
        ("검백색", ["검정계열", "흰색계열"], None),
        ("갈색검흰", ["갈색계열", "검정계열", "흰색계열"], None),
        ("흑갈색", ["갈색계열"], None),
        ("검정색", ["검정계열"], None),
        ("갈기", ["기타"], None),
        ("백구", ["기타"], None),
        ("회복중", ["기타"], None),
        ("노령", ["기타"], None),
        ("갈색빛", ["갈색계열"], None),
    ],
)
@pytest.mark.parametrize("species", ["개", "고양이"])
def test_extended_color_normalization(raw, expected, pattern, species):
    tags, actual_pattern = parse_color_tags(raw, species)

    assert set(tags or []) == set(expected)
    assert actual_pattern == pattern

@pytest.mark.parametrize("species", ["개", "고양이"])
@pytest.mark.parametrize(
    "raw, expected",
    [
        ("검색", ["기타"]),
        ("검색중", ["기타"]),
        ("검색불가", ["기타"]),
        ("갈검색", ["갈색계열", "검정계열"]),
        ("황검색", ["노랑계열", "검정계열"]),
        ("기타(흰.검색)", ["흰색계열", "검정계열"]),
        ("기타(흰갈검색)", ["흰색계열", "갈색계열", "검정계열"]),
        ("붉은색", ["기타"]),
        ("옅은색", ["기타"]),
        ("등쪽은 어둡고 얼굴과 다리쪽은 옅은색", ["기타"]),
        ("은색", ["회색계열"]),
        ("은색&흰색", ["회색계열", "흰색계열"]),
        ("검정색은색", ["검정계열", "회색계열"]),
        ("흰색아님", ["기타"]),
        ("검정색아님", ["기타"]),
        ("황갈", ["갈색계열"]),
        ("황갈색", ["갈색계열"]),
        ("황갈/검정", ["갈색계열", "검정계열"]),
        ("옅은 황색", ["노랑계열"]),
        ("갈검흰", ["갈색계열", "검정계열", "흰색계열"]),
    ],
)
def test_color_false_positive(raw, expected, species):
    tags, _ = parse_color_tags(raw, species)
    assert set(tags or []) == set(expected)
