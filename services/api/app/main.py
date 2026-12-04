from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from n2b_shared import news_desk as nd
from n2b_shared.config import get_settings
from n2b_shared.db import get_conn, run_migrations
from n2b_shared.neo4j_init import init_neo4j
from n2b_shared.queue import (
    GROUP_ANALYZE,
    GROUP_INGEST,
    GROUP_TAG,
    STREAM_INGEST,
    STREAM_STEP4,
    STREAM_STEP5,
    STREAM_STEP6,
    STREAM_STEP7,
    STREAM_TAG,
    ensure_group,
    get_redis,
)
from n2b_shared.retrieval import backfill_internal_index
from n2b_shared.storage import ensure_buckets

from .routers import (
    admin,
    auth_router,
    data_management,
    desk,
    health,
    ingest,
    intelligence,
    internal_db,
    jobs,
    mcp_keys,
    pipeline,
    sibling,
    tools,
)
from .seed import seed_defaults

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    for attempt in range(10):
        try:
            applied = run_migrations()
            logger.info("Migrations applied: %s", applied)
            break
        except Exception as exc:
            logger.warning("Waiting for Postgres (%s): %s", attempt + 1, exc)
            await asyncio.sleep(2)

    for attempt in range(10):
        try:
            created = ensure_buckets()
            logger.info("MinIO buckets ensured (created=%s)", created)
            break
        except Exception as exc:
            logger.warning("Waiting for MinIO (%s): %s", attempt + 1, exc)
            await asyncio.sleep(2)

    try:
        r = get_redis()
        ensure_group(r, STREAM_INGEST, GROUP_INGEST)
        ensure_group(r, STREAM_TAG, GROUP_TAG)
        for st in (STREAM_STEP4, STREAM_STEP5, STREAM_STEP6, STREAM_STEP7):
            ensure_group(r, st, GROUP_ANALYZE)
    except Exception as exc:
        logger.warning("Redis group init warning: %s", exc)

    init_neo4j()
    seed_defaults()
    try:
        with get_conn() as conn, conn.cursor() as cur:
            indexed = backfill_internal_index(cur)
            conn.commit()
        logger.info("Internal DB records indexed for hybrid search: %s", indexed)
    except Exception as exc:
        logger.warning("Internal index backfill skipped: %s", exc)
    desk_task = asyncio.create_task(_desk_auto_import())
    try:
        yield
    finally:
        desk_task.cancel()


async def _desk_auto_import() -> None:
    """Bring the four news archives into the news desk at start-up, then again every DESK_AUTO_IMPORT_HOURS."""
    hours = float(get_settings().DESK_AUTO_IMPORT_HOURS)
    desk.set_auto_import_schedule(hours, None, datetime.now(UTC) + timedelta(seconds=5))
    await asyncio.sleep(5)
    while True:
        try:
            results = await asyncio.to_thread(desk.import_enabled_sources)
            logger.info("News desk auto import: %s", [(r["source_key"], r["status"], r["new"]) for r in results])
            with get_conn() as conn:
                indexed = await asyncio.to_thread(nd.backfill_desk_tokens, conn, 500)
            if indexed:
                logger.info("News desk FTS tokens backfilled: %s items", indexed)
        except Exception as exc:
            logger.warning("News desk auto import failed: %s", exc)
        now = datetime.now(UTC)
        if hours <= 0:
            desk.set_auto_import_schedule(hours, now, None)
            return
        next_at = now + timedelta(hours=hours)
        desk.set_auto_import_schedule(hours, now, next_at)
        await asyncio.sleep(hours * 3600)


settings = get_settings()
allowed_origins = [o.strip() for o in settings.ALLOWED_ORIGINS.split(",") if o.strip()]

app = FastAPI(
    title="News-to-Biz Ingestion Gateway & Console API",
    version="0.2.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(auth_router.router)
app.include_router(health.router)
app.include_router(admin.router)
app.include_router(ingest.router)
app.include_router(sibling.router)
app.include_router(internal_db.router)
app.include_router(pipeline.router)
app.include_router(jobs.router)
app.include_router(tools.router)
app.include_router(data_management.router)
app.include_router(intelligence.router)
app.include_router(desk.router)
app.include_router(mcp_keys.router)
