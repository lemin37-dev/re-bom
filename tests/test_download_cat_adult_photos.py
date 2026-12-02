"""scripts/download_cat_adult_photos.py 의 사진 고르기 규칙 시험 (AWS·S3 호출 없음)."""
import importlib.util
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "download_cat_adult_photos", Path(__file__).resolve().parents[1] / "scripts" / "download_cat_adult_photos.py"
)
mod = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(mod)


def _rows():
    rows = [{"desertion_no": f"P{i}", "breed_name_raw": "페르시안", "color_tag": "['흰색계열']"} for i in range(6)]
    rows += [{"desertion_no": f"S{i}", "breed_name_raw": "샴", "color_tag": "['갈색계열']"} for i in range(2)]
    rows += [{"desertion_no": f"K{i}", "breed_name_raw": "한국 고양이", "color_tag": c}
             for i, c in enumerate(["['검정계열']"] * 10 + ["['노랑계열']"] * 10)]
    rows += [{"desertion_no": "X0", "breed_name_raw": "기타", "color_tag": "['기타']"}]
    return rows


def test_pure_breeds_are_capped_per_breed():
    chosen = mod.pick(_rows(), n=30, per_breed=3, seed=1)
    pure = [r for r in chosen if r["breed_name_raw"] not in mod.NOT_PURE]
    assert sum(r["breed_name_raw"] == "페르시안" for r in pure) == 3
    assert sum(r["breed_name_raw"] == "샴" for r in pure) == 2


def test_fills_rest_round_robin_over_color_groups():
    chosen = mod.pick(_rows(), n=9, per_breed=3, seed=1)
    assert len(chosen) == 9
    domestic = [r for r in chosen if r["breed_name_raw"] in mod.NOT_PURE]
    assert {r["color_tag"] for r in domestic} >= {"['검정계열']", "['노랑계열']"}


def test_same_seed_same_result_and_no_duplicates():
    a = mod.pick(_rows(), n=12, per_breed=3, seed=7)
    b = mod.pick(_rows(), n=12, per_breed=3, seed=7)
    assert [r["desertion_no"] for r in a] == [r["desertion_no"] for r in b]
    assert len({r["desertion_no"] for r in a}) == len(a)


def test_n_larger_than_pool_returns_all():
    assert len(mod.pick(_rows(), n=999, per_breed=3, seed=1)) == 3 + 2 + 20 + 1


def _cand(no, year, weight, note=None):
    return {"desertion_no": no, "birth_year": year, "weight_kg": weight, "age_note": note}


def test_eligible_drops_kitten_like_and_used_and_unknown_weight():
    rows = [
        _cand("ok", 2022, 3.0),
        _cand("young-year", 2025, 3.0),          # 출생연도 기준 초과
        _cand("60days", 2023, 3.0, "60일미만"),  # 연도는 옛날인데 60일 미만으로 적힌 공고
        _cand("tiny", 2022, 0.4),                # 연도는 성묘인데 0.4kg
        _cand("noweight", 2022, None),
        _cand("used", 2022, 3.0),
        {"desertion_no": "noyear", "birth_year": None, "weight_kg": 3.0, "age_note": None},
    ]
    kept = mod.eligible(rows, max_birth_year=2024, min_weight=1.5, exclude={"used"})
    assert [r["desertion_no"] for r in kept] == ["ok"]


def test_eligible_keeps_weight_at_threshold():
    kept = mod.eligible([_cand("a", 2020, 1.5), _cand("b", 2020, 1.49)], 2024, 1.5, set())
    assert [r["desertion_no"] for r in kept] == ["a"]
