import json
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

from botocore.exceptions import ClientError


TEST_BUCKET = "rebom-data-559987919299"

TEST_LOCK_KEY = (
    "bench_tmp/b-storage-test/locks/shelter-detail.lock.json"
)


@contextmanager
def shelter_detail_writer_lock(s3, bucket, run_id):
    if bucket != TEST_BUCKET:
        raise RuntimeError("DETAIL_BUCKET_MISMATCH")

    record = {
        "run_id": run_id,
        "owner": uuid4().hex,
        "acquired_at": datetime.now(timezone.utc).isoformat(),
    }

    try:
        response = s3.put_object(
            Bucket=bucket,
            Key=TEST_LOCK_KEY,
            Body=json.dumps(record).encode("utf-8"),
            ContentType="application/json",
            IfNoneMatch="*",
        )

    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")

        if code in {
            "PreconditionFailed",
            "412",
            "ConditionalRequestConflict",
            "409",
        }:
            raise RuntimeError(
                "SHELTER_DETAIL_WRITER_LOCKED"
            ) from exc

        raise

    etag = response["ETag"]

    print("SHELTER_DETAIL_LOCK: ACQUIRED", flush=True)

    try:
        yield

    finally:
        s3.delete_object(
            Bucket=bucket,
            Key=TEST_LOCK_KEY,
            IfMatch=etag,
        )

        print("SHELTER_DETAIL_LOCK: RELEASED", flush=True)
