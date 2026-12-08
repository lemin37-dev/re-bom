"""검색 API 응답 모양. 공공 API 원본 필드를 화면용 이름으로 옮긴다.

보호소 대표자 실명(careOwnerNm)과 동물등록번호(rfidCd)는 응답에 넣지 않는다.
필드를 허용 목록으로만 옮기므로 원본에 새 필드가 생겨도 그대로 새어 나가지 않는다.
"""
from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer
from pydantic.alias_generators import to_camel

from rebom.storage.cleaning.region import normalize_sido
from rebom.serving.derive import age_label, age_years, birth_year, sido, sigungu, size, weight_kg
from rebom.serving.tags import TagMatch, chips
from rebom.storage.cleaning.color import parse_color_tags
from rebom.embedding.cat_color import shows_color

PHOTO_KEYS = tuple(f"popfile{i}" for i in range(1, 9))


class _Model(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class _DevOnly(_Model):
    """dev 모드에서만 채우는 칸(_dev_only)이 비어 있으면 응답에서 키를 아예 뺀다. prod 응답에 null 로도 보이지 않게."""

    _dev_only: ClassVar[tuple[str, ...]] = ()

    @model_serializer(mode="wrap")
    def _drop_dev_only(self, handler):
        data = handler(self)
        if isinstance(data, dict):
            for name in self._dev_only:
                field = type(self).model_fields[name]
                for key in (name, field.alias):
                    if key in data and data[key] is None:
                        del data[key]
        return data


# ---- dev 모드 순위 근거 (serving/rank_debug.py) ----

class FilterHit(_Model):
    name: str  # species / state / sex / shelter / region / age / weight / q
    condition: str  # 질의에서 고른 값 (예: dog, 서울,경기, 10.0kg 미만)
    value: str | None = None  # 이 공고의 실제 값 (예: 개 (417000), 8.0kg, 검색어→걸린 칸)


class TagCheck(_Model):
    category: str  # fur / ear / eye
    label: str
    exclusive: bool  # True 면 다른 태그가 붙었을 때 결과에서 뺀다 (지금 강아지 범주는 모두)
    picked: list[str]  # 고른 태그
    have: list[str]  # 이 아이의 그 범주 태그
    result: Literal["match", "other", "unknown"]  # 맞음 / 다름 / 정보 없음


class VectorHit(_Model):
    kind: str  # text / image
    version: str  # 비교한 활성 버전 (예: text_embedding@3)
    model: str
    distance: float | None = None  # 코사인 거리. 벡터가 없거나 종료 공고면 null
    similarity: float | None = None  # 1 - 거리


class RankDebug(_Model):
    position: int  # 전체 결과에서 몇 번째 (1부터)
    filters: list[FilterHit]
    tag_match: TagMatch | None = None
    tags: list[TagCheck] = []
    vector: VectorHit | None = None
    sort_key: str  # 마지막 정렬 칸: happenDate / noticeEnd
    sort_value: str | None = None


class QueryVectorInfo(_Model):
    kind: str
    version: str
    model: str
    dim: int


class SimilarityStats(_Model):
    """질의 벡터와의 similarity 분포. 필터를 통과한 공고 전체 기준(다른 태그 제외 전)."""

    scored: int  # 거리가 있는 공고 수
    missing: int  # 거리가 없는 공고 수 (벡터 없음 또는 종료 공고). 이 공고들은 맨 뒤
    top: float | None = None
    nth_rank: int  # nth 가 몇 번째 값인지 (100)
    nth: float | None = None  # similarity 높은 순 nth_rank 번째 값. 공고가 그보다 적으면 null
    median: float | None = None


class PageDebug(_Model):
    env: str
    data_mode: str
    order: list[str]  # 정렬 순서 설명 (위에서부터 적용)
    excluded: int  # 반대 태그로 뺀 아이 수
    vector: QueryVectorInfo | None = None
    similarity: SimilarityStats | None = None  # 질의 벡터가 있을 때만


class Shelter(_Model):
    lat: float | None = None
    lng: float | None = None
    coordinate_status: str | None = None
    facility_type: str | None = None
    weekday_open_time: str | None = None
    weekday_close_time: str | None = None
    weekend_open_time: str | None = None
    weekend_close_time: str | None = None
    closed_days: str | None = None
    reg_no: str | None = None
    name: str | None = None
    tel: str | None = None
    addr: str | None = None
    sido: str | None = None
    sigungu: str | None = None


class ShelterSummary(Shelter):
    animal_count: int  # 보호중인 동물 수



class PhotoTag(_Model):
    code: str  # 예: ear.drop
    label: str  # 예: 늘어진 귀


class AnimalSummary(_DevOnly):
    _dev_only: ClassVar[tuple[str, ...]] = ("rank",)
    desertion_no: str
    notice_no: str | None = None
    species: str | None = None  # 개 / 고양이 / 기타축종
    species_code: str | None = None
    breed: str | None = None
    color: str | None = None
    color_groups: list[str] = []  # 털색 계열(흰색계열 …, 털색 필터와 같은 값). db 모드는 RDS color_tag, sample 모드는 원문에서
    sex: str | None = None  # M / F / Q
    neutered: str | None = None  # Y / N / U
    age_text: str | None = None  # 원문 그대로 (예: "2026(60일미만)(년생)"). 파싱은 정제 단계에서
    weight_text: str | None = None  # 원문 그대로 (예: "0.8~0.9(Kg)")
    age_years: int | None = None  # 출생연도 기준 추정 나이 (sample 모드 임시 파싱)
    age_label: str | None = None  # "60일 미만", "1살 미만", "3살"
    birth_year: int | None = None  # 출생 연도 (db 모드: RDS birth_year, sample 모드: 원문 앞 네 자리)
    weight_kg: float | None = None  # Silver weight_kg 와 같음: 범위는 큰 값, g→kg, 이상치 None
    size: str | None = None  # 개만 small / medium / large (10kg 미만 · 25kg 미만 · 이상). weight_kg 로 계산
    state: str | None = None  # 보호중 / 종료(입양) ...
    is_protected: bool
    special_mark: str | None = None
    # 한 줄 소개: 활성 글 임베딩 버전의 카드 글(A4: 털색·성격·생김새·건강·특징·크기, 가린 글). 없으면 null → 화면은 special_mark
    intro: str | None = None
    thumbnail: str | None = None
    photos: list[str]
    happen_date: str | None = None
    happen_place: str | None = None
    notice_start: str | None = None
    notice_end: str | None = None
    org_name: str | None = None
    shelter: Shelter
    updated_at: str | None = None
    photo_tags: list[PhotoTag] = []  # 대표 사진을 보고 모델이 붙인 태그 (serving/tags.py)
    tag_match: TagMatch | None = None  # 태그를 골랐을 때만: all · some · unknown · other
    similarity: float | None = None  # 글·사진으로 찾을 때만: 1 - 코사인 거리. 벡터가 없는 공고는 null
    rank: RankDebug | None = None  # REBOM_ENV=dev 에서만: 순위 근거. prod 에서는 키가 없다


class AnimalDetail(AnimalSummary):
    end_reason: str | None = None
    health_check: str | None = None
    vaccination_check: str | None = None
    sociality: str | None = None  # sfeSoci
    health_note: str | None = None  # sfeHealth
    etc_note: str | None = None  # etcBigo


class AnimalPage(_DevOnly):
    _dev_only: ClassVar[tuple[str, ...]] = ("debug",)
    total: int
    matched: int | None = None  # 태그를 골랐을 때 고른 범주가 모두 맞는 아이 수 (이 아이들이 맨 앞)
    # 글로 찾을 때(글만·글+사진) 기본 노출 수. 목록의 main 번째 뒤는 '더보기'(조금 덜 비슷한 아이). 그 밖에는 null
    main: int | None = None
    page: int
    size: int
    items: list[AnimalSummary]
    debug: PageDebug | None = None  # REBOM_ENV=dev 에서만: 정렬 순서 설명. prod 에서는 키가 없다


class PlaceCount(_Model):
    reg_no: str  # 보호소 등록번호
    count: int  # 조건에 맞는 아이 수


class PlaceList(_Model):
    """지도용: 목록 검색과 같은 조건에 맞는 아이들의 보호소별 마릿수. 문장·사진은 거르지 않으므로 마릿수에 영향이 없다."""
    total: int
    items: list[PlaceCount]


class ShelterList(_Model):
    total: int
    items: list[ShelterSummary]


class TagOption(_Model):
    code: str  # 예: ear.drop
    label: str  # 예: 늘어진 귀
    count: int  # 이 태그가 붙은 보호중 동물 수


class TagCategory(_Model):
    key: str  # fur / ear / eye
    label: str
    tags: list[TagOption]


class TagCatalog(_Model):
    species: str  # dog / cat
    categories: list[TagCategory]  # 이 종의 태그 세트. 아직 없는 종은 빈 목록


class BreedOption(_Model):
    name: str  # 예: 푸들 (강아지는 62종 이름, 고양이는 공고 품종 원문)
    count: int  # 이 품종인 보호중 동물 수
    similar_count: int  # 이 품종을 닮은 보호중 믹스견 수 (with_similar 로 함께 볼 때 더해짐, 고양이는 0)


class BreedCatalog(_Model):
    species: str  # dog / cat
    breeds: list[BreedOption]


class RegionOption(_Model):
    name: str  # 짧은 시·도 이름 (serving/regions.py SIDO, 예: 충남, 전남·광주). GET /animals?region= 에 그대로 쓴다
    count: int  # 이 시·도의 보호중 동물 수


class RegionCatalog(_Model):
    species: str  # dog / cat
    regions: list[RegionOption]  # 16개 시·도 전부, 목록 순서


class RewriteConditions(_Model):
    species: str | None = None  # dog / cat
    regions: list[str] = []  # 시·도 (예: 경기)
    sex: str | None = None  # M / F
    neuter: str | None = None  # Y / N
    size: str | None = None  # small / medium / large (개만)
    breed: str | None = None  # 첫 품종 (조건 창은 품종 하나). breed_mode 가 similar 면 닮은 믹스견도 함께(with_similar)
    colors: list[str] = []  # 털색 계열
    tags: list[str] = []  # 사진 태그 코드 (털·귀·눈매)
    breeds: list[str] = []  # 뽑은 품종 전부
    breed_mode: str | None = None  # exact(그 품종만) / similar(닮은 믹스견까지)
    exclude: list[str] = []  # 원하지 않는 것. 검색 GET /animals 의 exclude 로 보내면 순위를 내린다


class RewriteChange(_Model):
    from_: str = Field(alias="from")  # 원문 구절 (예: 피부병 없는)
    to: str  # 바꾼 말 (예: 피부가 건강한)
    kind: str  # negation(부정 → 긍정) / expansion(두루뭉술한 말 → 카드 말)


class QueryRewriteOut(_Model):
    conditions: RewriteConditions
    rest_text: str  # 조건을 뺀 남은 문장. 글 벡터 검색에 쓰고, 비면 조건만으로 찾는다
    changes: list[RewriteChange] = []  # v3: 남은 문장에서 바꾼 말 (화면·로그용, 검색에는 rest_text 만 씀)
    source: str  # model / fallback (원문 그대로)
    reason: str | None = None  # fallback 이유: empty / no_key / model_error / bad_answer
    version: dict  # prompt · model · provider · effort


class Health(_Model):
    status: str
    data_mode: str
    env: str  # dev / prod
    animal_count: int


def _photos(raw: dict[str, Any]) -> list[str]:
    return [raw[k] for k in PHOTO_KEYS if raw.get(k)]


def _breed(raw: dict[str, Any]) -> str | None:
    """기타 축종은 kindNm 이 '기타축종' 이고 실제 이름은 kindFullNm('[기타축종] 토끼')에만 있다."""
    name = raw.get("kindNm")
    full = raw.get("kindFullNm") or ""
    if not name or name == "기타축종":
        return full.split("]", 1)[-1].strip() or name
    return name


def shelter_of(raw: dict[str, Any]) -> Shelter:
    addr = raw.get("careAddr")
    return Shelter(
        reg_no=raw.get("careRegNo"),
        name=raw.get("careNm"),
        tel=raw.get("careTel"),
        addr=addr,
        sido=normalize_sido(
            raw.get("_careSido") or addr
            if raw.get("_careAddressConsistent") is True
            or "_careSido" not in raw
            else raw.get("_careSido")
        ),
        sigungu=sigungu(addr),
        lat=raw.get("latitude") if raw.get("coordinate_status") == "range_valid" else None,
        lng=raw.get("longitude") if raw.get("coordinate_status") == "range_valid" else None,
        coordinate_status=raw.get("coordinate_status"),
        facility_type=raw.get("facility_type"),
        weekday_open_time=raw.get("weekday_open_time"),
        weekday_close_time=raw.get("weekday_close_time"),
        weekend_open_time=raw.get("weekend_open_time"),
        weekend_close_time=raw.get("weekend_close_time"),
        closed_days=raw.get("closed_days"),
    )


def _color_fields(raw: dict[str, Any]) -> dict[str, Any]:
    """털색 원문과 털색 계열. 고양이 털색 칸에 색이 아닌 말(예: '허피스감염')이 있으면 둘 다 비운다(12-08, cat_color.shows_color)."""
    color = raw.get("colorCd")
    if str(raw.get("upKindCd") or "") == "422400" and not shows_color(color):
        return {"color": None, "color_groups": []}
    groups = raw["_colorGroups"] if "_colorGroups" in raw else list(parse_color_tags(color)[0] or [])
    return {"color": color, "color_groups": groups}


def _summary_fields(raw: dict[str, Any], tags: Iterable[str] = (), today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    kg = raw["_weightKg"] if "_weightKg" in raw else weight_kg(raw.get("weight"), raw.get("upKindNm"))
    # db 모드는 정제된 값을 _ 키로 넘긴다(원문 파싱 안 함). sample 모드는 원문에서 계산한다
    photos = raw["_photos"] if "_photos" in raw else _photos(raw)
    thumbnail = raw["_thumbnail"] if "_thumbnail" in raw else (photos[0] if photos else None)
    return {
        "desertion_no": raw["desertionNo"],
        "notice_no": raw.get("noticeNo"),
        "species": raw.get("upKindNm"),
        "species_code": raw.get("upKindCd"),
        "breed": _breed(raw),
        **_color_fields(raw),
        "sex": raw.get("sexCd"),
        "neutered": raw.get("neuterYn"),
        "age_text": raw.get("age"),
        "weight_text": raw.get("weight"),
        "age_years": raw["_ageYears"] if "_ageYears" in raw else age_years(raw.get("age"), today),
        "age_label": raw["_ageLabel"] if "_ageLabel" in raw else age_label(raw.get("age"), today),
        "birth_year": raw["_birthYear"] if "_birthYear" in raw else birth_year(raw.get("age")),
        "weight_kg": kg,
        "size": size(kg, raw.get("upKindCd")),
        "state": raw.get("processState"),
        "is_protected": raw["_isProtected"] if "_isProtected" in raw else raw.get("processState") == "보호중",
        "special_mark": raw.get("specialMark"),
        "intro": raw.get("_intro"),
        "thumbnail": thumbnail,
        "photos": photos,
        "happen_date": raw.get("happenDt"),
        "happen_place": raw.get("happenPlace"),
        "notice_start": raw.get("noticeSdt"),
        "notice_end": raw.get("noticeEdt"),
        "org_name": raw.get("orgNm"),
        "shelter": shelter_of(raw),
        "updated_at": raw.get("updTm"),
        "photo_tags": chips(tags),
        "similarity": raw.get("_similarity"),
    }


def to_summary(raw: dict[str, Any], tags: Iterable[str] = ()) -> AnimalSummary:
    return AnimalSummary(**_summary_fields(raw, tags))


def to_detail(raw: dict[str, Any], tags: Iterable[str] = ()) -> AnimalDetail:
    return AnimalDetail(
        **_summary_fields(raw, tags),
        end_reason=raw.get("endReason"),
        health_check=raw.get("healthChk"),
        vaccination_check=raw.get("vaccinationChk"),
        sociality=raw.get("sfeSoci"),
        health_note=raw.get("sfeHealth"),
        etc_note=raw.get("etcBigo"),
    )
