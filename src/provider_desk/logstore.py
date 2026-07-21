"""Redacted conversations in an S3-compatible bucket (MinIO when run locally).

Nothing reaches the bucket without passing through the redactor first.
"""

from __future__ import annotations

import json
import os
import sqlite3
from typing import Any

import boto3

from provider_desk.redact import Redactor

BUCKET = os.environ.get("PROVIDER_DESK_BUCKET", "provider-desk-logs")


def client() -> Any:
    return boto3.client(
        "s3",
        # Empty means real S3 endpoints, which is what the tests' moto mock serves.
        endpoint_url=os.environ.get("PROVIDER_DESK_S3_ENDPOINT", "http://127.0.0.1:9000") or None,
        aws_access_key_id=os.environ.get("PROVIDER_DESK_S3_KEY", "provider-desk"),
        aws_secret_access_key=os.environ.get("PROVIDER_DESK_S3_SECRET", "provider-desk-local"),
        region_name="us-east-1",
    )


def ensure_bucket(s3: Any) -> None:
    names = {b["Name"] for b in s3.list_buckets().get("Buckets", [])}
    if BUCKET not in names:
        s3.create_bucket(Bucket=BUCKET)


def redact_transcript(
    conn: sqlite3.Connection,
    transcript: list[dict[str, Any]],
    extra: list[tuple[str, str]] | None = None,
) -> list[dict[str, Any]]:
    r = Redactor(conn, extra)
    return [{k: r(v) if isinstance(v, str) else v for k, v in turn.items()} for turn in transcript]


def put(
    s3: Any,
    key: str,
    conn: sqlite3.Connection,
    transcript: list[dict[str, Any]],
    meta: dict[str, Any],
    extra: list[tuple[str, str]] | None = None,
) -> None:
    body = json.dumps({**meta, "turns": redact_transcript(conn, transcript, extra)}, sort_keys=True)
    s3.put_object(Bucket=BUCKET, Key=key, Body=body.encode(), ContentType="application/json")


def get(s3: Any, key: str) -> dict[str, Any]:
    out: dict[str, Any] = json.loads(s3.get_object(Bucket=BUCKET, Key=key)["Body"].read())
    return out


def keys(s3: Any, prefix: str) -> list[str]:
    out: list[str] = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=prefix):
        out += [o["Key"] for o in page.get("Contents", [])]
    return out
