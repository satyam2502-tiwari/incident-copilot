"""Stdio MCP client that connects the agent to mcp_server/server.py."""

import asyncio
import json
import os
import sys
import threading
from contextlib import AsyncExitStack
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER_SCRIPT = Path(__file__).resolve().parents[3] / "mcp_server" / "server.py"
TOOL_TIMEOUT_SECONDS = 15.0


class MCPClient:
    """Synchronous wrapper around the async MCP stdio client.

    Running the async MCP session on one background event-loop thread keeps a
    single mcp_server/server.py subprocess open across tool calls and ensures
    the stdio_client context manager opens and closes in the same asyncio task.
    """

    def __init__(
        self,
        server_script: Path = SERVER_SCRIPT,
        timeout: float = TOOL_TIMEOUT_SECONDS,
        scenario: str | None = None,
    ):
        self.server_script = Path(server_script)
        self.timeout = timeout
        self.scenario = scenario
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._exit_stack: AsyncExitStack | None = None
        self._session: ClientSession | None = None

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    def connect(self):
        """Start the MCP server subprocess and initialize the ClientSession."""
        if self._session is not None:
            return

        loop = asyncio.new_event_loop()
        ready = threading.Event()
        startup_error: list[BaseException] = []

        def _run_loop():
            asyncio.set_event_loop(loop)
            ready.set()
            try:
                loop.run_forever()
            finally:
                loop.close()

        thread = threading.Thread(target=_run_loop, daemon=True)
        thread.start()
        ready.wait()

        self._loop = loop
        self._thread = thread

        try:
            future = asyncio.run_coroutine_threadsafe(self._async_connect(), loop)
            future.result(timeout=self.timeout)
        except Exception as exc:
            startup_error.append(exc)
            self.close()
            raise startup_error[0]

    async def _async_connect(self):
        env = os.environ.copy()
        # Pass the per-request scenario to the child process without modifying os.environ.
        if self.scenario is not None:
            env["INCIDENT_SCENARIO"] = self.scenario
        elif "INCIDENT_SCENARIO" in os.environ:
            env["INCIDENT_SCENARIO"] = os.environ["INCIDENT_SCENARIO"]

        server_params = StdioServerParameters(
            command=sys.executable,
            args=[str(self.server_script)],
            env=env,
        )

        stack = AsyncExitStack()
        read_stream, write_stream = await stack.enter_async_context(
            stdio_client(server_params)
        )
        session = await stack.enter_async_context(
            ClientSession(read_stream, write_stream)
        )
        await session.initialize()
        self._exit_stack = stack
        self._session = session

    def close(self):
        """Close the MCP session and stop the background event loop."""
        if self._loop is not None and self._exit_stack is not None:
            try:
                future = asyncio.run_coroutine_threadsafe(
                    self._exit_stack.aclose(), self._loop
                )
                future.result(timeout=5.0)
            except Exception:
                pass
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        self._exit_stack = None
        self._session = None
        self._loop = None
        self._thread = None

    def _run(self, coro):
        if self._session is None or self._loop is None:
            self.connect()
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout=self.timeout)

    def list_tools(self) -> list[dict]:
        """Fetch tools from the MCP server and convert to neutral dict format."""
        try:
            response = self._run(self._async_list_tools())
        except Exception:
            return []

        tools = []
        for tool in response.tools:
            schema = tool.inputSchema or {"type": "object", "properties": {}}
            tools.append(
                {
                    "name": tool.name,
                    "description": tool.description or "",
                    "parameters": schema,
                }
            )
        return tools

    async def _async_list_tools(self):
        return await asyncio.wait_for(
            self._session.list_tools(), timeout=self.timeout
        )

    def call_tool(self, name: str, args: dict | None = None) -> str:
        """Call one MCP tool with a 15s timeout. Returns an error string on failure."""
        try:
            result = self._run(self._async_call_tool(name, args or {}))
        except (TimeoutError, asyncio.TimeoutError):
            return f"Error calling tool '{name}': timed out after {int(self.timeout)}s."
        except Exception as exc:
            return f"Error calling tool '{name}': {exc}"

        parts = []
        for item in getattr(result, "content", []) or []:
            text = getattr(item, "text", None)
            parts.append(text if text is not None else str(item))

        output = "\n".join(parts).strip()
        if not output:
            output = json.dumps({"isError": getattr(result, "isError", False)})

        if getattr(result, "isError", False) and not output.lower().startswith("error"):
            return f"Error from tool '{name}': {output}"
        return output

    async def _async_call_tool(self, name: str, args: dict):
        return await asyncio.wait_for(
            self._session.call_tool(name, arguments=args),
            timeout=self.timeout,
        )
