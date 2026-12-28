"""Pydantic schemas and scenario validation for the Incident Copilot API."""

import re
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

SCENARIOS_DIR = Path(__file__).resolve().parents[2] / "mcp_server" / "scenarios"
SCENARIO_NAME_RE = re.compile(r"[a-z0-9_]+")
VALID_CATEGORIES = frozenset(
    {"high_memory", "database_connections", "bad_deployment", "healthy", "unknown"}
)


def valid_scenario_names() -> list[str]:
    """Discover available scenario names from mcp_server/scenarios/*.json."""
    if not SCENARIOS_DIR.is_dir():
        return []
    names = []
    for path in sorted(SCENARIOS_DIR.glob("*.json")):
        if SCENARIO_NAME_RE.fullmatch(path.stem):
            names.append(path.stem)
    return names


def parse_cause_category(answer: str) -> str:
    """Extract CAUSE_CATEGORY from the agent's final answer, or 'unknown'."""
    if not answer:
        return "unknown"
    matches = re.findall(
        r"^\s*CAUSE_CATEGORY\s*:\s*(.+?)\s*$",
        answer,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    if not matches:
        return "unknown"
    raw = matches[-1].strip().strip("`*\"'.,")
    token = raw.split()[0].lower() if raw else ""
    if token in VALID_CATEGORIES:
        return token
    return "unknown"


class InvestigateRequest(BaseModel):
    alert: str = Field(..., description="Incident alert text (5 to 1000 characters).")
    scenario: str = Field(..., description="Simulated scenario name.")

    @field_validator("alert")
    @classmethod
    def validate_alert(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 5 or len(cleaned) > 1000:
            raise ValueError("alert must be between 5 and 1000 characters.")
        return cleaned

    @field_validator("scenario")
    @classmethod
    def validate_scenario(cls, value: str) -> str:
        cleaned = value.strip()
        valid = valid_scenario_names()
        if cleaned not in valid:
            raise ValueError(
                f"Unknown scenario '{cleaned}'. Valid scenarios: {', '.join(valid)}"
            )
        return cleaned


class StepOut(BaseModel):
    tool: str
    args: dict
    result_preview: str


class InvestigationOut(BaseModel):
    id: int
    created_at: str
    scenario: str
    alert: str
    final_answer: str
    cause_category: str
    steps: list[StepOut]
    stopped_reason: str
    llm_calls: int | None = None
    total_tokens: int | None = None
    seconds: float
