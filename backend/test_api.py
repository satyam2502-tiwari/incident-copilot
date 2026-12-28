"""Offline API tests using FastAPI TestClient and FakeLLM (no real API calls)."""

import sys
import tempfile
import threading
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agent.llm import DailyQuotaError, FakeLLM, LLMReply, LLMRetryError
from app.config import Settings
from app.main import create_app
from app.tracing import NoOpTracer

FAILED = False


class FakeSearcher:
    def search(self, query, mode="rerank", top_k=3):
        return [{"source": "high-memory.md", "text": "Pod status shows OOMKilled"}]


class FakeMCPClient:
    def __init__(self, scenario=None):
        self.scenario = scenario

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        pass

    def list_tools(self):
        return [
            {
                "name": "get_pod_status",
                "description": "Get pods for one service.",
                "parameters": {
                    "type": "object",
                    "properties": {"service": {"type": "string"}},
                    "required": ["service"],
                },
            }
        ]

    def call_tool(self, name, args):
        return '[{"name": "payment-service", "last_state": "OOMKilled"}]'


def _make_settings(
    db_path: Path,
    api_key: str = "test-secret-key",
    rate_limit: int = 5,
    daily_limit: int = 30,
) -> Settings:
    return Settings(
        app_api_key=api_key,
        allowed_origins=["http://localhost:3000"],
        rate_limit_per_minute=rate_limit,
        investigation_daily_limit=daily_limit,
        db_path=db_path,
    )


def _good_llm():
    return FakeLLM(
        [
            LLMReply(
                text=None,
                tool_calls=[
                    {
                        "id": "c1",
                        "name": "get_pod_status",
                        "args": {"service": "payment-service"},
                    }
                ],
                total_tokens=100,
            ),
            LLMReply(
                text=(
                    "## Likely cause\nOOMKilled per high-memory.md\n"
                    "CAUSE_CATEGORY: high_memory"
                ),
                tool_calls=[],
                total_tokens=150,
            ),
        ]
    )


def check(name, fn):
    global FAILED
    try:
        fn()
    except Exception as exc:
        FAILED = True
        print(f"FAIL: {name}: {exc}", file=sys.stderr)
        return
    print(f"PASS: {name}")


def test_health_returns_200_without_key():
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(
            settings=_make_settings(Path(tmp) / "test.db", api_key="secret"),
            llm=_good_llm(),
            searcher=FakeSearcher(),
            mcp_client_factory=FakeMCPClient,
            tracer=NoOpTracer(),
        )
        with TestClient(app) as client:
            res = client.get("/health")
            assert res.status_code == 200
            assert res.json() == {"status": "ok"}


def test_investigate_without_key_returns_401():
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(
            settings=_make_settings(Path(tmp) / "test.db", api_key="secret"),
            llm=_good_llm(),
            searcher=FakeSearcher(),
            mcp_client_factory=FakeMCPClient,
            tracer=NoOpTracer(),
        )
        with TestClient(app) as client:
            res = client.post(
                "/investigate",
                json={"alert": "payment service restarted", "scenario": "high_memory"},
            )
            assert res.status_code == 401


def test_unknown_scenario_returns_422_with_valid_list():
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(
            settings=_make_settings(Path(tmp) / "test.db"),
            llm=_good_llm(),
            searcher=FakeSearcher(),
            mcp_client_factory=FakeMCPClient,
            tracer=NoOpTracer(),
        )
        with TestClient(app) as client:
            res = client.post(
                "/investigate",
                headers={"X-API-Key": "test-secret-key"},
                json={"alert": "payment service restarted", "scenario": "not_real"},
            )
            assert res.status_code == 422
            body_text = res.text
            assert "high_memory" in body_text


def test_alert_length_bounds_return_422():
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(
            settings=_make_settings(Path(tmp) / "test.db"),
            llm=_good_llm(),
            searcher=FakeSearcher(),
            mcp_client_factory=FakeMCPClient,
            tracer=NoOpTracer(),
        )
        with TestClient(app) as client:
            short_res = client.post(
                "/investigate",
                headers={"X-API-Key": "test-secret-key"},
                json={"alert": "hi", "scenario": "high_memory"},
            )
            assert short_res.status_code == 422

            long_res = client.post(
                "/investigate",
                headers={"X-API-Key": "test-secret-key"},
                json={"alert": "x" * 1001, "scenario": "high_memory"},
            )
            assert long_res.status_code == 422


def test_valid_investigate_returns_200_and_steps():
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(
            settings=_make_settings(Path(tmp) / "test.db"),
            llm=_good_llm(),
            searcher=FakeSearcher(),
            mcp_client_factory=FakeMCPClient,
            tracer=NoOpTracer(),
        )
        with TestClient(app) as client:
            res = client.post(
                "/investigate",
                headers={"X-API-Key": "test-secret-key"},
                json={
                    "alert": "payment-service restarted 6 times",
                    "scenario": "high_memory",
                },
            )
            assert res.status_code == 200
            data = res.json()
            assert data["cause_category"] == "high_memory"
            assert len(data["steps"]) >= 1
            assert data["total_tokens"] == 250


def test_investigation_saved_and_fetched_by_id():
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(
            settings=_make_settings(Path(tmp) / "test.db"),
            llm=_good_llm(),
            searcher=FakeSearcher(),
            mcp_client_factory=FakeMCPClient,
            tracer=NoOpTracer(),
        )
        with TestClient(app) as client:
            post_res = client.post(
                "/investigate",
                headers={"X-API-Key": "test-secret-key"},
                json={
                    "alert": "payment-service restarted 6 times",
                    "scenario": "high_memory",
                },
            )
            assert post_res.status_code == 200
            inv_id = post_res.json()["id"]

            get_res = client.get(
                f"/investigations/{inv_id}",
                headers={"X-API-Key": "test-secret-key"},
            )
            assert get_res.status_code == 200
            assert get_res.json()["id"] == inv_id
            assert get_res.json()["cause_category"] == "high_memory"


def test_rate_limit_returns_429_after_allowed_requests():
    with tempfile.TemporaryDirectory() as tmp:
        replies = [
            LLMReply(text="Done.\nCAUSE_CATEGORY: high_memory", tool_calls=[])
            for _ in range(3)
        ]
        app = create_app(
            settings=_make_settings(Path(tmp) / "test.db", rate_limit=2),
            llm=FakeLLM(replies),
            searcher=FakeSearcher(),
            mcp_client_factory=FakeMCPClient,
            tracer=NoOpTracer(),
        )
        with TestClient(app) as client:
            for _ in range(2):
                ok = client.post(
                    "/investigate",
                    headers={"X-API-Key": "test-secret-key"},
                    json={"alert": "check payment service", "scenario": "high_memory"},
                )
                assert ok.status_code == 200

            limited = client.post(
                "/investigate",
                headers={"X-API-Key": "test-secret-key"},
                json={"alert": "check payment service", "scenario": "high_memory"},
            )
            assert limited.status_code == 429
            assert "Retry-After" in limited.headers


def test_daily_cap_returns_429():
    with tempfile.TemporaryDirectory() as tmp:
        replies = [
            LLMReply(text="Done.\nCAUSE_CATEGORY: high_memory", tool_calls=[])
            for _ in range(2)
        ]
        app = create_app(
            settings=_make_settings(Path(tmp) / "test.db", rate_limit=10, daily_limit=1),
            llm=FakeLLM(replies),
            searcher=FakeSearcher(),
            mcp_client_factory=FakeMCPClient,
            tracer=NoOpTracer(),
        )
        with TestClient(app) as client:
            first = client.post(
                "/investigate",
                headers={"X-API-Key": "test-secret-key"},
                json={"alert": "check payment service", "scenario": "high_memory"},
            )
            assert first.status_code == 200

            second = client.post(
                "/investigate",
                headers={"X-API-Key": "test-secret-key"},
                json={"alert": "check payment service", "scenario": "high_memory"},
            )
            assert second.status_code == 429
            assert "daily" in second.json()["detail"].lower()


def test_concurrent_second_request_returns_503():
    started = threading.Event()
    allow_finish = threading.Event()

    class BlockingLLM:
        def generate(self, system_prompt, messages, tools):
            started.set()
            allow_finish.wait(timeout=5.0)
            return LLMReply(text="Done.\nCAUSE_CATEGORY: high_memory", tool_calls=[])

    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(
            settings=_make_settings(Path(tmp) / "test.db", rate_limit=10),
            llm=BlockingLLM(),
            searcher=FakeSearcher(),
            mcp_client_factory=FakeMCPClient,
            tracer=NoOpTracer(),
        )
        with TestClient(app) as client:
            results = {}

            def run_first():
                results["first"] = client.post(
                    "/investigate",
                    headers={"X-API-Key": "test-secret-key"},
                    json={"alert": "check payment service", "scenario": "high_memory"},
                )

            t1 = threading.Thread(target=run_first)
            t1.start()
            assert started.wait(timeout=3.0)

            second = client.post(
                "/investigate",
                headers={"X-API-Key": "test-secret-key"},
                json={"alert": "check payment service", "scenario": "high_memory"},
            )
            assert second.status_code == 503
            assert (
                second.json()["detail"]
                == "Another investigation is running, try again shortly"
            )

            allow_finish.set()
            t1.join(timeout=3.0)
            assert results["first"].status_code == 200


def test_quota_error_returns_503_with_safe_message():
    class QuotaErrorLLM:
        def generate(self, system_prompt, messages, tools):
            raise DailyQuotaError(
                "Daily quota reached for gemini-model. key=SUPER_SECRET_KEY"
            )

    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(
            settings=_make_settings(Path(tmp) / "test.db"),
            llm=QuotaErrorLLM(),
            searcher=FakeSearcher(),
            mcp_client_factory=FakeMCPClient,
            tracer=NoOpTracer(),
        )
        with TestClient(app) as client:
            res = client.post(
                "/investigate",
                headers={"X-API-Key": "test-secret-key"},
                json={"alert": "check payment service", "scenario": "high_memory"},
            )
            assert res.status_code == 503
            assert (
                res.json()["detail"]
                == "The AI model is temporarily unavailable (quota or overload). Try again later."
            )
            assert "SUPER_SECRET_KEY" not in res.text
            assert "Traceback" not in res.text


def test_sql_injection_alert_stored_and_returned_unchanged():
    tricky_alert = "'; DROP TABLE investigations; -- payment-service issue"
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(
            settings=_make_settings(Path(tmp) / "test.db"),
            llm=_good_llm(),
            searcher=FakeSearcher(),
            mcp_client_factory=FakeMCPClient,
            tracer=NoOpTracer(),
        )
        with TestClient(app) as client:
            res = client.post(
                "/investigate",
                headers={"X-API-Key": "test-secret-key"},
                json={"alert": tricky_alert, "scenario": "high_memory"},
            )
            assert res.status_code == 200
            inv_id = res.json()["id"]
            assert res.json()["alert"] == tricky_alert

            fetched = client.get(
                f"/investigations/{inv_id}",
                headers={"X-API-Key": "test-secret-key"},
            )
            assert fetched.status_code == 200
            assert fetched.json()["alert"] == tricky_alert

            recent = client.get(
                "/investigations",
                headers={"X-API-Key": "test-secret-key"},
            )
            assert recent.status_code == 200
            assert len(recent.json()) == 1


def test_partial_result_returns_200_and_saves_to_history():
    class PartialFailureLLM:
        def __init__(self):
            self.calls = 0

        def generate(self, system_prompt, messages, tools):
            self.calls += 1
            if self.calls == 1:
                return LLMReply(
                    text=None,
                    tool_calls=[
                        {
                            "id": "c1",
                            "name": "get_pod_status",
                            "args": {"service": "payment-service"},
                        }
                    ],
                    total_tokens=90,
                )
            raise LLMRetryError("503 UNAVAILABLE", code=503)

    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(
            settings=_make_settings(Path(tmp) / "test.db"),
            llm=PartialFailureLLM(),
            searcher=FakeSearcher(),
            mcp_client_factory=FakeMCPClient,
            tracer=NoOpTracer(),
        )
        with TestClient(app) as client:
            res = client.post(
                "/investigate",
                headers={"X-API-Key": "test-secret-key"},
                json={
                    "alert": "payment-service restarted 6 times",
                    "scenario": "high_memory",
                },
            )
            assert res.status_code == 200
            data = res.json()
            assert data["stopped_reason"] == "llm_unavailable"
            assert data["cause_category"] == "unknown"
            assert len(data["steps"]) == 1
            assert "get_pod_status" in data["final_answer"]

            fetched = client.get(
                f"/investigations/{data['id']}",
                headers={"X-API-Key": "test-secret-key"},
            )
            assert fetched.status_code == 200
            assert fetched.json()["stopped_reason"] == "llm_unavailable"
            assert fetched.json()["cause_category"] == "unknown"


if __name__ == "__main__":
    check("GET /health returns 200 without key", test_health_returns_200_without_key)
    check("POST /investigate without key returns 401", test_investigate_without_key_returns_401)
    check("unknown scenario returns 422 with valid list", test_unknown_scenario_returns_422_with_valid_list)
    check("alert shorter than 5 or longer than 1000 returns 422", test_alert_length_bounds_return_422)
    check("valid request returns 200, cause_category, and steps", test_valid_investigate_returns_200_and_steps)
    check("investigation is saved and fetched by id", test_investigation_saved_and_fetched_by_id)
    check("rate limit returns 429 after allowed requests", test_rate_limit_returns_429_after_allowed_requests)
    check("daily cap returns 429", test_daily_cap_returns_429)
    check("concurrent second request returns 503", test_concurrent_second_request_returns_503)
    check("quota error returns 503 with safe message", test_quota_error_returns_503_with_safe_message)
    check("SQL-like alert is stored and returned unchanged", test_sql_injection_alert_stored_and_returned_unchanged)
    check("partial result returns 200 and is saved to history", test_partial_result_returns_200_and_saves_to_history)
    if FAILED:
        sys.exit(1)
