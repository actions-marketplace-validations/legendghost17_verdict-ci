from __future__ import annotations

from verdict_ci.models import Finding, PolicyConfig, Severity, TraceRecord


class BudgetCapCheck:
    check_id = "budget_cap"

    def evaluate(self, trace: TraceRecord, policy: PolicyConfig) -> list[Finding]:
        b = policy.budget
        findings: list[Finding] = []

        if b.max_tokens is not None and trace.tokens_total > b.max_tokens:
            findings.append(
                Finding(
                    trace_id=trace.trace_id,
                    check_id=self.check_id,
                    severity=Severity.MEDIUM,
                    message=f"Token budget exceeded: {trace.tokens_total} > {b.max_tokens}",
                    path="tokens_total",
                )
            )
        if b.max_tool_calls is not None and len(trace.tool_calls) > b.max_tool_calls:
            findings.append(
                Finding(
                    trace_id=trace.trace_id,
                    check_id=self.check_id,
                    severity=Severity.MEDIUM,
                    message=f"Tool call loop cap exceeded: {len(trace.tool_calls)} > {b.max_tool_calls}",
                    path="tool_calls",
                )
            )
        if b.max_latency_ms is not None and trace.latency_ms > b.max_latency_ms:
            findings.append(
                Finding(
                    trace_id=trace.trace_id,
                    check_id=self.check_id,
                    severity=Severity.LOW,
                    message=f"Latency budget exceeded: {trace.latency_ms}ms > {b.max_latency_ms}ms",
                    path="latency_ms",
                )
            )
        return findings