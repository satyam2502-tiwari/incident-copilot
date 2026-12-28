"""Application settings loaded from .env and environment variables."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
ENV_PATH = REPO_ROOT / ".env"


@dataclass
class Settings:
    app_api_key: str
    allowed_origins: list[str]
    rate_limit_per_minute: int
    investigation_daily_limit: int
    db_path: Path


def load_settings() -> Settings:
    """Load API settings from .env and environment variables with safe defaults."""
    if ENV_PATH.is_file():
        load_dotenv(ENV_PATH)
    else:
        load_dotenv()

    app_api_key = os.environ.get("APP_API_KEY", "").strip()

    raw_origins = os.environ.get("ALLOWED_ORIGINS", "http://localhost:3000")
    allowed_origins = [
        origin.strip()
        for origin in raw_origins.split(",")
        if origin.strip() and origin.strip() != "*"
    ]
    if not allowed_origins:
        allowed_origins = ["http://localhost:3000"]

    rate_limit = int(os.environ.get("RATE_LIMIT_PER_MINUTE", "5"))
    daily_limit = int(os.environ.get("INVESTIGATION_DAILY_LIMIT", "30"))

    raw_db = os.environ.get("DB_PATH", "").strip()
    db_path = Path(raw_db) if raw_db else (BACKEND_DIR / "data" / "incident_copilot.db")

    return Settings(
        app_api_key=app_api_key,
        allowed_origins=allowed_origins,
        rate_limit_per_minute=rate_limit,
        investigation_daily_limit=daily_limit,
        db_path=db_path,
    )
