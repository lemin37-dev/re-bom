"""embedding/card_llm: 로컬에서 만든 글 카드 LLM 결과를 Gold 로 옮겨 재사용하는 규칙. 외부 호출 없음."""
from datetime import UTC, datetime

from rebom.common import gold_catalog as gc
from rebom.common.gold_version_registry import canonical_config
from rebom.embedding import card_llm as c

OUT = {"personality": ["사람을 잘 따름"], "appearance": [], "health_level": "good", "health": [], "other": [],
       "rewritten": [], "dropped": [{"text": "칩없음", "reason": "admin"}]}


def test_build_input_masks_phone_and_leading_id_and_skips_empty():
    p = c.build_input("관리번호 12-345 순함 문의 010-1234-5678", "", None, ["순함"])
    assert p == {"특징": "순함 문의 [번호]", "성격 태그": "순함"}


def test_input_hash_ignores_key_order():
    assert c.input_hash({"a": "1", "b": "2"}) == c.input_hash({"b": "2", "a": "1"})


def test_plan_skips_notices_already_in_gold():
    a = c.build_input("순함", None, None, [])
    b = c.build_input("겁많음", None, None, [])
    done = {("1", c.input_hash(a)), ("2", "old-hash")}  # 2번은 글이 바뀌어 해시가 다름 → 다시 부름
    assert c.plan({"1": a, "2": b, "3": {}}, done) == ["2"]  # 3번은 입력이 비어 부르지 않음


def test_check_record_rejects_unmasked_phone_and_wrong_hash():
    good = {"no": "1", "prompt_version": c.PROMPT_LABEL, "input": {"특징": "순함"}, "output": OUT}
    good["input_sha256"] = c.input_hash(good["input"])
    assert c.check_record(good) is None
    phone = {**good, "input": {"특징": "문의 010-1234-5678"}}
    phone["input_sha256"] = c.input_hash(phone["input"])
    assert c.check_record(phone) == "unmasked_phone"
    assert c.check_record({**good, "input_sha256": "x"}) == "input_hash_mismatch"
    assert c.check_record({**good, "prompt_version": "other"}) == "prompt_label_mismatch"


def test_config_is_registrable_and_tracks_prompt():
    cfg = c.config()
    canonical_config(cfg)  # model_id 가 있어야 등록된다
    assert cfg["prompt_sha256"] == c._sha(c.SYSTEM)


def test_gold_rows_match_inference_and_request_keys():
    rec = {"no": "1", "prompt_version": c.PROMPT_LABEL, "input": {"특징": "순함"}, "output": OUT, "model": c.MODEL,
           "cost": 0.0005, "tokens": [900, 120], "ms": 1500, "requested_at": "2026-12-02T05:00:00+00:00"}
    rec["input_sha256"] = c.input_hash(rec["input"])
    ts = datetime(2026, 12, 2, tzinfo=UTC)
    inf = c.inference_row(rec, "text_card@1", "run", ts)
    assert {k: inf[k] for k in gc.INFERENCE_LOG_KEYS} == {
        "subject_type": "animal", "subject_key": "1", "task": "text_card", "version": "text_card@1",
        "input_hash": rec["input_sha256"]}
    assert '"health_level": "good"' in inf["detail"]
    req = c.request_row(rec, "text_card@1", "run", ts)
    assert req["dt"] == "2026-12-02" and req["cost_usd"] == 0.0005 and req["prompt_tokens"] == 900


# ---- 카드 조립 (12-02 팀 확정 형식) -----------------------------------------------------------------------------------

def _out(**kw):
    return {"personality": [], "appearance": [], "health_level": "none", "health": [], "other": [], "rewritten": [],
            "dropped": [], **kw}


def test_card_text_team_format_without_age_and_with_size_last():
    row = {"color_raw": "진갈색", "size": "small", "birth_year": 2021, "health_chk": None, "vaccination_chk": None}
    out = _out(personality=["사람을 좋아함", "활발함"])
    assert c.card_text(row, ["친화적", "활발"], out, 2026) == "털색 진갈색. 성격: 친화적, 활발, 사람을 좋아함. 크기: 소형견."


def test_card_text_health_levels_and_record_without_disease_names():
    row = {"color_raw": "검정색", "size": "medium", "birth_year": 2023, "health_chk": "사상충,파보",
           "vaccination_chk": "광견병"}
    card = c.card_text(row, [], _out(health_level="recovered", health=["심장사상충 치료 완료"]), 2026)
    assert card == "털색 검정색. 건강: 건강 회복(심장사상충 치료 완료), 예방접종(광견병) 받음, 건강검진 받음. 크기: 중형견."
    assert "파보" not in card
    seems = c.card_text({"size": "small"}, [], _out(health_level="seems"), 2026)
    assert seems == "건강: 건강해 보임. 크기: 소형견."


def test_size_phrase_matches_filter_and_marks_this_year():
    assert c.size_phrase("small", 2026, 2026) == "지금은 소형견"
    assert c.size_phrase("large", 2020, 2026) == "대형견"
    assert c.size_phrase(None, 2020, 2026) is None  # 체중 오류로 Silver size 가 비면 크기 말 없음
