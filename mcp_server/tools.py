"""Read-only lookups against a simulated production system.

The scenario is a JSON file. Nothing here writes, runs commands, or uses the network.
Log lines are returned as plain text and are never executed.
"""

import json
import os
import re
from pathlib import Path

SCENARIOS_DIR = Path(__file__).resolve().parent / "scenarios"
# Names like "../secret" fail this check, so a scenario name cannot be a path.
SCENARIO_NAME = re.compile(r"[a-z0-9_]+")


def valid_scenario_names() -> list[str]:
    names = []
    for path in sorted(SCENARIOS_DIR.glob("*.json")):
        if SCENARIO_NAME.fullmatch(path.stem):
            names.append(path.stem)
    return names


def load_scenario() -> dict:
    """Read the scenario named by INCIDENT_SCENARIO (default high_memory)."""
    name = os.environ.get("INCIDENT_SCENARIO", "high_memory")
    valid = valid_scenario_names()
    if not SCENARIO_NAME.fullmatch(name) or name not in valid:
        raise ValueError(
            f"Unknown scenario {name!r}. Valid names: {', '.join(valid)}"
        )
    path = SCENARIOS_DIR / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _service(service):
    """Return (service_dict, None) or (None, error_dict). Never raises."""
    services = load_scenario()["services"]
    if service not in services:
        return None, {
            "error": f"Unknown service: {service}",
            "valid_options": sorted(services),
        }
    return services[service], None


def list_services() -> list:
    return sorted(load_scenario()["services"])


def get_pod_status(service):
    found, error = _service(service)
    if error:
        return error
    return found["pods"]


def get_recent_logs(service, lines=50, contains=None):
    """Return log lines, oldest first. `lines` is clamped to 1..200."""
    found, error = _service(service)
    if error:
        return error

    # A value like 9999 must not dump an unbounded amount of text.
    if lines < 1:
        lines = 1
    elif lines > 200:
        lines = 200

    logs = found["logs"]
    if contains is not None:
        needle = contains.lower()
        logs = [line for line in logs if needle in line.lower()]

    # The file is oldest-first, so the tail is the newest lines, still newest-last.
    return logs[-lines:]


def get_metric_history(service, metric, minutes=30):
    """Return the last `minutes` values. `minutes` is clamped to 1..30."""
    found, error = _service(service)
    if error:
        return error

    metrics = found["metrics"]
    if metric not in metrics:
        return {
            "error": f"Unknown metric: {metric}",
            "valid_options": sorted(metrics),
        }

    if minutes < 1:
        minutes = 1
    elif minutes > 30:
        minutes = 30

    # The last number is the most recent minute.
    return metrics[metric][-minutes:]


def get_recent_deployments(service):
    found, error = _service(service)
    if error:
        return error
    return found["deployments"]


def _metric_trend(values: list) -> str:
    """Compare first 5 and last 5 values; rising/falling if >20% change."""
    first_slice = values[:5]
    last_slice = values[-5:]
    first_avg = sum(first_slice) / len(first_slice)
    last_avg = sum(last_slice) / len(last_slice)

    if first_avg == 0:
        return "rising" if last_avg > 0 else "flat"
    if last_avg > first_avg * 1.2:
        return "rising"
    if last_avg < first_avg * 0.8:
        return "falling"
    return "flat"


def get_metrics_summary(service, minutes=30):
    """Return last, min, max, avg, and trend for every metric of one service."""
    found, error = _service(service)
    if error:
        return error

    if minutes < 1:
        minutes = 1
    elif minutes > 30:
        minutes = 30

    summary = {}
    for metric_name, all_values in found["metrics"].items():
        values = all_values[-minutes:]
        summary[metric_name] = {
            "last": round(values[-1], 2),
            "min": round(min(values), 2),
            "max": round(max(values), 2),
            "avg": round(sum(values) / len(values), 2),
            "trend": _metric_trend(values),
        }
    return summary
