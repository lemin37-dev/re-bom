"""검색 결합·임계치(serving/ranking.py). 값은 docs/search_threshold_v0.1_20261128.md 의 결정과 같아야 한다."""
from __future__ import annotations

import pytest

from rebom.serving import ranking


def test_decided_values():
    assert (ranking.TEXT_WEIGHT, ranking.IMAGE_WEIGHT) == (0.7, 0.3)
    assert ranking.Z_TEXT == (0.6662, 0.0522) and ranking.Z_IMAGE == (0.7322, 0.0605)
    assert ranking.FUSED_THRESHOLD == 0.75 and ranking.TEXT_BELOW_TOP == 0.03 and ranking.MORE_BAND == 0.03
    assert ranking.MAX_MAIN == 500 and ranking.MAX_MORE == 500


def test_text_threshold_follows_the_top_similarity():
    rows = [("a", 0.70, None), ("b", 0.78, None), ("c", 0.75, None), ("d", 0.72, None), ("e", None, None)]
    out = ranking.rank(rows, "text")
    assert [(r.no, r.tier) for r in out] == [("b", "main"), ("c", "main"), ("d", "more")]  # 0.75 = 0.78−0.03, 0.72 = 하한
    assert ranking.rank([("a", None, None)], "text") == []


def test_fused_uses_z_sum_order_and_base_threshold():
    rows = [("a", 0.80, 0.75), ("b", 0.75, 0.95), ("c", 0.70, 0.80), ("d", 0.70, 0.70)]
    out = ranking.rank(rows, "fused")
    assert [(r.no, r.tier) for r in out] == [("b", "main"), ("a", "main"), ("c", "more")]  # d 는 기준 0.70 → 빠짐
    assert out[0].base == pytest.approx(0.81) and out[0].score == pytest.approx(ranking.z_sum(0.75, 0.95))


def test_fused_base_uses_only_available_similarity():
    assert ranking.base_similarity(0.8, None) == pytest.approx(0.8)
    assert ranking.base_similarity(None, 0.9) == pytest.approx(0.9)
    assert ranking.base_similarity(None, None) is None
    assert ranking.z_sum(None, None) == 0


def test_cap_keeps_main_then_more_up_to_limits(monkeypatch):
    monkeypatch.setattr(ranking, "MAX_MAIN", 2)
    monkeypatch.setattr(ranking, "MAX_MORE", 1)
    rows = [(str(i), 0.80 - i * 0.005, None) for i in range(10)]  # 최고 0.80 → main ≥ 0.77, more ≥ 0.74
    out = ranking.cap(ranking.rank(rows, "text"))
    assert [(r.no, r.tier) for r in out] == [("0", "main"), ("1", "main"), ("7", "more")]
