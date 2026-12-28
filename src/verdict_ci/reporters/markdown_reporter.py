from __future__ import annotations

from verdict_ci.models import Report


def render_markdown(report: Report) -> str:
    status = "PASS" if report.passed else "FAIL"
    lines = [
        f"## VERDICT Gate: {status}",
        f"- Traces: **{report.passed_traces}/{report.total_traces}** passed ({report.pass_rate:.1%})",
        f"- Findings: **{len(report.findings)}**",
    ]
    for reg in report.regression_failures:
        lines.append(f"- Regression: {reg}")
    for f in report.findings[:25]:
        lines.append(f"- `[{f.severity.value.upper()}]` `{f.trace_id}` ({f.check_id}): {f.message}")
    return "\n".join(lines)