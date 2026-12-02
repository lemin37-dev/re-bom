"""Silver READY 발행 고르기: --publish-id latest (태깅 뒤 글 임베딩 DAG, 12/2). 가짜 S3."""
from __future__ import annotations

import io
import json

import pytest
from botocore.exceptions import ClientError

from rebom.common.silver_input import latest_ready_id, load_ready


def record(pid, status="READY"):
    return {"publish_id": pid, "status": status, "bronze_run_id": "r", "notice_run_id": "r", "photo_run_id": "p",
            "notice_table": "rebom_silver.notice", "photo_table": "rebom_silver.photo",
            "notice_snapshot_id": 11, "photo_snapshot_id": 22}


class S3:
    def __init__(self, objects):
        self.objects = {k: json.dumps(v).encode() for k, v in objects.items()}

    def get_paginator(self, name):
        assert name == "list_objects_v2"
        objects = self.objects

        class P:
            def paginate(self, Bucket, Prefix):
                yield {"Contents": [{"Key": k} for k in sorted(objects) if k.startswith(Prefix)]}
        return P()

    def get_object(self, Bucket, Key):
        if Key not in self.objects:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return {"Body": io.BytesIO(self.objects[Key])}


def slot(seq, pid):
    return {f"pub/_sequence/slots/{seq:020d}.json": {"publish_seq": seq, "publish_id": pid}}


def test_latest_skips_unwritten_and_not_ready():
    s3 = S3({**slot(9, "silver_a"), **slot(10, "silver_b"), **slot(11, "silver_c"), **slot(12, "silver_d"),
             "pub/silver_a.json": record("silver_a"), "pub/silver_b.json": record("silver_b"),
             "pub/silver_c.json": record("silver_c", status="FAILED")})  # 12 는 기록 없음
    assert latest_ready_id(s3, "b", "pub") == "silver_b"
    got = load_ready(s3, "b", "pub/", "latest")
    assert got.publish_id == "silver_b" and got.notice_snapshot_id == 11


def test_explicit_id_unchanged():
    s3 = S3({**slot(1, "silver_a"), "pub/silver_a.json": record("silver_a")})
    assert load_ready(s3, "b", "pub", "silver_a").publish_id == "silver_a"


def test_latest_without_ready_fails():
    with pytest.raises(ValueError, match="No READY"):
        latest_ready_id(S3({**slot(1, "silver_a")}), "b", "pub")


def test_bad_slot_fails():
    s3 = S3({"pub/_sequence/slots/00000000000000000003.json": {"publish_seq": 4, "publish_id": "x"}})
    with pytest.raises(ValueError, match="slot"):
        latest_ready_id(s3, "b", "pub")
