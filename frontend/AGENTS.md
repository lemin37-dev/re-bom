# RE:봄 frontend

유기동물 입양 매칭 서비스의 프론트엔드입니다. Next.js(App Router) + React + Tailwind CSS v4 + TypeScript.

## 실행

```bash
pnpm install
pnpm dev        # 개발 서버 (기본 http://localhost:3000, PORT 환경 변수로 변경)
pnpm build      # 프로덕션 빌드 (동물 상세는 요청 시 렌더)
pnpm dev:lan   # 같은 Wi-Fi의 휴대폰에서 접속할 때 (0.0.0.0 바인딩)
pnpm start      # 빌드 결과 실행
pnpm lint       # ESLint (eslint-config-next)
pnpm typecheck  # tsc --noEmit
```

## 기술 스택

- Runtime: Next.js 16 (App Router), React 19, React DOM 19
- Styling: Tailwind CSS v4 (`@tailwindcss/postcss`, `postcss.config.mjs`) + 기존 CSS 파일
- Language: TypeScript 5.9 (strict), 경로 별칭 `@/*` → `src/*`
- Lint/Format: ESLint 9 + eslint-config-next, oxfmt
- Node.js 20.9 이상 (`.mise.toml`)

## 폴더 구조

```
src/
├─ app/                  # Next.js 라우트 (얇게 유지: 화면 컴포넌트만 렌더)
│  ├─ layout.tsx         # <html>, 전역 CSS, Providers, ExperienceShell
│  ├─ page.tsx           # /             입양 찾기
│  ├─ animals/[id]/      # /animals/:구조번호  동물 상세 (브라우저에서 API로 불러옴)
│  ├─ guide/             # /guide        입양 절차 안내
│  ├─ shelters/          # /shelters     보호센터
│  ├─ about/             # /about        서비스 소개
│  ├─ ops/               # /ops          운영 모니터링 (비밀번호, 서비스 틀·메뉴 없음)
│  └─ not-found.tsx
│
├─ web/                  # 웹(넓은 화면) 전용 화면 구성·배치
│  ├─ layout/            # WebHeader
│  ├─ screens/           # WebSearchScreen (입양 찾기 화면 배치)
│  ├─ components/        # SearchCard, SearchSuggestions, SearchResults, ResultMap, CenterFilterBanner
│  └─ styles/            # header.css, search.css
│
├─ mobile/               # 앱(모바일 프레임) 전용 화면 구성·배치
│  ├─ layout/            # MobileHeader, MobileTabs
│  ├─ screens/           # MobileSearchScreen
│  ├─ components/        # MobileHero, MobileSearchForm, MobileSuggestions, MobileResults, MobilePetCard
│  └─ styles/            # mobile.css (.app-preview-mode / .mobile-app 범위)
│
│  ── 이하 웹·앱 공통 ──
├─ screens/              # 웹·앱이 같은 본문을 쓰는 화면 (앱에서는 compact 속성으로 조정)
│  ├─ search/            # SearchScreen: 모드에 따라 web/mobile 화면 선택
│  ├─ animal-detail/     # AnimalDetail + PetGallery, ProfilePanel, DetailInformation, DetailModal
│  ├─ adoption-guide/    # AdoptionGuide
│  ├─ shelter-directory/ # ShelterDirectory
│  ├─ about/             # AboutPage
│  ├─ ops/               # OpsScreen: 로그인, 탭1 수집·처리 현황(날짜 기준), 탭2 자연어·챗봇 추적, 탭3 흐름 ERD·스키마 비교 (ops.css 는 .ops 범위만, 라이트 '모눈종이 레일': 왼쪽 레일에 탭·날짜·나가기)
│  └─ common/            # Checklist, SupportCards (여러 화면에서 사용)
├─ components/           # 공통 UI
│  ├─ layout/            # ExperienceShell(웹/앱 틀 조립), SiteFooter
│  ├─ animal/            # AnimalArt, PetCard, Reasons
│  ├─ mascot/            # MascotArt, HeroMascot, ThemeToggle, MascotState, MascotDialog
│  ├─ search/            # FilterDialog, TagPicker(사진 태그로 찾기)
│  ├─ map/               # IllustratedMap
│  ├─ icons/             # Icon
│  └─ ui/                # SectionTitle
├─ providers/            # 전역 상태 (Context)
│  ├─ ViewModeProvider   # 웹/앱 모드 (화면 폭 자동, NEXT_PUBLIC_VIEW_MODE 로 고정 가능)
│  ├─ SearchProvider     # 검색어·사진·조건·정렬 등 검색 상태 (모드 전환 시 유지)
│  ├─ MascotProvider     # 마스코트 테마
│  └─ ExperienceProvider # 화면 이동, 스크롤 복원, 상세 하단 버튼 포털 자리
├─ hooks/                # useScrollMemory, useTagCatalog(사진 태그 사전 한 번만 받기)
├─ data/                 # 상수·예시 데이터 (filters, shelters(지역 예시), adoption-guide, mascots)
├─ lib/                  # api: 검색 API 호출·응답 변환, search: 조건→API 파라미터, animal: 상태·날짜·태그
├─ constants/            # routes (경로, 주 메뉴)
├─ types/                # Animal, Shelter, Filters, ViewMode, TagCatalog
└─ styles/               # globals.css(진입점), tokens, fonts, 공통 CSS
```

### 어디에 코드를 둘까

- 웹/앱 중 한쪽에서만 쓰는 화면 배치·컴포넌트 → `src/web/` 또는 `src/mobile/`
- 양쪽이 공유하는 화면 본문 → `src/screens/`, 작은 UI → `src/components/`
- 새 페이지 → `src/app/<경로>/page.tsx`는 화면 컴포넌트만 렌더하고, 로직은 `screens/`에 둡니다.
- 데이터 모양은 `src/types/`. 서버 데이터는 `src/lib/api.ts`로만 불러오고, 응답 변환(`toAnimal`)도 그곳에 둡니다.

## 스타일

- `src/styles/globals.css`가 유일한 CSS 진입점이며 모든 CSS 파일을 `@import`합니다.
  **import 순서가 cascade 순서**이므로 순서를 바꾸지 마세요.
- 디자인 토큰은 `src/styles/tokens.css`의 Tailwind v4 `@theme`에 있습니다 (`--color-forest` 등).
- Tailwind 유틸리티 클래스도 사용할 수 있습니다. 전역 요소 스타일은 `@layer base` 안에 둡니다.
- 한글 글꼴은 `src/styles/fonts.css`의 `@font-face`가 `public/fonts/`의 Noto Sans KR WOFF2를 유니코드 범위별로 불러옵니다.

## 동작 메모

- 웹/앱 화면은 화면 폭으로 자동 선택합니다(`ViewModeProvider`, 768px 이상 웹). 하이브리드 앱(웹뷰) 빌드처럼 항상 앱 화면이 필요하면 `.env.local` 에 `NEXT_PUBLIC_VIEW_MODE=app` (웹 고정은 `web`).
- 앱 화면은 미리보기 틀 없이 화면 전체(`100dvh`)를 씁니다.
- 화면 이동은 `useExperience().navigate(href)`를 사용하세요. 모드·경로별 스크롤 위치 복원을 함께 처리합니다.
- 동물·보호센터 정보는 검색 API(레포 루트 `scripts/serve/run_api`, 기본 http://localhost:8000)에서 옵니다. 주소는 `.env.local`의 `NEXT_PUBLIC_API_BASE_URL`로 바꿉니다.
- 매칭 점수·이유·거리는 아직 API에 없어 화면에서 숨겨집니다(`Animal`의 선택 필드). 문장 검색은 글 벡터, 사진 검색은 사진 벡터로 순서를 정합니다(db 모드. sample 모드는 문장을 단어 일치로 거르고 사진 검색은 503).
- 공고 사진은 칸 크기를 고정하고 `object-fit: contain`으로 전체를 보입니다(`cover`로 자르면 얼굴이 잘림). 남는 곳은 칸 배경색(`a.bg`)입니다.
- 순위 근거(개발용): 루트 `.env` 에 `REBOM_ENV=dev` 를 넣고 API 를 띄우면 응답에 `rank`(카드별: 순위, 통과한 필터와 실제 값, 태그 단계·범주별 판정, 벡터 거리·similarity, 정렬값)와 `debug`(정렬 순서 설명)가 붙고, 카드 아래 `RankDebugBox`·목록 위 `RankOrderNote` 에 보입니다. 프론트 스위치는 따로 없고 API 가 보낼 때만 그립니다. prod(기본)에서는 키 자체가 없습니다.
- 매칭 점수·이유·거리는 아직 API에 없어 화면에서 숨겨집니다(`Animal`의 선택 필드). 문장 검색은 단어 일치, 사진 검색은 미연결입니다.
- 검색 탭: 입양 찾기는 강아지·고양이 탭으로 나뉩니다(`SpeciesTabs`, 상태는 `SearchProvider`의 `species`, 기본 강아지, 기타 축종은 검색하지 않음). 목록은 검색 전에도 탭의 축종만 부르고(문장·사진의 벡터 유사도도 API 가 그 축종 공고하고만 잼), 탭마다 보일 조건은 `data/filters.ts`의 `filterKeys` 표 하나로 정합니다(크기는 강아지만). 탭을 바꾸면 그 탭에 없는 조건은 '무관'으로 돌아가고 고른 태그는 지워집니다. 보호센터 보기는 탭과 상관없이 그 센터의 모든 아이를 보여 줍니다.
- 조건(메인 필터, 안 맞으면 뺌): 지역 · 품종 · 크기(강아지만) · 성별 · 중성화. 품종은 조건 창의 `BreedSelect`가 `/breeds?species=`(강아지 62종, 고양이는 공고 품종)를 받아 이름 검색과 함께 보여 줍니다. 유사품종을 따로 고르는 목록은 없고, 품종을 고르면 '닮은 믹스견도 함께 보기' 체크(기본 끔, `Filters.withSimilar`, API `with_similar=true`)가 나옵니다. 자연어 검색은 '같은·닮은'이 붙은 품종일 때만 함께 찾습니다(Query Rewrite v2). 탭을 바꾸면 품종은 '무관'으로 돌아갑니다. 조건은 사진 태그처럼 고르는 즉시 검색합니다(검색 전이어도): 조건 창의 적용·닫기(X·바깥·Esc)와 검색 영역의 '조건 초기화'는 마지막으로 제출한 문장·사진으로 다시 찾고, 입력 중인 문장은 '찾아보기'를 눌러야 들어갑니다.
- 문장 검색(Query Rewrite): '찾아보기'를 누르면 문장을 지금 탭과 함께 `/query/rewrite?species=`로 보내 조건과 남은 문장으로 나눕니다(`SearchProvider.search`, `lib/search.ts applyRewrite`). 문장에 축종이 없으면 API 가 지금 탭의 사진 태그·품종·크기로 뽑고, 문장에 다른 축종이 적혀 있으면(`conditions.species`) 그 탭으로 옮깁니다. 뽑힌 조건은 탭·조건 칩·사진 태그에 덮어쓰고(뽑힌 칸만), 품종은 '같은·닮은'이 붙었을 때만(`breedMode` similar) 닮은 믹스견도 함께 켭니다. '피부병 없이' 같은 부정은 `exclude` 로 받아 `/animals?exclude=` 로 보냅니다(순위만 내림). 남은 문장으로 글 벡터 검색을 하고, 입력칸의 문장은 바꾸지 않습니다. 사진이 붙어 있으면 생김새(품종·털색·털·귀·눈매)는 사진이 대신 보므로 문장에서 뽑혀도 넣지 않고, 조건 창의 품종·털색과 `TagPicker` 를 막습니다(`SearchProvider.photoCovers`, `lib/search.ts PHOTO_COVERED_FILTERS`). 나누지 못하면 원문 그대로 찾습니다. 나누는 동안에도 '찾는 중'입니다.
- 사진 태그 검색: `TagPicker`는 검색 탭 종의 태그 세트 `/tags?species=dog|cat`(범주별 상세 태그)를 보여 줍니다. 강아지는 털·귀 모양·눈매, 고양이는 털·눈매이고, 종별 태그 세트는 API `serving/tags.py`의 `TAG_SETS` 표 하나로 정합니다. 화면은 고른 태그를 `/animals?tags=`로 보냅니다(API 는 `species` 탭의 태그가 아니면 422). 태그는 보조 필터입니다(11/30 결정): 고른 범주에 다른 태그가 붙은 아이는 빠지고, 태그가 없는 아이는 남아 맞는 아이 뒤에 옵니다(모두 맞음 → 일부 맞음 → 태그 정보 없음, 응답 `tagMatch`·`matched`). 털색은 조건 창의 '털색'(보조 필터, API `color=`)으로 고르며 털색 정보가 없는 아이는 남깁니다. 태그를 누르면 마지막으로 제출한 문장으로 바로 다시 검색합니다. sample 모드 태그는 `data/sample/photo_tags.json`(실제 태거 결과)이며 `/tags`를 받지 못하면 태그 영역을 숨깁니다.

- 사진 검색 업로드: `lib/photo.ts shrinkPhoto` 가 긴 변 1024px 넘는 사진을 JPEG 0.9 로 줄여 보냅니다(EXIF 회전 반영). 서버 전처리(`src/rebom/embedding/prep.py`, 긴 변 1024·JPEG 90)와 같은 크기라 결과는 거의 같고, 1024 이하·GIF·줄이지 못한 사진은 원본 그대로입니다. 같은 사진으로 '더 만나기'를 부르면 줄인 결과를 다시 씁니다. 1024 보다 작게 줄이지 마세요(공고 사진 벡터와 입력 조건이 달라짐).

- 챗봇 패널(`components/chat/ChatDock`): 웹은 오른쪽 아래 팝업이고, 머리를 끌어 옮기고 네 변·모서리를 끌어 크기를 바꾼다(`useFloatingPanel`, 최소 320×380, 화면 밖으로 못 나감, 닫았다 열어도 자리·크기 유지). 머리의 넓게 보기 버튼(또는 머리 두 번 누르기)은 화면 가장자리 16px 만 남기고 덮고, 대화는 가운데 760px 안에 둔다. 넓게 보기에서 Esc 는 먼저 원래 크기로 돌아간다. 앱 시트는 넓게 보기만 있다(화면 전체 높이). 축종은 탭 대신 머리의 바꾸기 버튼(다른 쪽 얼굴·이름) 하나로 바꾼다(대화는 축종마다 따로, 검색창 탭도 같이 바뀜).

- 목록 불러오기: 첫 화면 `FIRST_PAGE_SIZE`(20건, 문장 검색의 기본 노출 최소 20건과 맞춤), 그 뒤 '더 만나기'는 `offset` 으로 `PAGE_SIZE`(20건, 첫 화면과 같은 수)씩 불러옵니다(12-08, 8 → 20).

- 운영 모니터링(`/ops`): 서버 데이터는 `src/lib/ops-api.ts`(쿠키를 보내려고 `credentials: 'include'`)로만 부르고 응답 모양은 `src/types/ops.ts`. API 가 db 모드이고 `REBOM_OPS_PASSWORD_HASH`·`REBOM_OPS_SESSION_SECRET` 가 있어야 열린다(없으면 화면이 안내 문구를 보임). 로컬 http 에서는 루트 `.env` 에 `REBOM_OPS_COOKIE_SECURE=false`. `ExperienceShell` 은 `/ops` 에서 서비스 헤더·탭·푸터를 그리지 않는다. 어느 환경의 기록을 볼지는 화면이 고르지 않는다: API 배포의 `REBOM_OPS_ENV`(k3s 개발 `test`, EKS 운영 `prod`)만 쓴다.

## 휴대폰에서 테스트 (같은 Wi-Fi)

PC의 LAN IP를 `ipconfig`로 확인합니다 (예: `192.168.0.10`).

1. API: `.\scripts\serve\run_api.ps1 -BindHost 0.0.0.0` (bash는 `HOST=0.0.0.0 scripts/serve/run_api.sh`)
2. 루트 `.env`의 `REBOM_CORS_ORIGINS`에 `http://192.168.0.10:3000` 추가. 빠지면 화면은 뜨지만 데이터가 비어 보입니다.
3. `frontend/.env.local`에 `NEXT_PUBLIC_API_BASE_URL=http://192.168.0.10:8000`
4. `pnpm dev:lan` 후 폰에서 `http://192.168.0.10:3000` 접속
5. 안 열리면 Windows 방화벽에서 3000, 8000 포트 인바운드를 허용합니다.

<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->
