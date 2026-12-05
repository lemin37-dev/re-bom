-- 015: 챗봇 품종 정보 질문 (chat-route-v2 · chat-answer-v3)
-- chat_turn.intent 에 breed(강아지 품종의 일반 정보 질문), fallback_reason 에 no_breed(어느 품종인지 알 수 없음)를 더한다.
-- 값 목록은 DBML 에서 Enum, 여기서는 text + CHECK. 012 의 CHECK 이름은 PostgreSQL 기본 이름이다.

ALTER TABLE chat_turn DROP CONSTRAINT chat_turn_intent_check;
ALTER TABLE chat_turn ADD CONSTRAINT chat_turn_intent_check
    CHECK (intent IN ('search', 'explain', 'notice', 'breed', 'out_of_scope'));

ALTER TABLE chat_turn DROP CONSTRAINT chat_turn_fallback_reason_check;
ALTER TABLE chat_turn ADD CONSTRAINT chat_turn_fallback_reason_check
    CHECK (fallback_reason IN ('route_error', 'answer_error', 'no_evidence', 'out_of_scope', 'no_focus', 'no_breed',
                               'turn_limit'));

COMMENT ON COLUMN chat_turn.intent IS '의도: search · explain · notice · breed · out_of_scope
예: search';
