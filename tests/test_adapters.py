from __future__ import annotations

import json
from pathlib import Path

import pytest

from verdict_ci.adapters import convert_jsonl, convert_jsonl_with_report, detect_format, normalize_record
from verdict_ci.loader import load_traces


def test_mcp_single_call_and_out_of_order_response(tmp_path: Path):
    src = tmp_path / "mcp.jsonl"
    dst = tmp_path / "out.jsonl"
    lines = [
        "",
        json.dumps({"jsonrpc": "2.0", "id": 7, "result": {"status": "found"}}),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {"name": "fetch_order", "arguments": '{"order_id": "A1"}'},
            }
        ),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 8,
                "method": "tools/call",
                "params": {"arguments": {"x": 1}},
                "error": {"code": -32000, "message": "boom"},
            }
        ),
    ]
    src.write_bytes(b"\xef\xbb\xbf" + "\n".join(lines).encode("utf-8"))

    count = convert_jsonl(src, dst, fmt="mcp")
    assert count == 2

    records = load_traces(dst)
    assert records[0].tool_calls[0].name == "fetch_order"
    assert records[0].tool_calls[0].arguments == {"order_id": "A1"}
    assert records[0].tool_calls[0].result == {"status": "found"}
    assert records[1].tool_calls[0].name == "unknown"
    assert records[1].tool_calls[0].result == {"error": {"code": -32000, "message": "boom"}}


def test_mcp_events_out_of_order_and_invalid_json_args():
    raw = {
        "trace_id": "mcp-evt",
        "events": [
            {"jsonrpc": "2.0", "id": "r1", "result": "ok"},
            {
                "jsonrpc": "2.0",
                "id": "r1",
                "method": "tools/call",
                "params": {"name": "search", "arguments": "{not-json sk-1234567890abcdefghijklmno"},
            },
        ],
    }
    rec = normalize_record(raw, fallback_id="fb", fmt="mcp")
    assert len(rec.tool_calls) == 1
    assert rec.tool_calls[0].result == "ok"
    assert "_raw" in rec.tool_calls[0].arguments
    assert "sk-1234567890abcdefghijklmno" in rec.tool_calls[0].arguments["_raw"]


def test_openai_tool_calls_legacy_function_call_and_out_of_order_tool_msg():
    raw = {
        "trace_id": "oai-1",
        "usage": {"total_tokens": 420},
        "messages": [
            {"role": "user", "content": "Refund order 42"},
            {"role": "tool", "tool_call_id": "call_1", "content": '{"ok": true}'},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "fetch_order", "arguments": '{"order_id": "42"}'},
                    }
                ],
            },
            {
                "role": "assistant",
                "content": "Refunded.",
                "function_call": {"name": "refund_order", "arguments": {"order_id": "42", "amount": 10}},
            },
        ],
    }
    assert detect_format(raw) == "openai"
    rec = normalize_record(raw, fallback_id="fb", fmt="auto")
    assert rec.prompt == "Refund order 42"
    assert rec.final_output == "Refunded."
    assert rec.tokens_total == 420
    assert len(rec.tool_calls) == 2
    assert rec.tool_calls[0].name == "fetch_order"
    assert rec.tool_calls[0].result == '{"ok": true}'
    assert rec.tool_calls[1].name == "refund_order"
    assert rec.tool_calls[1].arguments == {"order_id": "42", "amount": 10}


def test_openai_choices_and_responses_api_and_standalone_function_obj():
    chat = {
        "id": "chatcmpl-1",
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": "Done",
                    "tool_calls": [
                        {"id": "c1", "function": {"name": "ping", "arguments": ""}},
                    ],
                }
            }
        ],
    }
    rec = normalize_record(chat, fallback_id="fb", fmt="openai")
    assert rec.trace_id == "chatcmpl-1"
    assert rec.tool_calls[0].name == "ping"
    assert rec.tool_calls[0].arguments == {}

    resp_api = {
        "id": "resp-1",
        "output": [
            {"type": "function_call_output", "call_id": "fc1", "output": "pong"},
            {"type": "function_call", "call_id": "fc1", "name": "ping", "arguments": '{"n": 1}'},
        ],
    }
    rec2 = normalize_record(resp_api, fallback_id="fb", fmt="openai")
    assert rec2.tool_calls[0].result == "pong"
    assert rec2.tool_calls[0].arguments == {"n": 1}

    standalone = {"id": "tc1", "type": "function", "function": {"name": "echo", "arguments": '{"a": 1}'}}
    assert detect_format(standalone) == "openai"
    rec3 = normalize_record(standalone, fallback_id="fb", fmt="auto")
    assert rec3.tool_calls[0].name == "echo"


def test_langgraph_steps_stream_updates_and_events(tmp_path: Path):
    raw_steps = {
        "thread_id": "lg-1",
        "steps": [
            {"node": "agent", "tool_calls": [{"id": "c1", "name": "fetch_order", "arguments": {"id": "1"}}]},
            {"node": "tools", "tool_call_id": "c1", "name": "fetch_order", "output": {"price": 20}},
            {"node": "agent", "output": "Complete."},
        ],
    }
    assert detect_format(raw_steps) == "langgraph"
    rec = normalize_record(raw_steps, fallback_id="fb", fmt="langgraph")
    assert rec.trace_id == "lg-1"
    assert rec.final_output == "Complete."
    assert rec.tool_calls[0].name == "fetch_order"
    assert rec.tool_calls[0].result == {"price": 20}

    # Nested stream_mode="updates" shape
    raw_updates = {
        "trace_id": "lg-2",
        "updates": [
            {"agent": {"messages": [{"role": "human", "content": "hi"}]}},
            {"tools": {"messages": [{"type": "tool", "tool_call_id": "c9", "name": "lookup", "content": "ok"}]}},
            {
                "agent": {
                    "messages": [
                        {
                            "type": "ai",
                            "content": "Found it.",
                            "tool_calls": [{"id": "c9", "name": "lookup", "args": {"q": "x"}}],
                        }
                    ]
                }
            },
        ],
    }
    rec2 = normalize_record(raw_updates, fallback_id="fb", fmt="auto")
    assert rec2.prompt == "hi"
    assert rec2.final_output == "Found it."
    assert rec2.tool_calls[0].result == "ok"

    # Out-of-order on_tool_end / on_tool_start across JSONL lines
    src = tmp_path / "lg_events.jsonl"
    dst = tmp_path / "lg_out.jsonl"
    src.write_text(
        "\n".join(
            [
                json.dumps({"event": "on_tool_end", "run_id": "r1", "name": "calc", "data": {"output": 42}}),
                json.dumps({"event": "on_tool_start", "run_id": "r1", "name": "calc", "data": {"input": {"a": 6}}}),
            ]
        ),
        encoding="utf-8",
    )
    assert convert_jsonl(src, dst, fmt="auto") == 1
    out = load_traces(dst)
    assert out[0].tool_calls[0].name == "calc"
    assert out[0].tool_calls[0].arguments == {"a": 6}
    assert out[0].tool_calls[0].result == 42


def test_mixed_format_auto_mode_and_malformed_lines(tmp_path: Path):
    src = tmp_path / "mixed.jsonl"
    dst = tmp_path / "out.jsonl"
    src.write_text(
        "\n".join(
            [
                "   ",
                json.dumps({"schema_version": "1.0", "trace_id": "v1", "tool_calls": [{"name": "a", "arguments": {}}]}),
                "{bad json line",
                json.dumps([1, 2, 3]),
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "b", "arguments": {}}}),
                json.dumps({"role": "assistant", "function_call": {"name": "c", "arguments": "{}"}}),
                json.dumps({"node": "tools", "tool": "d", "args": {"k": "v"}}),
            ]
        ),
        encoding="utf-8",
    )

    res = convert_jsonl_with_report(src, dst, fmt="auto", strict=False)
    assert res.records_written == 4
    assert res.skipped_lines == 2
    assert len(res.warnings) == 2

    records = load_traces(dst)
    assert [r.tool_calls[0].name for r in records] == ["a", "b", "c", "d"]

    with pytest.raises(ValueError):
        convert_jsonl_with_report(src, dst, fmt="auto", strict=True)


def test_all_malformed_file_and_invalid_format_raise(tmp_path: Path):
    src = tmp_path / "corrupt.jsonl"
    dst = tmp_path / "out.jsonl"
    src.write_text("not json\nstill not json\n", encoding="utf-8")

    with pytest.raises(ValueError, match="No valid JSONL records"):
        convert_jsonl_with_report(src, dst, fmt="auto")

    with pytest.raises(ValueError, match="Unsupported format"):
        normalize_record({}, fallback_id="x", fmt="xml")


def test_empty_file_writes_empty_output(tmp_path: Path):
    src = tmp_path / "empty.jsonl"
    dst = tmp_path / "out.jsonl"
    src.write_text("\n  \n", encoding="utf-8")

    res = convert_jsonl_with_report(src, dst)
    assert res.records_written == 0
    assert dst.read_text(encoding="utf-8") == ""


def test_anthropic_messages_blocks_and_out_of_order_tool_result(tmp_path: Path):
    raw = {
        "id": "msg_01",
        "stop_reason": "tool_use",
        "usage": {"input_tokens": 120, "output_tokens": 80},
        "messages": [
            {"role": "user", "content": [{"type": "text", "text": "Fetch order 99"}]},
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "toolu_1",
                        "content": "permission denied",
                        "is_error": True,
                    }
                ],
            },
            {
                "role": "assistant",
                "content": [
                    {"type": "tool_use", "id": "toolu_1", "name": "fetch_order", "input": {"order_id": "99"}},
                    {"type": "text", "text": "Unable to fetch order."},
                ],
            },
        ],
    }
    assert detect_format(raw) == "anthropic"
    rec = normalize_record(raw, fallback_id="fb", fmt="auto")
    assert rec.trace_id == "msg_01"
    assert rec.prompt == "Fetch order 99"
    assert rec.final_output == "Unable to fetch order."
    assert rec.tokens_total == 200
    assert len(rec.tool_calls) == 1
    assert rec.tool_calls[0].name == "fetch_order"
    assert rec.tool_calls[0].arguments == {"order_id": "99"}
    assert rec.tool_calls[0].result == {"error": "permission denied", "is_error": True}

    # Standalone JSONL out-of-order tool_result / tool_use
    src = tmp_path / "anth.jsonl"
    dst = tmp_path / "anth_out.jsonl"
    src.write_text(
        "\n".join(
            [
                json.dumps({"type": "tool_result", "tool_use_id": "tu_9", "content": {"ok": True}}),
                json.dumps({"type": "tool_use", "id": "tu_9", "name": "ping", "input": {"x": 1}}),
            ]
        ),
        encoding="utf-8",
    )
    assert convert_jsonl(src, dst, fmt="anthropic") == 1
    out = load_traces(dst)
    assert out[0].tool_calls[0].name == "ping"
    assert out[0].tool_calls[0].result == {"ok": True}


def test_otel_otlp_envelope_and_flat_span():
    otlp = {
        "resourceSpans": [
            {
                "scopeSpans": [
                    {
                        "spans": [
                            {
                                "traceId": "4bf92f3577b34da6a3ce929d0e0e4736",
                                "spanId": "00f067aa0ba902b7",
                                "name": "execute_tool refund_order",
                                "startTimeUnixNano": "1000000000",
                                "endTimeUnixNano": "1250000000",
                                "attributes": [
                                    {"key": "gen_ai.tool.name", "value": {"stringValue": "refund_order"}},
                                    {"key": "gen_ai.tool.call.id", "value": {"stringValue": "call_otel_1"}},
                                    {
                                        "key": "gen_ai.tool.call.arguments",
                                        "value": {"stringValue": '{"order_id":"123","amount":25}'},
                                    },
                                    {"key": "gen_ai.tool.call.result", "value": {"stringValue": "refunded"}},
                                    {"key": "gen_ai.usage.input_tokens", "value": {"intValue": "150"}},
                                    {"key": "gen_ai.usage.output_tokens", "value": {"intValue": "50"}},
                                    {"key": "gen_ai.prompt", "value": {"stringValue": "Refund 123"}},
                                    {"key": "gen_ai.completion", "value": {"stringValue": "Done."}},
                                ],
                            }
                        ]
                    }
                ]
            }
        ]
    }
    assert detect_format(otlp) == "otel"
    rec = normalize_record(otlp, fallback_id="fb", fmt="auto")
    assert rec.trace_id == "4bf92f3577b34da6a3ce929d0e0e4736"
    assert rec.prompt == "Refund 123"
    assert rec.final_output == "Done."
    assert rec.tokens_total == 200
    assert rec.latency_ms == pytest.approx(250.0)
    assert len(rec.tool_calls) == 1
    assert rec.tool_calls[0].name == "refund_order"
    assert rec.tool_calls[0].call_id == "call_otel_1"
    assert rec.tool_calls[0].arguments == {"order_id": "123", "amount": 25}
    assert rec.tool_calls[0].result == "refunded"

    flat = {
        "trace_id": "otel-flat",
        "spanId": "sp-1",
        "name": "tool.fetch_order",
        "duration_ms": 42.5,
        "attributes": {
            "tool.name": "fetch_order",
            "tool.input": {"order_id": "123"},
            "tool.output": {"status": "paid"},
            "llm.token_count.total": 90,
        },
    }
    assert detect_format(flat) == "otel"
    rec2 = normalize_record(flat, fallback_id="fb", fmt="otel")
    assert rec2.tokens_total == 90
    assert rec2.latency_ms == pytest.approx(42.5)
    assert rec2.tool_calls[0].name == "fetch_order"
    assert rec2.tool_calls[0].arguments == {"order_id": "123"}
    assert rec2.tool_calls[0].result == {"status": "paid"}
