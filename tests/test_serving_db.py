"""검색 API db 모드를 실제 PostgreSQL 에 돌려 본다. REBOM_TEST_PG_DSN 이 있을 때만 돈다.

⚠ 그 DB 의 public 스키마를 지우고 다시 만든다(test_serving_sync_db.py 와 같음). 운영 DB 를 넣지 말 것.
"""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

psycopg = pytest.importorskip("psycopg")
from fastapi.testclient import TestClient  # noqa: E402

from rebom.common.config import DataMode, Settings  # noqa: E402
from rebom.serving import db_repository  # noqa: E402
from rebom.serving.app import create_app  # noqa: E402

DSN = os.environ.get("REBOM_TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="REBOM_TEST_PG_DSN 없음")
MIGRATIONS = Path(__file__).resolve().parents[1] / "db" / "migrations"
TODAY = date(2026, 11, 25)


def _notice(no, **kw):
    base = {"desertion_no": no, "notice_no": f"N-{no}", "status_group": "PROTECTING", "process_state_raw": "보호중",
            "species_code": "417000", "species_name": "개", "breed_name_raw": "믹스견", "breed_full_name_raw": "[개] 믹스견",
            "sex_code": "F", "neuter_code": "Y", "birth_year": 2023, "weight_raw": "5(Kg)", "weight_kg": 5,
            "color_raw": "갈색", "special_mark": "온순함", "happen_date": date(2026, 11, 20), "happen_place": "공원",
            "org_name": "서울특별시 마포구", "notice_start_date": date(2026, 11, 20), "notice_end_date": date(2026, 11, 30),
            "care_reg_no": "311", "care_name": "마포 보호소", "care_tel": "02-000", "care_address": "서울특별시 마포구 1",
            "content_hash": "a" * 64}
    base.update(kw)
    return base


@pytest.fixture()
def client():
    c = psycopg.connect(DSN, autocommit=True)
    c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public; CREATE DOMAIN vector AS text")
    for name in ("003_service_tables.sql", "004_vector_tables_v01.sql", "005_schema_migrations.sql",
                 "006_embedding_drop_config_columns.sql", "007_image_embedding_drop_photo_run_id.sql",
                 "010_vector_drop_trace_columns.sql"):
        c.execute((MIGRATIONS / name).read_text(encoding="utf-8").replace("vector(768)", "vector"))
    now = datetime.now(timezone.utc)
    rows = [
        _notice("1001"),
        _notice("1002", sex_code="M", birth_year=2016, weight_kg=12, happen_date=date(2026, 11, 22),
                special_mark="겁이 많음", care_reg_no="411", care_name="수원 보호소", care_address="경기도 수원시 2",
                org_name="경기도 수원시"),
        _notice("1003", species_code="422400", species_name="고양이", happen_date=date(2026, 11, 21),
                notice_end_date=date(2026, 11, 24)),  # 공고 기간이 끝난 보호중 → 입양 가능
        # 종료 뒤 30일 안: 보임 / 지남: 안 보임
        _notice("1004", status_group="CLOSED", process_state_raw="종료(입양)", closed_transition_at=now - timedelta(days=3),
                visible_until=now + timedelta(days=27), happen_date=date(2026, 11, 1)),
        _notice("1005", status_group="CLOSED", process_state_raw="종료(입양)", closed_transition_at=now - timedelta(days=40),
                visible_until=now - timedelta(days=10)),
    ]
    cols = list(rows[0]) + ["closed_transition_at", "visible_until"]
    with c.cursor() as cur:
        cur.executemany(f"INSERT INTO service_notice ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})",
                        [tuple(r.get(k) for k in cols) for r in rows])
        cur.executemany("INSERT INTO service_notice_photo (desertion_no, image_slot, sha256, photo_version, serving_s3_key, "
                        "thumb_s3_key) VALUES (%s, %s, %s, 1, %s, %s)",
                        [("1001", 2, "b" * 64, "images/1001/2.webp", None),
                         ("1001", 1, "a" * 64, "images/1001/1.webp", "images/1001/1_thumb.webp")])
        cur.executemany("INSERT INTO service_notice_tag (desertion_no, subject_type, subject_key, task, tag_code, tag_label, "
                        "version, source, searchable, displayable) VALUES (%s, 'photo', %s, 'photo_trait', %s, %s, "
                        "'photo_trait@1', 'photo', %s, true)",
                        [("1001", "a" * 64, "ear.drop", "늘어진 귀", True), ("1001", "a" * 64, "fur.fluffy", "복슬복슬", True),
                         ("1002", "c" * 64, "fur.short", "짧은 털", True), ("1002", "c" * 64, "eye.round", "둥근 눈매", False)])
    c.close()
    app = create_app(Settings(data_mode=DataMode.DB, db_dsn=DSN, image_base_url="https://cdn.example", _env_file=None))
    app.state.repo._today = lambda: TODAY
    yield TestClient(app)


def ids(body):
    return [i["desertionNo"] for i in body["items"]]


def test_visible_rows_and_health(client):
    assert client.get("/health").json() == {"status": "ok", "dataMode": "db", "animalCount": 4}
    body = client.get("/animals").json()
    assert body["total"] == 4 and ids(body) == ["1002", "1003", "1001", "1004"]  # 발견일 최신순, 30일 지난 종료 제외


def test_summary_fields_from_clean_columns(client):
    item = next(i for i in client.get("/animals").json()["items"] if i["desertionNo"] == "1001")
    assert item["photos"] == ["https://cdn.example/images/1001/1.webp", "https://cdn.example/images/1001/2.webp"]
    assert item["thumbnail"] == "https://cdn.example/images/1001/1_thumb.webp"
    assert (item["ageYears"], item["ageLabel"], item["weightKg"], item["isProtected"]) == (3, "3살", 5.0, True)
    assert (item["birthYear"], item["size"]) == (2023, "small")
    assert item["happenDate"] == "20261120" and item["shelter"]["sido"] == "서울특별시"
    assert [t["code"] for t in item["photoTags"]] == ["fur.fluffy", "ear.drop"]
    assert not any("owner" in k.lower() for k in item)


def test_filters(client):
    get = lambda **p: ids(client.get("/animals", params=p).json())  # noqa: E731
    assert get(species="cat") == ["1003"]
    assert get(state="ended") == ["1004"]
    assert get(state="available") == ["1003"]  # 보호중 + 공고 종료일(11-24)이 오늘(11-25) 전
    assert get(state="protect", sex="M") == ["1002"]
    assert get(region="경기") == ["1002"]
    assert get(shelter="311", state="protect") == ["1003", "1001"]
    assert get(q="겁이 온순") == ["1002", "1003", "1001", "1004"]
    assert get(q="겁이") == ["1002"]
    assert get(age_min=5) == ["1002"]
    assert get(weight_lt=10) == ["1003", "1001", "1004"]
    assert get(sort="notice_end", species="dog") == ["1001", "1002", "1004"]


def test_tags_rank_not_filter(client):
    body = client.get("/animals", params={"tags": "ear.drop,fur.fluffy", "species": "dog"}).json()
    # 1001 모두 맞음, 1004 태그 없음(unknown), 1002 털 반대(짧은 털)라 빠짐
    assert ids(body) == ["1001", "1004"] and body["matched"] == 1 and body["total"] == 2
    assert body["items"][0]["tagMatch"] == "all"
    counts = {t["code"]: t["count"] for c in client.get("/tags").json()["categories"] for t in c["tags"]}
    assert counts["ear.drop"] == 1 and counts["fur.short"] == 1 and counts["eye.round"] == 0  # searchable 만


def test_detail_shelters_and_missing(client):
    d = client.get("/animals/1004").json()
    assert d["isProtected"] is False and d["state"] == "종료(입양)"
    assert client.get("/animals/1005").status_code == 404  # 보관 기간 지난 종료 공고
    shelters = client.get("/shelters").json()["items"]
    assert [(s["regNo"], s["animalCount"]) for s in shelters] == [("311", 2), ("411", 1)]


def test_reconnects_after_connection_drop(client):
    repo = client.app.state.repo
    client.get("/health")
    repo._conn.close()
    assert client.get("/health").json()["animalCount"] == 4


def test_age_of():
    assert db_repository.age_of(2026, TODAY) == 0 and db_repository.age_of(None, TODAY) is None


def test_places_and_several_shelters(client):
    places = client.get("/animals/places", params={"state": "protect"}).json()
    assert places["total"] == client.get("/animals", params={"state": "protect"}).json()["total"]
    regs = ",".join(p["regNo"] for p in places["items"])
    assert client.get("/animals", params={"state": "protect", "shelter": regs}).json()["total"] == places["total"]


def test_breed_similar_and_neuter(client):
    rows = [_notice("2001", breed_name_raw="토이 푸들", is_mix=False),
            _notice("2002", breed_name_raw="믹스견", is_mix=True, neuter_code="N"),
            _notice("2003", breed_name_raw="진도견", is_mix=False)]
    cols = list(rows[0])
    with psycopg.connect(DSN, autocommit=True) as c, c.cursor() as cur:
        cur.executemany(f"INSERT INTO service_notice ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})",
                        [tuple(r[k] for k in cols) for r in rows])
        cur.executemany("INSERT INTO service_notice_tag (desertion_no, subject_type, subject_key, task, tag_code, tag_label, "
                        "version, source, searchable, displayable) VALUES (%s, 'photo', %s, 'photo_breed', 'breed.푸들', "
                        "'푸들', 'photo_breed@1', 'photo', true, false)",
                        [("2002", "d" * 64), ("2003", "e" * 64)])
    get = lambda **p: set(ids(client.get("/animals", params={"species": "dog", **p}).json()))  # noqa: E731
    assert get(breed="푸들") == {"2001"}  # 토이 푸들도 푸들 계열
    assert get(breed="푸들", with_similar="true") == {"2001", "2002"}  # 순종 진도견의 푸들 태그는 닮은 믹스견이 아니다
    assert get(neuter="N") == {"2002"}
    poodle = next(b for b in client.get("/breeds", params={"species": "dog"}).json()["breeds"] if b["name"] == "푸들")
    assert (poodle["count"], poodle["similarCount"]) == (1, 1)


def test_region_short_name_and_counts(client):
    with psycopg.connect(DSN, autocommit=True) as c:
        c.execute("UPDATE service_notice SET care_address = '충청남도 천안시 1', org_name = '충청남도 천안시' "
                  "WHERE desertion_no = '1002'")
    assert ids(client.get("/animals", params={"region": "충남"}).json()) == ["1002"]
    counts = {r["name"]: r["count"] for r in client.get("/regions", params={"species": "dog"}).json()["regions"]}
    assert (counts["충남"], counts["서울"], counts["경기"]) == (1, 1, 0)  # 1004 는 종료라 세지 않는다


def test_region_filter_uses_care_sido_first(client):
    with psycopg.connect(DSN, autocommit=True) as c:
        c.execute((MIGRATIONS / "014_service_notice_care_sido.sql").read_text(encoding="utf-8"))
        c.execute("UPDATE service_notice SET care_address = '광주광역시 북구 1', care_sido = NULL WHERE desertion_no = '1002'")
        c.execute("UPDATE service_notice SET care_sido = '경기도' WHERE desertion_no = '1001'")
    assert ids(client.get("/animals", params={"region": "전남·광주"}).json()) == ["1002"]  # 옛 이름 주소도 읽는다
    assert "1001" in ids(client.get("/animals", params={"region": "경기"}).json())  # 주소보다 care_sido 가 먼저
    counts = {r["name"]: r["count"] for r in client.get("/regions", params={"species": "dog"}).json()["regions"]}
    assert counts["전남·광주"] == 1 and counts["경기"] >= 1


def test_color_sub_filter_keeps_unknown(client):
    with psycopg.connect(DSN, autocommit=True) as c:
        c.execute("UPDATE service_notice SET color_tag = ARRAY['갈색계열'] WHERE desertion_no = '1001'")
        c.execute("UPDATE service_notice SET color_tag = ARRAY['흰색계열', '검정계열'] WHERE desertion_no = '1002'")
    got = set(ids(client.get("/animals", params={"species": "dog", "state": "protect", "color": "흰색계열"}).json()))
    assert got == {"1002"}  # 1001 은 갈색이라 빠짐
    got = set(ids(client.get("/animals", params={"species": "cat", "color": "흰색계열"}).json()))
    assert got == {"1003"}  # 털색 정보가 없는 아이는 남김
    items = {i["desertionNo"]: i for i in client.get("/animals", params={"size": 100}).json()["items"]}
    assert items["1002"]["colorGroups"] == ["흰색계열", "검정계열"]  # 카드의 털색 계열 칩 = RDS color_tag
    assert items["1003"]["colorGroups"] == []


def test_intro_is_active_card_text_after_011(client):
    """한 줄 소개(intro) = 활성 글 임베딩 버전의 카드 본문. 011 적용 전·카드 없는 공고·다른 버전은 null."""
    assert all(i["intro"] is None for i in client.get("/animals").json()["items"])  # 011 전: 칸이 없어도 그대로 돈다
    c = psycopg.connect(DSN, autocommit=True)
    c.execute((MIGRATIONS / "011_text_embedding_card_text.sql").read_text(encoding="utf-8"))
    c.execute("INSERT INTO active_version (task, version, config_hash, activated_by) "
              "VALUES ('text_embedding', 'text_embedding@4', %s, 'test')", ["d" * 64])
    c.cursor().executemany("INSERT INTO text_embedding (desertion_no, version, text_sha256, embedding, card_text) "
                  "VALUES (%s, %s, %s, '[0.1]', %s)",
                  [("1001", "text_embedding@4", "e" * 64, "털색 갈색. 성격: 순함. 크기: 소형견."),
                   ("1002", "text_embedding@3", "f" * 64, "옛 버전 카드")])
    c.close()
    client.app.state.repo._card_text = None  # 칸 확인을 다시 하게
    items = {i["desertionNo"]: i for i in client.get("/animals").json()["items"]}
    assert items["1001"]["intro"] == "털색 갈색. 성격: 순함. 크기: 소형견."
    assert items["1001"]["specialMark"] == "온순함"  # 원문은 그대로 둔다
    assert items["1002"]["intro"] is None and items["1003"]["intro"] is None  # 활성 아닌 버전·카드 없는 고양이
    assert client.get("/animals/1001").json()["intro"] == "털색 갈색. 성격: 순함. 크기: 소형견."


def test_normalized_shelter_region(client):
    address = "\uc804\ub77c\ubd81\ub3c4 \uc804\uc8fc\uc2dc"
    region = "\uc804\ubd81\ud2b9\ubcc4\uc790\uce58\ub3c4"

    with psycopg.connect(DSN, autocommit=True) as c:
        c.execute(
            (MIGRATIONS / "014_service_notice_care_sido.sql").read_text(
                encoding="utf-8"
            )
        )
        c.execute(
            "UPDATE service_notice SET care_address = %s, care_sido = %s WHERE care_reg_no = %s",
            (address, region, "311"),
        )

    animals = client.get("/animals").json()["items"]
    item = next(i for i in animals if i["desertionNo"] == "1001")

    assert item["shelter"]["sido"] == region
    assert item["shelter"]["addr"] == address

    detail = client.get("/animals/1001").json()
    assert detail["shelter"]["sido"] == region

    shelters = client.get("/shelters").json()["items"]
    shelter = next(s for s in shelters if s["regNo"] == "311")

    assert shelter["sido"] == region
    assert shelter["addr"] == address

    with psycopg.connect(DSN, autocommit=True) as c:
        c.execute(
            "UPDATE service_notice SET care_sido = NULL WHERE care_reg_no = %s",
            ("311",),
        )

    shelters = client.get("/shelters").json()["items"]
    shelter = next(s for s in shelters if s["regNo"] == "311")
    assert shelter["sido"] == region


def test_animal_shelter_coordinates(client):
    with psycopg.connect(DSN, autocommit=True) as c:
        c.execute(
            (MIGRATIONS / "013_service_shelter_detail.sql").read_text(
                encoding="utf-8"
            )
        )
        c.execute("""
            INSERT INTO service_shelter_detail (
                care_reg_no, care_address, latitude, longitude,
                coordinate_status, content_hash, silver_snapshot_id
            )
            SELECT care_reg_no, care_address, 37.5, 127.1,
                   'range_valid', repeat('a', 64), 123
            FROM service_notice WHERE desertion_no = '1001'
        """)

    def detail():
        response = client.get("/animals/1001")
        assert response.status_code == 200
        return response.json()["shelter"]

    shelter = detail()
    assert shelter["lat"] == 37.5
    assert shelter["lng"] == 127.1
    assert shelter["coordinateStatus"] == "range_valid"

    items = client.get("/animals").json()["items"]
    animal = next(i for i in items if i["desertionNo"] == "1001")
    assert animal["shelter"]["lat"] == shelter["lat"]
    assert animal["shelter"]["lng"] == shelter["lng"]

    centers = client.get("/shelters").json()["items"]
    center = next(i for i in centers if i["regNo"] == "311")
    assert center["lat"] == shelter["lat"]
    assert center["lng"] == shelter["lng"]

    with psycopg.connect(DSN, autocommit=True) as c:
        c.execute("""
            UPDATE service_shelter_detail
            SET coordinate_status = 'coordinate_conflict'
            WHERE care_reg_no = '311'
        """)

    shelter = detail()
    assert shelter["lat"] is None
    assert shelter["lng"] is None
    assert shelter["coordinateStatus"] == "coordinate_conflict"

    with psycopg.connect(DSN, autocommit=True) as c:
        c.execute("""
            UPDATE service_shelter_detail
            SET care_address = 'different address',
                coordinate_status = 'range_valid'
            WHERE care_reg_no = '311'
        """)

    shelter = detail()
    assert shelter["lat"] is None
    assert shelter["lng"] is None
    assert shelter["coordinateStatus"] is None

@pytest.mark.parametrize(
    "scenario,expected",
    [
        ("exact_identity", True),
        ("phone_only", False),
        ("multiple_candidates", False),
        ("inconsistent_notice", False),
        ("invalid_coordinate", False),
        ("existing_id", False),
        ("phone_format", True),
        ("missing_phone", False),
    ],
)
def test_shelter_coordinate_fallback(client, scenario, expected):
    with psycopg.connect(DSN, autocommit=True) as c:
        for migration in (
            "013_service_shelter_detail.sql",
            "016_service_shelter_gold.sql",
        ):
            c.execute(
                (MIGRATIONS / migration).read_text(
                    encoding="utf-8"
                )
            )

        c.execute("""
            INSERT INTO service_shelter_detail (
                care_reg_no, care_name, care_address, care_tel,
                latitude, longitude, coordinate_status,
                content_hash, silver_snapshot_id,
                gold_snapshot_id, policy_version, map_displayable,
                weekday_open_time
            )
            SELECT '999', care_name, care_address, care_tel,
                   37.5, 127.1, 'range_valid',
                   repeat('a', 64), 123,
                   456, 'test-v1', true, '09:00'
            FROM service_notice WHERE desertion_no = '1001'
        """)

        if scenario == "phone_only":
            c.execute("""
                UPDATE service_shelter_detail
                SET care_name = 'Different',
                    care_address = 'Different address'
            """)
        elif scenario == "multiple_candidates":
            c.execute("""
                INSERT INTO service_shelter_detail (
                    care_reg_no, care_name, care_address, care_tel,
                    latitude, longitude, coordinate_status,
                    content_hash, silver_snapshot_id,
                    gold_snapshot_id, policy_version, map_displayable
                )
                SELECT '998', care_name, care_address, care_tel,
                       latitude, longitude, coordinate_status,
                       content_hash, silver_snapshot_id,
                       gold_snapshot_id, policy_version, map_displayable
                FROM service_shelter_detail WHERE care_reg_no = '999'
            """)
        elif scenario == "inconsistent_notice":
            c.execute("""
                UPDATE service_notice
                SET care_address = 'Different address'
                WHERE desertion_no = '1003'
            """)
        elif scenario == "invalid_coordinate":
            c.execute("""
                UPDATE service_shelter_detail
                SET latitude = NULL, longitude = NULL,
                    coordinate_status = 'coordinate_conflict',
                    map_displayable = false
            """)
        elif scenario == "existing_id":
            c.execute("""
                INSERT INTO service_shelter_detail (
                    care_reg_no, care_address,
                    coordinate_status,
                    content_hash, silver_snapshot_id
                )
                VALUES (
                    '311', 'Different address',
                    'coordinate_conflict',
                    repeat('b', 64), 123
                )
            """)
        elif scenario == "phone_format":
            c.execute("""
                UPDATE service_shelter_detail SET care_tel = '02000'
            """)
        elif scenario == "missing_phone":
            c.execute("""
                UPDATE service_shelter_detail SET care_tel = ''
            """)
            c.execute("""
                UPDATE service_notice SET care_tel = ''
                WHERE care_reg_no = '311'
            """)

    detail = client.get("/animals/1001").json()["shelter"]

    animals = client.get("/animals").json()["items"]
    animal = next(
        a["shelter"] for a in animals
        if a["desertionNo"] == "1001"
    )

    shelters = client.get("/shelters").json()["items"]
    center = next(s for s in shelters if s["regNo"] == "311")

    for result in (detail, animal, center):
        assert result["regNo"] == "311"
        assert result["lat"] == (37.5 if expected else None)
        assert result["lng"] == (127.1 if expected else None)
        assert result.get("weekdayOpenTime") is None


def test_shelter_recovery_end_to_end(client):
    from rebom.storage.silver.shelter_detail_incremental import (
        prepare_shelter_detail_delta,
    )
    from rebom.storage.gold.shelter_serving import (
        transform_shelter,
    )
    from rebom.serving.sync.shelter_gold import (
        sync_gold_shelters,
    )

    from psycopg.conninfo import conninfo_to_dict

    info = conninfo_to_dict(DSN)
    assert info.get("host") == "127.0.0.1"
    assert info.get("port") == "15439"

    with psycopg.connect(DSN, autocommit=True) as c:
        for migration in (
            "013_service_shelter_detail.sql",
            "016_service_shelter_gold.sql",
        ):
            c.execute(
                (MIGRATIONS / migration).read_text(
                    encoding="utf-8"
                )
            )

    with psycopg.connect(DSN) as c:
        c.execute(
            "UPDATE service_notice SET care_address = %s "
            "WHERE care_reg_no = %s",
            ("\uc11c\uc6b8\ud2b9\ubcc4\uc2dc \uc911\uad6c \uc138\uc885\ub300\ub85c 110", "311"),
        )

        name, address, tel = c.execute("""
            SELECT care_name, care_address, care_tel
            FROM service_notice
            WHERE desertion_no = '1001'
        """).fetchone()

    rows = [
        {
            "care_reg_no": key,
            "care_name": name,
            "care_address": address,
            "care_tel": tel,
            "latitude": lat,
            "longitude": 127.1,
            "coordinate_status": "coordinate_conflict",
        }
        for key, lat in [
            ("311", 37.5),
            ("999", 37.53),
        ]
    ]

    from rebom.storage.cleaning.shelter_coordinate_quality import (
        clean_address,
    )

    query, reason = clean_address(address)
    assert not reason

    evidence = {
        row["care_reg_no"]: {
            "api_error": "",
            "match_count": 1,
            "address_check": "MATCH",
            "query_address": query,
            "latitude": row["latitude"],
            "longitude": row["longitude"],
            "kakao_latitude": 37.5,
            "kakao_longitude": 127.1,
        }
        for row in rows
    }

    def sync(source, number, apply=True):
        run_id = f"20261208T00000{number}-abcdef12"

        gold = [
            transform_shelter(row, 100 + number, run_id)
            for row in source
        ]

        state = {
            "silver_run_id": run_id,
            "gold_run_id": run_id,
            "silver_snapshot_id": 100 + number,
            "gold_snapshot_id": 200 + number,
        }

        with psycopg.connect(DSN) as c:
            return sync_gold_shelters(
                c, gold, state, apply=apply
            )

    def db_state():
        with psycopg.connect(DSN) as c:
            return {
                row[0]: tuple(row[1:])
                for row in c.execute("""
                    SELECT care_reg_no,
                           coordinate_status,
                           latitude,
                           longitude,
                           map_displayable
                    FROM service_shelter_detail
                """).fetchall()
            }

    def apply_delta(source, result):
        state = {
            row["care_reg_no"]: dict(row)
            for row in source
        }

        for row in result["delta_rows"]:
            state[row["care_reg_no"]] = row

        return list(state.values())

    def api_shelter():
        response = client.get("/animals/1001")
        assert response.status_code == 200
        return response.json()["shelter"]

    initial = sync(rows, 1)
    assert initial["inserted"] == 2
    assert initial["committed"] is True
    assert db_state()["311"] == (
        "coordinate_conflict", None, None, False
    )
    assert api_shelter()["lat"] is None

    recovery = prepare_shelter_detail_delta(
        [], rows, recovery_evidence=evidence
    )

    recovered = apply_delta(rows, recovery)

    preview = sync(recovered, 2, apply=False)
    assert preview["updated"] == 1
    assert preview["committed"] is False
    assert db_state()["311"][3] is False

    applied = sync(recovered, 2)
    assert applied["updated"] == 1
    assert applied["stored_content_verified"] is True
    assert applied["sync_state_verified"] is True

    assert db_state()["311"] == (
        "range_valid", 37.5, 127.1, True
    )

    assert db_state()["999"] == (
        "coordinate_conflict", None, None, False
    )

    assert api_shelter()["lat"] == 37.5
    assert api_shelter()["lng"] == 127.1

    replay = sync(recovered, 2)
    assert replay["updated"] == 0
    assert replay["inserted"] == 0

    revoked = prepare_shelter_detail_delta(
        [], recovered
    )

    restored = apply_delta(recovered, revoked)

    rollback = sync(restored, 3)
    assert rollback["updated"] == 1

    assert db_state()["311"] == (
        "coordinate_conflict", None, None, False
    )

    assert api_shelter()["lat"] is None
    assert api_shelter()["lng"] is None


@pytest.mark.parametrize(
    "notice_tel,detail_tel,address_match,expected",
    [
        ("02-0000-0000", "02-2286-6853", True, "02-2286-6853"),
        (None, "02-2286-6853", True, "02-2286-6853"),
        ("02-1234-5678", "02-2286-6853", True, "02-2286-6853"),
        ("02-1234-5678", None, True, "02-1234-5678"),
        ("02-1234-5678", "02-0000-0000", True, "02-1234-5678"),
        ("02-0000-0000", None, True, None),
        ("010-1234-****", None, True, None),
        ("02-1234-5678", "02-2286-6853", False, "02-1234-5678"),
        ("02-0000-0000", "02-2286-6853", False, None),
    ],
)
def test_shelter_phone_priority(
    client, notice_tel, detail_tel, address_match, expected
):
    with psycopg.connect(DSN, autocommit=True) as c:
        c.execute(
            (MIGRATIONS / "013_service_shelter_detail.sql")
            .read_text(encoding="utf-8")
        )

        c.execute(
            "UPDATE service_notice SET care_tel = %s WHERE care_reg_no = '311'",
            (notice_tel,),
        )

        c.execute("""
            INSERT INTO service_shelter_detail (
                care_reg_no, care_name, care_address, care_tel,
                coordinate_status, content_hash, silver_snapshot_id
            )
            SELECT care_reg_no, care_name, care_address, %s,
                   'range_valid', repeat('a', 64), 123
            FROM service_notice WHERE desertion_no = '1001'
        """, (detail_tel,))

        if not address_match:
            c.execute("""
                UPDATE service_shelter_detail
                SET care_address = 'Different address'
            """)

    detail = client.get("/animals/1001").json()["shelter"]

    animal = next(
        a["shelter"] for a in client.get("/animals").json()["items"]
        if a["desertionNo"] == "1001"
    )

    center = next(
        s for s in client.get("/shelters").json()["items"]
        if s["regNo"] == "311"
    )

    for result in (detail, animal, center):
        assert result["tel"] == expected
