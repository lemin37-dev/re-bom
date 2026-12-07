# 작업 지시서: 챗봇 v1 (대화 검색 · 추천 이유 · 공고 질문)

- 작성: 2026-12-04, 스레드 "챗봇 기능 설계"에서 lemin 과 정한 내용을 AI 코딩 도구에 맡기기 위해 정리
- 레포: `lemin37-dev/re-bom` (`develop` 기준, 마지막 확인 커밋 `60d64f4`, 스키마 v0.5 = 마이그레이션 001~011)
- **먼저 `AGENTS.md`(와 `frontend/AGENTS.md`)를 읽고 그대로 따른다.** 특히: git 작업은 요청받을 때만, 마이그레이션은 새 번호 파일로(적용은 사람이), 비밀값은 `.env` 에서만 읽는다.
- 모든 보고와 질문은 한국어로 한다.

---

## 0. 일하는 순서

1. 아래 "11. 시작 전에 사람에게 확인할 것"을 먼저 묻는다. 답을 받기 전에는 해당 항목을 구현하지 않는다.
2. 브랜치를 나눈다(이름 규칙은 `AGENTS.md`). 권장 순서:
   1. `feat/serve-chat-log` — 대화 기록 표(마이그레이션 012) + 문서
   2. `feat/serve-chat-api` — `POST /chat`, 의도 분류, 근거 모으기, 답변·근거 검증
   3. `feat/front-chat-panel` — 챗봇 버튼·우측 패널·왼쪽 공고 연동
3. 코드를 바꾸면 `tests/` 에 테스트를 추가·수정하고 `pytest` 를 돌린다. OpenRouter 는 실제로 부르지 않고 가짜 `chat` 함수(`QueryRewriter(chat=...)` 와 같은 방식)와 fixture 로 시험한다.
4. 프롬프트 버전 이름(`chat-route-v1`, `chat-answer-v1`)을 코드 상수로 두고, 바꾸면 번호를 올린다.

---

## 1. 결정 요약 (2026-12-04, lemin)

| 항목 | 결정 |
|---|---|
| 구조 | RAG + LLM. **의도 분류 → 의도별 고정 흐름**. LLM 이 도구를 골라 부르는 에이전트 방식은 쓰지 않는다 |
| 1순위 범위 | A 대화로 좁혀 가는 검색 · B 추천 이유 설명 · C 특정 공고 질문. (D 입양 절차·지원제도 Q&A 는 다음 단계) |
| 화면 | 챗봇 버튼 → 우측 챗봇 패널. 패널에서 고른 아이가 **왼쪽 화면에 바로 열린다.** 왼쪽에 보이는 공고가 바뀌면 그 공고 기준으로 답한다 |
| "이 아이" | 매 요청에 화면이 보내는 **지금 왼쪽에 보이는 공고 번호** (`focus_desertion_no`) |
| 비표시 정보 | 화면에 안 보이는 정보(닮은 품종, 성격·건강 정리 등)도 설명 가능. **AI 가 판단한 태그는 AI 판단이라고 반드시 밝힌다** |
| 모델 지식 | **어떤 상황에서도 쓰지 않는다.** 답은 넘겨준 근거 자료에 있는 것만 (2절 근거 검증으로 코드가 강제) |
| 품종 특징표 | 쓰지 않는다(`breed_features_v2.md` 는 품종견 기준이라 믹스견 비중이 높은 데이터에 맞지 않음, 내용 재점검 필요) |
| 대화 기록 | 세션 ID(UUID)와 함께 RDS 표에 저장, 퍼널 분석용. **보관 90일** |
| 스트리밍 | 필요 없음(한 번에 응답) |
| 선택 카드 | 필요. 연계 질문 제안(나중에 지원제도·행사·시설 정보 연결) |

### 지켜야 할 기존 원칙
- '귀염'은 어떤 경우에도 검색 조건·태그로 만들지 않는다(`tagging/tag_codes.py` 머리말, `serving/query_rewrite.py`).
- 보호자 실명(`careOwnerNm`)·동물등록번호는 근거 자료에 넣지 않는다. 보호소 이름·전화·주소는 넣는다(서비스 화면과 같음).
- OpenRouter 키는 검색 LLM 키 `rebom-search-llm-prod` 를 같이 쓴다. 환경변수 `OPENROUTER_KEY_QUERY_REWRITE` (`.env.example`, `infra/k8s/web/api.yaml` 에 이미 있음). 비용을 나눠 보기 위해 `app_name`·`app_url` 은 `rebom-chat` 으로 따로 둔다(`common/openrouter.py` 머리말).

---

## 2. 전체 흐름 (요청 1번)

```
POST /chat
 ├─ ① 세션·직전 턴 읽기 (chat_session, chat_turn 마지막 행: 조건 JSON, 보여 준 공고들)
 ├─ ② LLM 1: 의도 분류 + 조건 갱신  (chat-route-v1, Haiku 5.5, 구조화 출력)
 ├─ ③ 근거 모으기 (코드만, LLM 없음)
 │     A search  → 기존 검색(repo.search) 호출 → 상위 N마리 + 각 아이 근거
 │     B explain → 직전 턴에 보여 준 아이들(또는 focus 공고) + 조건 대비 일치 사실
 │     C notice  → focus 공고의 근거
 ├─ ④ LLM 2: 답변 생성 (chat-answer-v1, 문장마다 근거 ID 필수)
 ├─ ⑤ 근거 검증 (코드): 근거 ID 가 ③에서 넘긴 목록에 없거나 빈 문장은 버림 → 남은 문장 없으면 고정 문구
 ├─ ⑥ 선택 카드 고르기 (정해진 목록 안에서)
 └─ ⑦ chat_turn 저장 → 응답
```

- 의도가 `out_of_scope`(입양 절차·일반 상식·잡담 등)면 ③·④를 건너뛰고 고정 안내 문구 + 선택 카드로 답한다(LLM 2 호출 없음).
- LLM 1 이 실패하면(키 없음·시간 초과·답이 깨짐) 직전 조건을 그대로 두고 원문을 남은 문장으로 하는 검색(A)으로 처리한다. `query_rewrite.fallback` 과 같은 방식. 이유는 `fallback_reason` 에 남긴다.
- LLM 2 가 실패하면 고정 문구 + 카드만 보낸다.
- 시간 제한: 각 호출 8초, 재시도 없음(`query_rewrite.TIMEOUT_SEC` 과 같음).

---

## 3. API 계약

### `POST /chat`
요청(JSON, camelCase 는 기존 스키마 규칙 `schemas._Model` 따름):

| 필드 | 설명 |
|---|---|
| `sessionId` | UUID v4. 화면이 만든다. 처음 보는 값이면 `chat_session` 행을 만든다. 형식이 틀리면 422 |
| `message` | 사용자 말. 최대 300자 |
| `entry` | `panel` / `detail` (세션 시작 위치, 첫 요청에서만 저장) |
| `tab` | 지금 검색 탭 `dog` / `cat` (Query Rewrite v5 의 `tab` 과 같은 뜻) |
| `focusDesertionNo` | 지금 왼쪽에 보이는 공고 번호. 목록 화면이면 null |
| `suggestionId` | 선택 카드를 눌러서 온 요청이면 그 카드 ID (아니면 null) |

응답:

| 필드 | 설명 |
|---|---|
| `turn` | 이 세션의 턴 번호 (1부터) |
| `intent` | `search` / `explain` / `notice` / `out_of_scope` |
| `sentences` | `[{text, evidence: [근거 ID], label}]`. `label` = `공고` / `AI 판단` (5절 규칙으로 **코드가** 붙임) |
| `animals` | A 일 때 카드 목록(`AnimalSummary` 그대로, 최대 N마리). 카드를 누르면 화면이 왼쪽에 그 공고를 연다 |
| `conditions` | 지금 적용 중인 조건(`RewriteConditions` 와 같은 모양). 화면이 칩으로 보여 줄 수 있음 |
| `suggestions` | 선택 카드 `[{id, label}]` (6절) |
| `fallback` | null 또는 이유 (`route_error` / `answer_error` / `no_evidence` / `out_of_scope`) |

### `POST /chat/event` (퍼널용)
`{sessionId, turn, event, target}` — `event` = `card_open`(패널 카드 눌러 왼쪽에 열기) / `suggestion_click` / `tel_click`(보호소 전화 누름) / `panel_close`. 화면이 보낸다. 응답 204.

코드 위치: `src/rebom/serving/chat/` (`router.py` 의도 분류, `evidence.py` 근거 모으기, `answer.py` 답변·검증, `suggest.py` 선택 카드, `store.py` 기록, `api.py` 라우터). `app.py` 에는 `include_router` 만 추가한다(`ops_api` 와 같은 방식).

---

## 4. LLM 1 — 의도 분류 + 조건 갱신 (`chat-route-v1`)

- 모델·호출 방식은 `serving/query_rewrite.py` 와 같다: `anthropic/claude-haiku-5.5`, 공급자 `anthropic` 고정, JSON 스키마 강제, temperature 안 보냄.
- **입력**: `[검색 탭: …]` 줄, 직전 조건 JSON, 직전 턴에 보여 준 아이 수, focus 공고가 있는지(번호만, 내용은 안 넣음), 최근 사용자 말 3턴, 이번 말.
- **출력 스키마**: `intent`, `reset`(조건을 처음부터 다시: "다른 아이 보여줘"), 그리고 Query Rewrite v5 와 같은 `conditions`·`rest_text`·`exclude`·`changes`. 조건은 **직전 조건에 이번 말을 합친 전체 값**으로 받는다(부분 갱신 아님).
- 조건 값 검증은 `query_rewrite.normalize()` 를 그대로 재사용한다(목록 밖 값은 버림, 사진 태그는 축종별, 품종 별칭 등). **`/query/rewrite` 엔드포인트와 `query-rewrite-v5` 질문지는 바꾸지 않는다.** 공통 부분(스키마·정규화)은 함수로 빼서 같이 쓴다.
- 의도 판정 기준(질문지에 예시로):
  - `search`: 조건을 말함·바꿈("서울에 있는 중형견", "털 짧은 애로", "아까 조건에서 수컷만").
  - `explain`: 결과가 왜 나왔는지("왜 이 아이가 나왔어?", "1번이랑 2번 차이가 뭐야?").
  - `notice`: 특정 아이에 대한 질문("이 아이 산책 잘해?", "접종했어?"). focus 공고가 없으면 `notice` 대신 "어느 아이인지 골라 달라"는 고정 문구.
  - `out_of_scope`: 입양 절차, 일반 상식, 다른 동물 정보, 잡담.

---

## 5. 근거 모으기와 근거 ID (`evidence.py`)

근거는 **지금 RDS 에 있는 것만**이다. 아래 표 밖의 자료(품종 특징표, 웹, 모델 지식)는 넣지 않는다.

| 근거 ID | 출처 (RDS) | label |
|---|---|---|
| `notice.<칸>` — `age`(birth_year 로 계산, `age_label` 과 같은 규칙), `weight`, `size`, `sex`, `neuter`, `color`, `breed`(보호소가 적은 품종), `special_mark`, `sociality`(sfe_soci), `health_note`(sfe_health), `health_check`, `vaccination`, `happen_place`, `notice_end`, `shelter_name`, `shelter_tel`, `shelter_address` | `service_notice` | 공고 |
| `tag.<code>` (source = `rule`) | `service_notice_tag` | 공고 |
| `tag.<code>` (source = `photo`·`text`) — 털·귀·눈매·성격·건강정보 | `service_notice_tag` | **AI 판단** |
| `breed_like.<순위>` — 닮은 품종 Top3 (task `photo_breed`, `rank`·`similarity`·`tag_label`) | `service_notice_tag` | **AI 판단** |
| `card` — 글 카드 본문 | `text_embedding.card_text` (활성 버전) | 11절 Q1 |
| `match.<항목>` — 조건과 공고 값의 일치(B 용, 코드가 계산: 지역·성별·크기·품종·태그) | 코드 | 공고 또는 AI 판단(태그 일치면 AI 판단) |
| `rank.similarity` — 글/사진 유사도 순위(B 용) | 검색 결과 | 공고 아님 → "검색 유사도" 로 표기 |

- 값이 비어 있는 칸은 근거 목록에 넣지 않는다(빈 근거를 인용하지 못하게). 공공데이터 빈 필드는 키가 빠져 오므로 `dict.get`.
- 태그는 화면용 `displayable` 이 아니라 **활성 버전의 행 전부**를 쓴다(닮은 품종은 `displayable=false` 지만 챗봇은 씀 — `tag_codes.py` 67행, `breed_tags.py` 8행).
- A·B 에서 여러 마리를 넘길 때는 공고별로 `a1.notice.sex` 처럼 앞에 카드 번호(`a1`~`aN`)를 붙인다. 카드 번호는 응답 `animals` 순서와 같다.
- 전화번호 칸은 `shelter_tel` 하나뿐이다. 특이사항 원문 안의 전화번호는 글 카드처럼 `[번호]` 로 가린다(`embedding/text_card.PHONE`).

---

## 6. LLM 2 — 답변 생성 (`chat-answer-v1`) · 근거 검증 · 선택 카드

### 답변
- **입력**: 의도, 사용자 말, 5절 근거 목록(`ID: 값` 줄, label 포함).
- **출력 스키마**: `sentences: [{text, evidence: [ID, …]}]`, `suggestion_ids: [ID, …]`.
- 질문지에 넣을 규칙:
  - 근거 목록에 있는 사실만 말한다. 근거가 없는 질문에는 답하지 않는다(일반 상식·품종 특성·추측 금지).
  - 문장마다 근거 ID 를 1개 이상 단다.
  - AI 판단 근거를 쓴 문장은 문장 안에서도 "사진을 보고 AI 가 판단한 것으로는" 처럼 밝힌다.
  - 닮은 품종은 "OO 를 닮았다(AI 판단)" 까지만. 그 품종의 성격·특성은 말하지 않는다.
  - 건강은 공고 문구 그대로 전한다. 진단·권고를 하지 않는다.
  - 3~5문장, 존댓말.

### 근거 검증 (코드, 반드시)
1. 문장의 근거 ID 중 하나라도 이번 근거 목록에 없으면 그 문장을 버린다. 근거 ID 가 비어 있어도 버린다.
2. `label` 은 모델 답이 아니라 근거 ID 로 코드가 정한다: AI 판단 근거가 하나라도 있으면 `AI 판단`, 아니면 `공고`. 화면은 이 값으로 배지를 붙인다(모델이 고지를 빠뜨려도 배지는 빠지지 않는다).
3. 남은 문장이 없으면 고정 문구: "공고에 그 내용이 없어요. {보호소 이름}({전화})에 확인해 보세요." (`fallback = no_evidence`)
4. 버린 문장 수와 원래 답은 `chat_turn` 에 남긴다(질문지 개선용).

### 선택 카드 (`suggest.py`)
- 모델이 자유 문장을 만들지 않고 **정해진 목록에서 ID 로 고른다.** 코드가 목록 밖 ID 를 버리고 최대 3개.
- v1 목록(예시, 11절 Q4 에서 확정): `notice.health`(이 아이 건강 정보), `notice.personality`(성격), `notice.shelter`(보호소 연락처), `search.similar`(비슷한 아이 더 보기), `search.relax`(조건 넓히기), `explain.why`(왜 추천됐는지). 카드를 누르면 화면이 그 카드의 정해진 문장을 `message` 로, ID 를 `suggestionId` 로 보낸다.
- 나중에 지원제도·행사·시설 카드를 같은 목록 구조에 더한다(D 단계).

---

## 7. 대화 기록 표 — 마이그레이션 `012_chat_log.sql`

이름 앞에 `chat_` 를 붙인다(운영 표 `ops_` 와 같은 방식). `desertion_no` 는 FK 를 걸지 않는다(공고는 `visible_until` 뒤 지워지지만 대화 기록은 90일 남김).

**`chat_session`** (세션 1개 = 1행)
| 칼럼 | 타입 | 설명 |
|---|---|---|
| session_id | uuid PK | 화면이 만든 UUID v4 |
| started_at | timestamptz | |
| last_turn_at | timestamptz | |
| entry | text CHECK (`panel`,`detail`) | 시작 위치 |
| entry_desertion_no | varchar | 상세에서 시작했으면 그 공고 |
| tab | text CHECK (`dog`,`cat`) | 시작 탭 |
| turn_count | int | |

**`chat_turn`** (턴 1개 = 1행, PK `(session_id, turn_no)`, `session_id` FK ON DELETE CASCADE)
| 칼럼 | 설명 |
|---|---|
| created_at | |
| user_text | 사용자 말. 전화번호는 `[번호]` 로 가려 저장 |
| suggestion_id | 선택 카드로 온 요청이면 그 ID |
| focus_desertion_no | 그때 왼쪽에 보이던 공고 |
| tab | |
| intent | CHECK (`search`,`explain`,`notice`,`out_of_scope`) |
| conditions | jsonb, 이 턴 뒤 적용 중인 조건 (다음 턴이 읽음) |
| rest_text | |
| shown_desertion_nos | text[], 응답 카드 순서대로 |
| answer | jsonb, 검증 뒤 문장·근거·label |
| dropped_sentences | int, 근거 검증에서 버린 문장 수 |
| raw_answer | jsonb, 모델 원래 답 |
| suggestions | text[], 보여 준 선택 카드 ID |
| fallback_reason | text |
| llm | jsonb, 호출별 프롬프트 버전·모델·공급자·토큰·비용(usage.cost)·지연 ms |
| latency_ms | int, 요청 전체 |

**`chat_event`** (화면 이벤트 1개 = 1행, `session_id` FK ON DELETE CASCADE)
| 칼럼 | 설명 |
|---|---|
| id | bigserial PK |
| session_id, turn_no | |
| event | CHECK (`card_open`,`suggestion_click`,`tel_click`,`panel_close`) |
| target | 공고 번호 또는 카드 ID |
| created_at | |

- 인덱스: `chat_session(started_at)`, `chat_turn(created_at)`, `chat_event(session_id, turn_no)`.
- 같은 PR 에서 함께 고칠 것(`AGENTS.md` 규칙 2): `docs/schema/rds.dbml`(표·칼럼 note·Enum·`TableGroup chat_log`, 머리 줄을 `스키마 v0.6 = 마이그레이션 001~012` 로), `docs/data_contract.md` 새 절(17. 챗봇 대화 기록), `pytest tests/test_rds_schema_doc.py`, `python scripts/schema/build_schema_catalog.py` 로 `ops_schema_catalog.json` 재생성.
- 적용은 사람이 `python -m rebom.common.migrate apply`. AI 도구는 `status`·`apply --dry-run` 까지만.

### 90일 보관
- `src/rebom/serving/chat/retention.py`: `started_at < now() - interval '90 days'` 인 `chat_session` 을 지운다(CASCADE 로 턴·이벤트도). `--dry-run` 이면 지울 건수만 출력.
- 매일 실행 위치는 11절 Q5 에서 확인. AI 도구는 `--dry-run` 까지만 실행한다.

---

## 8. 화면 (`frontend/`, `frontend/AGENTS.md` 따름)

- 챗봇 버튼(검색·상세 화면 공통) → 우측 패널 열림. 모바일(앱 화면)은 아래에서 올라오는 시트.
- 세션 ID: 패널을 처음 열 때 `crypto.randomUUID()` 로 만들고 11절 Q6 에서 정한 저장소에 둔다.
- 매 요청에 `focusDesertionNo` = 지금 왼쪽 공고(목록이면 null), `tab` = 지금 검색 탭.
- 응답 표시: 문장마다 `label` 배지(`공고` / `AI 판단`), `animals` 는 작은 카드(번호 1~N 표시), `suggestions` 는 버튼.
- 패널 카드를 누르면 왼쪽에 그 공고 상세를 열고 `chat/event card_open` 을 보낸다. 다음 질문부터 그 공고가 focus.
- 응답이 오기 전에는 입력 중 표시. 스트리밍 없음.
- 카드에는 기존 카드 컴포넌트의 정보만 쓴다(새 필드 없음).

---

## 9. 테스트

- `tests/serving/chat/` 아래:
  - 의도 분류: 가짜 LLM 답으로 조건 합치기·`reset`·목록 밖 값 버리기·LLM 실패 시 fallback.
  - 근거 모으기: sample 모드 공고(`data/sample/`)로 근거 ID·label, 빈 칸 제외, 보호자 실명 없음, 전화번호 가림.
  - **근거 검증**: 없는 ID·빈 근거 문장 버림, label 을 코드가 정함, 전부 버려지면 고정 문구.
  - 선택 카드: 목록 밖 ID 버림, 최대 3개.
  - 기록: 턴 번호 증가, 직전 조건 읽기, 전화번호 가림, retention `--dry-run`.
  - API: 잘못된 UUID 422, focus 없이 notice 의도면 "아이를 골라 주세요" 문구.
- 실제 모델 평가(선택): 질문 30개(A·B·C 각 10개, 근거 밖 질문 포함)를 fixture 로 두고, 근거 밖 질문에 답을 지어내지 않는지 사람이 확인할 수 있게 결과 표를 만든다. 실제 호출은 사람에게 묻고 한다.

---

## 10. 끝났을 때 보고할 것

- 브랜치별 바뀐 파일, 실행한 `pytest` 명령과 결과(실행 못 한 것은 그렇다고).
- 사람이 실행할 명령문: `python -m rebom.common.migrate apply --by <이름>`(012), 보관 작업 등록.
- 제안 커밋 메시지·PR 제목(`feat(serve): …`, `feat(front): …`). PR 은 Draft, 대상 `develop`, merge commit.

---

## 11. 시작 전에 사람에게 확인할 것

1. **글 카드(`card_text`)의 label**: A4 글 카드는 Haiku 가 공고 글을 정리한 것이다. `AI 판단` 으로 표시할지, 별도 `AI 정리` 배지로 할지, 근거에서 빼고 원문 칸(특이사항·사회성·건강)만 쓸지. (제안: 근거에서 빼고 원문 칸만 — 원문이 있으니 정리본까지 넣으면 같은 사실이 두 번 나오고 label 만 갈림)
2. **A 의 카드 수 N**: 패널에 보여 줄 아이 수. (제안: 5마리, 나머지는 "왼쪽 목록에서 보기"로 검색 화면에 같은 조건을 적용)
3. **A 결과를 왼쪽 목록에도 반영할지**: 챗봇 조건이 바뀌면 왼쪽 검색 목록도 같은 조건으로 바뀌는지, 패널 안에서만 보이는지.
4. **선택 카드 v1 목록**: 6절 예시 6개로 시작해도 되는지.
5. **90일 삭제 실행 위치**: Airflow DAG(매일, `dags/` 에는 호출만) / k8s CronJob(웹 네임스페이스) 중 어디.
6. **세션 ID 저장소**: 탭을 닫으면 새 세션(`sessionStorage`, 제안) / 브라우저에 계속(`localStorage`).
7. **남용 막기**: 세션당 턴 상한(제안 30턴)·IP 당 분당 요청 상한을 둘지.

### 11절 답 (2026-12-04, lemin)
1. 글 카드: 근거에서 뺀다. 원문 칸(특이사항·사회성·건강)만 쓴다.
2. A 카드 수 N = 5.
3. 챗봇 조건이 바뀌면 왼쪽 검색 목록도 매 턴 같은 조건으로 바뀐다.
4. 선택 카드 v1 = 6절 예시 6개.
5. 90일 삭제는 Airflow DAG(매일, `dags/` 에는 호출만).
6. 세션 ID 는 `sessionStorage`.
7. 세션당 30턴 상한만 둔다(IP 상한은 다음 단계).
