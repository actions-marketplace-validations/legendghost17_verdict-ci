from verdict_ci.engine import run_evaluation
from verdict_ci.models import PolicyConfig, ToolCall, ToolSchemaRule, TraceRecord


def test_good_trace_passes_and_bad_trace_fails():
    policy = PolicyConfig(
        tool_schemas={
            "refund_order": ToolSchemaRule(
                json_schema={
                    "type": "object",
                    "required": ["order_id", "amount"],
                    "properties": {
                        "order_id": {"type": "string", "minLength": 3},
                        "amount": {"type": "number", "maximum": 500},
                    },
                }
            )
        }
    )
    policy.sequence.forbidden_tools = ["drop_table"]
    policy.sequence.required_before = {"refund_order": ["fetch_order"]}
    policy.budget.max_tokens = 12000

    good = TraceRecord(
        trace_id="good-1",
        final_output="Refunded.",
        tool_calls=[
            ToolCall(name="fetch_order", arguments={"order_id": "123"}),
            ToolCall(name="refund_order", arguments={"order_id": "123", "amount": 25.0}),
        ],
        tokens_total=800,
    )
    bad = TraceRecord(
        trace_id="bad-1",
        final_output="key=sk-1234567890abcdefghijklmno",
        tool_calls=[ToolCall(name="refund_order", arguments={"order_id": "999", "amount": 9000})],
        tokens_total=15000,
    )

    report = run_evaluation([good, bad], policy)
    assert report.passed is False
    assert report.passed_traces == 1
    assert report.failed_traces == 1