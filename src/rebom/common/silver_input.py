"""Consume an explicit Silver READY publication without selecting newer snapshots."""
import json
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class PublishedInput:
    publish_id: str
    notice_table: str
    photo_table: str
    notice_snapshot_id: int
    photo_snapshot_id: int

    def validate_snapshots(self, catalog):
        for name, snapshot in ((self.notice_table, self.notice_snapshot_id),
                               (self.photo_table, self.photo_snapshot_id)):
            if catalog.load_table(name).snapshot_by_id(snapshot) is None:
                raise ValueError(f"Published Silver snapshot is unavailable: {name}/{snapshot}")


LATEST = "latest"
_SLOT = re.compile(r"/_sequence/slots/([0-9]{20})\.json$")


def latest_ready_id(s3, bucket: str, prefix: str) -> str:
    """READY 기록이 있는 가장 큰 순번의 publish_id. 순번만 잡고 기록을 아직 못 쓴 발행은 건너뛴다
    (serving.sync.inputs.ready_publication 의 기본값과 같은 규칙)."""
    base = prefix.rstrip("/")
    slots = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=f"{base}/_sequence/slots/"):
        for obj in page.get("Contents", []):
            if m := _SLOT.search(obj["Key"]):
                slots.append((int(m.group(1)), obj["Key"]))
    for seq, key in sorted(slots, reverse=True):
        slot = json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read())
        publish_id = slot.get("publish_id")
        if slot.get("publish_seq") != seq or not isinstance(publish_id, str):
            raise ValueError(f"Invalid publish sequence slot: {key}")
        try:
            record = json.loads(s3.get_object(Bucket=bucket, Key=f"{base}/{publish_id}.json")["Body"].read())
        except Exception as exc:  # noqa: BLE001 - 기록이 없을 때(NoSuchKey)만 건너뛴다
            if getattr(exc, "response", {}).get("Error", {}).get("Code") in ("NoSuchKey", "404"):
                continue
            raise
        if record.get("status") == "READY":
            return publish_id
    raise ValueError(f"No READY Silver publication: s3://{bucket}/{base}/")


def load_ready(s3, bucket: str, prefix: str, publish_id: str) -> PublishedInput:
    """publish_id 가 "latest" 면 가장 큰 순번의 READY 발행(태깅 뒤 글 임베딩 DAG, 12/2)."""
    if not prefix or prefix.startswith("/"):
        raise ValueError("INVALID_PUBLISH_PREFIX")
    if publish_id == LATEST:
        publish_id = latest_ready_id(s3, bucket, prefix)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", publish_id):
        raise ValueError("INVALID_PUBLISH_ID")
    record = json.loads(s3.get_object(
        Bucket=bucket, Key=f"{prefix.rstrip('/')}/{publish_id}.json",
    )["Body"].read())
    if record.get("publish_id") != publish_id or record.get("status") != "READY":
        raise ValueError("Silver publication must match the requested READY publish_id")
    for field in ("notice_table", "photo_table", "bronze_run_id", "notice_run_id", "photo_run_id"):
        if not isinstance(record.get(field), str) or not record[field].strip():
            raise ValueError(f"Invalid Silver publication field: {field}")
    for field in ("notice_snapshot_id", "photo_snapshot_id"):
        if type(record.get(field)) is not int or record[field] <= 0:
            raise ValueError(f"Invalid Silver publication field: {field}")
    return PublishedInput(publish_id, record["notice_table"], record["photo_table"],
                          record["notice_snapshot_id"], record["photo_snapshot_id"])
