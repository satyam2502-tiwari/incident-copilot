"""Agent tool registry: local runbook search plus allowlisted MCP tools."""

import json
from pathlib import Path

# Explicit allowlist: only these tools can ever be executed by the agent.
ALLOWED_TOOLS = frozenset(
    {
        "search_runbooks",
        "list_services",
        "get_pod_status",
        "get_recent_logs",
        "get_metrics_summary",
        "get_metric_history",
        "get_recent_deployments",
    }
)

MAX_RESULT_CHARS = 2000
KNOWLEDGE_DIR = Path(__file__).resolve().parents[3] / "knowledge"

# Keep one Searcher instance so we do not reload embedding/reranker models on every call.
_SEARCHER = None


def _get_searcher():
    global _SEARCHER
    if _SEARCHER is None:
        from app.retrieval.search import Searcher

        _SEARCHER = Searcher(KNOWLEDGE_DIR)
    return _SEARCHER


def search_runbooks(query: str, searcher=None) -> list[dict]:
    """Search past incident runbooks using hybrid + rerank mode (top 3)."""
    active_searcher = searcher if searcher is not None else _get_searcher()
    results = active_searcher.search(query, mode="rerank", top_k=3)
    return [{"source": item["source"], "text": item["text"]} for item in results]


SEARCH_RUNBOOKS_TOOL = {
    "name": "search_runbooks",
    "description": (
        "Search past incident runbooks for symptoms, causes, checks, and fixes. "
        "Returns up to 3 matching runbook sections with their source file name."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Search query describing the alert, error, or symptom.",
            }
        },
        "required": ["query"],
    },
}


def truncate_result(text: str, max_chars: int = MAX_RESULT_CHARS) -> str:
    """Keep tool output within max_chars so long logs do not overflow context."""
    if len(text) <= max_chars:
        return text
    suffix = "\n... [truncated]"
    return text[: max_chars - len(suffix)] + suffix


class ToolRegistry:
    """Combines local search_runbooks with allowlisted live MCP tools."""

    def __init__(self, mcp_client=None, searcher=None):
        self.mcp_client = mcp_client
        self.searcher = searcher
        self._mcp_tools = []
        if self.mcp_client is not None:
            # Keep only MCP tools that are also in our explicit allowlist.
            for tool in self.mcp_client.list_tools():
                if tool["name"] in ALLOWED_TOOLS:
                    self._mcp_tools.append(tool)

    def tool_definitions(self) -> list[dict]:
        """Return neutral tool definitions to pass to the LLM."""
        return [SEARCH_RUNBOOKS_TOOL] + list(self._mcp_tools)

    def call(self, name: str, args: dict | None = None) -> str:
        """Validate tool name against ALLOWED_TOOLS, run it, and truncate output."""
        if name not in ALLOWED_TOOLS:
            return (
                f"Error: tool '{name}' is not allowed. "
                f"Allowed tools: {', '.join(sorted(ALLOWED_TOOLS))}"
            )

        args = args or {}

        try:
            if name == "search_runbooks":
                query = str(args.get("query", "")).strip()
                if not query:
                    return "Error: 'query' is required for search_runbooks."
                output = json.dumps(
                    search_runbooks(query, searcher=self.searcher), indent=2
                )
            else:
                if self.mcp_client is None:
                    return f"Error: MCP client is not configured for tool '{name}'."
                output = self.mcp_client.call_tool(name, args)
        except Exception as exc:
            output = f"Error running tool '{name}': {exc}"

        return truncate_result(str(output))
