-- 020: 챗봇 보호 현황 질문 (chat-route-v10 · chat-answer-v18)
-- chat_turn.intent 에 stats(지금 보호 중인 아이의 품종·지역별 수: RDS 보호중 공고 집계로 답한다)를 더한다. 전에는 out_of_scope.
-- 값 목록은 DBML 에서 Enum, 여기서는 text + CHECK. 이름은 015·019 와 같다. 019 다음에 적용한다.

ALTER TABLE chat_turn DROP CONSTRAINT chat_turn_intent_check;
ALTER TABLE chat_turn ADD CONSTRAINT chat_turn_intent_check
    CHECK (intent IN ('search', 'explain', 'notice', 'breed', 'adopt', 'stats', 'out_of_scope'));

COMMENT ON COLUMN chat_turn.intent IS '의도: search · explain · notice · breed · adopt · stats · out_of_scope
예: search';
