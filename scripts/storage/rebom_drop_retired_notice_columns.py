"""Silver 공고 Iceberg 표에서 2026-11-30 결정으로 뺀 칸을 지운다 (사람이 실행).

뺀 칸: src/rebom/storage/silver/transform_notice.py 의 RETIRED_NOTICE_FIELDS
  (rfid_yn, end_reason_text, weight_min_kg, weight_max_kg, quality_warning, notice_date, color_normalized, u60_at_notice)

정제 코드는 이 칸을 더 만들지 않고, 칸이 표에 남아 있어도 비교·적재 검사에서 건너뛴다. 그래서 코드 배포와 이 스크립트의
실행 순서는 상관없다. Iceberg 칸 삭제는 메타데이터만 바꾸고(새 schema-id) 기존 데이터 파일은 건드리지 않는다.

  python scripts/storage/rebom_drop_retired_notice_columns.py            # 지울 칸만 보여 줌 (기본)
  python scripts/storage/rebom_drop_retired_notice_columns.py --apply    # Silver 쓰기 잠금을 잡고 지움

클라우드 리소스를 바꾸는 명령이라 AI 도구는 --apply 를 실행하지 않는다(AGENTS.md 규칙 5).
"""
import argparse
import json

import boto3

from rebom.storage.silver.aws_catalog import get_aws_catalog
from rebom.storage.silver.environment_config import get_silver_environment
from rebom.storage.silver.s3_run_journal import silver_writer_lock
from rebom.storage.silver.transform_notice import RETIRED_NOTICE_FIELDS

BUCKET = "rebom-data-559987919299"
ACCOUNT = "559987919299"
REGION = "ap-northeast-2"


def plan_drop(column_names):
    """표의 칸 이름 목록 → 지울 칸(정렬). 뺀 칸이 아닌 것은 절대 고르지 않는다."""
    return sorted(set(column_names) & RETIRED_NOTICE_FIELDS)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--env", default="test")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    session = boto3.Session(region_name=REGION)
    if session.client("sts").get_caller_identity()["Account"] != ACCOUNT:
        raise RuntimeError("UNEXPECTED_AWS_ACCOUNT")

    env = get_silver_environment(args.env)
    catalog = get_aws_catalog(region=REGION)
    table = catalog.load_table(env.notice_table)
    columns = [field.name for field in table.schema().fields]
    drop = plan_drop(columns)

    print(json.dumps({
        "mode": "APPLY" if args.apply else "DRY_RUN",
        "table": env.notice_table,
        "schema_id": table.schema().schema_id,
        "columns": len(columns),
        "drop": drop,
    }, ensure_ascii=False, indent=2))

    if not drop:
        print("RETIRED_COLUMNS_ALREADY_DROPPED")
        return
    if not args.apply:
        print("DRY_RUN: 바꾸지 않음. 지우려면 --apply")
        return

    with silver_writer_lock(session.client("s3"), BUCKET, env.name, "drop-retired-notice-columns"):
        latest = catalog.load_table(env.notice_table)
        with latest.update_schema() as update:
            for name in plan_drop(field.name for field in latest.schema().fields):
                update.delete_column(name)
        after = catalog.load_table(env.notice_table)
        left = plan_drop(field.name for field in after.schema().fields)
        if left:
            raise RuntimeError(f"NOT_DROPPED: {left}")
        print(json.dumps({"dropped": drop, "schema_id": after.schema().schema_id}, indent=2))
        print("DROP_RETIRED_NOTICE_COLUMNS: PASS")


if __name__ == "__main__":
    main()
