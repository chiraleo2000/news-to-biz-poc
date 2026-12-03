from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

LOGICAL_BUCKETS: tuple[str, ...] = (
    # External 7
    "news",
    "trend",
    "agenda",
    "policy",
    "budget",
    "technology",
    "market",
    # Betimes Base 7
    "domain",
    "agency",
    "laws",
    "presales",
    "postsales",
    "capability",
    "partners",
)

EXTERNAL_BUCKETS: tuple[str, ...] = LOGICAL_BUCKETS[:7]
BETIMES_BUCKETS: tuple[str, ...] = LOGICAL_BUCKETS[7:]

INTERNAL_DBS: tuple[str, ...] = (
    "laws",
    "standards",
    "presales",
    "postsales",
    "partners",
    "capability",
    "agency",
    "domain",
)

DOC_TYPES: tuple[str, ...] = ("news", "agency", "law", "report", "line", "agent_summary")

CONN_TYPES: tuple[str, ...] = (
    "upload",
    "collector",
    "agent",
    "tinyfish",
    "searxng",
    "crawl4ai",
    "webhook",
    "s3",
    "rss",
    "url",
    "search",
    "api",
    "mcp",
    "line",
)

BucketType = Literal[
    "news",
    "trend",
    "agenda",
    "policy",
    "budget",
    "technology",
    "market",
    "domain",
    "agency",
    "laws",
    "presales",
    "postsales",
    "capability",
    "partners",
]
DocType = Literal["news", "agency", "law", "report", "line", "agent_summary"]
ConnType = Literal[
    "upload",
    "collector",
    "agent",
    "tinyfish",
    "searxng",
    "crawl4ai",
    "webhook",
    "s3",
    "rss",
    "url",
    "search",
    "api",
    "mcp",
    "line",
]
ConnStatus = Literal["draft", "tested", "active", "disabled"]
SourceStatus = Literal["draft", "tested", "approved", "active", "disabled"]
JobState = Literal["queued", "parsing", "tagged", "graph", "stored", "duplicate", "fail"]
BasisType = Literal["sourced", "inferred"]
DatePrecision = Literal["day", "month", "year", "unknown"]


class Provenance(BaseModel):
    channel: str = Field(..., description="upload | collector | agent | tinyfish | webhook | demo")
    actor: str
    provider: str = "internal"
    run_id: str | None = None
    fetched_at: datetime | None = None
    note: str | None = None


class CollectedPayload(BaseModel):
    payload_id: str
    source_id: str
    type: DocType
    bucket: BucketType = "news"
    url: str | None = None
    canonical_url: str | None = None
    origin_key: str | None = None
    title: str | None = None
    published_at: date | None = None
    event_date: date | None = None
    effective_date: date | None = None
    date_precision: DatePrecision = "unknown"
    content_type: str = "text/plain"
    body: str | None = None
    files: list[str] = Field(default_factory=list)
    idempotency_key: str | None = None
    is_counter_evidence: bool = False
    provenance: Provenance


class ConnectionCreate(BaseModel):
    conn_id: str | None = None
    name: str
    type: ConnType
    provider: str = "internal"
    endpoint: str | None = None
    seed_urls: list[str] = Field(default_factory=list)
    secret_ref: str | None = None
    scopes: list[str] = Field(default_factory=lambda: ["ingest:write"])
    daily_quota: int = 1000


class ConnectionOut(BaseModel):
    conn_id: str
    name: str
    type: str
    provider: str
    endpoint: str | None = None
    seed_urls: list[str] = Field(default_factory=list)
    secret_ref: str | None = None
    scopes: list[str] = Field(default_factory=list)
    daily_quota: int
    status: str
    last_tested_at: datetime | None = None
    last_test_result: str | None = None
    created_at: datetime
    updated_at: datetime
    api_key_once: str | None = None
    # Data-management enrichment (additive; None when the caller did not join data_owners)
    owner_id: str | None = None
    owner_name: str | None = None
    data_origin: str | None = None


class SourceConfigCreate(BaseModel):
    source_id: str | None = None
    conn_id: str
    name: str
    type: DocType = "news"
    bucket: BucketType = "news"
    provider: str = "internal"
    schedule_cron: str | None = "0 */6 * * *"
    keyword_set_id: str = "KW-01"
    policy_id: str = "POL-01"
    retention: str = "365d"
    config_json: dict[str, Any] = Field(default_factory=dict)


class SourceConfigOut(BaseModel):
    source_id: str
    conn_id: str
    name: str
    type: str
    bucket: str
    provider: str
    schedule_cron: str | None = None
    keyword_set_id: str
    policy_id: str
    retention: str
    status: str
    approved_by: str | None = None
    approved_at: datetime | None = None
    revision: int
    config_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    # Data-management enrichment (additive)
    owner_id: str | None = None
    owner_name: str | None = None
    owner_email: str | None = None
    data_origin: str | None = None
    last_run_at: datetime | None = None
    record_count: int | None = None
    endpoint: str | None = None


class JobCounts(BaseModel):
    in_count: int = Field(0, alias="in")
    dedup: int = 0
    out: int = 0

    model_config = {"populate_by_name": True}


class JobStatusOut(BaseModel):
    job_id: str
    run_id: str | None = None
    payload_id: str | None = None
    raw_id: str | None = None
    source_id: str
    channel: str
    step: int
    state: str
    counts: dict[str, Any] = Field(default_factory=lambda: {"in": 1, "dedup": 0, "out": 0})
    error: str | None = None
    error_code: str | None = None
    retries: int = 0
    created_at: datetime
    updated_at: datetime


class AuditEventOut(BaseModel):
    event_id: int
    actor: str
    role: str
    action: str
    target: str
    before_state: dict[str, Any] | None = None
    after_state: dict[str, Any] | None = None
    at: datetime


class RawRecordOut(BaseModel):
    raw_id: str
    payload_id: str
    source_id: str
    type: str
    bucket: str
    lang: str | None = None
    canonical_url: str | None = None
    origin_key: str | None = None
    content_hash: str
    simhash: str | None = None
    doc_version: int = 1
    supersedes_id: str | None = None
    cites_raw_id: str | None = None
    title: str | None = None
    published_at: date | None = None
    event_date: date | None = None
    effective_date: date | None = None
    date_precision: str = "unknown"
    observed_at: datetime
    text_normalized: str
    offset_map: dict[str, Any] = Field(default_factory=dict)
    files: list[str] = Field(default_factory=list)
    is_counter_evidence: bool = False
    status: str
    # Data-management enrichment (additive)
    data_origin: str | None = None
    owner_id: str | None = None
    owner_name: str | None = None


class ChunkOut(BaseModel):
    chunk_id: int
    raw_id: str
    doc_version: int
    ord: int
    page: int
    start_off: int
    end_off: int
    text: str


class EvidenceSpan(BaseModel):
    evidence_id: str
    raw_id: str
    doc_version: int = 1
    page: int = 1
    start_off: int = 0
    end_off: int = 0
    locator: str | None = None
    quote: str
    basis: BasisType = "sourced"
    observed_at: datetime | None = None


class TaggedRecordOut(BaseModel):
    raw_id: str
    type: str
    bucket: str
    keywords: list[dict[str, Any]] = Field(default_factory=list)
    synonyms: list[str] = Field(default_factory=list)
    topic_tags: list[str] = Field(default_factory=list)
    relevance_score: float = 0.0
    passed: bool = Field(False, alias="pass")

    model_config = {"populate_by_name": True}


class KeywordCreate(BaseModel):
    keyword_set_id: str = "KW-01"
    term: str
    bucket: BucketType = "news"
    weight: float = 1.0
    synonyms: list[str] = Field(default_factory=list)


class KeywordProposalCreate(BaseModel):
    terms: list[str] = Field(..., min_length=1)
    reason: str
    evidence_url: str | None = None


class IngestDocumentIn(BaseModel):
    source_id: str = "SRC-NEWS-03"
    type: DocType = "news"
    bucket: BucketType | None = None
    url: str | None = None
    origin_key: str | None = None
    title: str | None = None
    published_at: date | None = None
    event_date: date | None = None
    effective_date: date | None = None
    date_precision: DatePrecision = "unknown"
    content_type: str = "text/markdown"
    text: str
    idempotency_key: str | None = None
    is_counter_evidence: bool = False
    provider: str = "agent"
    run_id: str | None = None


class IngestUrlsIn(BaseModel):
    source_id: str = "SRC-NEWS-03"
    type: DocType = "news"
    bucket: BucketType | None = None
    urls: list[str] = Field(..., min_length=1, max_length=50)
    note: str | None = None
    provider: str = "agent"


class UploadRequestIn(BaseModel):
    filename: str
    type: DocType = "report"
    bucket: BucketType | None = None
    source_id: str = "SRC-UPLOAD-01"
    size: int = Field(..., ge=1)
    content_type: str = "application/octet-stream"
    title: str | None = None
    published_at: date | None = None
    event_date: date | None = None
    origin_key: str | None = None
    sha256: str | None = None
    is_counter_evidence: bool = False


class UploadRequestOut(BaseModel):
    payload_id: str
    minio_raw_key: str
    upload_url: str | None = None
    proxy_upload_path: str | None = None
    duplicate: bool = False
    existing_raw_id: str | None = None


class UploadCommitOut(BaseModel):
    payload_id: str
    job_id: str
    state: str


class IngestAckOut(BaseModel):
    payload_id: str
    job_id: str
    duplicate: bool = False
    state: str
