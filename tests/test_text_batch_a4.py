"""text_batch A4(card_llm 템플릿) 카드 만들기. LLM·Gold 호출 없음."""
from rebom.embedding import card_llm, text_batch, text_version

ROW = {"desertion_no": "9", "status_group": "PROTECTING", "color_raw": "흰색", "size": "small", "birth_year": 2020,
       "special_mark": "관리번호 1-2 순함 문의 010-1111-2222", "sfe_soci": None, "sfe_health": None,
       "health_chk": None, "vaccination_chk": None, "info_text": None}
VERSIONS = {"text_personality": "text_personality@1"}


def _tags(row, codes):
    return [{"task": "text_personality", "source": "text", "subject_type": "animal", "subject_key": row["desertion_no"],
             "source_hash": text_batch.text_tag_hash(row), "tag_code": c, "searchable": True,
             "version": "text_personality@1", "prompt_version": "text-personality-v1"} for c in codes]


def test_card_inputs_mask_and_include_personality_labels():
    inputs = text_batch.card_inputs([ROW], _tags(ROW, ["personality.gentle"]), VERSIONS)
    assert inputs == {"9": {"특징": "순함 문의 [번호]", "성격 태그": "순함"}}


def test_build_cards_uses_gold_outputs_and_skips_missing():
    tags = _tags(ROW, ["personality.gentle"])
    payload = text_batch.card_inputs([ROW], tags, VERSIONS)["9"]
    out = {"personality": ["얌전함"], "appearance": [], "health_level": "none", "health": [], "other": [],
           "rewritten": [], "dropped": []}
    cards = text_batch.build_cards([ROW], [], tags, "A4", VERSIONS, {("9", card_llm.input_hash(payload)): out}, 2026)
    assert [c.text for c in cards] == ["털색 흰색. 성격: 순함, 얌전함. 크기: 소형견."]
    assert cards[0].tag_versions == {"text_personality": "text_personality@1", "text_card": "text_card@1"}
    assert text_batch.build_cards([ROW], [], tags, "A4", VERSIONS, {}, 2026) == []  # LLM 결과 전이면 카드 없음


def test_a4_golden_cards_are_stable():
    cards = text_version.golden_cards("A4")
    assert cards[0] == "털색 진갈색. 성격: 친화적, 활발, 사람을 좋아함. 건강: 건강 양호, 예방접종(종합백신·광견병) 받음. 크기: 소형견."
    assert len(cards) == 4  # 보호 종료 공고는 카드 없음


def test_a4_cards_skip_cats_but_keep_rows_without_species():
    dog = {**ROW, "desertion_no": "10", "species_name": "개 믹스견"}
    cat = {**ROW, "desertion_no": "11", "species_name": "고양이 한국 고양이"}
    rows = [ROW, dog, cat]
    tags = _tags(ROW, []) + _tags(dog, []) + _tags(cat, [])
    inputs = text_batch.card_inputs(rows, tags, VERSIONS)
    assert sorted(inputs) == ["10", "9"]  # 고양이는 LLM 입력도 만들지 않는다(Haiku 를 부르지 않음)
    out = {"personality": [], "appearance": [], "health_level": "none", "health": [], "other": [],
           "rewritten": [], "dropped": []}
    outputs = {(no, card_llm.input_hash(p)): out for no, p in inputs.items()}
    outputs[("11", card_llm.input_hash(card_llm.build_input(cat["special_mark"], None, None, [])))] = out
    cards = text_batch.build_cards(rows, [], tags, "A4", VERSIONS, outputs, 2026)
    assert sorted(c.notice for c in cards) == ["10", "9"]  # Gold 에 결과가 있어도 고양이 카드는 만들지 않는다
