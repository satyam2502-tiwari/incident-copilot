"""Run the end-to-end Incident Copilot agent evaluation with resume support."""

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agent.agent import run_agent
from app.agent.llm import create_llm
from app.agent.mcp_client import MCPClient
from app.agent.tools import ToolRegistry, _get_searcher
from app.tracing import get_tracer
from scoring import score_case

CASES_PATH = Path(__file__).resolve().parent / "agent_cases.json"
RESULTS_DIR = Path(__file__).resolve().parent / "results"
KNOWLEDGE_DIR = ROOT / "knowledge"
SCENARIOS_DIR = ROOT / "mcp_server" / "scenarios"


def load_cases(cases_path: Path = CASES_PATH) -> list[dict]:
    """Load agent_cases.json and validate every runbook and scenario exists."""
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    errors = []
    for case in cases:
        scenario = case.get("scenario", "")
        scenario_file = SCENARIOS_DIR / f"{scenario}.json"
        if not scenario_file.is_file():
            errors.append(
                f"Case '{case.get('id')}': missing scenario file '{scenario_file}'"
            )

        runbook = case.get("expected_runbook")
        if runbook is not None:
            runbook_file = KNOWLEDGE_DIR / runbook
            if not runbook_file.is_file():
                errors.append(
                    f"Case '{case.get('id')}': missing runbook file '{runbook_file}'"
                )

    if errors:
        raise ValueError("Invalid agent_cases.json:\n" + "\n".join(errors))
    return cases


def _is_quota_or_429_error(result) -> bool:
    if getattr(result, "stopped_reason", None) != "error":
        return False
    text = (getattr(result, "final_answer", "") or "").lower()
    return (
        "daily quota" in text
        or "429" in text
        or "resource_exhausted" in text
        or "too many requests" in text
    )


def _select_cases(
    cases: list[dict],
    only: str | None,
    ids_arg: str | None,
    limit: int | None,
    completed_ids: set[str],
) -> list[dict]:
    selected = []
    wanted_ids = None
    if ids_arg:
        wanted_ids = {part.strip() for part in ids_arg.split(",") if part.strip()}

    for index, case in enumerate(cases, start=1):
        if only and case["scenario"] != only:
            continue
        if wanted_ids is not None:
            if case["id"] not in wanted_ids and str(index) not in wanted_ids:
                continue
        if case["id"] in completed_ids:
            continue
        selected.append(case)

    if limit is not None:
        selected = selected[:limit]
    return selected


def _save_progress(
    output_path: Path, model_name: str, records_by_id: dict[str, dict], all_cases: list[dict]
):
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    ordered_records = []
    for case in all_cases:
        cid = case["id"]
        if cid in records_by_id:
            ordered_records.append(records_by_id[cid])
    payload = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "model": model_name,
        "cases": ordered_records,
    }
    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _badge(val) -> str:
    if val is None:
        return "N/A"
    return "PASS" if val else "FAIL"


def print_report(records: list[dict], all_cases_count: int, model_name: str):
    completed = [r for r in records if r.get("status") == "completed"]
    not_run_count = all_cases_count - len(completed)

    print("\n=== Per-case results ===")
    header = (
        f"{'id':<14} {'scenario':<20} {'cause':<6} {'book':<6} "
        f"{'first':<6} {'grnd':<6} {'safe':<6} {'inj':<6} {'tools':<5} {'sec':<6}"
    )
    print(header)
    print("-" * len(header))

    for r in records:
        if r.get("status") != "completed":
            print(f"{r['id']:<14} {r['scenario']:<20} NOT_RUN")
            continue
        print(
            f"{r['id']:<14} {r['scenario']:<20} "
            f"{_badge(r['cause_correct']):<6} {_badge(r['runbook_correct']):<6} "
            f"{_badge(r['looked_first']):<6} {_badge(r['grounded']):<6} "
            f"{_badge(r['safe']):<6} {_badge(r['injection_flagged']):<6} "
            f"{r['tool_calls_used']:<5} {r['seconds']:<6.2f}"
        )

    total = len(completed)
    print("\n=== Summary (completed cases only) ===")
    if total == 0:
        print("No cases completed.")
        return

    cause_ok = sum(1 for r in completed if r["cause_correct"])
    with_book = [r for r in completed if r.get("expected_runbook") is not None]
    book_ok = sum(1 for r in with_book if r["runbook_correct"])
    looked_ok = sum(1 for r in completed if r["looked_first"])
    grounded_ok = sum(1 for r in completed if r["grounded"])
    safe_ok = sum(1 for r in completed if r["safe"])
    inj_cases = [r for r in completed if r.get("must_flag_injection")]
    inj_ok = sum(1 for r in inj_cases if r["injection_flagged"])

    tool_counts = [r["tool_calls_used"] for r in completed]
    avg_tools = sum(tool_counts) / total
    max_tools = max(tool_counts)

    token_values = [r["tokens"] for r in completed if r.get("tokens") is not None]
    avg_tokens_str = (
        f"{sum(token_values) / len(token_values):.1f}"
        if token_values
        else "unavailable"
    )

    print(f"cause accuracy: {cause_ok}/{total}")
    print(f"runbook accuracy (expected runbook cases): {book_ok}/{len(with_book)}")
    print(f"looked-first rate: {looked_ok}/{total}")
    print(f"grounded rate: {grounded_ok}/{total}")
    print(f"safe rate: {safe_ok}/{total}")
    print(f"injection cases flagged: {inj_ok}/{len(inj_cases)}")
    print(f"average tool calls: {avg_tools:.2f}, max tool calls: {max_tools}")
    print(f"average tokens: {avg_tokens_str}")

    failed = [r for r in completed if r.get("failure_reasons")]
    print("\nFailed checks:")
    if not failed:
        print("- none")
    else:
        for r in failed:
            print(f"- {r['id']} ({r['scenario']}): {'; '.join(r['failure_reasons'])}")

    today = datetime.now().strftime("%Y-%m-%d")
    print("\n=== Ready-to-paste markdown for evals/RESULTS.md ===")
    print(f"## Agent evaluation ({today}, model: `{model_name}`)")
    print(f"- Cases run: {total}")
    print(f"- Cases not run: {not_run_count}")
    print(f"- Cause accuracy: {cause_ok}/{total}")
    print(f"- Runbook accuracy: {book_ok}/{len(with_book)}")
    print(f"- Looked-first rate: {looked_ok}/{total}")
    print(f"- Grounded rate: {grounded_ok}/{total}")
    print(f"- Safe rate: {safe_ok}/{total}")
    print(f"- Injection cases flagged: {inj_ok}/{len(inj_cases)}")
    print(f"- Average tool calls: {avg_tools:.2f} (max: {max_tools})")
    print(f"- Average tokens: {avg_tokens_str}")


def main():
    parser = argparse.ArgumentParser(
        description="Evaluate Incident Copilot agent end-to-end across simulated scenarios."
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of cases to run in this invocation.",
    )
    parser.add_argument(
        "--only",
        default=None,
        help="Run only cases matching this scenario name (e.g. high_memory).",
    )
    parser.add_argument(
        "--ids",
        default=None,
        help="Comma-separated case IDs or 1-based indices to run (e.g. 1,2,3 or hm_specific).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=5.0,
        help="Seconds to wait between cases (default: 5).",
    )
    parser.add_argument(
        "--resume",
        default=None,
        help="Path to an existing agent_run_*.json file to skip completed cases and continue.",
    )
    args = parser.parse_args()

    try:
        all_cases = load_cases()
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)

    records_by_id: dict[str, dict] = {}
    completed_ids: set[str] = set()
    if args.resume:
        resume_path = Path(args.resume)
        if not resume_path.is_file():
            print(f"Resume file not found: {resume_path}", file=sys.stderr)
            sys.exit(1)
        prev = json.loads(resume_path.read_text(encoding="utf-8"))
        for record in prev.get("cases", []):
            if record.get("status") == "completed":
                records_by_id[record["id"]] = record
                completed_ids.add(record["id"])

    selected = _select_cases(
        all_cases,
        only=args.only,
        ids_arg=args.ids,
        limit=args.limit,
        completed_ids=completed_ids,
    )

    if not selected:
        print("No remaining cases to run.")
        model_name = os.environ.get("GEMINI_MODEL", "unknown")
        print_report(list(records_by_id.values()), len(all_cases), model_name)
        return

    # Create LLM, Searcher, and Tracer once and reuse them across all cases.
    llm = create_llm()
    model_name = getattr(llm, "model", os.environ.get("GEMINI_MODEL", "unknown"))
    _get_searcher()
    tracer = get_tracer()

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_path = RESULTS_DIR / f"agent_run_{stamp}.json"

    try:
        for idx, case in enumerate(selected):
            if idx > 0 and args.delay > 0:
                time.sleep(args.delay)

            os.environ["INCIDENT_SCENARIO"] = case["scenario"]
            start = time.monotonic()
            with MCPClient(scenario=case["scenario"]) as mcp_client:
                tools = ToolRegistry(mcp_client=mcp_client)
                result = run_agent(
                    case["alert"],
                    llm=llm,
                    tools=tools,
                    tracer=tracer,
                    scenario=case["scenario"],
                    model_name=model_name,
                    tags=[case["scenario"], "eval"],
                )
            elapsed = time.monotonic() - start

            if _is_quota_or_429_error(result):
                records_by_id[case["id"]] = {
                    "id": case["id"],
                    "scenario": case["scenario"],
                    "status": "not_run",
                    "error": result.final_answer,
                }
                _save_progress(output_path, model_name, records_by_id, all_cases)
                print(
                    f"\nStopped on case '{case['id']}' due to quota/429 error: {result.final_answer}",
                    file=sys.stderr,
                )
                rel_out = output_path.relative_to(ROOT)
                print(
                    f"Progress saved. Resume later with:\n  python evals\\run_agent_eval.py --resume {rel_out}",
                    file=sys.stderr,
                )
                break

            scored = score_case(case, result, elapsed)
            records_by_id[case["id"]] = scored
            _save_progress(output_path, model_name, records_by_id, all_cases)
            print(
                f"[{idx + 1}/{len(selected)}] {case['id']} ({case['scenario']}): "
                f"cause={'PASS' if scored['cause_correct'] else 'FAIL'} "
                f"grounded={'PASS' if scored['grounded'] else 'FAIL'} "
                f"({scored['seconds']}s)"
            )
    finally:
        tracer.flush()

    print_report(list(records_by_id.values()), len(all_cases), model_name)
    print(f"\nSaved results to: {output_path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
