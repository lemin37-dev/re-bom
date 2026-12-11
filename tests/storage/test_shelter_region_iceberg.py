import pyarrow as pa

from pyiceberg.catalog import load_catalog
from pyiceberg.types import StringType

from rebom.storage.silver import shelter_apply
from rebom.storage.silver.shelter_incremental import prepare_shelter_delta


def test_shelter_region_schema_evolution(tmp_path, monkeypatch):
    catalog = load_catalog(
        "shelter_region_local",
        type="sql",
        uri=f"sqlite:///{(tmp_path / 'catalog.db').as_posix()}",
        warehouse=str(tmp_path / "warehouse"),
    )

    catalog.create_namespace("local")

    schema = pa.schema([
        pa.field("care_reg_no", pa.string(), nullable=False),
        pa.field("care_name", pa.string()),
        pa.field("care_address", pa.string()),
        pa.field("care_tel", pa.string()),
        pa.field("org_name", pa.string()),
    ])

    table = catalog.create_table(
        "local.shelter",
        schema=schema,
    )

    original = {
        "care_reg_no": "001",
        "care_name": "Shelter",
        "care_address": "전라북도 전주시",
        "care_tel": "063-123-4567",
        "org_name": "전주시",
    }

    table.append(
        pa.Table.from_pylist([original], schema=schema)
    )

    assert len(table.schema().fields) == 5

    with table.update_schema() as update:
        update.add_column("sido", StringType())

    table.refresh()

    assert len(table.schema().fields) == 6

    previous = table.scan().to_arrow().to_pylist()

    assert previous[0]["sido"] is None

    raw = [{
        "careRegNo": "001",
        "careNm": "Shelter",
        "careAddr": "전라북도 전주시",
        "careTel": "063-123-4567",
        "orgNm": "전주시",
    }]

    delta = prepare_shelter_delta(raw, previous)

    assert len(delta["update_rows"]) == 1

    monkeypatch.setattr(
        shelter_apply,
        "validate_shelter_table",
        lambda *args, **kwargs: None,
    )

    result = shelter_apply.apply_shelter_delta(
        table,
        delta["delta_rows"],
    )

    assert result["updated"] == 1
    assert result["inserted"] == 0

    stored = table.scan().to_arrow().to_pylist()

    assert len(stored) == 1
    assert stored[0]["sido"] == "전북특별자치도"

    for key, value in original.items():
        assert stored[0][key] == value

    replay = prepare_shelter_delta(raw, stored)

    assert replay["delta_rows"] == []

    second = shelter_apply.apply_shelter_delta(
        table,
        replay["delta_rows"],
    )

    assert second["inserted"] == 0
    assert second["updated"] == 0
    assert second["iceberg_write"] is False

def test_shelter_region_mixed_batch(tmp_path, monkeypatch):
    catalog = load_catalog(
        "shelter_mixed_local",
        type="sql",
        uri=f"sqlite:///{(tmp_path / 'catalog.db').as_posix()}",
        warehouse=str(tmp_path / "warehouse"),
    )

    catalog.create_namespace("local")

    schema = pa.schema([
        pa.field("care_reg_no", pa.string(), nullable=False),
        pa.field("care_name", pa.string()),
        pa.field("care_address", pa.string()),
        pa.field("care_tel", pa.string()),
        pa.field("org_name", pa.string()),
    ])

    table = catalog.create_table("local.shelter", schema=schema)

    def row(key, address):
        return {
            "care_reg_no": key,
            "care_name": "Shelter",
            "care_address": address,
            "care_tel": None,
            "org_name": None,
        }

    original = [
        row("A", "강원도 춘천시"),
        row("B", None),
        row("C", "경기도 수원시"),
    ]

    table.append(pa.Table.from_pylist(original, schema=schema))

    with table.update_schema() as update:
        update.add_column("sido", StringType())

    table.refresh()

    previous = table.scan().to_arrow().to_pylist()

    incoming = [
        {
            "careRegNo": "A",
            "careNm": "Shelter",
            "careAddr": "강원도 춘천시",
        },
        {
            "careRegNo": "B",
            "careNm": "Shelter",
            "careAddr": None,
        },
        {
            "careRegNo": "D",
            "careNm": "Shelter",
            "careAddr": "광주광역시 북구",
        },
    ]

    delta = prepare_shelter_delta(incoming, previous)

    assert len(delta["insert_rows"]) == 1
    assert len(delta["update_rows"]) == 1
    assert delta["unchanged_keys"] == ["B"]
    assert delta["not_observed_keys"] == ["C"]

    monkeypatch.setattr(
        shelter_apply,
        "validate_shelter_table",
        lambda *args, **kwargs: None,
    )

    result = shelter_apply.apply_shelter_delta(
        table, delta["delta_rows"]
    )

    assert result["inserted"] == 1
    assert result["updated"] == 1

    stored = table.scan().to_arrow().to_pylist()
    indexed = {r["care_reg_no"]: r for r in stored}

    assert len(stored) == len(indexed) == 4
    assert indexed["A"]["sido"] == "강원특별자치도"
    assert indexed["B"]["sido"] is None
    assert indexed["C"]["care_address"] == "경기도 수원시"
    assert indexed["D"]["sido"] == "전남광주통합특별시"

    snapshot_id = table.current_snapshot().snapshot_id

    replay = prepare_shelter_delta(incoming, stored)

    assert replay["delta_rows"] == []

    second = shelter_apply.apply_shelter_delta(
        table, replay["delta_rows"]
    )

    assert second["inserted"] == 0
    assert second["updated"] == 0
    assert second["iceberg_write"] is False
    assert table.current_snapshot().snapshot_id == snapshot_id