-- 019: 챗봇 입양 절차 질문 (chat-route-v9 · chat-answer-v16)
-- chat_turn.intent 에 adopt(입양 절차 질문: 입양 안내 페이지 문구로 답하고 그 단계로 잇는다)를 더한다. 전에는 out_of_scope.
-- 값 목록은 DBML 에서 Enum, 여기서는 text + CHECK. 이름은 015 와 같다.

ALTER TABLE chat_turn DROP CONSTRAINT chat_turn_intent_check;
ALTER TABLE chat_turn ADD CONSTRAINT chat_turn_intent_check
    CHECK (intent IN ('search', 'explain', 'notice', 'breed', 'adopt', 'out_of_scope'));

COMMENT ON COLUMN chat_turn.intent IS '의도: search · explain · notice · breed · adopt · out_of_scope
예: search';
