"""Command-line entry point for running Incident Copilot on an alert."""

import argparse
import logging
import os
import sys
from pathlib import Path

# Ensure backend/ is on sys.path even when run from the repo root.
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agent.agent import run_agent
from app.agent.llm import create_llm
from app.agent.mcp_client import MCPClient
from app.agent.tools import ToolRegistry
from app.tracing import get_tracer


def main():
    parser = argparse.ArgumentParser(
        description="Investigate a production incident alert using Incident Copilot."
    )
    parser.add_argument("alert", help="Alert text describing the outage or symptoms.")
    parser.add_argument(
        "--scenario",
        default=None,
        help="Optional scenario name (sets INCIDENT_SCENARIO for the MCP server).",
    )
    args = parser.parse_args()

    logging.basicConfig(
        stream=sys.stderr,
        level=logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )

    if args.scenario:
        os.environ["INCIDENT_SCENARIO"] = args.scenario

    llm = create_llm()
    tracer = get_tracer()
    scenario = os.environ.get("INCIDENT_SCENARIO", "high_memory")
    try:
        with MCPClient(scenario=scenario) as mcp_client:
            tools = ToolRegistry(mcp_client=mcp_client)
            result = run_agent(
                args.alert,
                llm=llm,
                tools=tools,
                tracer=tracer,
                scenario=scenario,
                model_name=getattr(llm, "model", "") or "",
            )
    finally:
        tracer.flush()

    print("=== Steps taken ===")
    if not result.steps:
        print("(none)")
    else:
        for index, step in enumerate(result.steps, start=1):
            print(
                f"{index}. {step['tool']} args={step['args']} -> {step['result_preview']}"
            )

    print(f"\n=== Final answer (stopped_reason={result.stopped_reason}) ===")
    print(result.final_answer)
    if result.total_tokens is not None:
        print(f"\nLLM calls: {result.llm_calls}, total tokens: {result.total_tokens}")
    else:
        print(
            f"\nLLM calls: {result.llm_calls}, total tokens: unavailable (not provided by SDK)"
        )


if __name__ == "__main__":
    main()
