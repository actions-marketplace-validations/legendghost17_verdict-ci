from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from verdict_ci.models import ToolCall, TraceRecord


def normalize_record(raw: dict[str, Any], fallback_id: str) -> TraceRecord:
    """Convert raw MCP JSON-RPC / OpenAI-style tool-call logs into TraceRecord v1.0."""
    if raw.get("schema_version") == "1.0" and "tool_calls" in raw:
        payload = dict(raw)
        payload.setdefault("trace_id", fallback_id)
        return TraceRecord.model_validate(payload)

    trace_id = str(raw.get("trace_id") or raw.get("id") or fallback_id)
    prompt = str(raw.get("prompt") or raw.get("input") or "")
    final_output = str(raw.get("final_output") or raw.get("output") or "")
    calls: list[ToolCall] = []

    # Case 1: Single MCP JSON-RPC message {"method": "tools/call", "params": {"name": ..., "arguments": ...}}
    if raw.get("method") == "tools/call" and isinstance(raw.get("params"), dict):
        params = raw["params"]
        calls.append(
            ToolCall(
                name=str(params.get("name", "unknown")),
                arguments=params.get("arguments") or {},
                result=raw.get("result"),
            )
        )

    # Case 2: List of MCP events or OpenAI-style tool_calls
    for item in raw.get("events", []) or raw.get("messages", []):
        if isinstance(item, dict) and item.get("method") == "tools/call":
            params = item.get("params") or {}
            calls.append(
                ToolCall(
                    name=str(params.get("name", "unknown")),
                    arguments=params.get("arguments") or {},
                    result=item.get("result"),
                )
            )
        elif isinstance(item, dict) and "function" in item:
            fn = item["function"]
            args = fn.get("arguments", {})
            if isinstance(args, str):
                args = json.loads(args) if args.strip() else {}
            calls.append(ToolCall(name=str(fn.get("name", "unknown")), arguments=args))

    return TraceRecord(
        trace_id=trace_id,
        prompt=prompt,
        final_output=final_output,
        tool_calls=calls,
        tokens_total=int(raw.get("tokens_total") or 0),
        latency_ms=float(raw.get("latency_ms") or 0.0),
    )


def convert_jsonl(src: Path, dst: Path) -> int:
    records: list[TraceRecord] = []
    for idx, line in enumerate(src.read_text(encoding="utf-8").splitlines(), start=1):
        text = line.strip()
        if not text:
            continue
        records.append(normalize_record(json.loads(text), fallback_id=f"trace-{idx}"))

    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text("\n".join(r.model_dump_json() for r in records) + "\n", encoding="utf-8")
    return len(records)