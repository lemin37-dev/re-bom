from rebom.storage.silver.shelter_incremental import prepare_shelter_delta


def raw(key, name="Shelter", address="Seoul", tel="02-1234-5678", org="Seoul"):
    return {
        "careRegNo": key,
        "careNm": name,
        "careAddr": address,
        "careTel": tel,
        "orgNm": org,
    }


def silver(key):
    return {
        "care_reg_no": key,
        "care_name": "Shelter",
        "care_address": "Seoul",
        "care_tel": "02-1234-5678",
        "org_name": "Seoul",
        "sido": None,
    }


def test_insert():
    result = prepare_shelter_delta([raw("A")], [])
    assert result["insert_rows"] == [silver("A")]


def test_update():
    result = prepare_shelter_delta(
        [raw("A", address="Gyeonggi")],
        [silver("A")],
    )
    assert len(result["update_rows"]) == 1
    assert result["update_rows"][0]["care_address"] == "Gyeonggi"
    assert result["changes"][0]["previous_value"] == "Seoul"


def test_unchanged():
    result = prepare_shelter_delta([raw("A")], [silver("A")])
    assert result["delta_rows"] == []
    assert result["unchanged_keys"] == ["A"]


def test_null_preserves_previous():
    result = prepare_shelter_delta(
        [raw("A", tel=None)],
        [silver("A")],
    )
    assert result["delta_rows"] == []


def test_conflict_preserves_previous():
    result = prepare_shelter_delta(
        [raw("A", tel="111"), raw("A", tel="222")],
        [silver("A")],
    )
    assert result["delta_rows"] == []
    assert len(result["conflicts"]) == 1


def test_new_conflict_withheld():
    result = prepare_shelter_delta(
        [raw("A", tel="111"), raw("A", tel="222")],
        [],
    )
    assert result["insert_rows"][0]["care_tel"] is None


def test_not_observed_preserved():
    result = prepare_shelter_delta(
        [raw("A")],
        [silver("A"), silver("B")],
    )
    assert result["not_observed_keys"] == ["B"]
    assert result["delta_rows"] == []


def test_missing_key():
    result = prepare_shelter_delta([raw(None)], [])
    assert result["delta_rows"] == []
    assert len(result["missing_keys"]) == 1


def test_normalized_region_insert():
    result = prepare_shelter_delta(
        [raw("A", address="전라북도 전주시")],
        [],
    )
    row = result["insert_rows"][0]
    assert row["care_address"] == "전라북도 전주시"
    assert row["sido"] == "전북특별자치도"


def test_region_backfill():
    old = silver("A")
    old["care_address"] = "강원도 춘천시"

    result = prepare_shelter_delta(
        [raw("A", address="강원도 춘천시")],
        [old],
    )
    assert len(result["update_rows"]) == 1
    assert result["update_rows"][0]["sido"] == "강원특별자치도"


def test_region_address_changed():
    old = silver("A")
    old["care_address"] = "경기도 수원시"
    old["sido"] = "경기도"

    result = prepare_shelter_delta(
        [raw("A", address="전라남도 목포시")],
        [old],
    )
    assert result["update_rows"][0]["sido"] == "전남광주통합특별시"


def test_region_address_conflict():
    old = silver("A")
    old["care_address"] = "경기도 수원시"
    old["sido"] = "경기도"

    result = prepare_shelter_delta(
        [
            raw("A", address="전라남도 목포시"),
            raw("A", address="강원도 춘천시"),
        ],
        [old],
    )
    assert result["delta_rows"] == []
    assert len(result["conflicts"]) == 1


def test_region_idempotent():
    incoming = [raw("A", address="광주광역시 북구")]

    first = prepare_shelter_delta(incoming, [])
    second = prepare_shelter_delta(incoming, first["insert_rows"])

    assert second["delta_rows"] == []
    assert second["unchanged_keys"] == ["A"]


def test_new_address_conflict_region_missing():
    result = prepare_shelter_delta(
        [
            raw("A", address="경기도 수원시"),
            raw("A", address="강원도 춘천시"),
        ],
        [],
    )
    assert result["insert_rows"][0]["care_address"] is None
    assert result["insert_rows"][0]["sido"] is None


def test_region_missing_address_preserved():
    old = silver("A")
    old["care_address"] = "강원도 춘천시"
    old["sido"] = "강원특별자치도"

    result = prepare_shelter_delta(
        [raw("A", address=None)],
        [old],
    )
    assert result["delta_rows"] == []