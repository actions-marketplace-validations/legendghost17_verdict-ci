from __future__ import annotations

from verdict_ci.models import Finding, PolicyConfig, Severity, TraceRecord


class ToolSequenceCheck:
    check_id = "tool_sequence"

    def evaluate(self, trace: TraceRecord, policy: PolicyConfig) -> list[Finding]:
        findings: list[Finding] = []
        names = [c.name for c in trace.tool_calls]
        first_index: dict[str, int] = {}
        for i, name in enumerate(names):
            first_index.setdefault(name, i)

        forbidden = set(policy.sequence.forbidden_tools)
        for idx, name in enumerate(names):
            if name in forbidden:
                findings.append(
                    Finding(
                        trace_id=trace.trace_id,
                        check_id=self.check_id,
                        severity=Severity.CRITICAL,
                        message=f"Forbidden tool invoked: '{name}'",
                        path=f"tool_calls[{idx}].name",
                    )
                )

        for target, prereqs in sorted(policy.sequence.required_before.items()):
            if target not in first_index:
                continue
            target_idx = first_index[target]
            for req in prereqs:
                if req not in first_index or first_index[req] > target_idx:
                    findings.append(
                        Finding(
                            trace_id=trace.trace_id,
                            check_id=self.check_id,
                            severity=Severity.HIGH,
                            message=f"Tool '{target}' ran before required prerequisite '{req}'",
                            path=f"tool_calls[{target_idx}].name",
                        )
                    )
        return findings
