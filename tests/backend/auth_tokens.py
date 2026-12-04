"""Signed login tokens for the live-API tests.

The API no longer trusts a role written in a request header, so tests sign in the same way the console does:
with a token signed by the API's JWT_SECRET (passed to the test container by docker-compose).
"""

from __future__ import annotations

from n2b_shared.security import create_access_token


def bearer(actor: str, role: str) -> dict[str, str]:
    # a long-lived token: the full suite with a local model can run longer than a normal sign-in lasts
    token = create_access_token({"sub": actor, "email": actor, "role": role, "display_name": actor}, ttl_minutes=24 * 60)
    return {"Authorization": f"Bearer {token}"}
