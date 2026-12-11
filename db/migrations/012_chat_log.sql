-- 012_chat_log.sql — 챗봇 대화 기록 표 3개 (rebom DB, rebom 사용자로 실행)
-- 검색 화면 옆 챗봇 패널(POST /chat, POST /chat/event)의 기록. 품질 확인·퍼널용이고 화면은 다시 읽지 않는다
-- (다음 턴이 직전 조건 conditions 를 읽는 것만 예외).
--   chat_session  세션 1개 = 1행. 화면이 sessionStorage 에 둔 UUID
--   chat_turn     턴 1개 = 1행. 사용자 말·의도·조건·검증 뒤 답·LLM 호출 기록
--   chat_event    화면 이벤트 1개 = 1행 (카드 열기·선택 카드 누름·전화 누름·패널 닫기)
-- 90일 보관: src/rebom/serving/chat/retention.py 가 started_at 90일 지난 세션을 지우고, 턴·이벤트는 CASCADE 로 함께 지운다.
-- desertion_no 칼럼에는 FK 를 걸지 않는다. 공고는 visible_until 뒤 지워지지만 대화 기록은 90일 남긴다.
-- 보호자 실명(careOwnerNm)은 넣지 않고, 사용자 말의 전화번호는 [번호] 로 가려 저장한다 (docs/data_contract.md 17절).
-- 값 목록은 DBML 에서 Enum, 여기서는 text + CHECK.
-- 적용: python -m rebom.common.migrate apply (사람이)

CREATE TABLE IF NOT EXISTS chat_session (
    session_id          uuid         PRIMARY KEY,
    started_at          timestamptz  NOT NULL DEFAULT now(),
    last_turn_at        timestamptz,
    entry               text         NOT NULL CHECK (entry IN ('panel', 'detail')),
    entry_desertion_no  varchar(20),
    tab                 text         CHECK (tab IN ('dog', 'cat')),
    turn_count          integer      NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS chat_session_started_at ON chat_session (started_at);

CREATE TABLE IF NOT EXISTS chat_turn (
    session_id           uuid         NOT NULL REFERENCES chat_session (session_id) ON DELETE CASCADE,
    turn_no              integer      NOT NULL CHECK (turn_no >= 1),
    created_at           timestamptz  NOT NULL DEFAULT now(),
    user_text            text         NOT NULL,
    suggestion_id        text,
    focus_desertion_no   varchar(20),
    tab                  text         CHECK (tab IN ('dog', 'cat')),
    intent               text         NOT NULL CHECK (intent IN ('search', 'explain', 'notice', 'out_of_scope')),
    conditions           jsonb        NOT NULL DEFAULT '{}'::jsonb,
    rest_text            text         NOT NULL DEFAULT '',
    shown_desertion_nos  text[]       NOT NULL DEFAULT '{}',
    answer               jsonb        NOT NULL DEFAULT '[]'::jsonb,
    dropped_sentences    integer      NOT NULL DEFAULT 0,
    raw_answer           jsonb,
    suggestions          text[]       NOT NULL DEFAULT '{}',
    fallback_reason      text         CHECK (fallback_reason IN (
                                          'route_error', 'answer_error', 'no_evidence', 'out_of_scope', 'no_focus',
                                          'turn_limit')),
    llm                  jsonb        NOT NULL DEFAULT '[]'::jsonb,
    latency_ms           integer,
    PRIMARY KEY (session_id, turn_no)
);

CREATE INDEX IF NOT EXISTS chat_turn_created_at ON chat_turn (created_at);

CREATE TABLE IF NOT EXISTS chat_event (
    id          bigserial    PRIMARY KEY,
    session_id  uuid         NOT NULL REFERENCES chat_session (session_id) ON DELETE CASCADE,
    turn_no     integer,
    event       text         NOT NULL CHECK (event IN ('card_open', 'suggestion_click', 'tel_click', 'panel_close')),
    target      text,
    created_at  timestamptz  NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS chat_event_session_turn ON chat_event (session_id, turn_no);

COMMENT ON TABLE chat_session IS '챗봇 세션 1개 = 1행. 화면이 패널을 처음 열 때 만든 UUID(sessionStorage). started_at 90일 뒤 retention 이 지우고 턴·이벤트도 CASCADE 로 지움';
COMMENT ON COLUMN chat_session.session_id IS '화면이 만든 세션 ID (crypto.randomUUID, v4)
예: 3f1c2a9e-7b4d-4e0a-9c55-1d2e3f4a5b6c';
COMMENT ON COLUMN chat_session.started_at IS '세션 첫 요청 시각. 90일 보관 기준
예: 2026-12-04 14:02:11+09';
COMMENT ON COLUMN chat_session.last_turn_at IS '마지막 턴을 저장한 시각. 턴이 아직 없으면 NULL
예: 2026-12-04 14:09:40+09';
COMMENT ON COLUMN chat_session.entry IS '시작 위치: panel(검색 화면 패널) · detail(공고 상세)
예: panel';
COMMENT ON COLUMN chat_session.entry_desertion_no IS '상세에서 시작했으면 그 공고 번호. FK 없음(공고가 지워져도 기록은 남김)
예: 448567202600123';
COMMENT ON COLUMN chat_session.tab IS '시작할 때의 검색 탭: dog · cat
예: dog';
COMMENT ON COLUMN chat_session.turn_count IS '지금까지 저장한 턴 수. 30 이면 다음 턴은 LLM 을 부르지 않음(turn_limit)
예: 4';

COMMENT ON TABLE chat_turn IS '챗봇 턴 1개 = 1행. 사용자 말(전화번호는 [번호]), 의도, 이 턴 뒤 조건, 검증 뒤 답, LLM 호출 기록. 다음 턴이 직전 conditions 를 읽음';
COMMENT ON COLUMN chat_turn.session_id IS '세션 (chat_session, 지우면 함께 지움)
예: 3f1c2a9e-7b4d-4e0a-9c55-1d2e3f4a5b6c';
COMMENT ON COLUMN chat_turn.turn_no IS '세션 안 턴 번호, 1부터
예: 2';
COMMENT ON COLUMN chat_turn.created_at IS '저장 시각
예: 2026-12-04 14:03:05+09';
COMMENT ON COLUMN chat_turn.user_text IS '사용자 말. 전화번호는 [번호] 로 가려 저장
예: 서울에 사는 작은 아이 있어요? [번호] 로 연락돼요';
COMMENT ON COLUMN chat_turn.suggestion_id IS '선택 카드로 온 요청이면 그 카드 ID
예: notice.health';
COMMENT ON COLUMN chat_turn.focus_desertion_no IS '그때 왼쪽에 보이던 공고 번호(목록이면 NULL). FK 없음
예: 448567202600123';
COMMENT ON COLUMN chat_turn.tab IS '그때의 검색 탭: dog · cat
예: cat';
COMMENT ON COLUMN chat_turn.intent IS '의도: search · explain · notice · out_of_scope
예: search';
COMMENT ON COLUMN chat_turn.conditions IS '이 턴 뒤 적용 중인 검색 조건 (Rewrite Conditions). 다음 턴이 읽음
예: {"species":"dog","regions":["서울특별시"],"size":"small"}';
COMMENT ON COLUMN chat_turn.rest_text IS '조건으로 뽑고 남은 문장. 왼쪽 목록 글 검색에 씀
예: 순한 아이';
COMMENT ON COLUMN chat_turn.shown_desertion_nos IS '응답 카드에 보인 공고 번호, 카드 순서대로(a1..a5)
예: {448567202600123,448567202600142}';
COMMENT ON COLUMN chat_turn.answer IS '근거 검증 뒤 남은 문장: 문장·근거 ID·label
예: [{"text":"중성화를 마친 수컷이에요.","evidence":["notice.sex"],"label":"공고"}]';
COMMENT ON COLUMN chat_turn.dropped_sentences IS '근거 검증에서 버린 문장 수
예: 1';
COMMENT ON COLUMN chat_turn.raw_answer IS '모델이 낸 원래 답 (검증 전). LLM 2 를 부르지 않았으면 NULL
예: {"sentences":[{"text":"…","evidence":["notice.sex"]}],"suggestions":["notice.health"]}';
COMMENT ON COLUMN chat_turn.suggestions IS '보여 준 선택 카드 ID
예: {notice.health,search.similar}';
COMMENT ON COLUMN chat_turn.fallback_reason IS '고정 문구로 답한 이유. 정상 답이면 NULL
예: no_evidence';
COMMENT ON COLUMN chat_turn.llm IS 'LLM 호출별 기록: 단계·프롬프트 버전·모델·공급자·토큰·비용(usage.cost)·지연 ms
예: [{"step":"route","prompt_version":"chat-route-v1","model":"anthropic/claude-haiku-5.5","prompt_tokens":812,"completion_tokens":64,"cost_usd":0.0011,"latency_ms":930}]';
COMMENT ON COLUMN chat_turn.latency_ms IS '요청 전체 처리 시간 ms
예: 2140';

COMMENT ON TABLE chat_event IS '챗봇 패널의 화면 이벤트 1개 = 1행 (POST /chat/event). 퍼널용';
COMMENT ON COLUMN chat_event.id IS '행 번호
예: 5012';
COMMENT ON COLUMN chat_event.session_id IS '세션 (chat_session, 지우면 함께 지움)
예: 3f1c2a9e-7b4d-4e0a-9c55-1d2e3f4a5b6c';
COMMENT ON COLUMN chat_event.turn_no IS '이벤트가 난 응답의 턴 번호
예: 2';
COMMENT ON COLUMN chat_event.event IS '이벤트: card_open · suggestion_click · tel_click · panel_close
예: card_open';
COMMENT ON COLUMN chat_event.target IS '공고 번호 또는 선택 카드 ID (panel_close 면 NULL)
예: 448567202600123';
COMMENT ON COLUMN chat_event.created_at IS '기록 시각
예: 2026-12-04 14:03:20+09';
