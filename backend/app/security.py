"""API key authentication dependency using constant-time comparison."""

import secrets

from fastapi import Header, HTTPException, Request


def require_api_key(
    request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> None:
    """Validate X-API-Key against APP_API_KEY when auth is enabled."""
    settings = request.app.state.settings
    expected = settings.app_api_key
    if not expected:
        return

    if not x_api_key or not secrets.compare_digest(x_api_key, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing API key")
