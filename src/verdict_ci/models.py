from __future__ import annotations

from enum import Enum
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field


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


class SequenceRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    forbidden_tools: list[str] = Field(default_factory=list)
    required_before: dict[str, list[str]] = Field(default_factory=dict)  # target -> must precede


class LeakRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patterns: dict[str, str] = Field(default_factory=dict)  # label -> regex


class BudgetRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_tokens: int | None = None
    max_tool_calls: int | None = None
    max_latency_ms: float | None = None


class RegressionRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_pass_rate_drop: float = 0.0
    fail_on_new_failures: bool = True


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
    findings: list[Finding] = Field(default_factory=list)


class Report(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    passed: bool
    total_traces: int
    passed_traces: int
    failed_traces: int
    pass_rate: float
    findings: list[Finding] = Field(default_factory=list)
    regression_failures: list[str] = Field(default_factory=list)
    results: list[TraceResult] = Field(default_factory=list)