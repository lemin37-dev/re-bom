"""REBOM_DATA_MODE=db: RDS 서비스 표(service_notice·service_notice_photo·service_notice_tag)를 읽는 저장소.

표는 S3 → RDS 동기화(rebom.serving.sync)가 채운다. API 는 읽기만 한다.
- 보이는 공고: 보호중, 그리고 종료 뒤 visible_until 이 안 지난 공고(상세 링크 유지용, 30일)
- 태그: 동기화가 활성 버전 태그만 넣으므로 버전을 다시 고르지 않는다. 검색·칩에는 searchable 태그만 쓴다
- 글·사진 질의 벡터: 활성 버전(active_version) 행과 코사인 거리(<=>)로 비교한다(v0.1 인덱스 없음). 비교 대상은
  보호중 공고, 검색 탭(species)이 있으면 그 축종 공고의 벡터뿐이다.
  사진은 공고마다 가장 가까운 칸의 거리를 쓴다. 활성 버전 사진 벡터는 동기화가 현재 사진 칸과 맞춰 두므로 다시 조인하지 않는다.
  글 벡터가 있으면(글만, 글+사진) serving/ranking.py 의 임계치로 기본 노출·더보기만 남긴다. 벡터가 없는 공고와
  종료 공고는 이때 나오지 않는다. 사진만이면 거르지 않고 가까운 순으로 앞에 두며, 벡터가 없는 공고는 뒤에 둔다.
  거리는 보호중 공고에만 붙인다. 종료 공고(상세 노출 30일)는 벡터 순위에 섞이지 않는다.
- 응답 모양은 sample 모드와 같다. 행을 공공 API 이름(camelCase)으로 바꿔 schemas.to_summary 에 넘긴다.
  나이·체중은 정제된 칸(birth_year·weight_kg)을 쓰고 원문 파싱(derive)을 하지 않는다.
보호자 실명은 RDS 에 없다(동기화가 옮기지 않음).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
from typing import Any, Callable, Sequence

from rebom.serving.shelter_fallback import shelter_fallback_join
from rebom.serving.repository import (
    MATCH_RANK, SPECIES_CODES, STATS_NTH, AnimalQuery, count_places, shelter_list, QueryVector, SearchPage, TagRow,
    VectorKind, VectorSpec, VectorStats, VectorUnavailable, _words,
)
from rebom.serving import breeds, ranking, regions
from rebom.serving.db_pool import DEFAULT_SIZE, ConnectionPool
from rebom.serving.tags import tag_match

VISIBLE = "(n.status_group = 'PROTECTING' OR (n.visible_until IS NOT NULL AND n.visible_until > now()))"
NOTICE_FIELDS = (
    "desertion_no", "notice_no", "status_group", "process_state_raw", "closure_reason_code", "species_code",
    "species_name", "breed_name_raw", "breed_full_name_raw", "sex_code", "neuter_code", "birth_year", "weight_raw",
    "weight_kg", "color_raw", "color_tag", "special_mark", "sfe_soci", "sfe_health", "health_chk", "vaccination_chk", "happen_date",
    "happen_place", "org_name", "notice_start_date", "notice_end_date", "care_reg_no", "care_name", "care_tel",
    "care_address", "synced_at",
)
_SELECT = ", ".join(f"n.{c}" for c in NOTICE_FIELDS)
_SELECT += ", to_jsonb(n)->>'care_sido' AS care_sido, jsonb_exists(to_jsonb(n), 'care_sido') AS care_sido_available"
# 공고의 시·도 단어: Silver care_sido, 없으면 보호소 주소 첫 단어 (serving/regions.py sido_of 와 같은 순서).
# care_sido 칼럼(014)이 아직 없는 DB 도 있어 칸이 없으면 to_jsonb 로 읽는다. to_jsonb 는 행마다 JSON 을 만들어
# 시·도 조건이 붙은 목록이 0.6~0.8초 걸렸다(12-10). 칸이 있으면 n.care_sido 를 바로 읽는다(DbRepository._has_care_sido)
CARE_SIDO_JSON = "to_jsonb(n)->>'care_sido'"


def care_sido_expr(column: bool) -> str:
    return "n.care_sido" if column else CARE_SIDO_JSON


def sido_word(column: bool = False) -> str:
    return (f"coalesce(nullif({care_sido_expr(column)}, ''), "
            "split_part(coalesce(n.care_address, ''), ' ', 1))")


# 검색어를 찾는 칸 (sample 모드: specialMark·kindFullNm·colorCd·happenPlace·sfeSoci)
_TEXT = "concat_ws(' ', n.special_mark, n.breed_full_name_raw, n.color_raw, n.happen_place, n.sfe_soci)"


VECTOR_TASKS: dict[VectorKind, str] = {"text": "text_embedding", "image": "image_embedding"}
# 거리는 보호중 공고(검색 탭이 있으면 그 축종만)의 벡터와만 잰다. {scope} 자리에 축종 조건이 들어간다(vector_join)
_SCOPE = "JOIN service_notice s ON s.desertion_no = {alias}.desertion_no AND s.status_group = 'PROTECTING'"
_DISTANCE: dict[VectorKind, str] = {
    "text": "SELECT t.desertion_no, t.embedding <=> %s::vector AS dist FROM text_embedding t "
            f"{_SCOPE.format(alias='t')} WHERE t.version = %s{{scope}}",
    # 사진 칸(service_notice_photo)과 다시 맞추지 않는다. 동기화가 같은 트랜잭션에서 사진이 바뀌거나 빠진 칸의 벡터를
    # 지우므로(sync/plan.py plan_image_vectors) 활성 버전 행은 늘 현재 사진이다. 세 칸 조인을 두면 플래너가 1행으로 추정해
    # nested loop 를 골랐다(12-04 고양이 탭 1.37초 → 조인 없이 0.06초, 상위 20건 같음)
    "image": "SELECT e.desertion_no, min(e.embedding <=> %s::vector) AS dist FROM image_embedding e "
             f"{_SCOPE.format(alias='e')} WHERE e.version = %s{{scope}} GROUP BY e.desertion_no",
}


def vector_literal(values: Sequence[float]) -> str:
    return "[" + ",".join(repr(float(x)) for x in values) + "]"


def vector_join(vector: QueryVector | None, alias: str = "v", species: str | None = None) -> tuple[str, list[Any]]:
    """질의 벡터 → 거리 {alias}.dist 를 붙이는 LEFT JOIN 과 값. 벡터가 없으면 빈 문자열.
    species(검색 탭)를 주면 그 축종 공고의 벡터와만 거리를 잰다. 다른 축종은 거리 계산에도 들어가지 않는다."""
    if vector is None:
        return "", []
    scope, scope_args = (" AND s.species_code = %s", [SPECIES_CODES[species]]) if species else ("", [])
    sql = (f"LEFT JOIN ({_DISTANCE[vector.spec.kind].format(scope=scope)}) {alias} "
           f"ON {alias}.desertion_no = n.desertion_no AND n.status_group = 'PROTECTING'")
    return sql, [vector_literal(vector.values), vector.spec.version, *scope_args]


def _ymd(d: date | None) -> str | None:
    return d.strftime("%Y%m%d") if d else None


def age_of(birth_year: int | None, today: date) -> int | None:
    return None if birth_year is None else max(0, today.year - int(birth_year))


def to_raw(row: dict[str, Any], photos: Sequence[dict[str, Any]], image_base: str, today: date) -> dict[str, Any]:
    """RDS 행 → sample 모드와 같은 공공 API 이름의 dict. 앞에 _ 가 붙은 키는 schemas 가 원문 파싱 대신 쓰는 값."""
    def url(key: str | None) -> str | None:
        return f"{image_base.rstrip('/')}/{key.lstrip('/')}" if key else None

    years = age_of(row.get("birth_year"), today)
    raw = {
        "desertionNo": row["desertion_no"], "noticeNo": row.get("notice_no"),
        "upKindCd": row.get("species_code"), "upKindNm": row.get("species_name"),
        "kindNm": row.get("breed_name_raw"), "kindFullNm": row.get("breed_full_name_raw"),
        "colorCd": row.get("color_raw"), "sexCd": row.get("sex_code"), "neuterYn": row.get("neuter_code"),
        "age": f"{row['birth_year']}(년생)" if row.get("birth_year") else None, "weight": row.get("weight_raw"),
        "processState": row.get("process_state_raw"), "specialMark": row.get("special_mark"),
        "happenDt": _ymd(row.get("happen_date")), "happenPlace": row.get("happen_place"),
        "noticeSdt": _ymd(row.get("notice_start_date")), "noticeEdt": _ymd(row.get("notice_end_date")),
        "orgNm": row.get("org_name"), "careRegNo": row.get("care_reg_no"), "careNm": row.get("care_name"),
        "careTel": row.get("care_tel"), "careAddr": row.get("care_address"),
        "latitude": row.get("latitude"),
        "longitude": row.get("longitude"),
        "coordinate_status": row.get("coordinate_status"),
        "facility_type": row.get("facility_type"),
        "weekday_open_time": row.get("weekday_open_time"),
        "weekday_close_time": row.get("weekday_close_time"),
        "weekend_open_time": row.get("weekend_open_time"),
        "weekend_close_time": row.get("weekend_close_time"),
        "closed_days": row.get("closed_days"),
        **({"_careSido": row.get("care_sido")} if row.get("care_sido_available") else {}),
        "updTm": row["synced_at"].isoformat() if row.get("synced_at") else None,
        "endReason": row.get("closure_reason_code"), "healthChk": row.get("health_chk"),
        "vaccinationChk": row.get("vaccination_chk"), "sfeSoci": row.get("sfe_soci"), "sfeHealth": row.get("sfe_health"),
        "_birthYear": int(row["birth_year"]) if row.get("birth_year") is not None else None,
        "_ageYears": years,
        "_ageLabel": None if years is None else ("1살 미만" if years == 0 else f"{years}살"),
        "_colorGroups": list(row.get("color_tag") or []),
        "_weightKg": float(row["weight_kg"]) if row.get("weight_kg") is not None else None,
        "_isProtected": row.get("status_group") == "PROTECTING",
        "_photos": [url(p["serving_s3_key"]) for p in photos],
        "_thumbnail": url(photos[0].get("thumb_s3_key") or photos[0]["serving_s3_key"]) if photos else None,
    }
    return raw




def where(query: AnimalQuery, today: date, care_sido: bool = False) -> tuple[str, list[Any]]:
    """AnimalQuery → WHERE 절과 값. sample 모드의 _matches 와 같은 뜻. care_sido: service_notice.care_sido 칸이 있는지"""
    cond, args = [VISIBLE], []
    if query.species:
        cond.append("n.species_code = %s")
        args.append(SPECIES_CODES[query.species])
    if query.state == "protect":
        cond.append("n.status_group = 'PROTECTING'")
    elif query.state == "ended":
        cond.append("n.status_group = 'CLOSED'")
    elif query.state == "available":  # 보호중 + 공고 기간 끝남(종료일 없음도 가능). 프론트 isAvailable 과 같은 뜻
        cond.append("n.status_group = 'PROTECTING' AND (n.notice_end_date IS NULL OR n.notice_end_date < %s)")
        args.append(today)
    if query.sex:
        cond.append("n.sex_code = %s")
        args.append(query.sex)
    if query.neuter:
        cond.append("n.neuter_code = %s")
        args.append(query.neuter)
    if query.colors:  # 보조 필터: 털색 정보가 없는 아이는 남긴다
        cond.append("(coalesce(cardinality(n.color_tag), 0) = 0 OR n.color_tag && %s::text[])")
        args.append(list(query.colors))
    if query.breeds or query.similar:  # 순종 계열 OR (믹스견 AND 닮은 품종 태그). serving/breeds.py
        cond.append("(n.breed_name_raw = ANY(%s) OR (n.is_mix AND EXISTS (SELECT 1 FROM service_notice_tag t "
                    "WHERE t.desertion_no = n.desertion_no AND t.searchable AND t.tag_code = ANY(%s))))")
        args += [list(breeds.kind_names(query.breeds)), list(breeds.similar_codes(query.similar))]
    if query.shelter:
        cond.append("n.care_reg_no = ANY(%s)")
        args.append(list(shelter_list(query.shelter)))
    if query.regions:
        cond.append(f"{sido_word(care_sido)} = ANY(%s)")
        args.append(regions.address_words(query.regions))
    if query.age_min is not None or query.age_max is not None:
        age = "greatest(0, %s - n.birth_year)"
        cond.append("n.birth_year IS NOT NULL")
        if query.age_min is not None:
            cond.append(f"{age} >= %s")
            args += [today.year, query.age_min]
        if query.age_max is not None:
            cond.append(f"{age} <= %s")
            args += [today.year, query.age_max]
    if query.weight_min is not None:
        cond.append("n.weight_kg >= %s")
        args.append(query.weight_min)
    if query.weight_lt is not None:
        cond.append("n.weight_kg < %s")
        args.append(query.weight_lt)
    words = _words(query.q)
    if words:
        cond.append("(" + " OR ".join(f"strpos({_TEXT}, %s) > 0" for _ in words) + ")")
        args += words
    return " AND ".join(cond), args


def order_by(query: AnimalQuery, today: date) -> tuple[str, list[Any]]:
    if query.sort == "notice_end":  # 공고 중인 아이를 종료일 가까운 순으로 먼저, 끝난 공고는 뒤
        return ("(n.notice_end_date IS NOT NULL AND n.notice_end_date < %s), n.notice_end_date ASC NULLS LAST, "
                "n.desertion_no", [today])
    return "n.happen_date DESC NULLS LAST, n.desertion_no DESC", []


class DbRepository:
    """요청마다 연결 묶음(db_pool.ConnectionPool)에서 연결을 빌려 쓴다. 끊기면 새 연결로 한 번 더 시도한다."""

    def __init__(self, connect: Callable[[], Any], image_base_url: str = "", today: Callable[[], date] = date.today,
                 pool_size: int = DEFAULT_SIZE):
        self._pool = ConnectionPool(connect, size=pool_size)
        self._image_base = image_base_url
        self._today = today
        self._card_text: bool | None = None  # text_embedding.card_text(011) 가 있는지. 처음 한 번 본다
        self._care_sido: bool | None = None  # service_notice.care_sido(014) 가 있는지. 처음 한 번 본다

    def _rows(self, sql: str, args: Sequence[Any] = ()) -> list[dict[str, Any]]:
        from psycopg.rows import dict_row

        def query(conn) -> list[dict[str, Any]]:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(sql, list(args))
                return cur.fetchall()

        return self._pool.run(query)

    def _has_care_sido(self) -> bool:
        if self._care_sido is None:
            self._care_sido = bool(self._rows(
                "SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() "
                "AND table_name = 'service_notice' AND column_name = 'care_sido'"))
        return self._care_sido

    # ---- 읽기 도우미 ----

    def _photos(self, nos: Sequence[str]) -> dict[str, list[dict[str, Any]]]:
        out: dict[str, list[dict[str, Any]]] = defaultdict(list)
        if nos:
            for r in self._rows("SELECT desertion_no, serving_s3_key, thumb_s3_key FROM service_notice_photo "
                                "WHERE desertion_no = ANY(%s) ORDER BY desertion_no, image_slot", [list(nos)]):
                out[r["desertion_no"]].append(r)
        return out

    def _tags(self, nos: Sequence[str]) -> dict[str, frozenset[str]]:
        found: dict[str, set[str]] = defaultdict(set)
        if nos:
            for r in self._rows("SELECT desertion_no, tag_code FROM service_notice_tag "
                                "WHERE searchable AND desertion_no = ANY(%s)", [list(nos)]):
                found[r["desertion_no"]].add(r["tag_code"])
        return {no: frozenset(v) for no, v in found.items()}

    def _intros(self, nos: Sequence[str]) -> dict[str, str]:
        """공고 → 한 줄 소개 = 활성 글 임베딩 버전의 카드 본문(text_embedding.card_text, 011). 칸이 없거나 비면 빠진다."""
        if not nos:
            return {}
        if self._card_text is None:
            self._card_text = bool(self._rows(
                "SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() "
                "AND table_name = 'text_embedding' AND column_name = 'card_text'"))
        if not self._card_text:
            return {}
        rows = self._rows("SELECT t.desertion_no, t.card_text FROM text_embedding t "
                          "JOIN active_version a ON a.task = 'text_embedding' AND t.version = a.version "
                          "WHERE t.desertion_no = ANY(%s) AND t.card_text IS NOT NULL", [list(nos)])
        return {r["desertion_no"]: r["card_text"] for r in rows}

    def _notices(self, nos: Sequence[str]) -> list[dict[str, Any]]:
        """nos 순서대로 raw dict (보이는 공고만)."""
        from rebom.storage.silver.transform_shelter_detail import clean_phone
        if not nos:
            return []
        today = self._today()
        rows = {r["desertion_no"]: r for r in self._rows(
            f"SELECT {_SELECT} FROM service_notice n WHERE n.desertion_no = ANY(%s) AND {VISIBLE}", [list(nos)])}
        if rows and self._rows(
            "SELECT to_regclass('public.service_shelter_detail') IS NOT NULL AS available"
        )[0]["available"]:
            details = self._rows(
                "SELECT n.desertion_no, d.care_tel AS detail_care_tel, "
                "COALESCE(d.latitude, fallback.latitude) AS latitude, "
                "COALESCE(d.longitude, fallback.longitude) AS longitude, "
                "COALESCE(d.coordinate_status, fallback.coordinate_status) AS coordinate_status, "
                "d.facility_type, d.weekday_open_time, d.weekday_close_time, "
                "d.weekend_open_time, d.weekend_close_time, d.closed_days "
                "FROM service_notice n LEFT JOIN service_shelter_detail d "
                "ON n.care_reg_no = d.care_reg_no "
                "AND n.care_address = d.care_address "
                f"{shelter_fallback_join('n')} "
                "WHERE n.desertion_no = ANY(%s)",
                [list(rows)],
            )
            for detail in details:
                row = rows[detail["desertion_no"]]
                row["care_tel"] = (
                    clean_phone(detail.pop("detail_care_tel", None))
                    or clean_phone(row.get("care_tel"))
                )
                row.update(detail)
        for row in rows.values():
            row["care_tel"] = clean_phone(row.get("care_tel"))
        photos = self._photos(list(rows))
        intros = self._intros(list(rows))
        out = [to_raw(rows[no], photos.get(no, []), self._image_base, today) for no in nos if no in rows]
        for r in out:
            r["_intro"] = intros.get(r["desertionNo"])
        return out

    # ---- AnimalRepository ----

    def search(self, query: AnimalQuery) -> SearchPage:
        if query.vector is not None and query.vector.spec.kind == "text":
            return self._ranked_search(query)
        today = self._today()
        cond, args = where(query, today, self._has_care_sido())
        order, order_args = order_by(query, today)
        join, join_args = vector_join(query.vector, species=query.species)
        if query.vector:
            order = f"v.dist ASC NULLS LAST, {order}"
        select = f"SELECT n.desertion_no, {'v.dist' if query.vector else 'NULL::float8'} AS dist "                  f"FROM service_notice n {join} WHERE {cond} ORDER BY {order}"
        start = query.start
        if not query.tags:
            total = self._rows(f"SELECT count(*) AS n FROM service_notice n WHERE {cond}", args)[0]["n"]
            rows = self._rows(f"{select} LIMIT %s OFFSET %s", [*join_args, *args, *order_args, query.size, start])
            return SearchPage(total, self._with_tags(rows))
        # 태그는 거르지 않고 순서를 바꾼다(serving/tags.py). 조건에 맞는 번호를 모두 읽어 단계별로 줄 세운다
        rows = self._rows(select, [*join_args, *args, *order_args])
        tags = self._tags([r["desertion_no"] for r in rows])
        ranked = [(r, tag_match(tags.get(r["desertion_no"], frozenset()), query.tags)) for r in rows]
        excluded = sum(1 for _, m in ranked if m is None)
        ranked = [(r, m) for r, m in ranked if m is not None]
        ranked.sort(key=lambda x: MATCH_RANK[x[1]])  # 안정 정렬이라 같은 단계 안에서는 거리·고른 정렬이 유지된다
        matched = sum(1 for _, m in ranked if m == "all")
        page = [r for r, _ in ranked[start:start + query.size]]
        return SearchPage(len(ranked), self._with_tags(page, tags), matched, excluded)

    def _ranked_search(self, query: AnimalQuery) -> SearchPage:
        """글 벡터 검색(글만, 글+사진). 필터를 통과한 공고 전체의 유사도를 읽어 ranking.py 로 기본 노출·더보기를 고른다.
        순서: 기본 노출 → 더보기, 그 안에서 태그 단계 → 점수(글만 = 글 유사도, 글+사진 = z합) → 고른 정렬."""
        today = self._today()
        cond, args = where(query, today, self._has_care_sido())
        order, order_args = order_by(query, today)
        tjoin, targs = vector_join(query.vector, "vt", query.species)
        ijoin, iargs = vector_join(query.image_vector, "vi", query.species)
        idist = "vi.dist" if query.image_vector else "NULL::float8"
        njoin, nargs = vector_join(query.neg_vector, "vn", query.species)  # 부정(exclude) 글 벡터와의 거리
        ndist = "vn.dist" if query.neg_vector else "NULL::float8"
        rows = self._rows(f"SELECT n.desertion_no, vt.dist AS tdist, {idist} AS idist, {ndist} AS ndist FROM service_notice n "
                          f"{tjoin} {ijoin} {njoin} WHERE {cond} ORDER BY {order}",
                          [*targs, *iargs, *nargs, *args, *order_args])
        sims = [(r["desertion_no"], None if r["tdist"] is None else 1 - float(r["tdist"]),
                 None if r["idist"] is None else 1 - float(r["idist"])) for r in rows]
        neg = {r["desertion_no"]: 1 - float(r["ndist"]) for r in rows if r.get("ndist") is not None}
        ranked = ranking.rank(sims, "fused" if query.image_vector else "text", neg)
        matched, excluded, tags = None, 0, None
        if query.tags:
            tags = self._tags([r.no for r in ranked])
            steps = [(r, tag_match(tags.get(r.no, frozenset()), query.tags)) for r in ranked]
            excluded = sum(1 for _, m in steps if m is None)
            steps = [(r, m) for r, m in steps if m is not None]
            steps.sort(key=lambda x: (x[0].tier != "main", MATCH_RANK[x[1]]))  # 안정 정렬: 같은 단계 안은 점수 순
            ranked = [r for r, _ in steps]
        ranked = ranking.cap(ranked)
        if query.tags:
            step_of = {r.no: m for r, m in steps}
            matched = sum(1 for r in ranked if step_of[r.no] == "all")  # 상한을 건 뒤 실제로 보이는 수
        main = sum(1 for r in ranked if r.tier == "main")
        start = query.start
        # _similarity 는 임계치를 건 기준 유사도(글만 = 글 유사도)
        page = [{"desertion_no": r.no, "dist": 1 - r.base} for r in ranked[start:start + query.size]]
        return SearchPage(len(ranked), self._with_tags(page, tags), matched, excluded, main)

    def _with_tags(self, hits: Sequence[dict[str, Any]],
                   tags: dict[str, frozenset[str]] | None = None) -> list[dict[str, Any]]:
        """hits: desertion_no 와 dist(질의 벡터와의 코사인 거리, 없으면 None) 행."""
        nos = [h["desertion_no"] for h in hits]
        dist = {h["desertion_no"]: h.get("dist") for h in hits}
        tags = tags if tags is not None else self._tags(nos)
        rows = self._notices(nos)
        for r in rows:
            r["_tags"] = tags.get(r["desertionNo"], frozenset())
            d = dist.get(r["desertionNo"])
            r["_distance"] = None if d is None else round(float(d), 6)  # dev 모드 순위 근거(rank_debug)용
            r["_similarity"] = None if d is None else round(1 - float(d), 4)
        return rows

    def places(self, query: AnimalQuery) -> list[tuple[str, int]]:
        cond, args = where(query, self._today(), self._has_care_sido())
        if not query.tags:
            rows = self._rows(f"SELECT n.care_reg_no, count(*) AS n FROM service_notice n WHERE {cond} "
                              "AND n.care_reg_no IS NOT NULL GROUP BY n.care_reg_no", args)
            return sorted(((r["care_reg_no"], r["n"]) for r in rows), key=lambda x: (-x[1], x[0]))
        rows = self._rows(f"SELECT n.desertion_no, n.care_reg_no FROM service_notice n WHERE {cond}", args)
        tags = self._tags([r["desertion_no"] for r in rows])
        return count_places([(r["care_reg_no"], tags.get(r["desertion_no"])) for r in rows], query)

    def get(self, desertion_no: str) -> dict[str, Any] | None:
        rows = self._with_tags([{"desertion_no": desertion_no}])
        return rows[0] if rows else None

    def tags_of(self, desertion_no: str) -> frozenset[str]:
        return self._tags([desertion_no]).get(desertion_no, frozenset())

    def tag_rows(self, nos: Sequence[str]) -> dict[str, list[TagRow]]:
        """동기화가 활성 버전 행만 넣으므로 searchable·displayable 과 상관없이 모두 읽는다(닮은 품종은 displayable=false)."""
        out: dict[str, list[TagRow]] = defaultdict(list)
        if nos:
            for r in self._rows("SELECT desertion_no, tag_code, tag_label, source, task, rank, similarity "
                                "FROM service_notice_tag WHERE desertion_no = ANY(%s) "
                                "ORDER BY desertion_no, task, rank NULLS LAST, tag_code", [list(nos)]):
                out[r["desertion_no"]].append(TagRow(r["tag_code"], r["tag_label"], r["source"], r["task"],
                                                     r["rank"], r["similarity"]))
        return dict(out)

    def vector_spec(self, kind: VectorKind) -> VectorSpec:
        """활성 버전과 그 버전의 질의 모델·차원(active_version.query_config). 값을 짐작하지 않고, 없으면 사람에게 넘긴다."""
        task = VECTOR_TASKS[kind]
        rows = self._rows("SELECT version, query_config FROM active_version WHERE task = %s", [task])
        if not rows:
            raise VectorUnavailable(f"active_version 에 {task} 가 없습니다. 활성 버전 전환은 사람이 합니다.")
        version, qc = rows[0]["version"], rows[0]["query_config"] or {}
        if not qc.get("model_id") or not qc.get("dim"):
            sync = "photo_vector" if kind == "image" else "text_vector"
            raise VectorUnavailable(
                f"active_version.query_config 가 비어 {version} 의 질의 모델·차원을 모릅니다. "
                f"동기화 'python -m rebom.serving.sync {sync}' 가 레지스트리에서 채웁니다. 돌려도 비면 레지스트리 "
                f"{version} 설정에 model_id·dim 이 있는지 사람에게 확인을 요청해 주세요.")
        return VectorSpec(kind, version, str(qc["model_id"]), int(qc["dim"]))

    def vector_stats(self, query: AnimalQuery) -> VectorStats | None:
        """검색과 같은 조건·거리로 전체를 한 번 더 훑는다(dev 모드에서만 부르므로 prod 비용은 없다)."""
        if query.vector is None:
            return None
        cond, args = where(query, self._today(), self._has_care_sido())
        join, join_args = vector_join(query.vector, species=query.species)
        row = self._rows(
            f"WITH d AS (SELECT v.dist FROM service_notice n {join} WHERE {cond}) "
            "SELECT count(dist) AS scored, count(*) - count(dist) AS missing, 1 - min(dist) AS top, "
            "1 - percentile_cont(0.5) WITHIN GROUP (ORDER BY dist) AS median, "
            "(SELECT 1 - dist FROM d WHERE dist IS NOT NULL ORDER BY dist LIMIT 1 OFFSET %s) AS nth FROM d",
            [*join_args, *args, STATS_NTH - 1])[0]
        sim = {k: None if row[k] is None else round(float(row[k]), 4) for k in ("top", "nth", "median")}
        return VectorStats(scored=row["scored"], missing=row["missing"], **sim)

    def shelters(self) -> list[tuple[dict[str, Any], int]]:
        from rebom.storage.silver.transform_shelter_detail import clean_phone
        column = self._has_care_sido()
        sido = care_sido_expr(column)
        sido_ok = "true" if column else "bool_and(jsonb_exists(to_jsonb(n), 'care_sido'))"
        detail_exists = self._rows(
            "SELECT to_regclass('public.service_shelter_detail') IS NOT NULL AS available"
        )[0]["available"]

        if not detail_exists:
            rows = self._rows(
                "SELECT n.care_reg_no, min(n.care_name) AS care_name, "
                "min(n.care_tel) AS care_tel, "
                "min(n.care_address) AS care_address, "
                "CASE WHEN count(DISTINCT n.care_address) = 1 "
                f"AND count(DISTINCT {sido}) = 1 "
                f"THEN min({sido}) END AS care_sido, "
                "bool_and(n.care_address IS NOT NULL) "
                "AND count(DISTINCT n.care_address) = 1 AS care_address_consistent, "
                f"{sido_ok} AS care_sido_available, "
                "count(*) FILTER (WHERE n.status_group = 'PROTECTING') AS protected "
                f"FROM service_notice n WHERE {VISIBLE} "
                "AND n.care_reg_no IS NOT NULL GROUP BY n.care_reg_no "
                "ORDER BY protected DESC, care_name"
            )
            return [({
                "careRegNo": r["care_reg_no"],
                "careNm": r["care_name"],
                "careTel": clean_phone(r.get("detail_care_tel")) or clean_phone(r.get("care_tel")),
                "careAddr": r["care_address"],
                **({"_careSido": r["care_sido"]} if r["care_sido_available"] else {}),
                "_careAddressConsistent": r["care_address_consistent"],
            }, r["protected"]) for r in rows]

        rows = self._rows(
            "WITH centers AS ("
            "SELECT n.care_reg_no, min(n.care_name) AS care_name, "
            "min(n.care_tel) AS care_tel, "
            "min(n.care_address) AS care_address, "
                "CASE WHEN count(DISTINCT n.care_address) = 1 "
                f"AND count(DISTINCT {sido}) = 1 "
                f"THEN min({sido}) END AS care_sido, "
                "bool_and(n.care_address IS NOT NULL) "
                "AND count(DISTINCT n.care_address) = 1 AS care_address_consistent, "
                f"{sido_ok} AS care_sido_available, "
            "count(*) FILTER (WHERE n.status_group = 'PROTECTING') AS protected "
            f"FROM service_notice n WHERE {VISIBLE} "
            "AND n.care_reg_no IS NOT NULL GROUP BY n.care_reg_no"
            ") "
            "SELECT c.*, d.care_tel AS detail_care_tel, "
            "COALESCE(d.latitude, fallback.latitude) AS latitude, "
            "COALESCE(d.longitude, fallback.longitude) AS longitude, "
            "COALESCE(d.coordinate_status, fallback.coordinate_status) AS coordinate_status, "
            "d.facility_type, d.weekday_open_time, d.weekday_close_time, "
            "d.weekend_open_time, d.weekend_close_time, d.closed_days "
            "FROM centers c LEFT JOIN service_shelter_detail d "
            "ON c.care_reg_no = d.care_reg_no "
            "AND c.care_address = d.care_address "
            f"{shelter_fallback_join('c')} "
            "ORDER BY c.protected DESC, c.care_name"
        )

        return [
            ({
                "careRegNo": r["care_reg_no"],
                "careNm": r["care_name"],
                "careTel": clean_phone(r.get("detail_care_tel")) or clean_phone(r.get("care_tel")),
                "careAddr": r["care_address"],
                **({"_careSido": r["care_sido"]} if r["care_sido_available"] else {}),
                "_careAddressConsistent": r["care_address_consistent"],
                "latitude": r["latitude"],
                "longitude": r["longitude"],
                "coordinate_status": r["coordinate_status"],
                "facility_type": r["facility_type"],
                "weekday_open_time": r["weekday_open_time"],
                "weekday_close_time": r["weekday_close_time"],
                "weekend_open_time": r["weekend_open_time"],
                "weekend_close_time": r["weekend_close_time"],
                "closed_days": r["closed_days"],
            }, r["protected"])
            for r in rows
        ]

    def count(self) -> int:
        return self._rows(f"SELECT count(*) AS n FROM service_notice n WHERE {VISIBLE}")[0]["n"]

    def breed_counts(self, species: str) -> tuple[dict[str, int], dict[str, int]]:
        code = SPECIES_CODES[species]
        kinds = self._rows("SELECT breed_name_raw AS name, count(*) AS n FROM service_notice "
                           "WHERE status_group = 'PROTECTING' AND species_code = %s AND breed_name_raw IS NOT NULL "
                           "GROUP BY breed_name_raw", [code])
        similar = self._rows("SELECT t.tag_code, count(DISTINCT t.desertion_no) AS n FROM service_notice_tag t "
                             "JOIN service_notice n USING (desertion_no) WHERE t.searchable AND n.is_mix "
                             "AND n.status_group = 'PROTECTING' AND n.species_code = %s AND t.tag_code LIKE 'breed.%%' "
                             "GROUP BY t.tag_code", [code])
        return {r["name"]: r["n"] for r in kinds}, {r["tag_code"]: r["n"] for r in similar}

    def region_counts(self, species: str) -> dict[str, int]:
        rows = self._rows(f"SELECT {sido_word(self._has_care_sido())} AS word, count(*) AS n FROM service_notice n "
                          "WHERE n.status_group = 'PROTECTING' AND n.species_code = %s GROUP BY 1",
                          [SPECIES_CODES[species]])
        counts: Counter[str] = Counter()
        for r in rows:
            if sido := regions.sido_of(None, r["word"]):
                counts[sido] += r["n"]
        return dict(counts)

    def tag_counts(self) -> dict[str, int]:
        """태그별 보호중 동물 수."""
        rows = self._rows("SELECT t.tag_code, count(DISTINCT t.desertion_no) AS n FROM service_notice_tag t "
                          "JOIN service_notice n USING (desertion_no) "
                          "WHERE t.searchable AND n.status_group = 'PROTECTING' GROUP BY t.tag_code")
        return {r["tag_code"]: r["n"] for r in rows}


def connect_from_settings(dsn: str | None) -> Callable[[], Any]:
    """REBOM_DB_DSN 이 있으면 그것으로, 없으면 Secrets Manager(rebom.common.migrate.db_params)로 붙는다."""
    import psycopg

    if dsn:
        return lambda: psycopg.connect(dsn, autocommit=True)

    def _connect():
        from rebom.common.migrate import db_params

        return psycopg.connect(**db_params(), autocommit=True)

    return _connect

