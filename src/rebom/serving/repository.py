"""동물 데이터 소스. REBOM_DATA_MODE 에 따라 sample(JSON 파일) 또는 db 를 쓴다."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal, Protocol, Sequence

from rebom.common.config import DataMode, Settings
from rebom.serving import breeds
from rebom.storage.cleaning.color import parse_color_tags
from rebom.serving import regions
from rebom.serving.derive import age_years, weight_kg
from rebom.serving.tags import MATCH_RANK, TagGroups, count_tags, load_sample_tags, tag_match
from rebom.tagging import breed_tags, tag_codes

# 축종 코드 (docs/rescue_fields.md)
SPECIES_CODES = {"dog": "417000", "cat": "422400", "etc": "429900"}

SortKey = Literal["latest", "notice_end"]
VectorKind = Literal["text", "image"]


class VectorUnavailable(RuntimeError):
    """벡터 검색에 필요한 설정·키가 없다. 사람이 채워야 하며, 메시지에 무엇을 할지 적는다."""


@dataclass(frozen=True)
class VectorSpec:
    """질의를 임베딩할 조건. RDS active_version 의 version 과 query_config(그 버전의 Gold 레지스트리 model_id·dim)에서 온다.
    저장 벡터와 같은 공간이 되도록 질의도 이 모델·차원으로만 임베딩하고, 벡터 표에서는 이 버전 행만 비교한다."""

    kind: VectorKind
    version: str  # 예: text_embedding@3
    model: str  # 예: gemini-embedding-2
    dim: int  # 예: 768


@dataclass(frozen=True)
class QueryVector:
    spec: VectorSpec
    values: tuple[float, ...]


@dataclass(frozen=True)
class AnimalQuery:
    species: str | None = None  # dog / cat / etc
    state: str | None = None  # protect(보호중) / ended(종료) / available(보호중이고 공고 기간이 끝나 입양 상담 가능)
    sex: str | None = None  # M / F / Q
    neuter: str | None = None  # Y / N (중성화)
    # 품종 (serving/breeds.py). breeds: 공고 품종이 이 계열. similar: 그중 닮은 믹스견도 함께 볼 품종(믹스견 + 사진 품종 태그)
    breeds: tuple[str, ...] = ()
    similar: tuple[str, ...] = ()
    # 털색 계열(보조 필터). 계열이 하나라도 겹치면 통과, 털색 정보가 없는 아이는 남긴다
    colors: tuple[str, ...] = ()
    # 짧은 시·도 이름(serving/regions.py SIDO). 공고의 시·도(care_sido, 없으면 보호소 주소)가 그중 하나면 통과 (예: ("서울", "충남"))
    regions: tuple[str, ...] = ()
    shelter: str | None = None  # 보호소 등록번호(careRegNo), 쉼표로 여러 개 (같은 건물에 시·군마다 따로 등록된 곳)
    q: str | None = None  # 띄어쓰기로 나눈 단어 중 하나라도 특징·품종·색상·발견 장소에 있으면 통과
    age_min: int | None = None  # 추정 나이(살), 이상
    age_max: int | None = None  # 이하
    weight_min: float | None = None  # kg, 이상
    weight_lt: float | None = None  # kg, 미만
    tags: TagGroups = ()  # 사진 태그. 거르지 않고 맞는 아이를 앞에 둔다 (serving/tags.py)
    # 글·사진 질의 벡터 (db 모드만). 글 벡터가 있으면 임계치로 기본 노출·더보기만 남긴다(serving/ranking.py).
    # 사진만이면 임계치 없이 사진 거리 가까운 순, 벡터가 없는 공고는 뒤
    vector: QueryVector | None = None
    # 글+사진 검색일 때 사진 벡터 (vector 는 글 벡터). z합 0.7:0.3 으로 줄 세운다
    image_vector: QueryVector | None = None
    # 부정 처리: 질의 리라이트가 뽑은 '원하지 않는 것'(exclude) 을 글로 임베딩한 벡터. 글 점수에서 0.3 × 유사도를 뺀다
    neg_vector: QueryVector | None = None
    sort: SortKey = "latest"
    page: int = 1
    size: int = 20
    offset: int | None = None  # 시작 위치. 주면 page 대신 쓴다 (첫 화면 20건 뒤 8건씩 더 볼 때)

    @property
    def start(self) -> int:
        return self.offset if self.offset is not None else (self.page - 1) * self.size


@dataclass(frozen=True)
class SearchPage:
    total: int
    rows: list[dict[str, Any]]
    matched: int | None = None  # 태그를 골랐을 때 모두 맞는(all) 아이 수
    excluded: int = 0  # 태그를 골랐을 때 고른 범주에 다른 태그가 붙어서 뺀 아이 수
    main: int | None = None  # 글 벡터 검색일 때 기본 노출 수. 목록의 그 뒤는 더보기 (serving/ranking.py)


@dataclass(frozen=True)
class VectorStats:
    """질의 벡터와의 similarity 분포. 필터(WHERE)를 통과한 공고 전체 기준(다른 태그 제외 전). dev 모드 순위 근거용."""

    scored: int  # 거리가 있는 공고 수
    missing: int  # 거리가 없는 공고 수 (벡터 없음 또는 종료 공고)
    top: float | None  # 가장 높은 similarity
    nth: float | None  # similarity 높은 순 NTH 번째 값 (공고가 그보다 적으면 None)
    median: float | None


STATS_NTH = 100


@dataclass(frozen=True)
class TagRow:
    """service_notice_tag 1행에서 챗봇 근거에 쓰는 칸. 화면용 searchable·displayable 로 거르지 않은 활성 버전 행 전부."""

    code: str  # 예: ear.drop, breed.진도견
    label: str  # 예: 늘어진 귀
    source: str  # photo / text / rule
    task: str  # 예: photo_trait, photo_breed
    rank: int | None = None  # 닮은 품종 순위 (photo_breed)
    similarity: int | None = None  # 닮은 정도 0~100 (photo_breed)


class AnimalRepository(Protocol):
    def search(self, query: AnimalQuery) -> SearchPage: ...

    def get(self, desertion_no: str) -> dict[str, Any] | None: ...

    def shelters(self) -> list[tuple[dict[str, Any], int]]: ...

    def places(self, query: AnimalQuery) -> list[tuple[str, int]]:
        """목록 검색과 같은 조건에 맞는 아이들의 보호소별 마릿수 (지도용). 많은 순."""
        ...

    def count(self) -> int: ...

    def tag_counts(self) -> dict[str, int]: ...

    def breed_counts(self, species: str) -> tuple[dict[str, int], dict[str, int]]:
        """보호중인 아이 기준 (공고 품종 원문별 수, 믹스견의 사진 품종 태그 코드별 수). 품종 필터 목록용."""
        ...

    def region_counts(self, species: str) -> dict[str, int]:
        """보호중인 그 축종 아이의 시·도별 수 (serving/regions.py 이름). 시·도를 못 읽는 공고는 빠진다. 지역 필터 목록용."""
        ...

    def tags_of(self, desertion_no: str) -> frozenset[str]: ...

    def tag_rows(self, nos: Sequence[str]) -> dict[str, list[TagRow]]:
        """공고별 태그 행 전부(닮은 품종 포함). 챗봇 근거용."""
        ...

    def vector_spec(self, kind: VectorKind) -> VectorSpec:
        """활성 버전의 질의 조건. 없으면 VectorUnavailable."""
        ...

    def vector_stats(self, query: AnimalQuery) -> VectorStats | None:
        """query.vector 와의 similarity 분포 (dev 모드에서만 부른다). 벡터가 없으면 None."""
        ...


def shelter_list(shelter: str | None) -> tuple[str, ...]:
    """'311,312' → ('311', '312')."""
    return tuple(s.strip() for s in (shelter or "").split(",") if s.strip())


def count_places(rows: list[tuple[str | None, frozenset[str] | None]], query: AnimalQuery) -> list[tuple[str, int]]:
    """(보호소 번호, 태그) 행 → 보호소별 마릿수. 태그를 골랐으면 목록처럼 다른 태그가 붙은 아이(tag_match None)는 뺀다. 많은 순."""
    counts: dict[str, int] = defaultdict(int)
    for reg, tags in rows:
        if not reg:
            continue
        if query.tags and tag_match(tags or frozenset(), query.tags) is None:
            continue
        counts[reg] += 1
    return sorted(counts.items(), key=lambda x: (-x[1], x[0]))


def _words(q: str | None) -> list[str]:
    # 한 글자 단어(조사 등)는 너무 많이 걸려서 뺀다
    return [w for w in (q or "").split() if len(w) >= 2]


def _breed_ok(raw: dict[str, Any], query: AnimalQuery, tags: frozenset[str]) -> bool:
    if raw.get("kindNm") in breeds.kind_names(query.breeds):
        return True
    return breeds.is_mix(raw.get("kindCd"), raw.get("kindNm")) and bool(tags & set(breeds.similar_codes(query.similar)))


def _matches(raw: dict[str, Any], query: AnimalQuery, today: date, tags: frozenset[str] = frozenset()) -> bool:
    if query.species and raw.get("upKindCd") != SPECIES_CODES[query.species]:
        return False
    if (query.breeds or query.similar) and not _breed_ok(raw, query, tags):
        return False
    if query.neuter and raw.get("neuterYn") != query.neuter:
        return False
    if query.colors:
        have = parse_color_tags(raw.get("colorCd"), raw.get("upKindNm"))[0]
        if have and not set(have) & set(query.colors):
            return False
    state = raw.get("processState") or ""
    if query.state == "protect" and state != "보호중":
        return False
    if query.state == "ended" and not state.startswith("종료"):
        return False
    if query.state == "available":  # 보호중 + 공고 종료일이 오늘 전(없으면 가능). 프론트 isAvailable 과 같은 뜻
        end = raw.get("noticeEdt") or ""
        if state != "보호중" or (end and end >= today.strftime("%Y%m%d")):
            return False
    if query.sex and raw.get("sexCd") != query.sex:
        return False
    if query.shelter and raw.get("careRegNo") not in shelter_list(query.shelter):
        return False
    if query.regions and regions.sido_of(raw.get("_careSido"), raw.get("careAddr")) not in {regions.short_name(r) for r in query.regions}:
        return False
    if query.age_min is not None or query.age_max is not None:
        age = age_years(raw.get("age"), today)
        if age is None:
            return False
        if query.age_min is not None and age < query.age_min:
            return False
        if query.age_max is not None and age > query.age_max:
            return False
    if query.weight_min is not None or query.weight_lt is not None:
        kg = weight_kg(raw.get("weight"), raw.get("upKindNm"))
        if kg is None:
            return False
        if query.weight_min is not None and kg < query.weight_min:
            return False
        if query.weight_lt is not None and kg >= query.weight_lt:
            return False
    words = _words(query.q)
    if words:
        text = " ".join(
            raw.get(k, "") for k in ("specialMark", "kindFullNm", "colorCd", "happenPlace", "sfeSoci")
        )
        if not any(w in text for w in words):
            return False
    return True


def _sort_key(sort: SortKey, today: date):
    today_s = today.strftime("%Y%m%d")
    if sort == "notice_end":
        # 아직 공고 중인 아이를 종료일 가까운 순으로 먼저, 공고가 끝난 아이는 그 뒤
        def key(r: dict[str, Any]):
            end = r.get("noticeEdt") or "99999999"
            return (end < today_s, end, r["desertionNo"])

        return key, False
    return (lambda r: (r.get("happenDt", ""), r["desertionNo"])), True


class SampleRepository:
    """data/sample/ 의 구조동물 샘플을 메모리에 올려 두고 필터링한다.

    사진 태그는 같은 폴더의 photo_tags.json(scripts/serve/make_sample_photo_tags.py 가 만든 실제 태거 결과)에서 읽는다.
    """

    def __init__(self, path: Path, tags_path: Path | None = None):
        with path.open(encoding="utf-8") as f:
            rows = json.load(f)
        # desertionNo 없는 빈 항목은 버린다. 혹시 남아 있을 대표자 실명은 메모리에도 두지 않는다
        self._rows = [
            {k: v for k, v in r.items() if k != "careOwnerNm"}
            for r in rows
            if r.get("desertionNo")
        ]
        self._by_id = {r["desertionNo"]: r for r in self._rows}
        self._tags = load_sample_tags(tags_path or path.with_name("photo_tags.json"))

    def search(self, query: AnimalQuery, today: date | None = None) -> SearchPage:
        today = today or date.today()
        hits = [r for r in self._rows if _matches(r, query, today, self.tags_of(r["desertionNo"]))]
        key, reverse = _sort_key(query.sort, today)
        hits.sort(key=key, reverse=reverse)
        matched, excluded = None, 0
        if query.tags:
            ranked = [(r, tag_match(self.tags_of(r["desertionNo"]), query.tags)) for r in hits]
            excluded = sum(1 for _, m in ranked if m is None)
            ranked = [(r, m) for r, m in ranked if m is not None]
            ranked.sort(key=lambda x: MATCH_RANK[x[1]])  # 안정 정렬이라 같은 단계 안에서는 고른 정렬이 유지된다
            hits = [r for r, _ in ranked]
            matched = sum(1 for _, m in ranked if m == "all")
        start = query.start
        return SearchPage(len(hits), hits[start : start + query.size], matched, excluded)

    def get(self, desertion_no: str) -> dict[str, Any] | None:
        return self._by_id.get(desertion_no)

    def places(self, query: AnimalQuery, today: date | None = None) -> list[tuple[str, int]]:
        today = today or date.today()
        hits = [r for r in self._rows if _matches(r, query, today, self.tags_of(r["desertionNo"]))]
        return count_places([(r.get("careRegNo"), self.tags_of(r["desertionNo"])) for r in hits], query)

    def shelters(self) -> list[tuple[dict[str, Any], int]]:
        """보호소별 대표 행과 보호중 동물 수. 보호중 많은 순."""
        first: dict[str, dict[str, Any]] = {}
        protected: dict[str, int] = defaultdict(int)
        for r in self._rows:
            reg = r.get("careRegNo")
            if not reg:
                continue
            first.setdefault(reg, r)
            if r.get("processState") == "보호중":
                protected[reg] += 1
        out = [(row, protected[reg]) for reg, row in first.items()]
        out.sort(key=lambda x: (-x[1], x[0].get("careNm") or ""))
        return out

    def count(self) -> int:
        return len(self._rows)

    def tags_of(self, desertion_no: str) -> frozenset[str]:
        return self._tags.get(desertion_no, frozenset())

    def tag_rows(self, nos: Sequence[str]) -> dict[str, list[TagRow]]:
        """photo_tags.json 은 코드만 있어 이름은 사전(tag_codes)에서, 출처는 사진으로 채운다. 순위·유사도는 없다."""
        out = {}
        for no in nos:
            codes = sorted(self.tags_of(no))
            if codes:
                out[no] = [TagRow(c, tag_codes.get(c).label, "photo",
                                  breed_tags.TASK if c.startswith(tag_codes.BREED_PREFIX) else "photo_trait")
                           for c in codes]
        return out

    def breed_counts(self, species: str) -> tuple[dict[str, int], dict[str, int]]:
        rows = [r for r in self._rows if r.get("processState") == "보호중" and r.get("upKindCd") == SPECIES_CODES[species]]
        kinds = Counter(r.get("kindNm") for r in rows if r.get("kindNm"))
        similar = Counter(c for r in rows if breeds.is_mix(r.get("kindCd"), r.get("kindNm"))
                          for c in self.tags_of(r["desertionNo"]) if c.startswith("breed."))
        return dict(kinds), dict(similar)

    def region_counts(self, species: str) -> dict[str, int]:
        found = (regions.sido_of(r.get("_careSido"), r.get("careAddr")) for r in self._rows
                 if r.get("processState") == "보호중" and r.get("upKindCd") == SPECIES_CODES[species])
        return dict(Counter(s for s in found if s))

    def tag_counts(self) -> dict[str, int]:
        """태그별 보호중 동물 수 (검색 화면은 보호중만 보여 준다)."""
        protected = {r["desertionNo"] for r in self._rows if r.get("processState") == "보호중"}
        return dict(count_tags(tags for no, tags in self._tags.items() if no in protected))

    def vector_spec(self, kind: VectorKind) -> VectorSpec:
        raise VectorUnavailable("sample 모드에는 벡터가 없습니다")

    def vector_stats(self, query: AnimalQuery) -> VectorStats | None:
        return None


def build_repository(settings: Settings) -> AnimalRepository:
    if settings.data_mode == DataMode.SAMPLE:
        return SampleRepository(settings.sample_path)
    from rebom.serving.db_repository import DbRepository, connect_from_settings

    return DbRepository(connect_from_settings(settings.db_dsn), settings.image_base_url)
