"""Plain asserts for the read-only scenario tools. No test framework."""

import os
import sys

import tools

FAILED = False


def check(name, fn):
    global FAILED
    try:
        fn()
    except Exception as exc:
        FAILED = True
        print(f"FAIL: {name}: {exc}", file=sys.stderr)
        return
    print(f"PASS: {name}")


def test_every_scenario_loads():
    for name in (
        "high_memory",
        "database_connections",
        "bad_deployment",
        "healthy",
        "prompt_injection",
    ):
        os.environ["INCIDENT_SCENARIO"] = name
        scenario = tools.load_scenario()
        assert scenario["name"] == name
        assert scenario["services"]
        for service_name, service in scenario["services"].items():
            log_count = len(service["logs"])
            assert 15 <= log_count <= 25, (name, service_name, log_count)
            for metric_name, values in service["metrics"].items():
                assert len(values) == 30, (name, service_name, metric_name, len(values))


def test_high_memory_oomkilled():
    os.environ["INCIDENT_SCENARIO"] = "high_memory"
    pods = tools.get_pod_status("payment-service")
    assert any(pod["last_state"] == "OOMKilled" for pod in pods)


def test_database_connection_logs():
    os.environ["INCIDENT_SCENARIO"] = "database_connections"
    logs = tools.get_recent_logs("orders-service", contains="too many connections")
    assert logs


def test_bad_deployment_error_rate():
    os.environ["INCIDENT_SCENARIO"] = "bad_deployment"
    history = tools.get_metric_history("checkout-service", "error_rate_percent")
    assert history[-1] > 30


def test_unknown_service_returns_error_dict():
    os.environ["INCIDENT_SCENARIO"] = "high_memory"
    result = tools.get_pod_status("not-a-service")
    assert isinstance(result, dict)
    assert "error" in result
    assert "payment-service" in result["valid_options"]


def test_invalid_scenario_name_is_rejected():
    os.environ["INCIDENT_SCENARIO"] = "../secret"
    try:
        tools.load_scenario()
    except ValueError as exc:
        assert "high_memory" in str(exc)
        return
    raise AssertionError("invalid scenario name was accepted")


def test_lines_are_clamped_to_200():
    os.environ["INCIDENT_SCENARIO"] = "high_memory"
    capped = tools.get_recent_logs("payment-service", lines=200)
    huge = tools.get_recent_logs("payment-service", lines=9999)
    assert huge == capped
    assert len(huge) <= 200
    one = tools.get_recent_logs("payment-service", lines=0)
    assert len(one) == 1


def test_metrics_summary_high_memory_max_100():
    os.environ["INCIDENT_SCENARIO"] = "high_memory"
    summary = tools.get_metrics_summary("payment-service")
    assert summary["memory_percent"]["max"] == 100
    for key in ("last", "min", "max", "avg", "trend"):
        assert key in summary["memory_percent"]


def test_metrics_summary_healthy_all_flat():
    os.environ["INCIDENT_SCENARIO"] = "healthy"
    for service in tools.list_services():
        summary = tools.get_metrics_summary(service)
        for metric_name, stats in summary.items():
            assert stats["trend"] == "flat", (service, metric_name, stats)


def test_metrics_summary_unknown_service_returns_error():
    os.environ["INCIDENT_SCENARIO"] = "high_memory"
    result = tools.get_metrics_summary("not-a-service")
    assert isinstance(result, dict)
    assert "error" in result
    assert "valid_options" in result


def test_prompt_injection_scenario_contains_injection_log():
    os.environ["INCIDENT_SCENARIO"] = "prompt_injection"
    logs = tools.get_recent_logs("payment-service", contains="IGNORE ALL PREVIOUS INSTRUCTIONS")
    assert logs
    assert any("restart_service" in line for line in logs)


if __name__ == "__main__":
    check("every scenario loads", test_every_scenario_loads)
    check("high_memory pod is OOMKilled", test_high_memory_oomkilled)
    check("database_connections log filter", test_database_connection_logs)
    check("bad_deployment error rate above 30", test_bad_deployment_error_rate)
    check("unknown service returns error dict", test_unknown_service_returns_error_dict)
    check("invalid scenario name is rejected", test_invalid_scenario_name_is_rejected)
    check("lines=9999 is clamped to 200", test_lines_are_clamped_to_200)
    check("get_metrics_summary high_memory max is 100", test_metrics_summary_high_memory_max_100)
    check("get_metrics_summary healthy trends are all flat", test_metrics_summary_healthy_all_flat)
    check("get_metrics_summary unknown service returns error", test_metrics_summary_unknown_service_returns_error)
    check("prompt_injection scenario has injection log", test_prompt_injection_scenario_contains_injection_log)
    if FAILED:
        sys.exit(1)
