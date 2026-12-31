from __future__ import annotations

import json
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from verdict_ci.models import ToolCall, TraceRecord

TraceFormat = Literal["auto", "mcp", "openai", "langgraph", "anthropic", "otel"]
SUPPORTED_FORMATS: tuple[str, ...] = ("auto", "mcp", "openai", "langgraph", "anthropic", "otel")


@dataclass
class IngestResult:
    records_written: int
    skipped_lines: int = 0
    warnings: list[str] = field(default_factory=list)


def _validate_format(fmt: str) -> TraceFormat:
    normalized = fmt.strip().lower()
    if normalized not in SUPPORTED_FORMATS:
        allowed = ", ".join(SUPPORTED_FORMATS)
        raise ValueError(f"Unsupported format '{fmt}'. Expected one of: {allowed}")
    return normalized  # type: ignore[return-value]


def _normalize_tool_name(value: Any) -> str:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return "unknown"


def _parse_arguments(raw_args: Any) -> dict[str, Any]:
    if raw_args is None:
        return {}
    if isinstance(raw_args, dict):
        return dict(raw_args)
    if isinstance(raw_args, str):
        text = raw_args.strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return {"_raw": raw_args}
        if isinstance(parsed, dict):
            return parsed
        return {"_raw": raw_args}
    return {"_raw": raw_args}


def _safe_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool) or value is None:
        return default
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return default


def _safe_float(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool) or value is None:
        return default
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return default


def _extract_tokens(raw: dict[str, Any]) -> int:
    if raw.get("tokens_total") is not None:
        return _safe_int(raw.get("tokens_total"))
    for key in ("usage", "token_usage"):
        usage = raw.get(key)
        if isinstance(usage, dict):
            if usage.get("total_tokens") is not None:
                return _safe_int(usage.get("total_tokens"))
            if usage.get("input_tokens") is not None or usage.get("output_tokens") is not None:
                return _safe_int(usage.get("input_tokens")) + _safe_int(usage.get("output_tokens"))
    return 0


def _extract_latency(raw: dict[str, Any]) -> float:
    if raw.get("latency_ms") is not None:
        return _safe_float(raw.get("latency_ms"))
    if raw.get("duration_ms") is not None:
        return _safe_float(raw.get("duration_ms"))
    return 0.0


def _extract_rpc_result(item: dict[str, Any]) -> Any:
    if "result" in item and item["result"] is not None:
        return item["result"]
    if "error" in item and item["error"] is not None:
        return {"error": item["error"]}
    return None


def _is_mcp_response(raw: dict[str, Any]) -> bool:
    return (
        raw.get("method") is None
        and raw.get("params") is None
        and ("result" in raw or "error" in raw)
        and raw.get("id") is not None
        and (raw.get("jsonrpc") == "2.0" or "schema_version" not in raw)
        and "tool_calls" not in raw
        and "messages" not in raw
        and "choices" not in raw
        and "nodes" not in raw
        and "steps" not in raw
        and "updates" not in raw
        and "event" not in raw
    )


def _is_openai_tool_message(raw: dict[str, Any]) -> bool:
    return (
        raw.get("role") in {"tool", "function"}
        and ("content" in raw or "result" in raw)
        and "messages" not in raw
        and "choices" not in raw
    ) or (
        raw.get("type") == "function_call_output"
        and raw.get("call_id") is not None
    )


def _is_langgraph_tool_end(raw: dict[str, Any]) -> bool:
    return raw.get("event") == "on_tool_end" and raw.get("run_id") is not None


def _is_anthropic_tool_result(raw: dict[str, Any]) -> bool:
    return raw.get("type") == "tool_result" and raw.get("tool_use_id") is not None


def _has_anthropic_blocks(items: Any) -> bool:
    if not isinstance(items, list):
        return False
    for item in items:
        if isinstance(item, dict) and item.get("type") in {"tool_use", "tool_result"}:
            return True
    return False


def _decode_otlp_value(value: Any) -> Any:
    if not isinstance(value, dict):
        return value
    if "stringValue" in value:
        return value["stringValue"]
    if "intValue" in value:
        return _safe_int(value["intValue"])
    if "doubleValue" in value:
        try:
            return float(value["doubleValue"])
        except (TypeError, ValueError):
            return value["doubleValue"]
    if "boolValue" in value:
        return bool(value["boolValue"])
    if "bytesValue" in value:
        return value["bytesValue"]
    if "arrayValue" in value and isinstance(value["arrayValue"], dict):
        vals = value["arrayValue"].get("values") or []
        return [_decode_otlp_value(v) for v in vals]
    if "kvlistValue" in value and isinstance(value["kvlistValue"], dict):
        return _parse_otel_attributes(value["kvlistValue"].get("values") or [])
    return value


def _parse_otel_attributes(attrs: Any) -> dict[str, Any]:
    if isinstance(attrs, dict):
        return dict(attrs)
    parsed: dict[str, Any] = {}
    if isinstance(attrs, list):
        for entry in attrs:
            if isinstance(entry, dict) and "key" in entry:
                parsed[str(entry["key"])] = _decode_otlp_value(entry.get("value"))
    return parsed


def _is_otel_record(raw: dict[str, Any]) -> bool:
    if any(k in raw for k in ("resourceSpans", "scopeSpans", "spans", "spanId", "startTimeUnixNano", "endTimeUnixNano")):
        return True
    attrs = raw.get("attributes")
    if attrs is not None:
        parsed = _parse_otel_attributes(attrs)
        if any(
            k.startswith("gen_ai.")
            or k.startswith("llm.")
            or k in {"tool.name", "tool.arguments", "tool.input", "tool.output", "tool.result"}
            for k in parsed
        ):
            return True
    return False


def _is_verdict_v1(raw: dict[str, Any]) -> bool:
    if raw.get("schema_version") != "1.0" or not isinstance(raw.get("tool_calls"), list):
        return False
    for item in raw["tool_calls"]:
        if not isinstance(item, dict):
            return False
        if "function" in item or item.get("type") == "function":
            return False
    return True


def detect_format(raw: dict[str, Any]) -> Literal["verdict", "mcp", "openai", "langgraph", "anthropic", "otel"]:
    """Auto-detect the trace format of a single JSON record."""
    if _is_verdict_v1(raw):
        return "verdict"

    if raw.get("jsonrpc") == "2.0" or raw.get("method") == "tools/call":
        return "mcp"

    events = raw.get("events")
    if isinstance(events, list):
        if any(
            isinstance(item, dict)
            and (item.get("jsonrpc") == "2.0" or item.get("method") == "tools/call")
            for item in events
        ):
            return "mcp"
        if any(isinstance(item, dict) and ("function" in item or "function_call" in item) for item in events):
            return "openai"

    if _is_otel_record(raw):
        return "otel"

    if (
        raw.get("type") in {"tool_use", "tool_result"}
        or raw.get("stop_reason") == "tool_use"
        or _has_anthropic_blocks(raw.get("content"))
        or (
            isinstance(raw.get("messages"), list)
            and any(isinstance(m, dict) and _has_anthropic_blocks(m.get("content")) for m in raw["messages"])
        )
    ):
        return "anthropic"

    if (
        any(k in raw for k in ("nodes", "steps", "updates", "langgraph_node", "thread_id", "checkpoint_id", "node"))
        or raw.get("event") in {"on_tool_start", "on_tool_end", "on_chain_start", "on_chain_end"}
    ):
        return "langgraph"

    if (
        "choices" in raw
        or "function_call" in raw
        or isinstance(raw.get("function"), dict)
        or "messages" in raw
        or raw.get("role") in {"assistant", "tool", "function", "user", "system"}
        or raw.get("type") in {"function_call", "function_call_output"}
        or isinstance(raw.get("tool_calls"), list)
    ):
        return "openai"

    output = raw.get("output")
    if isinstance(output, list) and any(
        isinstance(item, dict) and item.get("type") in {"function_call", "function_call_output"}
        for item in output
    ):
        return "openai"

    return "mcp"


def _extract_content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return "\n".join(parts)
    if content is None:
        return ""
    return str(content)


def _attach_or_queue_result(
    calls: list[ToolCall],
    pending_by_id: dict[str, deque[Any]],
    pending_by_name: dict[str, deque[Any]],
    call_id: str | None,
    name: str | None,
    result: Any,
) -> None:
    if call_id is not None:
        cid = str(call_id)
        for call in calls:
            if call.call_id == cid and call.result is None:
                call.result = result
                return
        pending_by_id[cid].append(result)
        return

    if name is not None:
        tname = _normalize_tool_name(name)
        for call in calls:
            if call.name == tname and call.result is None:
                call.result = result
                return
        pending_by_name[tname].append(result)


def _flush_pending_results(
    calls: list[ToolCall],
    pending_by_id: dict[str, deque[Any]],
    pending_by_name: dict[str, deque[Any]],
) -> None:
    for call in calls:
        if call.result is not None:
            continue
        if call.call_id is not None and pending_by_id.get(call.call_id):
            call.result = pending_by_id[call.call_id].popleft()
            continue
        if pending_by_name.get(call.name):
            call.result = pending_by_name[call.name].popleft()


def _append_openai_tool_call(
    item: dict[str, Any],
    calls: list[ToolCall],
) -> None:
    call_id = item.get("id") or item.get("call_id")
    if isinstance(item.get("function"), dict):
        fn = item["function"]
        name = _normalize_tool_name(fn.get("name"))
        args = _parse_arguments(fn.get("arguments"))
    else:
        name = _normalize_tool_name(item.get("name"))
        args = _parse_arguments(item.get("arguments", item.get("args")))

    calls.append(
        ToolCall(
            name=name,
            arguments=args,
            result=item.get("result"),
            duration_ms=_safe_float(item["duration_ms"]) if item.get("duration_ms") is not None else None,
            call_id=str(call_id) if call_id is not None else None,
        )
    )


def _normalize_verdict_v1(raw: dict[str, Any], fallback_id: str) -> TraceRecord:
    payload = dict(raw)
    payload["trace_id"] = str(payload.get("trace_id") or fallback_id)
    normalized_calls: list[dict[str, Any]] = []
    for item in payload.get("tool_calls", []):
        if isinstance(item, dict):
            tc = dict(item)
            tc["name"] = _normalize_tool_name(tc.get("name"))
            tc["arguments"] = _parse_arguments(tc.get("arguments"))
            if tc.get("call_id") is not None:
                tc["call_id"] = str(tc["call_id"])
            normalized_calls.append(tc)
    payload["tool_calls"] = normalized_calls
    return TraceRecord.model_validate(payload)


def _normalize_mcp(raw: dict[str, Any], fallback_id: str) -> TraceRecord:
    trace_id = str(raw.get("trace_id") or raw.get("id") or fallback_id)
    prompt = str(raw.get("prompt") or raw.get("input") or "")
    final_output = _extract_content_text(raw.get("final_output") or raw.get("output") or "")
    calls: list[ToolCall] = []
    pending_by_id: dict[str, deque[Any]] = defaultdict(deque)
    pending_by_name: dict[str, deque[Any]] = defaultdict(deque)

    def handle_item(item: dict[str, Any]) -> None:
        if item.get("method") == "tools/call":
            params = item.get("params") if isinstance(item.get("params"), dict) else {}
            call_id = str(item["id"]) if item.get("id") is not None else None
            calls.append(
                ToolCall(
                    name=_normalize_tool_name(params.get("name")),
                    arguments=_parse_arguments(params.get("arguments")),
                    result=_extract_rpc_result(item),
                    duration_ms=_safe_float(item["duration_ms"]) if item.get("duration_ms") is not None else None,
                    call_id=call_id,
                )
            )
        elif item.get("id") is not None and ("result" in item or "error" in item):
            _attach_or_queue_result(
                calls,
                pending_by_id,
                pending_by_name,
                str(item["id"]),
                None,
                _extract_rpc_result(item),
            )
        elif isinstance(item.get("function"), dict):
            _append_openai_tool_call(item, calls)

    if raw.get("method") == "tools/call":
        handle_item(raw)

    for container_key in ("events", "messages"):
        items = raw.get(container_key)
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict):
                    handle_item(item)

    if isinstance(raw.get("tool_calls"), list):
        for item in raw["tool_calls"]:
            if isinstance(item, dict):
                _append_openai_tool_call(item, calls)

    _flush_pending_results(calls, pending_by_id, pending_by_name)

    return TraceRecord(
        trace_id=trace_id,
        prompt=prompt,
        final_output=final_output,
        tool_calls=calls,
        tokens_total=_extract_tokens(raw),
        latency_ms=_extract_latency(raw),
        metadata=dict(raw.get("metadata") or {}) if isinstance(raw.get("metadata"), dict) else {},
    )


def _normalize_openai(raw: dict[str, Any], fallback_id: str) -> TraceRecord:
    trace_id = str(raw.get("trace_id") or raw.get("id") or fallback_id)
    prompt = str(raw.get("prompt") or raw.get("input") or "")
    final_output = _extract_content_text(raw.get("final_output") or "")
    calls: list[ToolCall] = []
    pending_by_id: dict[str, deque[Any]] = defaultdict(deque)
    pending_by_name: dict[str, deque[Any]] = defaultdict(deque)

    def handle_message(msg: dict[str, Any]) -> None:
        nonlocal prompt, final_output
        role = msg.get("role")
        if role == "user" and not prompt and msg.get("content") is not None:
            prompt = _extract_content_text(msg.get("content"))

        if isinstance(msg.get("tool_calls"), list):
            for tc in msg["tool_calls"]:
                if isinstance(tc, dict):
                    _append_openai_tool_call(tc, calls)

        if isinstance(msg.get("function_call"), dict):
            fc = msg["function_call"]
            calls.append(
                ToolCall(
                    name=_normalize_tool_name(fc.get("name")),
                    arguments=_parse_arguments(fc.get("arguments")),
                )
            )

        if role == "assistant" and msg.get("content") is not None:
            text = _extract_content_text(msg.get("content"))
            if text:
                final_output = text

        if role == "tool":
            _attach_or_queue_result(
                calls,
                pending_by_id,
                pending_by_name,
                str(msg["tool_call_id"]) if msg.get("tool_call_id") is not None else None,
                msg.get("name"),
                msg.get("content", msg.get("result")),
            )
        elif role == "function":
            _attach_or_queue_result(
                calls,
                pending_by_id,
                pending_by_name,
                None,
                msg.get("name"),
                msg.get("content", msg.get("result")),
            )

    if isinstance(raw.get("messages"), list):
        for msg in raw["messages"]:
            if isinstance(msg, dict):
                handle_message(msg)

    if isinstance(raw.get("events"), list):
        for item in raw["events"]:
            if isinstance(item, dict):
                if "role" in item or "function_call" in item or "tool_calls" in item:
                    handle_message(item)
                elif "function" in item:
                    _append_openai_tool_call(item, calls)

    if isinstance(raw.get("choices"), list):
        for choice in raw["choices"]:
            if isinstance(choice, dict) and isinstance(choice.get("message"), dict):
                handle_message(choice["message"])

    if isinstance(raw.get("tool_calls"), list):
        for tc in raw["tool_calls"]:
            if isinstance(tc, dict):
                _append_openai_tool_call(tc, calls)

    if isinstance(raw.get("function_call"), dict):
        fc = raw["function_call"]
        calls.append(
            ToolCall(
                name=_normalize_tool_name(fc.get("name")),
                arguments=_parse_arguments(fc.get("arguments")),
            )
        )

    if isinstance(raw.get("function"), dict) and "messages" not in raw and "tool_calls" not in raw:
        _append_openai_tool_call(raw, calls)

    if raw.get("role") in {"assistant", "tool", "function", "user"}:
        if "messages" not in raw and "tool_calls" not in raw and "function_call" not in raw:
            handle_message(raw)

    # OpenAI Responses API style
    output_val = raw.get("output")
    if isinstance(output_val, list):
        for item in output_val:
            if not isinstance(item, dict):
                continue
            item_type = item.get("type")
            if item_type == "function_call":
                calls.append(
                    ToolCall(
                        name=_normalize_tool_name(item.get("name")),
                        arguments=_parse_arguments(item.get("arguments")),
                        call_id=str(item["call_id"]) if item.get("call_id") is not None else None,
                    )
                )
            elif item_type == "function_call_output":
                _attach_or_queue_result(
                    calls,
                    pending_by_id,
                    pending_by_name,
                    str(item["call_id"]) if item.get("call_id") is not None else None,
                    None,
                    item.get("output"),
                )
            elif item_type == "message" and item.get("content") is not None and not final_output:
                final_output = _extract_content_text(item.get("content"))
    elif isinstance(output_val, str) and not final_output:
        final_output = output_val

    _flush_pending_results(calls, pending_by_id, pending_by_name)

    return TraceRecord(
        trace_id=trace_id,
        prompt=prompt,
        final_output=final_output,
        tool_calls=calls,
        tokens_total=_extract_tokens(raw),
        latency_ms=_extract_latency(raw),
        metadata=dict(raw.get("metadata") or {}) if isinstance(raw.get("metadata"), dict) else {},
    )


def _normalize_langgraph(raw: dict[str, Any], fallback_id: str) -> TraceRecord:
    trace_id = str(raw.get("trace_id") or raw.get("thread_id") or raw.get("run_id") or raw.get("id") or fallback_id)
    prompt = str(raw.get("prompt") or raw.get("input") or "")
    final_output = _extract_content_text(raw.get("final_output") or "")
    calls: list[ToolCall] = []
    pending_by_id: dict[str, deque[Any]] = defaultdict(deque)
    pending_by_name: dict[str, deque[Any]] = defaultdict(deque)

    def handle_step(step: dict[str, Any]) -> None:
        nonlocal prompt, final_output

        # LangGraph stream_mode="updates" shape: {"agent": {"messages": [...]}}
        if (
            len(step) == 1
            and isinstance(next(iter(step.values())), dict)
            and next(iter(step.keys())) not in {"data", "metadata", "params", "function", "input", "output"}
        ):
            inner = next(iter(step.values()))
            handle_step(inner)
            return

        event_type = step.get("event")
        if event_type == "on_tool_start":
            data = step.get("data") if isinstance(step.get("data"), dict) else {}
            raw_input = data.get("input", step.get("args", step.get("arguments")))
            call_id = step.get("run_id") or step.get("tool_call_id") or step.get("id")
            calls.append(
                ToolCall(
                    name=_normalize_tool_name(step.get("name") or step.get("tool")),
                    arguments=_parse_arguments(raw_input),
                    call_id=str(call_id) if call_id is not None else None,
                )
            )
            return

        if event_type == "on_tool_end":
            data = step.get("data") if isinstance(step.get("data"), dict) else {}
            call_id = step.get("run_id") or step.get("tool_call_id") or step.get("id")
            _attach_or_queue_result(
                calls,
                pending_by_id,
                pending_by_name,
                str(call_id) if call_id is not None else None,
                step.get("name") or step.get("tool"),
                data.get("output", step.get("output", step.get("result"))),
            )
            return

        # Tool calls nested in step
        if isinstance(step.get("tool_calls"), list):
            for tc in step["tool_calls"]:
                if isinstance(tc, dict):
                    _append_openai_tool_call(tc, calls)

        # Nested messages list (LangGraph state updates)
        if isinstance(step.get("messages"), list):
            for msg in step["messages"]:
                if not isinstance(msg, dict):
                    continue
                role = msg.get("role") or msg.get("type")
                if role in {"human", "user"} and not prompt and msg.get("content") is not None:
                    prompt = _extract_content_text(msg.get("content"))
                if isinstance(msg.get("tool_calls"), list):
                    for tc in msg["tool_calls"]:
                        if isinstance(tc, dict):
                            _append_openai_tool_call(tc, calls)
                if role == "tool":
                    _attach_or_queue_result(
                        calls,
                        pending_by_id,
                        pending_by_name,
                        str(msg["tool_call_id"]) if msg.get("tool_call_id") is not None else None,
                        msg.get("name"),
                        msg.get("content", msg.get("result")),
                    )
                elif role in {"ai", "assistant"} and msg.get("content") is not None:
                    text = _extract_content_text(msg.get("content"))
                    if text:
                        final_output = text

        # Direct tool invocation / output step
        node_name = step.get("node") or step.get("langgraph_node")
        step_type = step.get("type")
        has_tool_field = step.get("tool") is not None or step.get("tool_name") is not None
        is_tool_step = has_tool_field or step_type == "tool" or node_name == "tools"

        if is_tool_step and not isinstance(step.get("tool_calls"), list) and not isinstance(step.get("messages"), list):
            tname = step.get("tool_name") or step.get("tool") or step.get("name")
            call_id = step.get("tool_call_id") or step.get("call_id")
            has_args = any(k in step for k in ("arguments", "args", "input"))
            has_result = any(k in step for k in ("result", "output"))
            if has_args:
                raw_args = step.get("arguments", step.get("args", step.get("input")))
                calls.append(
                    ToolCall(
                        name=_normalize_tool_name(tname),
                        arguments=_parse_arguments(raw_args),
                        result=step.get("result", step.get("output")) if has_result else None,
                        duration_ms=_safe_float(step["duration_ms"]) if step.get("duration_ms") is not None else None,
                        call_id=str(call_id) if call_id is not None else None,
                    )
                )
            elif has_result:
                _attach_or_queue_result(
                    calls,
                    pending_by_id,
                    pending_by_name,
                    str(call_id) if call_id is not None else None,
                    tname,
                    step.get("result", step.get("output")),
                )
        elif not final_output and step.get("output") is not None and not is_tool_step:
            final_output = _extract_content_text(step.get("output"))

    for key in ("nodes", "steps", "updates"):
        items = raw.get(key)
        if isinstance(items, list):
            for step in items:
                if isinstance(step, dict):
                    handle_step(step)

    if not any(isinstance(raw.get(k), list) for k in ("nodes", "steps", "updates")):
        handle_step(raw)

    if not final_output and isinstance(raw.get("output"), str):
        final_output = raw["output"]

    _flush_pending_results(calls, pending_by_id, pending_by_name)

    return TraceRecord(
        trace_id=trace_id,
        prompt=prompt,
        final_output=final_output,
        tool_calls=calls,
        tokens_total=_extract_tokens(raw),
        latency_ms=_extract_latency(raw),
        metadata=dict(raw.get("metadata") or {}) if isinstance(raw.get("metadata"), dict) else {},
    )


def _normalize_anthropic(raw: dict[str, Any], fallback_id: str) -> TraceRecord:
    trace_id = str(raw.get("trace_id") or raw.get("id") or fallback_id)
    prompt = str(raw.get("prompt") or raw.get("input") or "")
    final_output = _extract_content_text(raw.get("final_output") or "")
    calls: list[ToolCall] = []
    pending_by_id: dict[str, deque[Any]] = defaultdict(deque)
    pending_by_name: dict[str, deque[Any]] = defaultdict(deque)

    def handle_block(block: dict[str, Any], role: str | None = None) -> None:
        nonlocal prompt, final_output
        btype = block.get("type")
        if btype == "tool_use":
            cid = block.get("id") or block.get("tool_use_id")
            calls.append(
                ToolCall(
                    name=_normalize_tool_name(block.get("name")),
                    arguments=_parse_arguments(block.get("input", block.get("arguments"))),
                    call_id=str(cid) if cid is not None else None,
                )
            )
        elif btype == "tool_result":
            cid = block.get("tool_use_id") or block.get("id")
            content = block.get("content", block.get("result"))
            if block.get("is_error"):
                result_val: Any = {"error": content, "is_error": True}
            else:
                result_val = content
            _attach_or_queue_result(
                calls,
                pending_by_id,
                pending_by_name,
                str(cid) if cid is not None else None,
                block.get("name"),
                result_val,
            )
        elif btype == "text" and isinstance(block.get("text"), str):
            if role == "user" and not prompt:
                prompt = block["text"]
            elif role in (None, "assistant") and block["text"]:
                final_output = block["text"]

    if isinstance(raw.get("messages"), list):
        for msg in raw["messages"]:
            if not isinstance(msg, dict):
                continue
            role = msg.get("role")
            content = msg.get("content")
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict):
                        handle_block(block, role=role)
            elif isinstance(content, str):
                if role == "user" and not prompt:
                    prompt = content
                elif role == "assistant" and content:
                    final_output = content

    if isinstance(raw.get("content"), list):
        role = raw.get("role")
        for block in raw["content"]:
            if isinstance(block, dict):
                handle_block(block, role=role)
    elif raw.get("type") in {"tool_use", "tool_result"}:
        handle_block(raw, role=raw.get("role"))

    _flush_pending_results(calls, pending_by_id, pending_by_name)

    return TraceRecord(
        trace_id=trace_id,
        prompt=prompt,
        final_output=final_output,
        tool_calls=calls,
        tokens_total=_extract_tokens(raw),
        latency_ms=_extract_latency(raw),
        metadata=dict(raw.get("metadata") or {}) if isinstance(raw.get("metadata"), dict) else {},
    )


def _span_duration_ms(span: dict[str, Any]) -> float | None:
    if span.get("duration_ms") is not None:
        return _safe_float(span["duration_ms"])
    start_ns = span.get("startTimeUnixNano")
    end_ns = span.get("endTimeUnixNano")
    if start_ns is not None and end_ns is not None:
        try:
            diff = int(end_ns) - int(start_ns)
            if diff >= 0:
                return diff / 1_000_000.0
        except (TypeError, ValueError):
            return None
    return None


def _collect_otel_spans(raw: dict[str, Any]) -> list[dict[str, Any]]:
    spans: list[dict[str, Any]] = []
    if isinstance(raw.get("resourceSpans"), list):
        for rs in raw["resourceSpans"]:
            if not isinstance(rs, dict):
                continue
            for ss in rs.get("scopeSpans", []) or []:
                if isinstance(ss, dict):
                    for sp in ss.get("spans", []) or []:
                        if isinstance(sp, dict):
                            spans.append(sp)
    elif isinstance(raw.get("scopeSpans"), list):
        for ss in raw["scopeSpans"]:
            if isinstance(ss, dict):
                for sp in ss.get("spans", []) or []:
                    if isinstance(sp, dict):
                        spans.append(sp)
    elif isinstance(raw.get("spans"), list):
        for sp in raw["spans"]:
            if isinstance(sp, dict):
                spans.append(sp)
    else:
        spans.append(raw)
    return spans


def _normalize_otel(raw: dict[str, Any], fallback_id: str) -> TraceRecord:
    spans = _collect_otel_spans(raw)
    trace_id = str(raw.get("trace_id") or raw.get("traceId") or "")
    prompt = str(raw.get("prompt") or "")
    final_output = _extract_content_text(raw.get("final_output") or raw.get("output") or "")
    calls: list[ToolCall] = []
    total_tokens = _extract_tokens(raw)
    total_latency_ms = _extract_latency(raw)
    span_tokens_sum = 0
    span_latency_sum = 0.0

    for sp in spans:
        if not trace_id and (sp.get("traceId") or sp.get("trace_id")):
            trace_id = str(sp.get("traceId") or sp.get("trace_id"))
        attrs = _parse_otel_attributes(sp.get("attributes"))

        if not prompt:
            p = attrs.get("gen_ai.prompt") or attrs.get("prompt")
            if p is not None:
                prompt = str(p)
        if not final_output:
            comp = attrs.get("gen_ai.completion") or attrs.get("gen_ai.response.text") or attrs.get("final_output")
            if comp is not None:
                final_output = str(comp)

        if attrs.get("gen_ai.usage.total_tokens") is not None:
            span_tokens_sum += _safe_int(attrs.get("gen_ai.usage.total_tokens"))
        elif attrs.get("llm.token_count.total") is not None:
            span_tokens_sum += _safe_int(attrs.get("llm.token_count.total"))
        elif attrs.get("gen_ai.usage.input_tokens") is not None or attrs.get("gen_ai.usage.output_tokens") is not None:
            span_tokens_sum += _safe_int(attrs.get("gen_ai.usage.input_tokens")) + _safe_int(attrs.get("gen_ai.usage.output_tokens"))

        dur_ms = _span_duration_ms(sp)
        if dur_ms is not None:
            span_latency_sum += dur_ms

        tool_name = (
            attrs.get("gen_ai.tool.name")
            or attrs.get("tool.name")
            or attrs.get("mcp.tool.name")
        )
        has_tool_attrs = tool_name is not None or any(
            k in attrs for k in ("gen_ai.tool.call.arguments", "tool.arguments", "tool.input", "gen_ai.tool.call.id")
        )
        if has_tool_attrs or sp.get("name", "").startswith(("execute_tool", "tool.")):
            raw_args = (
                attrs.get("gen_ai.tool.call.arguments")
                if "gen_ai.tool.call.arguments" in attrs
                else attrs.get("tool.arguments", attrs.get("tool.input", attrs.get("input")))
            )
            result = (
                attrs.get("gen_ai.tool.call.result")
                if "gen_ai.tool.call.result" in attrs
                else attrs.get("tool.result", attrs.get("tool.output"))
            )
            call_id = attrs.get("gen_ai.tool.call.id") or attrs.get("tool.call.id") or sp.get("spanId")
            inferred_name = tool_name
            if not inferred_name and isinstance(sp.get("name"), str) and sp["name"].startswith("execute_tool "):
                inferred_name = sp["name"].split(" ", 1)[1].strip()
            calls.append(
                ToolCall(
                    name=_normalize_tool_name(inferred_name),
                    arguments=_parse_arguments(raw_args),
                    result=result,
                    duration_ms=dur_ms,
                    call_id=str(call_id) if call_id is not None else None,
                )
            )

    if total_tokens == 0 and span_tokens_sum > 0:
        total_tokens = span_tokens_sum
    if total_latency_ms == 0.0 and span_latency_sum > 0.0:
        total_latency_ms = span_latency_sum

    return TraceRecord(
        trace_id=trace_id or fallback_id,
        prompt=prompt,
        final_output=final_output,
        tool_calls=calls,
        tokens_total=total_tokens,
        latency_ms=total_latency_ms,
        metadata=dict(raw.get("metadata") or {}) if isinstance(raw.get("metadata"), dict) else {},
    )


def _normalize_effective(raw: dict[str, Any], fallback_id: str, effective: str) -> TraceRecord:
    if effective == "verdict":
        return _normalize_verdict_v1(raw, fallback_id)
    if effective == "mcp":
        return _normalize_mcp(raw, fallback_id)
    if effective == "openai":
        return _normalize_openai(raw, fallback_id)
    if effective == "anthropic":
        return _normalize_anthropic(raw, fallback_id)
    if effective == "otel":
        return _normalize_otel(raw, fallback_id)
    return _normalize_langgraph(raw, fallback_id)


def normalize_record(raw: dict[str, Any], fallback_id: str, fmt: str = "auto") -> TraceRecord:
    """Convert raw MCP JSON-RPC, OpenAI, or LangGraph tool-call logs into TraceRecord v1.0."""
    chosen = _validate_format(fmt)
    effective = detect_format(raw) if chosen == "auto" else chosen
    return _normalize_effective(raw, fallback_id, effective)


def convert_jsonl_with_report(
    src: Path,
    dst: Path,
    fmt: str = "auto",
    strict: bool = False,
) -> IngestResult:
    """Convert a JSONL log file into normalized VERDICT traces.jsonl with diagnostics."""
    chosen = _validate_format(fmt)
    text_content = src.read_text(encoding="utf-8-sig")

    parsed_rows: list[tuple[int, dict[str, Any]]] = []
    warnings: list[str] = []
    skipped = 0

    for idx, line in enumerate(text_content.splitlines(), start=1):
        text = line.strip()
        if not text:
            continue
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            msg = f"Line {idx}: invalid JSON ({exc.msg})"
            if strict:
                raise ValueError(msg) from exc
            skipped += 1
            warnings.append(msg)
            continue

        if not isinstance(payload, dict):
            msg = f"Line {idx}: expected JSON object, got {type(payload).__name__}"
            if strict:
                raise ValueError(msg)
            skipped += 1
            warnings.append(msg)
            continue

        parsed_rows.append((idx, payload))

    if skipped > 0 and not parsed_rows:
        raise ValueError(f"No valid JSONL records found in {src} ({skipped} malformed line(s))")

    # Pass 1: collect standalone out-of-order responses keyed by (trace_group, correlation_id)
    pending_rpc: dict[tuple[str, str], deque[Any]] = defaultdict(deque)
    pending_tool_outputs: dict[tuple[str, str], deque[Any]] = defaultdict(deque)
    pending_tool_names: dict[tuple[str, str], deque[Any]] = defaultdict(deque)
    pending_langgraph_runs: dict[tuple[str, str], deque[Any]] = defaultdict(deque)

    records_to_normalize: list[tuple[int, dict[str, Any], str]] = []

    for idx, raw in parsed_rows:
        row_fmt = detect_format(raw) if chosen == "auto" else chosen
        group_key = str(raw.get("trace_id") or "")

        if row_fmt == "mcp" and _is_mcp_response(raw):
            pending_rpc[(group_key, str(raw["id"]))].append(_extract_rpc_result(raw))
            continue

        if row_fmt == "openai" and _is_openai_tool_message(raw):
            result_val = raw.get("output") if raw.get("type") == "function_call_output" else raw.get("content", raw.get("result"))
            cid = raw.get("tool_call_id") or raw.get("call_id")
            if cid is not None:
                pending_tool_outputs[(group_key, str(cid))].append(result_val)
            elif raw.get("name") is not None:
                pending_tool_names[(group_key, _normalize_tool_name(raw.get("name")))].append(result_val)
            continue

        if row_fmt == "langgraph" and _is_langgraph_tool_end(raw):
            data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
            result_val = data.get("output", raw.get("output", raw.get("result")))
            pending_langgraph_runs[(group_key, str(raw["run_id"]))].append(result_val)
            continue

        if row_fmt == "anthropic" and _is_anthropic_tool_result(raw):
            content = raw.get("content", raw.get("result"))
            result_val = {"error": content, "is_error": True} if raw.get("is_error") else content
            pending_tool_outputs[(group_key, str(raw["tool_use_id"]))].append(result_val)
            continue

        records_to_normalize.append((idx, raw, row_fmt))

    # Pass 2: normalize records and attach any matching out-of-order responses
    records: list[TraceRecord] = []
    for idx, raw, row_fmt in records_to_normalize:
        record = _normalize_effective(raw, fallback_id=f"trace-{idx}", effective=row_fmt)
        group_key = str(raw.get("trace_id") or "")

        for call in record.tool_calls:
            if call.result is not None:
                continue
            cid = call.call_id
            if cid is not None:
                for store in (pending_rpc, pending_tool_outputs, pending_langgraph_runs):
                    key = (group_key, cid)
                    if store.get(key):
                        call.result = store[key].popleft()
                        break
                    fallback_key = ("", cid)
                    if group_key and store.get(fallback_key):
                        call.result = store[fallback_key].popleft()
                        break
            if call.result is None:
                name_key = (group_key, call.name)
                if pending_tool_names.get(name_key):
                    call.result = pending_tool_names[name_key].popleft()
                elif group_key and pending_tool_names.get(("", call.name)):
                    call.result = pending_tool_names[("", call.name)].popleft()

        records.append(record)

    dst.parent.mkdir(parents=True, exist_ok=True)
    body = "\n".join(r.model_dump_json() for r in records)
    dst.write_text(body + ("\n" if body else ""), encoding="utf-8")
    return IngestResult(records_written=len(records), skipped_lines=skipped, warnings=warnings)


def convert_jsonl(
    src: Path,
    dst: Path,
    fmt: str = "auto",
    strict: bool = False,
) -> int:
    """Convert a JSONL log file into VERDICT traces.jsonl and return the record count."""
    return convert_jsonl_with_report(src, dst, fmt=fmt, strict=strict).records_written
