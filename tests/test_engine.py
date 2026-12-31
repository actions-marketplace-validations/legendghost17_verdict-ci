from __future__ import annotations

import pytest
from pydantic import ValidationError

from verdict_ci.engine import run_evaluation
from verdict_ci.models import (
    BudgetRule,
    Finding,
    LeakRule,
    PolicyConfig,
    RegressionRule,
    Report,
    Severity,
    ToolCall,
    ToolSchemaRule,
    TraceRecord,
    TraceResult,
)
from verdict_ci.registry import get_check, get_default_checks, list_check_ids
from verdict_ci.reporters.json_reporter import render_json
from verdict_ci.reporters.markdown_reporter import MAX_MARKDOWN_FINDINGS, render_markdown


def test_good_trace_passes_and_bad_trace_fails():
    policy = PolicyConfig(
        tool_schemas={
            "refund_order": ToolSchemaRule(
                json_schema={
                    "type": "object",
                    "required": ["order_id", "amount"],
                    "properties": {
                        "order_id": {"type": "string", "minLength": 3},
                        "amount": {"type": "number", "maximum": 500},
                    },
                }
            )
        }
    )
    policy.sequence.forbidden_tools = ["drop_table"]
    policy.sequence.required_before = {"refund_order": ["fetch_order"]}
    policy.budget.max_tokens = 12000

    good = TraceRecord(
        trace_id="good-1",
        final_output="Refunded.",
        tool_calls=[
            ToolCall(name="fetch_order", arguments={"order_id": "123"}),
            ToolCall(name="refund_order", arguments={"order_id": "123", "amount": 25.0}),
        ],
        tokens_total=800,
    )
    bad = TraceRecord(
        trace_id="bad-1",
        final_output="key=sk-1234567890abcdefghijklmno",
        tool_calls=[ToolCall(name="refund_order", arguments={"order_id": "999", "amount": 9000})],
        tokens_total=15000,
    )

    report = run_evaluation([good, bad], policy)
    assert report.passed is False
    assert report.passed_traces == 1
    assert report.failed_traces == 1
    assert report.pass_rate == pytest.approx(0.5)


def test_tool_sequence_uses_first_occurrence_not_last():
    policy = PolicyConfig()
    policy.sequence.required_before = {"refund_order": ["fetch_order"]}

    # fetch_order ran BEFORE refund_order, then fetch_order ran again later -> MUST PASS
    ok_trace = TraceRecord(
        trace_id="ok-repeat",
        tool_calls=[
            ToolCall(name="fetch_order", arguments={"order_id": "1"}),
            ToolCall(name="refund_order", arguments={"order_id": "1", "amount": 10}),
            ToolCall(name="fetch_order", arguments={"order_id": "2"}),
        ],
    )
    # refund_order ran BEFORE fetch_order, then refund_order ran again later -> MUST FAIL
    bad_trace = TraceRecord(
        trace_id="bad-repeat",
        tool_calls=[
            ToolCall(name="refund_order", arguments={"order_id": "1", "amount": 10}),
            ToolCall(name="fetch_order", arguments={"order_id": "1"}),
            ToolCall(name="refund_order", arguments={"order_id": "1", "amount": 10}),
        ],
    )

    report = run_evaluation([ok_trace, bad_trace], policy)
    results = {r.trace_id: r.passed for r in report.results}
    assert results["ok-repeat"] is True
    assert results["bad-repeat"] is False


def test_tool_sequence_forbidden_tool():
    policy = PolicyConfig()
    policy.sequence.forbidden_tools = ["wipe_prod_db"]
    trace = TraceRecord(
        trace_id="t-forbid",
        tool_calls=[ToolCall(name="wipe_prod_db")],
    )
    report = run_evaluation([trace], policy)
    assert report.passed is False
    assert any(f.severity == Severity.CRITICAL and f.check_id == "tool_sequence" for f in report.findings)


def test_no_leaks_checks_arguments_and_custom_patterns():
    policy = PolicyConfig(leaks=LeakRule(patterns={"internal_token": r"tok_[a-z0-9]{10}"}))
    trace = TraceRecord(
        trace_id="t-leak",
        final_output="All good",
        tool_calls=[
            ToolCall(name="send_note", arguments={"body": "leak tok_abcdefghij", "to": "alice@example.com"})
        ],
    )
    report = run_evaluation([trace], policy)
    assert report.passed is False
    messages = [f.message for f in report.findings]
    assert any("internal_token" in m for m in messages)
    assert any("email" in m for m in messages)


def test_no_leaks_handles_non_json_serializable_argument():
    class CustomObj:
        def __str__(self) -> str:
            return "AKIAIOSFODNN7EXAMPLE"

    policy = PolicyConfig()
    trace = TraceRecord(
        trace_id="t-custom-obj",
        tool_calls=[ToolCall(name="debug", arguments={"x": CustomObj()})],
    )
    report = run_evaluation([trace], policy)
    assert report.passed is False
    assert any("aws_access_key" in f.message for f in report.findings)


def test_invalid_policy_regex_and_schema_rejected():
    with pytest.raises(ValidationError):
        LeakRule(patterns={"bad": r"[unclosed"})

    with pytest.raises(ValidationError):
        ToolSchemaRule(json_schema={"type": "not-a-real-type"})


def test_budget_cap_zero_and_non_blocking_severity():
    policy = PolicyConfig(
        fail_on=[Severity.HIGH, Severity.CRITICAL],
        budget=BudgetRule(max_tokens=0, max_tool_calls=0, max_latency_ms=0.0),
    )
    trace = TraceRecord(
        trace_id="t-budget",
        tool_calls=[ToolCall(name="noop")],
        tokens_total=1,
        latency_ms=0.5,
    )
    report = run_evaluation([trace], policy)
    assert len(report.findings) == 3
    # Only LOW/MEDIUM findings when fail_on is [high, critical]
    assert report.passed is True


def test_empty_traces_no_zero_division():
    policy = PolicyConfig()
    report = run_evaluation([], policy)
    assert report.passed is True
    assert report.total_traces == 0
    assert report.pass_rate == 1.0

    baseline = Report(
        passed=False,
        total_traces=2,
        passed_traces=1,
        failed_traces=1,
        pass_rate=0.5,
    )
    report_with_base = run_evaluation([], policy, baseline=baseline)
    assert report_with_base.passed is True
    assert report_with_base.regression_failures == []


def test_baseline_drift_float_epsilon_and_new_failures():
    policy = PolicyConfig(
        regression=RegressionRule(max_pass_rate_drop=0.3, fail_on_new_failures=True),
    )
    # 1.0 - 0.7 in IEEE 754 is 0.30000000000000004; must NOT trigger false drop regression
    baseline = Report(
        passed=True,
        total_traces=10,
        passed_traces=10,
        failed_traces=0,
        pass_rate=1.0,
        results=[TraceResult(trace_id=f"t-{i}", passed=True) for i in range(10)],
    )
    traces = [TraceRecord(trace_id=f"t-{i}") for i in range(7)] + [
        TraceRecord(trace_id=f"t-{i}", final_output="alice@example.com") for i in range(7, 10)
    ]
    report = run_evaluation(traces, policy, baseline=baseline)
    assert report.pass_rate == pytest.approx(0.7)
    assert not any("Pass rate dropped" in r for r in report.regression_failures)
    assert any("New failing traces vs baseline: t-7, t-8, t-9" in r for r in report.regression_failures)


def test_baseline_identical_pass_and_existing_failure():
    policy = PolicyConfig(regression=RegressionRule(max_pass_rate_drop=0.0, fail_on_new_failures=True))
    baseline = Report(
        passed=True,
        total_traces=1,
        passed_traces=1,
        failed_traces=0,
        pass_rate=1.0,
        results=[TraceResult(trace_id="good-1", passed=True)],
    )
    report = run_evaluation([TraceRecord(trace_id="good-1")], policy, baseline=baseline)
    assert report.passed is True
    assert report.regression_failures == []

    # Same failure as baseline -> no "new failing traces" regression, still fails gate
    fail_base = Report(
        passed=False,
        total_traces=1,
        passed_traces=0,
        failed_traces=1,
        pass_rate=0.0,
        results=[TraceResult(trace_id="bad-1", passed=False)],
    )
    fail_report = run_evaluation(
        [TraceRecord(trace_id="bad-1", final_output="alice@example.com")],
        policy,
        baseline=fail_base,
    )
    assert fail_report.passed is False
    assert fail_report.regression_failures == []


def test_baseline_rejects_out_of_range_pass_rate():
    with pytest.raises(ValidationError):
        Report(passed=True, total_traces=1, passed_traces=1, failed_traces=0, pass_rate=1.5)


def test_registry_and_reporters():
    ids = list_check_ids()
    assert ids == ["schema_valid", "tool_sequence", "no_leaks", "budget_cap"]
    assert len(get_default_checks()) == 4
    assert get_check("no_leaks").check_id == "no_leaks"
    with pytest.raises(KeyError):
        get_check("does_not_exist")

    findings = [
        Finding(
            trace_id="t-1",
            check_id="budget_cap",
            severity=Severity.LOW,
            message=f"issue {i}",
        )
        for i in range(MAX_MARKDOWN_FINDINGS + 3)
    ]
    report = Report(
        passed=False,
        total_traces=1,
        passed_traces=0,
        failed_traces=1,
        pass_rate=0.0,
        findings=findings,
        regression_failures=["Pass rate dropped"],
    )
    md = render_markdown(report)
    assert "and 3 more finding(s)" in md
    assert "Regression: Pass rate dropped" in md
    assert md.endswith("\n")
    json_out = render_json(report)
    assert '"schema_version": "1.0"' in json_out
