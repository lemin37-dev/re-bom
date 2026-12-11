"""검색 결합·임계치(serving/ranking.py). 값은 docs/search_threshold_v0.2_20261201.md 의 결정과 같아야 한다."""
from __future__ import annotations

import pytest

from rebom.serving import ranking


@pytest.fixture
def no_fill(monkeypatch):
    """최소 20건 채우기를 끈다 (임계치만 보는 테스트)."""
    monkeypatch.setattr(ranking, "MIN_MAIN", 0)


def test_decided_values():
    assert (ranking.TEXT_WEIGHT, ranking.IMAGE_WEIGHT) == (0.4, 0.6)
    assert ranking.Z_TEXT == (0.6662, 0.0522) and ranking.Z_IMAGE == (0.7322, 0.0605)
    assert ranking.TEXT_BELOW_TOP == 0.03 and ranking.FUSED_BELOW_TOP == 0.03 and ranking.MORE_BAND == 0.03
    assert ranking.MIN_MAIN == 20 and ranking.MAX_MAIN == 500 and ranking.MAX_MORE == 500
    assert ranking.NEG_ALPHA == 0.3


def test_text_threshold_follows_the_top_similarity(no_fill):
    rows = [("a", 0.70, None), ("b", 0.78, None), ("c", 0.75, None), ("d", 0.72, None), ("e", None, None)]
    out = ranking.rank(rows, "text")
    assert [(r.no, r.tier) for r in out] == [("b", "main"), ("c", "main"), ("d", "more")]  # 0.75 = 0.78−0.03, 0.72 = 하한
    assert ranking.rank([("a", None, None)], "text") == []


def test_fused_uses_z_sum_order_and_relative_base_threshold(no_fill):
    rows = [("a", 0.80, 0.75), ("b", 0.75, 0.95), ("c", 0.70, 0.80), ("d", 0.70, 0.70)]
    out = ranking.rank(rows, "fused")
    # 기준 = 0.4×글 + 0.6×사진: a 0.77 · b 0.87 · c 0.76 · d 0.70 → 최고 0.87, 기본 ≥ 0.84, 더보기 ≥ 0.81
    assert [(r.no, r.tier) for r in out] == [("b", "main")]
    assert out[0].base == pytest.approx(0.87) and out[0].score == pytest.approx(ranking.z_sum(0.75, 0.95))


def test_fused_base_uses_only_available_similarity():
    assert ranking.base_similarity(0.8, None) == pytest.approx(0.8)
    assert ranking.base_similarity(None, 0.9) == pytest.approx(0.9)
    assert ranking.base_similarity(None, None) is None
    assert ranking.z_sum(None, None) == 0


def test_fewer_than_min_main_fills_from_more_by_base(monkeypatch):
    """기본 노출이 MIN_MAIN 보다 적으면 더보기에서 기준 유사도 순으로 올린다(filled)."""
    monkeypatch.setattr(ranking, "MIN_MAIN", 3)
    rows = [("a", 0.80, None), ("b", 0.765, None), ("c", 0.755, None), ("d", 0.745, None)]  # main ≥ 0.77: a
    out = ranking.rank(rows, "text")
    assert [(r.no, r.tier, r.filled) for r in out] == [
        ("a", "main", False), ("b", "main", True), ("c", "main", True), ("d", "more", False)]


def test_negative_terms_lower_text_score_without_removing():
    """부정: 글 점수 = 글 유사도 − 0.3 × 제외 말 유사도. 공고는 빠지지 않고 순위만 내려간다."""
    rows = [("skin", 0.80, None), ("clean", 0.78, None)]
    out = ranking.rank(rows, "text", neg={"skin": 0.40, "clean": 0.20})  # skin 0.68 · clean 0.72
    assert [r.no for r in out] == ["clean", "skin"]
    assert out[0].text == pytest.approx(0.78 - 0.3 * 0.20) and out[1].text == pytest.approx(0.80 - 0.3 * 0.40)
    assert ranking.text_score(0.8, None) == 0.8


def test_cap_keeps_main_then_more_up_to_limits(monkeypatch, no_fill):
    monkeypatch.setattr(ranking, "MAX_MAIN", 2)
    monkeypatch.setattr(ranking, "MAX_MORE", 1)
    rows = [(str(i), 0.80 - i * 0.005, None) for i in range(10)]  # 최고 0.80 → main ≥ 0.77, more ≥ 0.74
    out = ranking.cap(ranking.rank(rows, "text"))
    assert [(r.no, r.tier) for r in out] == [("0", "main"), ("1", "main"), ("7", "more")]
