from __future__ import annotations

from verdict_ci.models import Report

MAX_MARKDOWN_FINDINGS = 25


def _format_drift_value(metric: str, value: float) -> str:
    if metric == "latency_ms":
        return f"{value:.1f}ms"
    return f"{int(round(value))}"


def render_markdown(report: Report) -> str:
    status = "PASS" if report.passed else "FAIL"
    lines = [
        f"## VERDICT Gate: {status}",
        f"- Traces: **{report.passed_traces}/{report.total_traces}** passed ({report.pass_rate:.1%})",
        f"- Findings: **{len(report.findings)}**",
    ]
    if report.drift_metrics:
        lines.extend(
            [
                "",
                "### Baseline Drift",
                "| Metric | Baseline | Current | Delta | Threshold | Status |",
                "|--------|----------|---------|-------|-----------|--------|",
            ]
        )
        for m in report.drift_metrics:
            base_str = _format_drift_value(m.metric, m.baseline)
            curr_str = _format_drift_value(m.metric, m.current)
            delta_num = f"+{_format_drift_value(m.metric, m.delta)}" if m.delta > 0 else _format_drift_value(m.metric, m.delta)
            pct_str = f" ({m.delta_pct:+.1f}%)" if m.delta_pct is not None else " (baseline 0)"
            thresh_str = f"<={m.threshold_pct:.1f}%" if m.threshold_pct is not None else "report only"
            row_status = "FAIL" if m.regressed else "OK"
            lines.append(f"| `{m.metric}` | {base_str} | {curr_str} | {delta_num}{pct_str} | {thresh_str} | {row_status} |")
        lines.append("")
    for reg in report.regression_failures:
        lines.append(f"- Regression: {reg}")
    for f in report.findings[:MAX_MARKDOWN_FINDINGS]:
        lines.append(f"- `[{f.severity.value.upper()}]` `{f.trace_id}` ({f.check_id}): {f.message}")
    remaining = len(report.findings) - MAX_MARKDOWN_FINDINGS
    if remaining > 0:
        lines.append(
            f"- _...and {remaining} more finding(s) (see `artifacts/verdict.json` for full details)._"
        )
    return "\n".join(lines) + "\n"
