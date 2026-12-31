from __future__ import annotations

from verdict_ci.checks.base import Check
from verdict_ci.models import Finding, PolicyConfig, Report, TraceRecord, TraceResult
from verdict_ci.registry import get_default_checks

DEFAULT_CHECKS: list[Check] = get_default_checks()
_FLOAT_EPS = 1e-12


def run_evaluation(
    traces: list[TraceRecord],
    policy: PolicyConfig,
    baseline: Report | None = None,
    checks: list[Check] | None = None,
) -> Report:
    active_checks = checks if checks is not None else get_default_checks()
    blocking = set(policy.fail_on)

    results: list[TraceResult] = []
    all_findings: list[Finding] = []
    passed_count = 0

    for trace in traces:
        trace_findings: list[Finding] = []
        for check in active_checks:
            trace_findings.extend(check.evaluate(trace, policy))

        trace_passed = not any(f.severity in blocking for f in trace_findings)
        if trace_passed:
            passed_count += 1

        results.append(
            TraceResult(trace_id=trace.trace_id, passed=trace_passed, findings=trace_findings)
        )
        all_findings.extend(trace_findings)

    total = len(traces)
    pass_rate = (passed_count / total) if total > 0 else 1.0
    regression_failures: list[str] = []

    if baseline is not None:
        drop = baseline.pass_rate - pass_rate
        if drop > policy.regression.max_pass_rate_drop + _FLOAT_EPS:
            regression_failures.append(
                f"Pass rate dropped from {baseline.pass_rate:.1%} to {pass_rate:.1%} "
                f"(allowed drop: {policy.regression.max_pass_rate_drop:.1%})"
            )
        if policy.regression.fail_on_new_failures:
            baseline_failed = {r.trace_id for r in baseline.results if not r.passed}
            newly_failed = sorted(
                {r.trace_id for r in results if not r.passed and r.trace_id not in baseline_failed}
            )
            if newly_failed:
                regression_failures.append(
                    f"New failing traces vs baseline: {', '.join(newly_failed)}"
                )

    overall_passed = (passed_count == total) and not regression_failures

    return Report(
        passed=overall_passed,
        total_traces=total,
        passed_traces=passed_count,
        failed_traces=total - passed_count,
        pass_rate=pass_rate,
        findings=all_findings,
        regression_failures=regression_failures,
        results=results,
    )
