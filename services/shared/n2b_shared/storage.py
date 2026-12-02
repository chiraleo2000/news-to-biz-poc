from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlparse

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

from .config import get_settings

REQUIRED_BUCKETS = ("raw", "parsed", "structured", "internal")


def get_s3_client():
    s = get_settings()
    scheme = "https" if s.MINIO_SECURE else "http"
    endpoint_url = s.MINIO_ENDPOINT if "://" in s.MINIO_ENDPOINT else f"{scheme}://{s.MINIO_ENDPOINT}"
    return boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=s.MINIO_ACCESS_KEY,
        aws_secret_access_key=s.MINIO_SECRET_KEY,
        region_name="us-east-1",
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def ensure_buckets() -> list[str]:
    client = get_s3_client()
    existing = {b["Name"] for b in client.list_buckets().get("Buckets", [])}
    created: list[str] = []
    for bucket in REQUIRED_BUCKETS:
        if bucket not in existing:
            client.create_bucket(Bucket=bucket)
            created.append(bucket)
    return created


def generate_presigned_put(
    bucket: str,
    key: str,
    content_type: str = "application/octet-stream",
    expires: int = 900,
) -> dict[str, str]:
    client = get_s3_client()
    direct_url = client.generate_presigned_url(
        ClientMethod="put_object",
        Params={"Bucket": bucket, "Key": key, "ContentType": content_type},
        ExpiresIn=expires,
    )
    parsed = urlparse(direct_url)
    proxy_path = f"/s3{parsed.path}?{parsed.query}"
    return {"direct_url": direct_url, "proxy_path": proxy_path}


def put_bytes(bucket: str, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
    client = get_s3_client()
    client.put_object(Bucket=bucket, Key=key, Body=data, ContentType=content_type)


def get_bytes(bucket: str, key: str) -> bytes:
    client = get_s3_client()
    resp = client.get_object(Bucket=bucket, Key=key)
    return resp["Body"].read()


def put_json(bucket: str, key: str, payload: Any) -> None:
    raw = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
    put_bytes(bucket, key, raw, content_type="application/json; charset=utf-8")


def object_exists(bucket: str, key: str) -> bool:
    client = get_s3_client()
    try:
        client.head_object(Bucket=bucket, Key=key)
        return True
    except ClientError:
        return False


def count_prefix(bucket: str, prefix: str = "", cap: int = 1000) -> int:
    """Number of objects under a prefix, stopping at `cap` so a dashboard call stays fast on big buckets."""
    client = get_s3_client()
    paginator = client.get_paginator("list_objects_v2")
    total = 0
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix, PaginationConfig={"PageSize": 1000}):
        total += len(page.get("Contents", []))
        if total >= cap:
            return cap
    return total


def list_prefix(bucket: str, prefix: str = "") -> list[str]:
    client = get_s3_client()
    paginator = client.get_paginator("list_objects_v2")
    keys: list[str] = []
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for item in page.get("Contents", []):
            keys.append(item["Key"])
    return keys
