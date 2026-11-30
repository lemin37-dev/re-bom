from rebom.storage.silver.transform_notice import transform_notice


def test_mix_breed():
    result = transform_notice({
        "desertionNo": "TEST-001",
        "kindCd": "000114",
        "kindNm": "믹스견",
        "age": "2026(60일미만)(년생)",
    })
    assert result["is_mix"] is True


def test_other_breed():
    result = transform_notice({
        "desertionNo": "TEST-002",
        "kindCd": "000115",
        "kindNm": "기타",
        "age": "2022(년생)",
    })
    assert result["is_mix"] is True


def test_pure_breed():
    result = transform_notice({
        "desertionNo": "TEST-003",
        "kindCd": "000128",
        "kindNm": "푸들",
        "age": "2021(년생)",
    })
    assert result["is_mix"] is False

import pytest


@pytest.mark.parametrize(
    "weight,expected_weight,expected_size",
    [
        ("10(Kg)", 10.0, "medium"),
        ("10.1(Kg)", 10.1, "medium"),
        ("24.9(Kg)", 24.9, "medium"),
        ("25(Kg)", 25.0, "large"),
        ("1.8~2.0(Kg)", 2.0, "small"),
        ("2500(Kg)", None, None),
    ],
)
def test_weight_kg_and_size(weight, expected_weight, expected_size):
    result = transform_notice({
        "desertionNo": "TEST-WEIGHT",
        "upKindCd": "417000",
        "upKindNm": "\uac1c",
        "weight": weight,
    })
    assert result["weight_kg"] == expected_weight
    assert result["size"] == expected_size


def test_size_not_assigned_to_cat():
    result = transform_notice({
        "desertionNo": "TEST-CAT",
        "upKindCd": "422400",
        "upKindNm": "\uace0\uc591\uc774",
        "weight": "4(Kg)",
    })
    assert result["weight_kg"] == 4.0
    assert result["size"] is None

def test_info_text_without_rfid():
    result = transform_notice({
        "desertionNo": "TEST-INFO",
        "sfeSoci": "친화적",
        "sfeHealth": "건강 양호",
        "specialMark": "사람을 좋아함",
        "rfidCd": "123456789",
    })
    assert result["info_text"] == "친화적 건강 양호 사람을 좋아함"
    assert "rfid_yn" not in result  # 동물등록번호는 있는지도 옮기지 않는다(11/30)


def test_missing_info():
    result = transform_notice({
        "desertionNo": "TEST-EMPTY",
        "sfeSoci": "",
        "sfeHealth": None,
        "specialMark": " ",
        "rfidCd": None,
    })
    assert result["info_text"] is None


def test_notice_start_date_only():
    from datetime import date

    result = transform_notice({
        "desertionNo": "TEST-DATE",
        "noticeSdt": "20261111",
    })
    assert result["notice_start_date"] == date(2026, 11, 11)
    assert "notice_date" not in result


def test_retired_fields_not_in_row():
    from rebom.storage.silver.transform_notice import RETIRED_NOTICE_FIELDS

    result = transform_notice({
        "desertionNo": "TEST-RETIRED",
        "upKindCd": "417000",
        "upKindNm": "\uac1c",
        "weight": "3~5(Kg)",
        "colorCd": "갈색&검정",
        "endReason": "입양",
        "rfidCd": "123",
        "age": "2026(60일미만)(년생)",
    })
    assert not RETIRED_NOTICE_FIELDS & set(result)
    assert result["weight_kg"] == 5.0  # 범위면 큰 값


def test_explicit_grams_converted_to_kg():
    result = transform_notice({
        "desertionNo": "TEST-GRAMS",
        "upKindNm": "\uac1c",
        "upKindCd": "417000",
        "weight": "330g(Kg)",
    })
    assert result["weight_raw"] == "330g(Kg)"
    assert result["weight_kg"] == 0.33
    assert result["weight_parse_status"] == "parsed_grams"
    assert result["size"] == "small"
