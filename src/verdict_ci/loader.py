from __future__ import annotations

import json
from pathlib import Path

import yaml

from verdict_ci.models import PolicyConfig, Report, TraceRecord


def load_policy(path: Path) -> PolicyConfig:
    data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ValueError(f"Policy file '{path}' must contain a YAML mapping")
    return PolicyConfig.model_validate(data)


def load_traces(path: Path) -> list[TraceRecord]:
    traces: list[TraceRecord] = []
    for line_no, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON in '{path}' at line {line_no}: {exc.msg}") from exc
        if not isinstance(payload, dict):
            raise ValueError(
                f"Invalid trace in '{path}' at line {line_no}: expected JSON object, got {type(payload).__name__}"
            )
        if not payload.get("trace_id"):
            payload["trace_id"] = f"line-{line_no}"
        traces.append(TraceRecord.model_validate(payload))
    return traces


def load_report(path: Path) -> Report:
    text = path.read_text(encoding="utf-8-sig")
    return Report.model_validate_json(text)
