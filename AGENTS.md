# AGENTS.md — Re:봄 레포 작업 규칙 (AI 코딩 도구용)

유기동물 입양 멀티모달 검색 파이프라인. Airflow 수집 → 정제 → 임베딩·태깅 → pgvector 검색 API. Python, k3s 배포.
사람용 상세 설명은 `BRANCH_AND_STRUCTURE_DRAFT.md`. 둘이 다르면 이 파일을 따르고, 차이를 사용자에게 알린다.

## Git
- `main`, `develop` 에 직접 commit·push 하지 않는다. force push, 브랜치 삭제, 히스토리 재작성 금지.
- 사용자가 요청하지 않으면 commit·push·PR 생성 같은 git 작업을 하지 않는다. 변경은 파일 수정까지만 하고 알려준다.
- 브랜치 이름: `<type>/<scope>-<짧은-설명>` (영어 소문자, 하이픈). 예: `feat/ingest-incremental`
  - type: `feat` `fix` `docs` `infra` `exp`
  - scope: `ingest` `clean` `embed` `tag` `serve` `front` `common`
- PR 대상은 `develop`. PR 제목: `<type>(<scope>): 무엇을 했는지` (한국어 가능). 예: `feat(ingest): 수정일 기준 증분 수집 추가`
- 개별 커밋 메시지 형식은 자유지만, 위 PR 제목 형식을 쓰면 좋다.
- PR을 만들 때는 `.github/pull_request_template.md` 의 항목을 모두 채운다. '확인한 것'에는 실제로 실행한 명령과 결과만 적고, 실행하지 못한 것은 그렇다고 적는다. '작성 정보'에 AI 도구 이름과 요청자를 적는다.
- PR은 Draft로 올린다. 리뷰어 지정·머지는 사람이 한다.
- `develop` 머지는 merge commit 으로 한다(squash·rebase 금지). 쌓인 브랜치가 있어서 squash 하면 위 브랜치에 같은 변경이 다시 생긴다. PR 본문·안내에서 squash 를 권하지 않는다.

## 코드를 어디에 두나
| 내용 | 위치 |
|---|---|
| API 수집, 사진 다운로드 | `src/rebom/ingestion/` |
| 정제, 나이·체중 파싱, 적재 | `src/rebom/cleaning/` |
| 텍스트·이미지 임베딩 | `src/rebom/embedding/` |
| 태깅·추론 | `src/rebom/tagging/` |
| 검색 API, 챗봇 | `src/rebom/serving/` |
| 웹·모바일 화면 (Next.js) | `frontend/` (그 안의 `AGENTS.md` 도 따른다) |
| 설정·로깅·DB/S3 연결 등 공용 코드 | `src/rebom/common/` |
| Airflow DAG | `dags/` |
| DB 스키마 SQL (실제 DB) | `db/migrations/` (`001_init.sql`, `002_…`) |
| DB 스키마 설명·태그 목록 (ERD, dbdiagram.io) | `docs/schema/rds.dbml` |
| Dockerfile, k3s 매니페스트 | `infra/` |
| 일회성 스크립트 | `scripts/` |
| 실험·EDA | `notebooks/` |
| 테스트, 테스트용 작은 JSON | `tests/`, `tests/fixtures/` |
| 팀 공용 API 샘플 데이터 | `data/sample/` (개인정보 제거 후) |
| 워크플로·워크플로용 스크립트 | `.github/workflows/`, `.github/scripts/` |
| 문서 (데이터 계약 등) | `docs/` |

- 필요한 폴더가 없으면 위 표대로 만든다. 표에 없는 최상위 폴더는 새로 만들지 않는다.
- `lib` 라는 폴더 이름은 쓰지 않는다 (`.gitignore` 에 걸림).
- 맡은 작업의 scope 폴더 밖 코드를 고쳐야 하면, 고치기 전에 사용자에게 알린다.

## 반드시 지킬 것
1. **비밀값·개인정보 금지**: API 키·토큰은 `.env` 에서만 읽는다. 코드·노트북·테스트 데이터에 키를 쓰지 않는다. `.env` 는 읽기만 하고 수정하지 않는다 (새 키가 필요하면 `.env.example` 에 이름만 추가).
   보호자 실명(`careOwnerNm`)·연락처는 저장·출력·샘플에 넣지 않는다.
2. **마이그레이션은 새 파일로**: 이미 있는 `db/migrations/*.sql` 은 수정하지 않고 다음 번호 파일을 추가한다. 스키마를 바꾸면 같은 PR 에서 다음도 함께 고친다.
   - `docs/schema/rds.dbml`: 표 `note`(한 줄 설명), 칼럼 `note`(설명 + 둘째 줄 `예: 값`), 값이 정해진 칼럼은 `Enum`(태그는 값마다 설명), 표 영역은 `TableGroup`. 실제 DB 의 구조는 마이그레이션이 기준이고 DBML 은 설명용이다(Enum 은 DB 에서 text + CHECK).
   - `docs/data_contract.md` 의 해당 절.
   - `pytest tests/test_rds_schema_doc.py` 로 DBML 과 마이그레이션의 표·칼럼 이름이 같은지 확인한다.
   - 파이프라인 층 표(Bronze·Silver·Gold)를 바꾸면 `docs/schema/{bronze,silver,gold}.dbml` 도 고치고 `pytest tests/test_pipeline_schema_doc.py` 로 확인한다.
   - DBML 이나 마이그레이션을 바꾸면 `python scripts/schema/build_schema_catalog.py` 로 `src/rebom/serving/ops_schema_catalog.json` 을 다시 만들어 같이 커밋한다(CI 가 `--check` 로 막는다).
   - dbdiagram.io 에서 내보낸 SQL 은 마이그레이션으로 쓰지 않는다(PostgreSQL ENUM 타입이 생기고 CHECK·인덱스가 빠짐).
   - 마이그레이션 파일 안에 `BEGIN`/`COMMIT` 을 쓰지 않는다. 적용은 사람이 `python -m rebom.common.migrate apply --by <이름>` 으로 하고(--by 필수, 없거나 `User` 같은 자리채움 값이면 거부), 도구가 파일마다 트랜잭션으로 묶어 `schema_migrations` 에 기록한다. AI 도구는 `status`·`apply --dry-run` 까지만 실행하고 적용 명령문을 적어 넘긴다.
   - 스키마 버전 이름은 `docs/schema/rds.dbml` 머리 줄(`// 버전: 스키마 v0.1 = 마이그레이션 001~007.`)에 적는다. 새 마이그레이션을 추가하면 이 줄의 마지막 번호를 고치고, 이미 태그가 달린 이름이면 버전을 올린다(v0.1 → v0.2). develop 에 머지되면 `.github/workflows/schema-version.yml` 이 `schema-vX.Y` 태그를 자동으로 단다(사람이 손으로 달지 않는다). PR 에서도 같은 검사가 돈다.
3. **DAG는 호출만**: `dags/` 에는 태스크 순서와 호출만 둔다. 실제 처리 로직은 `src/rebom/<역할>/` 함수로 만든다.
4. **커밋하면 안 되는 파일**: `data/sample/` 을 제외한 `data/` 아래 파일, 모델 가중치(`*.pt`, `*.safetensors`, `*.onnx`), `*.parquet`, 로그.
5. **인프라 적용은 사람만**: `terraform apply`·`destroy`·`import`·`state` 변경, 그리고 클라우드·클러스터 리소스를 직접 만들거나 바꾸거나 지우는 명령(aws CLI 생성·수정·삭제, `kubectl apply`·`delete`, `helm install`·`upgrade`·`uninstall` 등)은 AI 도구가 실행하지 않는다. `fmt`·`validate`·`plan` 같은 읽기 작업까지만 하고, 적용할 명령문을 적어서 사람에게 넘긴다.

6. **활성 버전 전환은 사람이**: RDS `active_version` 의 `version`·`config_hash` 를 바꾸거나 Secrets Manager 권한을 고치는 일은 AI 도구가 실행하지 않는다. `query_config` 는 동기화가 레지스트리에서 채우므로 손으로 넣지 않는다(검색 API 는 사용자 입력을 활성 버전과 같은 모델·차원으로 임베딩한다). Gemini 키·시크릿을 못 읽으면 우회하지 말고 사람에게 요청한다.
   - 전환은 `python -m rebom.serving.sync activate` 한 명령으로 한다(`docs/data_contract.md` 16.2). `active_version` 을 SQL 로 직접 바꾸지 않는다.
   - AI 도구는 아래 1·2번(읽기·`--dry-run`)까지만 실행하고, 결과와 함께 3번 명령문을 채워 사람에게 넘긴다. 새 Gold 버전을 만들었거나 활성 버전을 물으면 1번부터 한다.
     ```powershell
     # RDS 터널(127.0.0.1:15432) 뒤. $env:AWS_PROFILE="rebom"; $env:REBOM_DB_HOST="127.0.0.1"; $env:REBOM_DB_PORT="15432"; $env:REBOM_SILVER_PROD_ENABLED="1"
     # 운영 DB 시크릿을 꼭 준다: $env:REBOM_DB_SECRET_ID="rebom/prod/rebom-db". 빼면 기본값 rebom/dev/rebom-db(개발 DB rebom_dev)에 붙는다
     python -m rebom.serving.sync versions --gold-env prod   # 1) Gold gold_version_registry 등록 버전 ↔ RDS active_version
     python -m rebom.serving.sync activate --version <task@N> --by <이름> --gold-env prod --silver-env prod --dry-run   # 2) 건수만, 되돌림
     python -m rebom.serving.sync activate --version <task@N> --by <이름> --gold-env prod --silver-env prod             # 3) 사람이 실행
     ```
   - 되돌리기는 `previous_version` 으로 같은 3번 명령을 사람이 실행한다.

## 작업 습관
- 코드를 바꾸면 관련 테스트를 `tests/` 에 추가하거나 고치고 `pytest` 를 실행한다.
- 외부 API 테스트는 실제 호출 대신 `tests/fixtures/` 나 `data/sample/` 의 샘플 JSON을 사용한다.
- 새 파일은 LF 줄바꿈, UTF-8 로 저장한다.
- 공공데이터 API의 빈 필드는 키 자체가 빠져 오므로 `dict.get` 으로 다룬다. 기본 키는 `desertionNo`.
