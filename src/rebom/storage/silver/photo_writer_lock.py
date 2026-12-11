"""?? Current ? History ?? ??? ????."""

import json
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

from botocore.exceptions import ClientError

from rebom.storage.silver.environment_config import get_silver_environment


@contextmanager
def photo_writer_lock(s3, bucket, environment, run_id):
    key = get_silver_environment(environment).photo_lock_key

    record = {
        "run_id": run_id,
        "owner": uuid4().hex,
        "acquired_at": datetime.now(timezone.utc).isoformat(),
    }

    try:
        response = s3.put_object(
            Bucket=bucket,
            Key=key,
            Body=json.dumps(record).encode("utf-8"),
            ContentType="application/json",
            IfNoneMatch="*",
        )
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")

        if code in {
            "PreconditionFailed", "412",
            "ConditionalRequestConflict", "409",
        }:
            raise RuntimeError(
                f"PHOTO_WRITER_LOCKED: {key}"
            ) from exc

        raise

    etag = response["ETag"]
    print("PHOTO_WRITER_LOCK: ACQUIRED", flush=True)

    try:
        yield
    finally:
        s3.delete_object(
            Bucket=bucket,
            Key=key,
            IfMatch=etag,
        )
        print("PHOTO_WRITER_LOCK: RELEASED", flush=True)
