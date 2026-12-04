-- 011_text_embedding_card_text.sql — 글 카드 본문을 RDS 에 둔다: 공고 카드의 한 줄 소개 (rebom DB, rebom 사용자로 실행)
-- 2026-12-03 결정: 화면의 한 줄 소개를 원문 specialMark 대신 활성 글 임베딩 버전의 카드 글(A4: 털색·성격·생김새·건강·특징·크기)로 보인다.
--   검색에 쓰는 글과 화면에 보이는 글이 같다. 본문은 Gold gold_text_embedding.input_text(전화번호·관리번호를 가린 카드)이고,
--   sync text_vector 가 text_sha256 과 함께 채운다. 비어 있으면(칸을 만든 직후, 카드가 없는 공고) 화면은 specialMark 를 보인다.
-- 행은 그대로 두고 칸만 더한다. 이미 들어간 행은 다음 sync text_vector 가 채운다.
-- 적용: python -m rebom.common.migrate apply (사람이)

ALTER TABLE text_embedding ADD COLUMN IF NOT EXISTS card_text text;

COMMENT ON COLUMN text_embedding.card_text IS '임베딩한 카드 본문(Gold input_text, 가린 글). 공고 카드의 한 줄 소개로 보인다(011). 예: 털색 흰색. 성격: 순함, 친화적. 크기: 소형견.';
