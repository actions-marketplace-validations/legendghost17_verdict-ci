from __future__ import annotations

import hashlib
import json

from verdict_ci.checks.base import Check
from verdict_ci.models import (
    DriftMetric,
    Finding,
    PolicyConfig,
    Report,
    TraceRecord,
    TraceResult,
)
from verdict_ci.registry import get_default_checks

DEFAULT_CHECKS: list[Check] = get_default_checks()
_FLOAT_EPS = 1e-12


def _compute_sequence_signature(results: list[TraceResult]) -> str:
    canonical = sorted((r.trace_id, r.tool_sequence) for r in results)
    payload = json.dumps(canonical, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


def _evaluate_drift_metric(
    metric: str,
    label: str,
    baseline_val: float,
    current_val: float,
    threshold_pct: float | None,
) -> tuple[DriftMetric, str | None]:
    delta = float(current_val - baseline_val)
    if baseline_val == 0:
        if current_val == 0:
            return (
                DriftMetric(
                    metric=metric,
                    baseline=0.0,
                    current=0.0,
                    delta=0.0,
                    delta_pct=0.0,
                    threshold_pct=threshold_pct,
                    regressed=False,
                ),
                None,
            )
        regressed = threshold_pct is not None and current_val > 0
        msg = (
            f"{label} drift exceeded: baseline was 0, current is {current_val:g} "
            f"(allowed drift: {threshold_pct:.1f}%)"
            if regressed and threshold_pct is not None
            else None
        )
        return (
            DriftMetric(
                metric=metric,
                baseline=0.0,
                current=float(current_val),
                delta=delta,
                delta_pct=None,
                threshold_pct=threshold_pct,
                regressed=regressed,
            ),
            msg,
        )

    delta_pct = (delta / float(baseline_val)) * 100.0
    regressed = threshold_pct is not None and delta_pct > threshold_pct + _FLOAT_EPS
    msg = (
        f"{label} drifted from {baseline_val:g} to {current_val:g} "
        f"({delta_pct:+.1f}%, allowed drift: {threshold_pct:.1f}%)"
        if regressed and threshold_pct is not None
        else None
    )
    return (
        DriftMetric(
            metric=metric,
            baseline=float(baseline_val),
            current=float(current_val),
            delta=delta,
            delta_pct=delta_pct,
            threshold_pct=threshold_pct,
            regressed=regressed,
        ),
        msg,
    )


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
    total_tool_calls = 0
    total_tokens = 0
    total_latency_ms = 0.0

    for trace in traces:
        trace_findings: list[Finding] = []
        for check in active_checks:
            trace_findings.extend(check.evaluate(trace, policy))

        trace_passed = not any(f.severity in blocking for f in trace_findings)
        if trace_passed:
            passed_count += 1

        call_count = len(trace.tool_calls)
        tok = max(0, trace.tokens_total)
        lat = max(0.0, float(trace.latency_ms))
        seq = [c.name for c in trace.tool_calls]

        total_tool_calls += call_count
        total_tokens += tok
        total_latency_ms += lat

        results.append(
            TraceResult(
                trace_id=trace.trace_id,
                passed=trace_passed,
                tool_call_count=call_count,
                tokens_total=tok,
                latency_ms=lat,
                tool_sequence=seq,
                findings=trace_findings,
            )
        )
        all_findings.extend(trace_findings)

    total = len(traces)
    pass_rate = (passed_count / total) if total > 0 else 1.0
    seq_signature = _compute_sequence_signature(results)
    regression_failures: list[str] = []
    drift_metrics: list[DriftMetric] = []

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

        # Golden baseline numeric drift checks (skip only if legacy baseline omitted the metric)
        drift_specs: list[tuple[str, str, float | None, float, float | None]] = [
            ("tokens", "Total tokens", baseline.total_tokens, float(total_tokens), policy.regression.max_token_drift_pct),
            ("latency_ms", "Total latency (ms)", baseline.total_latency_ms, total_latency_ms, policy.regression.max_latency_drift_pct),
            ("tool_calls", "Total tool calls", baseline.total_tool_calls, float(total_tool_calls), policy.regression.max_tool_call_drift_pct),
        ]
        for metric_key, label, base_val, curr_val, threshold in drift_specs:
            if base_val is None:
                continue
            metric_row, failure_msg = _evaluate_drift_metric(
                metric_key, label, float(base_val), curr_val, threshold
            )
            drift_metrics.append(metric_row)
            if failure_msg:
                regression_failures.append(failure_msg)

        if (
            policy.regression.fail_on_sequence_drift
            and baseline.tool_sequence_signature is not None
            and baseline.tool_sequence_signature != seq_signature
        ):
            regression_failures.append(
                f"Tool sequence signature drifted from {baseline.tool_sequence_signature} to {seq_signature}"
            )

    overall_passed = (passed_count == total) and not regression_failures

    return Report(
        passed=overall_passed,
        total_traces=total,
        passed_traces=passed_count,
        failed_traces=total - passed_count,
        pass_rate=pass_rate,
        total_tool_calls=total_tool_calls,
        total_tokens=total_tokens,
        total_latency_ms=total_latency_ms,
        tool_sequence_signature=seq_signature,
        drift_metrics=drift_metrics,
        findings=all_findings,
        regression_failures=regression_failures,
        results=results,
    )
