from __future__ import annotations

from verdict_ci.models import Report

MAX_MARKDOWN_FINDINGS = 25


def render_markdown(report: Report) -> str:
    status = "PASS" if report.passed else "FAIL"
    lines = [
        f"## VERDICT Gate: {status}",
        f"- Traces: **{report.passed_traces}/{report.total_traces}** passed ({report.pass_rate:.1%})",
        f"- Findings: **{len(report.findings)}**",
    ]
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
