"""Re:봄 검색 API (FastAPI).

실행 (레포 루트에서, pip install -e ".[serve]" 후):
    uvicorn rebom.serving.app:create_app --factory --reload

글·사진으로 찾기(GET /animals?text=…, POST /animals/photo-search)는 db 모드에서만 된다. 질의를 Gemini 로 임베딩하므로
요청마다 비용이 든다(사진 1장 약 $0.000116, embedding/gemini.py 실측).
"""
from __future__ import annotations

import logging
import time
from dataclasses import asdict, replace
from datetime import date
from typing import Callable, Literal

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool

from rebom.common.config import DataMode, Settings, get_settings
from rebom.serving.chat import api as chat_api
from rebom.serving.chat.answer import Answerer
from rebom.serving.chat.router import ChatRouter
from rebom.serving.chat.store import MemoryChatStore
from rebom.serving.ops_api import build_router, load_catalog
from rebom.serving.ops_auth import LoginLimiter
from rebom.serving.query_embed import BadQueryImage, Embedder, QueryEmbedder, default_embedder
from rebom.serving.rank_debug import explain, page_debug
from rebom.serving.repository import (
    AnimalQuery, AnimalRepository, QueryVector, VectorKind, VectorUnavailable, build_repository,
)
from rebom.serving.schemas import (
    AnimalDetail,
    AnimalPage,
    BreedCatalog,
    Health,
    PageDebug,
    PlaceCount,
    PlaceList,
    QueryRewriteOut,
    RegionCatalog,
    RegionOption,
    RewriteChange,
    RewriteConditions,
    RankDebug,
    ShelterList,
    ShelterSummary,
    TagCatalog,
    shelter_of,
    to_detail,
    to_summary,
)
from rebom.serving import breeds, regions
from rebom.serving.query_rewrite import QueryRewriter
from rebom.serving.rewrite_trace import MemoryRewriteTraceStore, save_quietly, trace_of
from rebom.serving.tags import catalog, parse_tags, tag_match

log = logging.getLogger(__name__)
COLOR_GROUPS = ("흰색계열", "검정계열", "갈색계열", "노랑계열", "회색계열", "기타")  # service_notice.color_tag 값 (DBML color_group)
IMAGE_TYPES = ("image/jpeg", "image/png", "image/webp", "image/gif")
KIND_LABEL = {"text": "글", "image": "사진"}


EXCLUDE = Query(None, max_length=200, description="원하지 않는 것, 쉼표로 여러 개 (질의 리라이트의 exclude, 예: 피부병,질병). "
                "글 점수에서 0.3 × 그 말과의 유사도를 빼서 순위를 내린다(공고를 빼지는 않음). text 가 있을 때만 쓴다")


def filters(
    species: Literal["dog", "cat", "etc"] | None = None,
    state: Literal["protect", "ended", "available"] | None = Query(
        None, description="protect 보호중 / ended 종료 / available 보호중이고 공고 기간이 끝나 지금 입양 상담 가능(공고 종료일이 오늘 전)"),
    sex: Literal["M", "F", "Q"] | None = None,
    neuter: Literal["Y", "N"] | None = Query(None, description="중성화 여부"),
    breed: str | None = Query(None, max_length=300, description="품종, 쉼표로 여러 개. 강아지는 62종 이름(GET /breeds), "
                              "고양이는 공고 품종 원문. 맞지 않는 아이는 뺀다"),
    with_similar: bool = Query(False, description="breed 의 강아지 62종을 사진으로 닮은 믹스견도 함께 남긴다"),
    color: str | None = Query(None, max_length=100, description="털색 계열, 쉼표로 여러 개 (흰색계열·검정계열·갈색계열·"
                              "노랑계열·회색계열·기타). 다른 털색인 아이는 빼고 털색 정보가 없는 아이는 남긴다"),
    region: str | None = Query(None, max_length=100, description="시·도, 쉼표로 여러 개 (GET /regions 의 16개 이름, 예: 서울,충남,전남·광주. 강원도·충청남도 같은 정식·옛 이름도 받는다). "
                               "공고의 시·도(Silver care_sido, 없으면 보호소 주소)가 그 시·도면 남긴다(충남 → 충청남도). 목록 밖 이름은 422"),
    shelter: str | None = Query(None, max_length=600, description="보호소 등록번호(careRegNo), 쉼표로 여러 개"),
    q: str | None = Query(None, max_length=200, description="띄어쓰기로 나눈 단어 중 하나라도 포함"),
    age_min: int | None = Query(None, ge=0, le=40),
    age_max: int | None = Query(None, ge=0, le=40),
    weight_min: float | None = Query(None, ge=0),
    weight_lt: float | None = Query(None, gt=0),
    tags: str | None = Query(
        None, max_length=300,
        description="사진 태그 코드, 쉼표로 여러 개 (예: ear.drop,fur.fluffy). species 를 주면 그 축종의 태그만 받는다(아니면 422). 고른 범주에 다른 태그가 붙은 아이는 빼고, 태그가 없는 아이는 남겨 맞는 아이 뒤에 둔다",
    ),
    sort: Literal["latest", "notice_end"] = "latest",
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    offset: int | None = Query(None, ge=0, description="시작 위치(0부터). 주면 page 대신 쓴다 (예: 첫 화면 20건 뒤 offset=20&size=8)"),
) -> AnimalQuery:
    sido_names = tuple(t.strip() for t in (region or "").split(",") if t.strip())
    breed_names = breeds.parse_names(breed)
    colors = tuple(t.strip() for t in (color or "").split(",") if t.strip())
    unknown_colors = [c for c in colors if c not in COLOR_GROUPS]
    if unknown_colors:
        raise HTTPException(status_code=422, detail=f"털색 계열이 아닙니다: {', '.join(unknown_colors)}")
    unknown_regions = [r for r in sido_names if not regions.short_name(r)]
    sido_names = tuple(dict.fromkeys(regions.short_name(r) for r in sido_names if regions.short_name(r)))
    if unknown_regions:
        raise HTTPException(status_code=422, detail=f"시·도 이름이 아닙니다: {', '.join(unknown_regions)} (GET /regions)")
    try:
        tag_groups = parse_tags(tags, species)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return AnimalQuery(
        species=species, state=state, sex=sex, neuter=neuter, breeds=breed_names,
        similar=breeds.similar_of(breed_names) if with_similar else (), colors=colors, regions=sido_names, shelter=shelter, q=q,
        age_min=age_min, age_max=age_max, weight_min=weight_min, weight_lt=weight_lt,
        tags=tag_groups, sort=sort, page=page, size=size, offset=offset,
    )


def create_app(settings: Settings | None = None,
               embedder_factory: Callable[[int], Embedder] = default_embedder,
               rewriter: QueryRewriter | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="Re:봄 검색 API", version="0.1.0")
    app.state.settings = settings
    app.state.repo = build_repository(settings)
    app.state.embedder = QueryEmbedder(embedder_factory)
    app.state.rewriter = rewriter or QueryRewriter()
    # 운영 화면(/ops). db 모드에서만 RDS 에 붙는다. 비밀번호 설정이 없으면 라우터가 503 을 돌려준다
    app.state.ops_store = None
    # 챗봇(/chat). 대화 기록은 db 모드에서 RDS chat_* 표(012), sample 모드에서는 메모리에 둔다
    app.state.chat_store = MemoryChatStore()
    # 검색창 자연어 처리 기록(/query/rewrite, 018 rewrite_trace). sample 모드는 메모리
    app.state.rewrite_trace = MemoryRewriteTraceStore()
    if settings.data_mode == DataMode.DB:
        from rebom.serving.chat.store import DbChatStore
        from rebom.serving.db_repository import connect_from_settings
        from rebom.serving.ops_store import OpsStore
        from rebom.serving.rewrite_trace import DbRewriteTraceStore

        app.state.ops_store = OpsStore(connect_from_settings(settings.db_dsn))
        app.state.chat_store = DbChatStore(connect_from_settings(settings.db_dsn))
        app.state.rewrite_trace = DbRewriteTraceStore(connect_from_settings(settings.db_dsn))
    app.state.ops_limiter = LoginLimiter()
    app.state.ops_catalog = load_catalog()
    app.include_router(build_router())
    app.state.chat_router = ChatRouter()
    app.state.chat_answerer = Answerer()
    app.include_router(chat_api.build_router())

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
        # 운영 화면(/ops) 로그인 쿠키를 로컬 개발(웹 3000 → API 8000)에서도 보내도록. 배포는 같은 주소라 영향 없음
        allow_credentials=True,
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

    def negative(r: AnimalRepository, request: Request, exclude: str | None):
        """exclude('피부병,질병') → 글 벡터 하나(말을 띄어 이어 붙임). 없으면 None. 부정 처리(ranking.NEG_ALPHA)용."""
        terms = [t.strip() for t in (exclude or "").split(",") if t.strip()]
        if not terms:
            return None
        return embed(r, "text", request.app.state.embedder.text, " ".join(terms))

    def page_of(r: AnimalRepository, query: AnimalQuery, text_as_words: str | None = None) -> AnimalPage:
        """text_as_words: sample 모드에서 문장을 단어 포함(q)으로 바꿨을 때 그 문장 (dev 모드 설명용)."""
        result = r.search(query)
        start, today = query.start, date.today()
        items = []
        for i, x in enumerate(result.rows):
            tags = x["_tags"] if "_tags" in x else r.tags_of(x["desertionNo"])  # db 모드는 한 번에 읽어 둔다
            item = to_summary(x, tags)
            if query.tags:
                item.tag_match = tag_match(tags, query.tags)
            if settings.rank_debug:  # REBOM_ENV=dev 에서만. prod 응답에는 rank 키가 없다
                item.rank = RankDebug(**explain(x, tags, query, start + i + 1, today))
            items.append(item)
        page = AnimalPage(total=result.total, matched=result.matched, main=result.main, page=query.page, size=query.size,
                          items=items)
        if settings.rank_debug:
            page.debug = PageDebug(**page_debug(query, result, env=settings.env.value,
                                                data_mode=settings.data_mode.value, text_as_words=text_as_words,
                                                stats=r.vector_stats(query)))
        return page

    @app.get("/livez")
    def livez() -> dict[str, str]:
        """프로세스만 본다(liveness). DB 가 잠깐 끊겨도 파드를 재시작하지 않게 DB 를 부르지 않는다."""
        return {"status": "ok"}

    @app.get("/health", response_model=Health, response_model_by_alias=True)
    def health(r: AnimalRepository = Depends(repo)) -> Health:
        """DB 까지 본다(readiness)."""
        return Health(status="ok", data_mode=settings.data_mode.value, env=settings.env.value, animal_count=r.count())

    @app.get("/animals", response_model=AnimalPage, response_model_by_alias=True)
    def list_animals(
        request: Request,
        query: AnimalQuery = Depends(filters),
        text: str | None = Query(
            None, max_length=200,
            description="문장으로 찾기 (예: 겁이 많지만 사람을 좋아하는 아이). 보호중 공고의 글 벡터와 가까운 순. "
                        "가장 가까운 공고의 점수 − 0.03 위가 기본 노출(main, 20건 미만이면 더보기에서 채움), 그 아래 0.03 이 "
                        "더보기, 각각 최대 500 (serving/ranking.py). sample 모드는 벡터가 없어 q 와 같은 단어 포함으로 거른다",
        ),
        exclude: str | None = EXCLUDE,
        r: AnimalRepository = Depends(repo),
    ) -> AnimalPage:
        as_words = None
        if text and text.strip():
            if settings.data_mode == DataMode.SAMPLE:
                query, as_words = replace(query, q=text), text
            else:
                query = replace(query, vector=embed(r, "text", request.app.state.embedder.text, text),
                                neg_vector=negative(r, request, exclude))
        return page_of(r, query, as_words)

    @app.get("/animals/places", response_model=PlaceList, response_model_by_alias=True)
    def animal_places(
        query: AnimalQuery = Depends(filters),
        text: str | None = Query(None, max_length=200, description="GET /animals 와 같음. db 모드는 쓰지 않는다(아래)"),
        r: AnimalRepository = Depends(repo),
    ) -> PlaceList:
        """지도용: GET /animals 와 같은 조건에 맞는 아이들의 보호소별 마릿수. page·size·sort 는 쓰지 않는다.
        sample 모드의 문장은 단어 포함으로 거른다. db 모드는 문장을 임베딩하지 않으므로, 문장 검색의 임계치(기본 노출·더보기)가
        반영되지 않은 필터 기준 마릿수다(목록 total 보다 많을 수 있다)."""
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
                           text: str | None = Query(None, max_length=200, description="사진과 함께 쓴 문장 (선택)"),
                           exclude: str | None = EXCLUDE,
                           r: AnimalRepository = Depends(repo)) -> AnimalPage:
        """사진으로 찾기. 본문에 사진 파일을 그대로 보낸다(Content-Type: image/*). 필터는 GET /animals 와 같다.
        - 사진만: 공고마다 가장 닮은 사진 칸의 거리로 줄 세운다(임계치 없음).
        - 사진 + 문장(text, db 모드): z합 글 0.4 · 사진 0.6 으로 줄 세우고, 기준 유사도(0.4×글 + 0.6×사진)의
          최고값 − 0.03 위가 기본 노출(main, 20건 미만이면 더보기에서 채움), 그 아래 0.03 이 더보기, 각각 최대 500
          (serving/ranking.py). 생김새(털색·털·귀·눈매·품종)는 사진이 대신하므로 화면은 그 조건을 보내지 않는다."""
        data = await request.body()
        if not data:
            raise HTTPException(status_code=422, detail="사진이 비어 있습니다.")

        def search() -> AnimalPage:
            image = embed(r, "image", request.app.state.embedder.image, data)
            if text and text.strip() and settings.data_mode == DataMode.DB:
                words = embed(r, "text", request.app.state.embedder.text, text)
                return page_of(r, replace(query, vector=words, image_vector=image,
                                          neg_vector=negative(r, request, exclude)))
            return page_of(r, replace(query, vector=image))

        # 본문을 읽으려고 async 지만 Gemini 호출·DB 질의는 막는 함수다. 이벤트 루프에서 돌리면 사진 검색 하나가
        # 끝날 때까지 다른 모든 요청이 멈췄다(12-04: 사진 3건 중 목록 0.12초 → 3초). 다른 엔드포인트처럼 스레드에서 돈다
        return await run_in_threadpool(search)

    @app.get("/tags", response_model=TagCatalog, response_model_by_alias=True)
    def list_tags(
        species: Literal["dog", "cat"] = Query("dog", description="태그 세트를 볼 종 (강아지 털·귀·눈매, 고양이 털·눈매)"),
        r: AnimalRepository = Depends(repo),
    ) -> TagCatalog:
        return TagCatalog(**catalog(species, r.tag_counts()))

    @app.get("/query/rewrite", response_model=QueryRewriteOut, response_model_by_alias=True)
    def rewrite_query(
        request: Request,
        background: BackgroundTasks,
        text: str = Query("", max_length=200, description="검색창 문장. 필터 결정표의 조건과 남은 문장으로 나눈다"),
        species: Literal["dog", "cat"] | None = Query(
            None, description="지금 검색 탭. 문장에 축종이 없으면 이 축종의 사진 태그·품종·크기로 뽑는다. "
                              "conditions.species 는 문장에 적힌 축종만(탭을 바꿀 때만 값이 있다)"),
        r: AnimalRepository = Depends(repo),
    ) -> QueryRewriteOut:
        """실패해도 200: source=fallback 이면 조건 없이 원문이 rest_text 다(화면은 그대로 문장 검색).
        처리 기록은 응답 뒤 rewrite_trace 에 쓴다(실패해도 응답은 그대로)."""
        started = time.perf_counter()
        out = request.app.state.rewriter.rewrite(text, cat_breeds=r.breed_counts("cat")[0].keys(), tab=species)
        rec = trace_of(text, species, out, int((time.perf_counter() - started) * 1000))
        background.add_task(save_quietly, request.app.state.rewrite_trace, rec)
        return QueryRewriteOut(conditions=RewriteConditions(**asdict(out.conditions)), rest_text=out.rest_text,
                               changes=[RewriteChange.model_validate(c) for c in out.changes],
                               source=out.source, reason=out.reason, version=out.version)

    @app.get("/breeds", response_model=BreedCatalog, response_model_by_alias=True)
    def list_breeds(
        species: Literal["dog", "cat"] = Query("dog", description="품종 목록을 볼 종"),
        r: AnimalRepository = Depends(repo),
    ) -> BreedCatalog:
        return BreedCatalog(**breeds.catalog(species, *r.breed_counts(species)))

    @app.get("/regions", response_model=RegionCatalog, response_model_by_alias=True)
    def list_regions(
        species: Literal["dog", "cat"] = Query("dog", description="시·도별 보호중 마릿수를 볼 종"),
        r: AnimalRepository = Depends(repo),
    ) -> RegionCatalog:
        counts = r.region_counts(species)
        return RegionCatalog(species=species, regions=[RegionOption(name=n, count=counts.get(n, 0)) for n in regions.SIDO])

    @app.get("/shelters", response_model=ShelterList, response_model_by_alias=True)
    def list_shelters(r: AnimalRepository = Depends(repo)) -> ShelterList:
        items = [
            ShelterSummary(**shelter_of(row).model_dump(), animal_count=n) for row, n in r.shelters()
        ]
        return ShelterList(total=len(items), items=items)

    @app.get("/animals/{desertion_no}", response_model=AnimalDetail, response_model_by_alias=True)
    def get_animal(desertion_no: str, r: AnimalRepository = Depends(repo)) -> AnimalDetail:
        raw = r.get(desertion_no)
        if raw is None:
            raise HTTPException(status_code=404, detail="해당 구조번호의 동물이 없습니다.")
        return to_detail(raw, raw["_tags"] if "_tags" in raw else r.tags_of(desertion_no))

    return app
