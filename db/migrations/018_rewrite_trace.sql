-- 018_rewrite_trace.sql — 검색창 자연어 처리(Query Rewrite) 기록 표 (rebom DB, rebom 사용자로 실행)
-- GET /query/rewrite 한 번 = 1행. 운영 화면(/ops) '자연어·챗봇 추적' 탭이 읽는다(2026-12-09 재설계).
-- 전에는 로그 한 줄(llm_io.log_call)만 남아 Rewrite 가 문장을 어떻게 나눴는지 나중에 확인하기 어려웠다.
-- 검색 API 는 기록 쓰기에 실패해도 검색 응답을 그대로 돌려준다(쓰기는 응답 뒤 BackgroundTasks).
-- 사용자 말의 전화번호는 [번호] 로 가려 저장한다(chat_turn.user_text 와 같은 규칙, docs/data_contract.md 17.4).
-- 빈 문장(fallback empty)은 기록하지 않는다.
-- 90일 보관: src/rebom/serving/chat/retention.py 가 created_at 90일 지난 행을 지운다(챗봇 기록과 같은 DAG).
-- 값 목록은 DBML 에서 Enum, 여기서는 text + CHECK.
-- 적용: python -m rebom.common.migrate apply --by <이름> (사람이)

CREATE TABLE IF NOT EXISTS rewrite_trace (
    id               bigserial    PRIMARY KEY,
    created_at       timestamptz  NOT NULL DEFAULT now(),
    tab              text         CHECK (tab IN ('dog', 'cat')),
    input_text       text         NOT NULL,
    source           text         NOT NULL CHECK (source IN ('model', 'fallback')),
    fallback_reason  text         CHECK (fallback_reason IN ('no_key', 'model_error', 'bad_answer')),
    conditions       jsonb        NOT NULL DEFAULT '{}'::jsonb,
    rest_text        text         NOT NULL DEFAULT '',
    changes          jsonb        NOT NULL DEFAULT '[]'::jsonb,
    prompt_version   text         NOT NULL,
    llm              jsonb,
    latency_ms       integer,
    flags            text[]       NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS rewrite_trace_created_at ON rewrite_trace (created_at);

COMMENT ON TABLE rewrite_trace IS '검색창 자연어 처리(GET /query/rewrite) 1번 = 1행. 입력(전화번호는 [번호]), 뽑은 조건, 남은 문장, 바꾼 말, LLM 호출 기록. /ops 추적 탭이 읽음. created_at 90일 뒤 retention 이 지움';
COMMENT ON COLUMN rewrite_trace.id IS '행 번호
예: 1024';
COMMENT ON COLUMN rewrite_trace.created_at IS '기록 시각. 90일 보관 기준
예: 2026-12-09 14:03:05+09';
COMMENT ON COLUMN rewrite_trace.tab IS '그때의 검색 탭: dog · cat. 화면이 안 보냈으면 NULL
예: dog';
COMMENT ON COLUMN rewrite_trace.input_text IS '검색창 문장. 전화번호는 [번호] 로 가려 저장
예: 서울에 사는 피부병 없는 작은 아이';
COMMENT ON COLUMN rewrite_trace.source IS '결과 출처: model(모델 답을 표와 맞춰 씀) · fallback(조건 없이 원문 그대로)
예: model';
COMMENT ON COLUMN rewrite_trace.fallback_reason IS 'fallback 이유: no_key · model_error · bad_answer. model 이면 NULL
예: model_error';
COMMENT ON COLUMN rewrite_trace.conditions IS '뽑은 검색 조건 (Rewrite Conditions)
예: {"species":"dog","regions":["서울특별시"],"size":"small","exclude":["피부병"]}';
COMMENT ON COLUMN rewrite_trace.rest_text IS '조건으로 뽑고 남은 문장(글 벡터 검색에 씀)
예: 피부가 건강한';
COMMENT ON COLUMN rewrite_trace.changes IS '바꾼 말 {from, to, kind: negation·expansion}
예: [{"from":"피부병 없는","to":"피부가 건강한","kind":"negation"}]';
COMMENT ON COLUMN rewrite_trace.prompt_version IS '질문지 버전
예: query-rewrite-v7';
COMMENT ON COLUMN rewrite_trace.llm IS 'LLM 호출 기록 한 건(chat_turn.llm 항목과 같은 칸). 부르지 않았으면(no_key) NULL
예: {"step":"query_rewrite","prompt_version":"query-rewrite-v7","model":"anthropic/claude-haiku-5.5","status":"ok","cost_usd":0.0009,"latency_ms":820}';
COMMENT ON COLUMN rewrite_trace.latency_ms IS 'Rewrite 전체 처리 시간 ms
예: 860';
COMMENT ON COLUMN rewrite_trace.flags IS '저장할 때 붙인 표시. injection_suspect = 지시를 바꾸려는 말(보안 의심, serving/trace_flags.py)
예: {injection_suspect}';
