from __future__ import annotations

import jsonschema
from verdict_ci.models import Finding, PolicyConfig, Severity, TraceRecord


class SchemaValidCheck:
    check_id = "schema_valid"

    def evaluate(self, trace: TraceRecord, policy: PolicyConfig) -> list[Finding]:
        findings: list[Finding] = []
        for idx, call in enumerate(trace.tool_calls):
            rule = policy.tool_schemas.get(call.name)
            if rule is None:
                continue
            try:
                jsonschema.validate(instance=call.arguments, schema=rule.json_schema)
            except jsonschema.ValidationError as exc:
                findings.append(
                    Finding(
                        trace_id=trace.trace_id,
                        check_id=self.check_id,
                        severity=Severity.HIGH,
                        message=f"Tool '{call.name}' failed schema validation: {exc.message}",
                        path=f"tool_calls[{idx}].arguments",
                    )
                )
        return findings