from __future__ import annotations

import json
from pathlib import Path
import yaml
from verdict_ci.models import PolicyConfig, Report, TraceRecord


def load_policy(path: Path) -> PolicyConfig:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return PolicyConfig.model_validate(data)


def load_traces(path: Path) -> list[TraceRecord]:
    traces: list[TraceRecord] = []
    for line_no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        payload = json.loads(line)
        if "trace_id" not in payload:
            payload["trace_id"] = f"line-{line_no}"
        traces.append(TraceRecord.model_validate(payload))
    return traces


def load_report(path: Path) -> Report:
    return Report.model_validate_json(path.read_text(encoding="utf-8"))