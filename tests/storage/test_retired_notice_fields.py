"""2026-11-30 에 정제행에서 뺀 칸: 표에 칸이 남아 있어도 적재·변경 비교가 깨지지 않아야 한다."""
from unittest.mock import Mock

import pyarrow as pa

from rebom.storage.silver.apply_silver_pipeline import NOTICE_KEYS, prepare_arrow
from rebom.storage.silver.prepare_notice_delta import prepare_notice_delta
from rebom.storage.silver.transform_notice import RETIRED_NOTICE_FIELDS, transform_notice
from scripts.storage.rebom_drop_retired_notice_columns import plan_drop

RAW = {
    "desertionNo": "T-RETIRED", "processState": "보호중", "upKindCd": "417000", "upKindNm": "개",
    "weight": "3~5(Kg)", "noticeSdt": "20261111", "colorCd": "갈색", "rfidCd": "1", "endReason": "x",
}


def _table_with_retired_columns(row):
    fields = [pa.field(name, pa.string()) for name in row] + [pa.field(name, pa.string()) for name in sorted(RETIRED_NOTICE_FIELDS)]
    schema = pa.schema([f if f.name != "desertion_no" else pa.field("desertion_no", pa.string(), nullable=False)
                        for f in fields])
    table = Mock()
    table.schema.return_value.as_arrow.return_value = schema
    return table


def test_prepare_arrow_fills_retired_columns_with_null():
    row = {k: (None if v is None else str(v)) for k, v in transform_notice(RAW).items() if not isinstance(v, list)}
    table = _table_with_retired_columns(row)
    out, = prepare_arrow([row], table, NOTICE_KEYS, require_all_fields=True).to_pylist()
    assert all(out[name] is None for name in RETIRED_NOTICE_FIELDS)


def test_existing_row_with_retired_values_is_unchanged():
    new = transform_notice(RAW, source_type="updated")
    old = {**new, "rfid_yn": True, "end_reason_text": "x", "weight_min_kg": 3.0, "weight_max_kg": 5.0,
           "quality_warning": None, "notice_date": new["notice_start_date"], "color_normalized": "갈색",
           "u60_at_notice": False}
    result = prepare_notice_delta({"rows_by_kind": {"updated": [RAW]}}, [old])
    assert result["ready"]
    assert (result["insert_count"], result["update_count"], result["unchanged_count"]) == (0, 0, 1)


def test_plan_drop_only_picks_retired_columns():
    assert plan_drop(["desertion_no", "weight_kg", "notice_date", "rfid_yn"]) == ["notice_date", "rfid_yn"]
    assert plan_drop(["desertion_no", "size"]) == []
