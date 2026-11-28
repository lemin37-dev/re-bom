"""Re:봄 검색 API (FastAPI).

실행 (레포 루트에서, pip install -e ".[serve]" 후):
    uvicorn rebom.serving.app:create_app --factory --reload

글·사진으로 찾기(GET /animals?text=…, POST /animals/photo-search)는 db 모드에서만 된다. 질의를 Gemini 로 임베딩하므로
요청마다 비용이 든다(사진 1장 약 $0.000116, embedding/gemini.py 실측).
"""
from __future__ import annotations

import logging
from dataclasses import replace
from typing import Callable, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware

from rebom.common.config import DataMode, Settings, get_settings
from rebom.serving.query_embed import BadQueryImage, Embedder, QueryEmbedder, default_embedder
from rebom.serving.repository import (
    AnimalQuery, AnimalRepository, QueryVector, VectorKind, VectorUnavailable, build_repository,
)
from rebom.serving.schemas import (
    AnimalDetail,
    AnimalPage,
    Health,
    PlaceCount,
    PlaceList,
    ShelterList,
    ShelterSummary,
    TagCatalog,
    shelter_of,
    to_detail,
    to_summary,
)
from rebom.serving import lab
from rebom.serving.tags import catalog, parse_tags, tag_match

log = logging.getLogger(__name__)
IMAGE_TYPES = ("image/jpeg", "image/png", "image/webp", "image/gif")
KIND_LABEL = {"text": "글", "image": "사진"}


def filters(
    species: Literal["dog", "cat", "etc"] | None = None,
    state: Literal["protect", "ended"] | None = None,
    sex: Literal["M", "F", "Q"] | None = None,
    region: str | None = Query(None, max_length=100, description="시·도 단어, 쉼표로 여러 개 (예: 서울,경기)"),
    shelter: str | None = Query(None, max_length=600, description="보호소 등록번호(careRegNo), 쉼표로 여러 개"),
    q: str | None = Query(None, max_length=200, description="띄어쓰기로 나눈 단어 중 하나라도 포함"),
    age_min: int | None = Query(None, ge=0, le=40),
    age_max: int | None = Query(None, ge=0, le=40),
    weight_min: float | None = Query(None, ge=0),
    weight_lt: float | None = Query(None, gt=0),
    tags: str | None = Query(
        None, max_length=300,
        description="사진 태그 코드, 쉼표로 여러 개 (예: ear.drop,fur.fluffy). 거르지 않고 맞는 아이를 앞에 둔다. 털이 반대인 아이만 뺀다",
    ),
    sort: Literal["latest", "notice_end"] = "latest",
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
) -> AnimalQuery:
    regions = tuple(t.strip() for t in (region or "").split(",") if t.strip())
    try:
        tag_groups = parse_tags(tags)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return AnimalQuery(
        species=species, state=state, sex=sex, regions=regions, shelter=shelter, q=q,
        age_min=age_min, age_max=age_max, weight_min=weight_min, weight_lt=weight_lt,
        tags=tag_groups, sort=sort, page=page, size=size,
    )


def create_app(settings: Settings | None = None,
               embedder_factory: Callable[[int], Embedder] = default_embedder) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="Re:봄 검색 API", version="0.1.0")
    app.state.settings = settings
    app.state.repo = build_repository(settings)
    app.state.embedder = QueryEmbedder(embedder_factory)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )

    def repo(request: Request) -> AnimalRepository:
        return request.app.state.repo

    def embed(r: AnimalRepository, kind: VectorKind, make: Callable, data: str | bytes) -> QueryVector:
        try:
            return make(r.vector_spec(kind), data)
        except VectorUnavailable as exc:  # 사람이 채워야 하는 설정·키. 메시지에 할 일이 있다
            log.error("%s 벡터 검색 불가: %s", KIND_LABEL[kind], exc)
            raise HTTPException(status_code=503, detail=f"{KIND_LABEL[kind]} 벡터 검색을 쓸 수 없습니다. {exc}") from None
        except BadQueryImage as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        except Exception:  # noqa: BLE001 - 키·네트워크·모델 오류. 내용은 로그에만 남긴다
            log.exception("질의 임베딩 실패 (%s)", kind)
            raise HTTPException(status_code=503, detail="질의를 임베딩하지 못했습니다. 잠시 뒤 다시 시도해 주세요.") from None

    def page_of(r: AnimalRepository, query: AnimalQuery) -> AnimalPage:
        result = r.search(query)
        items = []
        for x in result.rows:
            tags = x["_tags"] if "_tags" in x else r.tags_of(x["desertionNo"])  # db 모드는 한 번에 읽어 둔다
            item = to_summary(x, tags)
            if query.tags:
                item.tag_match = tag_match(tags, query.tags)
            items.append(item)
        return AnimalPage(total=result.total, matched=result.matched, page=query.page, size=query.size, items=items)

    @app.get("/livez")
    def livez() -> dict[str, str]:
        """프로세스만 본다(liveness). DB 가 잠깐 끊겨도 파드를 재시작하지 않게 DB 를 부르지 않는다."""
        return {"status": "ok"}

    @app.get("/health", response_model=Health, response_model_by_alias=True)
    def health(r: AnimalRepository = Depends(repo)) -> Health:
        """DB 까지 본다(readiness)."""
        return Health(status="ok", data_mode=settings.data_mode.value, animal_count=r.count())

    @app.get("/animals", response_model=AnimalPage, response_model_by_alias=True)
    def list_animals(
        request: Request,
        query: AnimalQuery = Depends(filters),
        text: str | None = Query(
            None, max_length=200,
            description="문장으로 찾기 (예: 겁이 많지만 사람을 좋아하는 아이). 보호중 공고의 글 벡터와 가까운 순. "
                        "거르지 않고 순서만 바꾼다. sample 모드는 벡터가 없어 q 와 같은 단어 포함으로 거른다",
        ),
        r: AnimalRepository = Depends(repo),
    ) -> AnimalPage:
        if text and text.strip():
            if settings.data_mode == DataMode.SAMPLE:
                query = replace(query, q=text)
            else:
                query = replace(query, vector=embed(r, "text", request.app.state.embedder.text, text))
        return page_of(r, query)

    @app.get("/animals/places", response_model=PlaceList, response_model_by_alias=True)
    def animal_places(
        query: AnimalQuery = Depends(filters),
        text: str | None = Query(None, max_length=200, description="GET /animals 와 같음. 거르지 않으므로 db 모드는 쓰지 않는다"),
        r: AnimalRepository = Depends(repo),
    ) -> PlaceList:
        """지도용: GET /animals 와 같은 조건에 맞는 아이들의 보호소별 마릿수. page·size·sort 는 쓰지 않는다.
        문장·사진은 순서만 바꾸므로 마릿수가 같다(sample 모드의 문장은 단어 포함으로 거름)."""
        if text and text.strip() and settings.data_mode == DataMode.SAMPLE:
            query = replace(query, q=text)
        items = [PlaceCount(reg_no=reg, count=n) for reg, n in r.places(query)]
        return PlaceList(total=sum(i.count for i in items), items=items)

    @app.post(
        "/animals/photo-search", response_model=AnimalPage, response_model_by_alias=True,
        openapi_extra={"requestBody": {"required": True, "content": {
            t: {"schema": {"type": "string", "format": "binary"}} for t in IMAGE_TYPES}}},
    )
    async def photo_search(request: Request, query: AnimalQuery = Depends(filters),
                           r: AnimalRepository = Depends(repo)) -> AnimalPage:
        """사진으로 찾기. 본문에 사진 파일을 그대로 보낸다(Content-Type: image/*). 필터는 GET /animals 와 같다.
        공고마다 가장 닮은 사진 칸의 거리로 줄 세운다."""
        data = await request.body()
        if not data:
            raise HTTPException(status_code=422, detail="사진이 비어 있습니다.")
        vector = embed(r, "image", request.app.state.embedder.image, data)
        return page_of(r, replace(query, vector=vector))

    @app.get("/tags", response_model=TagCatalog, response_model_by_alias=True)
    def list_tags(
        species: Literal["dog", "cat"] = Query("dog", description="태그 세트를 볼 종. 고양이 태그 세트는 준비 중이라 비어 있다"),
        r: AnimalRepository = Depends(repo),
    ) -> TagCatalog:
        return TagCatalog(**catalog(species, r.tag_counts()))

    @app.get("/shelters", response_model=ShelterList, response_model_by_alias=True)
    def list_shelters(r: AnimalRepository = Depends(repo)) -> ShelterList:
        items = [
            ShelterSummary(**shelter_of(row).model_dump(), animal_count=n) for row, n in r.shelters()
        ]
        return ShelterList(total=len(items), items=items)

    if settings.search_lab and settings.data_mode == DataMode.DB:
        _add_lab(app, settings, repo, embed)

    @app.get("/animals/{desertion_no}", response_model=AnimalDetail, response_model_by_alias=True)
    def get_animal(desertion_no: str, r: AnimalRepository = Depends(repo)) -> AnimalDetail:
        raw = r.get(desertion_no)
        if raw is None:
            raise HTTPException(status_code=404, detail="해당 구조번호의 동물이 없습니다.")
        return to_detail(raw, raw["_tags"] if "_tags" in raw else r.tags_of(desertion_no))

    return app


def _add_lab(app: FastAPI, settings: Settings, repo: Callable, embed: Callable) -> None:
    """로컬 검색 품질 실험실 (serving/lab.py). REBOM_SEARCH_LAB=1 이고 db 모드일 때만 붙는다."""
    cache = lab.VectorCache()
    log.warning("검색 실험실 /lab/* 이 켜져 있습니다 (REBOM_SEARCH_LAB). 로컬에서만 쓰세요")

    @app.post("/lab/scores", include_in_schema=False)
    async def lab_scores(request: Request, query: AnimalQuery = Depends(filters),
                         text: str | None = Query(None, max_length=200), r=Depends(repo)) -> dict:
        """후보 전체의 글·사진 유사도. 본문에 사진을 보내면 사진도(없으면 글만)."""
        data = await request.body()
        text = (text or "").strip()
        tvec = ivec = None
        try:
            if text:
                spec = r.vector_spec("text")
                tvec = cache.get("text", spec.version, text, lambda: embed(r, "text", request.app.state.embedder.text, text))
            if data:
                spec = r.vector_spec("image")
                ivec = cache.get("image", spec.version, data,
                                 lambda: embed(r, "image", request.app.state.embedder.image, data))
        except VectorUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from None
        nos, tdist, ihits, tags = r.lab_candidates(query, tvec, ivec)
        rows = lab.score_rows(tdist, ihits, nos, tags, query.tags)
        return {"textVersion": tvec.spec.version if tvec else None, "imageVersion": ivec.spec.version if ivec else None,
                "filtered": len(nos), "zFixed": lab.Z_FIXED,
                "columns": ["desertionNo", "textSim", "imageSim", "imageSlot", "tagMatch"], "rows": rows}

    @app.get("/lab/notices", include_in_schema=False)
    def lab_notices(ids: str = Query(..., max_length=4000), text: str | None = Query(None, max_length=200),
                    tags: str | None = Query(None, max_length=300), r=Depends(repo)) -> dict:
        """보이는 공고의 내용과 근거(질의와 겹치는 글 조각, 고른 태그의 맞음·다름)."""
        nos = [x for x in ids.split(",") if x][:60]
        terms = lab.query_terms(text)
        groups = parse_tags(tags)
        items = []
        for raw, have, slots in r.lab_notices(nos):
            item = to_detail(raw, have).model_dump(by_alias=True)
            item["imageSlots"] = slots
            item["textEvidence"] = lab.text_evidence(raw, terms)
            item["tagEvidence"] = lab.tag_evidence(have, groups)
            items.append(item)
        return {"terms": terms, "items": items}
