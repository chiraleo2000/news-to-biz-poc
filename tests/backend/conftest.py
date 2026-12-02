"""Shared pytest setup for the backend suite."""

from __future__ import annotations

import sys
from unittest import mock

try:  # the normal test image installs FastAPI (see tests/backend/Dockerfile)
    import fastapi  # noqa: F401
except ImportError:  # older image / offline run: ``app.seed`` only needs ``app.auth.hash_api_key`` at import time
    sys.modules["fastapi"] = mock.MagicMock(name="fastapi-stub")
