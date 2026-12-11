-- 017: chat_turn.llm 칸 설명 갱신 (chat-route-v6 · chat-answer-v9, 2026-12-08)
-- llm 은 jsonb 라 칸 구조는 그대로다. 호출마다 남기는 항목에 응답 ID·상태·오류 코드·finish 이유·추론 토큰·캐시 토큰·시도 횟수를
-- 더했고, 실패한 호출도 기록하게 되어 012 의 COMMENT 를 새 설명으로 바꾼다. 설명은 docs/schema/rds.dbml 의 note 와 같다.

COMMENT ON COLUMN chat_turn.llm IS 'LLM 호출별 기록(실패한 호출 포함): 단계·프롬프트 버전·모델·공급자·토큰·비용(usage.cost)·지연 ms·응답 ID·상태(ok·bad_answer·error)·오류 코드·finish 이유(공급자 원래 값 포함)·추론 토큰·캐시 읽기/쓰기 토큰(응답에 없으면 null)·시도 횟수 [2026-12-08, chat-route-v6·chat-answer-v9]
예: [{"step":"route","prompt_version":"chat-route-v6","model":"anthropic/claude-haiku-5.5","provider":"Anthropic","prompt_tokens":5012,"completion_tokens":64,"cost_usd":0.0011,"latency_ms":930,"request_id":"gen-abc","status":"ok","error_code":null,"finish_reason":"stop","native_finish_reason":"end_turn","reasoning_tokens":0,"cached_tokens":4973,"cache_write_tokens":0,"attempts":1}]';
