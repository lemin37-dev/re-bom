-- 010_vector_drop_trace_columns.sql — 벡터 표에서 검색에 쓰지 않는 추적 칸을 뺀다 (rebom DB, rebom 사용자로 실행)
-- 2026-11-30 lemin 결정(스키마 미사용·중복 점검):
--   image_embedding: s3_key, photo_version, gold_run_id 삭제. 검색은 sha256·version·embedding 만 쓴다.
--     사진은 sha256(= service_notice_photo.sha256, Gold subject_key)으로, 사진 교체 순번은 service_notice_photo.photo_version 으로,
--     모델 실행은 Gold gold_image_embedding(subject_key = sha256, version)의 gold_run_id 로 찾는다.
--   text_embedding: text_kind(늘 'card'), gold_run_id 삭제. 키는 (desertion_no, version).
--     글 카드는 text_sha256(= Gold gold_text_embedding.source_hash)로 Gold 행을 찾는다.
-- 행은 지우지 않는다(칸만 뺌). text_kind 는 값이 'card' 하나라 키를 바꿔도 겹치는 행이 없다.
-- 적용: python -m rebom.common.migrate apply (사람이)

ALTER TABLE image_embedding
    DROP COLUMN IF EXISTS s3_key,
    DROP COLUMN IF EXISTS photo_version,
    DROP COLUMN IF EXISTS gold_run_id;

ALTER TABLE text_embedding DROP CONSTRAINT IF EXISTS text_embedding_pkey;
ALTER TABLE text_embedding
    DROP COLUMN IF EXISTS text_kind,
    DROP COLUMN IF EXISTS gold_run_id;
ALTER TABLE text_embedding ADD CONSTRAINT text_embedding_pkey PRIMARY KEY (desertion_no, version);

COMMENT ON TABLE image_embedding IS '공고 현재 사진 칸의 검색 벡터(칸 × 버전). Gold gold_image_embedding(sha256 단위)을 칸에 펼침. 검색 후보 = 보호중 + sha256 일치 + 활성 버전. 추적은 sha256·version 으로 Gold 행을 찾는다(010). v0.1 인덱스 없음';
COMMENT ON TABLE text_embedding IS '공고 글 카드 벡터(공고 × 버전). Gold gold_text_embedding 중 현재 카드 해시와 맞는 1행. 추적은 text_sha256·version 으로 Gold 행을 찾는다(010). v0.1 인덱스 없음';
