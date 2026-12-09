"""고양이 C1 카드: 털색 말(cat_color)과 카드 조립(cat_card). LLM 은 부르지 않는다."""
import pytest

from rebom.embedding import card_llm, cat_card, cat_color


@pytest.mark.parametrize("raw, pattern, expected", [
    ("레몬색&흰색", None, "치즈(노란색·흰색)"),
    ("기타(흰,노)", None, "치즈(노란색·흰색)"),
    ("기타(치즈냥이)", None, "치즈(노란색)"),
    ("검은색흰색황토색조합", None, "삼색(검정·흰색·황토색)"),
    ("기타(삼색이)", "삼색", "삼색(검정·흰색·노란색)"),
    ("기타(검,노,흰)", None, "삼색(검정·흰색·노란색)"),
    ("기타(고등어)", None, "고등어(줄무늬)"),
    ("기타(흰/고등어)", None, "고등어(줄무늬·흰색)"),
    ("기타(턱시도)", "턱시도", "턱시도(검정·흰색)"),
    ("기타(카오스)", None, "카오스(검정·갈색)"),
    ("흰색/검은색 얼룩무늬", "얼룩", "검정·흰색 얼룩"),
    ("평행·전체·부분줄무늬", "줄무늬", "줄무늬"),
    ("기타(검+흰)", None, "검정·흰색"),   # 검정·흰색만으로 턱시도라 하지 않는다
    ("기타(흰검)", None, "검정·흰색"),    # 순서가 달라도 같은 말
    ("은색/검정색 줄무늬", "줄무늬", "검정·회색 줄무늬"),  # 고등어라 짐작하지 않는다
    ("검은색", None, "검정"),            # '검은'의 '은'을 은색으로 읽지 않는다
    ("호피무늬", "호피", "호피무늬"),
    ("크림색/암갈색 말단", None, "갈색·크림색 포인트"),
    ("기타(믹스)", None, "기타(믹스)"),   # 뭉뚱그린 말은 원문 그대로 (12-08)
    ("기타()", None, "기타"),
    ("혼합", None, "혼합"),
    ("허피스감염", None, None),          # 색이 아닌 말(질병)은 털색이 없는 것
    ("", None, None),
])
def test_color_phrase(raw, pattern, expected):
    assert cat_color.phrase(raw, pattern) == expected


def _out(**kw):
    return card_llm.EMPTY_OUTPUT | kw


def test_card_color_and_personality_only():
    """건강·생김새·특징·접종은 넣지 않는다."""
    row = {"color_raw": "레몬색&흰색", "vaccination_chk": "종합백신", "health_chk": "Y"}
    out = _out(personality=["순함", "사람을 잘 따름", "개냥이"], appearance=["코에 까만 점"],
               health_level="sick", health=["결막염", "호흡기질환"], other=["장난감을 좋아함"])
    assert cat_card.card_text(row, ["순함"], out) == "털색: 치즈(노란색·흰색). 성격: 순함, 사람을 잘 따름, 개냥이."


def test_no_personality_color_only():
    row = {"color_raw": "기타(고등어)", "vaccination_chk": "종합백신"}
    assert cat_card.card_text(row, [], card_llm.EMPTY_OUTPUT) == "털색: 고등어(줄무늬)."
    assert cat_card.card_text(row, [], _out(health_level="good", health=["잘 먹음"])) == "털색: 고등어(줄무늬)."
    assert cat_card.card_text(row, ["겁많음"], _out(personality=["겁이 많음"])) == "털색: 고등어(줄무늬). 성격: 겁많음."


def test_no_weight_or_age_in_card():
    row = {"color_raw": "흰색", "weight_kg": 0.5, "birth_year": 2026, "size": None}
    assert cat_card.card_text(row, ["순함"], card_llm.EMPTY_OUTPUT) == "털색: 흰색. 성격: 순함."


def test_generic_color_kept_as_raw():
    assert cat_card.card_text({"color_raw": "기타(믹스)"}, [], card_llm.EMPTY_OUTPUT) == "털색: 기타(믹스)."
    assert cat_card.card_text({"color_raw": "기타()"}, ["순함"], card_llm.EMPTY_OUTPUT) == "털색: 기타. 성격: 순함."


def test_not_a_color_and_no_personality_is_empty():
    """털색 칸에 질병이 적힌 경우: 털색 줄 없음, 성격도 없으면 빈 카드(글 벡터 없음)."""
    assert cat_card.card_text({"color_raw": "허피스감염"}, [], card_llm.EMPTY_OUTPUT) == ""
    assert cat_card.card_text({"color_raw": "허피스감염"}, ["순함"], card_llm.EMPTY_OUTPUT) == "성격: 순함."


@pytest.mark.parametrize("raw, shown", [
    ("허피스감염", False), ("기타(믹스)", True), ("혼합", True), ("레몬색&흰색", True), (None, True), ("", True),
])
def test_shows_color(raw, shown):
    assert cat_color.shows_color(raw) is shown


def test_cat_prompt_is_separate_version():
    dog, cat = card_llm.config(), cat_card.config()
    assert dog["prompt_label"] == card_llm.PROMPT_LABEL and cat["prompt_label"] == cat_card.PROMPT_LABEL
    assert dog["prompt_sha256"] != cat["prompt_sha256"]
    assert dog["schema_sha256"] == cat["schema_sha256"]  # 출력 모양은 같아 카드 조립·Gold 기록 코드를 같이 쓴다
    rec = {"prompt_version": cat_card.PROMPT_LABEL, "input": {}, "input_sha256": card_llm.input_hash({}),
           "output": card_llm.EMPTY_OUTPUT}
    assert card_llm.check_record(rec, cat_card.CAT) is None
    assert card_llm.check_record(rec) == "prompt_label_mismatch"


# ---- 배치 연결 (@5 = 개 A4 + 고양이 C1) ----------------------------------------------------------------------------

from rebom.embedding import card_template, text_batch, text_version  # noqa: E402


def test_c1_template_is_cat_llm_template():
    spec = card_template.load("C1")
    assert spec.species == "cat" and spec.card_llm == "text_card@2"
    assert card_template.load("A4").species == "dog"


def test_species_filter_split():
    assert text_batch.card_species({"species_name": "개"}) and not text_batch.card_species({"species_name": "고양이"})
    assert text_batch.card_species({"species_name": "고양이"}, "cat") and not text_batch.card_species({"species_name": "개"}, "cat")
    assert text_batch.card_species({}, "cat")  # 종류 칸 없는 고정 예시는 그대로


def test_build_cards_cat_uses_cat_card():
    notices = [
        {"desertion_no": "d1", "status_group": "PROTECTING", "species_name": "개", "color_raw": "흰색", "special_mark": "."},
        {"desertion_no": "k1", "status_group": "PROTECTING", "species_name": "고양이", "color_raw": "레몬색&흰색",
         "special_mark": ".", "vaccination_chk": "종합백신"},
    ]
    versions = {"text_personality": "text_personality@1"}
    inputs = text_batch.card_inputs(notices, [], versions, "cat")
    assert list(inputs) == ["k1"]
    outputs = {("k1", card_llm.input_hash(inputs["k1"])): _out(personality=["개냥이"], health=["결막염"], health_level="sick")}
    cards = text_batch.build_cards(notices, [], [], "C1", versions, outputs)
    assert [(c.notice, c.text, c.template) for c in cards] == [("k1", "털색: 치즈(노란색·흰색). 성격: 개냥이.", "C1")]
    assert cards[0].tag_versions == {"text_card": "text_card@2"}


def test_species_specs_from_config():
    cfg = text_version.runtime_config("A4", {"text_personality": "text_personality@1"}, {"cat": "C1"})
    assert [s.version for s in text_batch.species_specs(cfg)] == ["C1"]
    text_version.check_config(cfg)  # 지금 코드와 같다
    assert text_batch.species_specs({"template_version": "A4"}) == []
    with pytest.raises(ValueError):
        text_batch.species_specs({"template_version": "A4", "species_templates": {"dog": {"template_version": "A4"}}})


def test_a4_config_unchanged_without_species():
    """종별 템플릿을 안 주면 키가 없다 → 등록된 text_embedding@4 지문이 그대로다."""
    cfg = text_version.runtime_config("A4", {"text_personality": "text_personality@1"})
    assert "species_templates" not in cfg


def test_dedupe_same_meaning_as_tag():
    """12-07: 태그와 같은 뜻으로 시작하는 LLM 말을 뺀다 ('경계, 경계심 있음' → '경계')."""
    row = {"color_raw": "흰색"}
    out = _out(personality=["경계심 있음", "겁이 많음", "사람을 좋아함", "순한 편"])
    assert cat_card.card_text(row, ["겁많음", "경계"], out) == "털색: 흰색. 성격: 겁많음, 경계, 사람을 좋아함, 순한 편."
    assert cat_card.card_text(row, ["순함"], out) == "털색: 흰색. 성격: 순함, 경계심 있음, 겁이 많음, 사람을 좋아함."


def test_golden_c1_has_dedupe_example():
    assert "털색: 흰색. 성격: 겁많음, 경계, 사람을 좋아함." in text_version.golden_cards("C1")


def test_api_hides_non_color_for_cats_only():
    """화면: 고양이 털색 칸의 질병 글은 털색·털색 계열로 보이지 않는다. 개와 정상 털색은 그대로."""
    from rebom.serving.schemas import _color_fields
    sick = {"upKindCd": "422400", "colorCd": "허피스감염", "_colorGroups": ["기타"]}
    assert _color_fields(sick) == {"color": None, "color_groups": []}
    mixed = {"upKindCd": "422400", "colorCd": "기타(믹스)", "_colorGroups": ["기타"]}
    assert _color_fields(mixed) == {"color": "기타(믹스)", "color_groups": ["기타"]}
    dog = {"upKindCd": "417000", "colorCd": "블랙탄", "_colorGroups": ["검정계열"]}
    assert _color_fields(dog) == {"color": "블랙탄", "color_groups": ["검정계열"]}


# ---- C2 (12-08: 원문 성격 구절·생김새·건강·특징, 화면 카드는 털색·성격만) -----------------------------------------------

def test_c2_keeps_original_phrases_and_looks_but_head_matches_c1():
    row = {"color_raw": "기타(고등어)"}
    out = _out(tag_phrases=["사람에게 호의적", "호기심 많은 아깽이", "호기심많은"], appearance=["코에 매력적인 까만점"])
    text = cat_card.card_text_c2(row, ["친화적", "호기심"], ["단모", "둥근 눈"], out)
    assert text == ("털색: 고등어(줄무늬). 성격: 친화적, 호기심. 성격 표현: 사람에게 호의적, 호기심 많은 아깽이. "
                    "생김새: 단모, 둥근 눈, 코에 매력적인 까만점.")
    assert text.startswith(cat_card.card_text(row, ["친화적", "호기심"], out)[:-1])  # 화면 카드 칸(털색·성격)은 C1 과 같다


@pytest.mark.parametrize("phrase, same", [
    ("경계심 조금 있음", True), ("겁이 많음", True), ("온순한 성격", True), ("성격이 온순함", True), ("호기심많은", True),
    ("활발한 성격으로 보입니다", True), ("순한 편입니다", True),
    ("사람에게 호의적", False), ("호기심 많은 아깽이", False), ("경계심이 있지만 순한 편", False), ("순하고 착함", False),
])
def test_c2_same_as_tag(phrase, same):
    assert cat_card.same_as_tag(phrase, ["친화적", "호기심", "경계", "겁많음", "순함", "활발"]) is same


def test_c2_health_like_a4_and_photo_tag_yields_to_text():
    row = {"color_raw": "레몬색&흰색", "vaccination_chk": "종합백신", "health_chk": "Y"}
    out = _out(personality=["개냥이"], appearance=["털이 긴 편"], health_level="recovered", health=["허피스"],
               other=["다른 고양이와 잘 지냄"])
    assert cat_card.card_text_c2(row, ["순함"], ["장모", "아몬드형 눈"], out) == (
        "털색: 치즈(노란색·흰색). 성격: 순함, 개냥이. 생김새: 아몬드형 눈, 털이 긴 편. "
        "건강: 건강 회복(허피스), 예방접종(종합백신) 받음, 건강검진 받음. 특징: 다른 고양이와 잘 지냄.")


def test_c2_prompt_and_schema_are_separate_from_c1():
    assert cat_card.CAT2.label == "card-c2-llm-v1" and "tag_phrases" in cat_card.SCHEMA_C2["required"]
    assert "tag_phrases" not in card_llm.SCHEMA["properties"]  # A4·C1 스키마(등록 지문)는 그대로
    assert card_llm.config(cat_card.CAT2)["schema_sha256"] != card_llm.config(cat_card.CAT)["schema_sha256"]
    assert "사람에게 호의적" in cat_card.SYSTEM_C2 and "사람에게 호의적" not in cat_card.SYSTEM


def test_c2_batch_uses_photo_cat_trait_and_records_its_version():
    from rebom.embedding import card_template, text_batch
    spec = card_template.load("C2")
    assert spec.species == "cat" and spec.card_llm == "text_card@3" and "photo_cat_trait" in spec.tag_tasks
    assert text_batch.llm_prompt(spec) is cat_card.CAT2
    versions = {"text_personality": "text_personality@1", "photo_cat_trait": "photo_cat_trait@1"}
    notices = [{"desertion_no": "k1", "status_group": "PROTECTING", "species_name": "고양이", "color_raw": "흰색",
                "special_mark": "코에 점"}]
    photos = [{"desertion_no": "k1", "image_slot": 1, "sha256": "AA", "original_s3_key": "k"}]
    tags = [{"task": "photo_cat_trait", "source": "photo", "subject_type": "photo", "subject_key": "aa",
             "source_hash": "aa", "tag_code": "cat_fur.short", "searchable": True, "version": "photo_cat_trait@1",
             "prompt_version": "cat-trait-vision-v1"}]
    payload = text_batch.card_inputs(notices, tags, versions, "cat")["k1"]
    outputs = {("k1", card_llm.input_hash(payload)): _out(appearance=["코에 점"])}
    cards = text_batch.build_cards(notices, photos, tags, "C2", versions, outputs)
    assert [(c.text, c.template) for c in cards] == [("털색: 흰색. 생김새: 단모, 코에 점.", "C2")]
    assert cards[0].tag_versions == {"photo_cat_trait": "photo_cat_trait@1", "text_card": "text_card@3"}


def test_c2_golden_cards():
    from rebom.embedding import text_version
    cards = text_version.golden_cards("C2")
    assert cards[0] == ("털색: 고등어(줄무늬). 성격: 친화적, 호기심. 성격 표현: 사람에게 호의적, 호기심 많은 아깽이. "
                        "생김새: 단모, 둥근 눈, 코에 매력적인 까만점.")
    assert "성격 표현: 낯선 사람에겐 경계하지만 금방 친해짐." in cards[3] and "경계심 조금 있음" not in cards[3]


def test_registered_tags_are_the_union_of_dog_and_cat_templates():
    # @7 = 개 A4(text_personality) + 고양이 C2(photo_cat_trait). 기본 템플릿 태그만 보면 실행 전에 멈췄다(12-09)
    from rebom.embedding import text_batch, text_version
    cfg = text_version.runtime_config("A4", {"text_personality": "text_personality@1",
                                             "photo_cat_trait": "photo_cat_trait@1"}, {"cat": "C2"})
    assert text_batch.needed_tag_tasks(cfg) == {"text_personality", "photo_cat_trait"} == set(cfg["tag_versions"])
    c1 = text_version.runtime_config("A4", {"text_personality": "text_personality@1"}, {"cat": "C1"})
    assert text_batch.needed_tag_tasks(c1) == {"text_personality"}
