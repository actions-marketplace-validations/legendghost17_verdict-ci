from __future__ import annotations

import re
from enum import Enum
from typing import Any, Literal

import jsonschema
from pydantic import BaseModel, ConfigDict, Field, field_validator


class Severity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ToolCall(BaseModel):
    model_config = ConfigDict(extra="allow")

    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    result: Any = None
    duration_ms: float | None = None
    call_id: str | None = None


class TraceRecord(BaseModel):
    model_config = ConfigDict(extra="allow")

    schema_version: Literal["1.0"] = "1.0"
    trace_id: str
    prompt: str = ""
    final_output: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tokens_total: int = 0
    latency_ms: float = 0.0
    metadata: dict[str, Any] = Field(default_factory=dict)


class ToolSchemaRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    json_schema: dict[str, Any]

    @field_validator("json_schema")
    @classmethod
    def validate_json_schema(cls, value: dict[str, Any]) -> dict[str, Any]:
        try:
            validator_cls = jsonschema.validators.validator_for(value)
            validator_cls.check_schema(value)
        except jsonschema.SchemaError as exc:
            raise ValueError(f"Invalid JSON Schema: {exc.message}") from exc
        return value


class SequenceRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    forbidden_tools: list[str] = Field(default_factory=list)
    required_before: dict[str, list[str]] = Field(default_factory=dict)  # target -> must precede


class LeakRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patterns: dict[str, str] = Field(default_factory=dict)  # label -> regex

    @field_validator("patterns")
    @classmethod
    def validate_patterns(cls, value: dict[str, str]) -> dict[str, str]:
        for label, pattern in value.items():
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(f"Invalid regex for leak pattern '{label}': {exc}") from exc
        return value


class BudgetRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_tokens: int | None = None
    max_tool_calls: int | None = None
    max_latency_ms: float | None = None


class RegressionRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_pass_rate_drop: float = Field(default=0.0, ge=0.0, le=1.0)
    fail_on_new_failures: bool = True
    max_token_drift_pct: float | None = Field(default=None, ge=0.0)
    max_latency_drift_pct: float | None = Field(default=None, ge=0.0)
    max_tool_call_drift_pct: float | None = Field(default=None, ge=0.0)
    fail_on_sequence_drift: bool = False


class PolicyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"] = "1.0"
    fail_on: list[Severity] = Field(default_factory=lambda: [Severity.HIGH, Severity.CRITICAL])
    tool_schemas: dict[str, ToolSchemaRule] = Field(default_factory=dict)
    sequence: SequenceRule = Field(default_factory=SequenceRule)
    leaks: LeakRule = Field(default_factory=LeakRule)
    budget: BudgetRule = Field(default_factory=BudgetRule)
    regression: RegressionRule = Field(default_factory=RegressionRule)


class Finding(BaseModel):
    trace_id: str
    check_id: str
    severity: Severity
    message: str
    path: str = ""


class TraceResult(BaseModel):
    trace_id: str
    passed: bool
    tool_call_count: int = Field(default=0, ge=0)
    tokens_total: int = Field(default=0, ge=0)
    latency_ms: float = Field(default=0.0, ge=0.0)
    tool_sequence: list[str] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)


class DriftMetric(BaseModel):
    metric: str
    baseline: float
    current: float
    delta: float
    delta_pct: float | None = None
    threshold_pct: float | None = None
    regressed: bool = False


class Report(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    passed: bool
    total_traces: int = Field(ge=0)
    passed_traces: int = Field(ge=0)
    failed_traces: int = Field(ge=0)
    pass_rate: float = Field(ge=0.0, le=1.0)
    total_tool_calls: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)
    total_latency_ms: float | None = Field(default=None, ge=0.0)
    tool_sequence_signature: str | None = None
    drift_metrics: list[DriftMetric] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    regression_failures: list[str] = Field(default_factory=list)
    results: list[TraceResult] = Field(default_factory=list)
