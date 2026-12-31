# VERDICT — Deterministic CI/PR Gate for AI Agent Tool Calls & MCP Servers

Catch broken tool schemas, unauthorized tool sequences, secret/PII leaks, budget spikes, and golden baseline drift **before** merging PRs — with zero LLM/GPU calls in CI.

## Why Teams Adopt VERDICT

LLM eval suites are slow, flaky, and require API keys in CI. **VERDICT** runs deterministic policy and regression gates on your recorded agent/MCP tool traces in under a second and posts a single sticky PR comment (`<!-- verdict-ci-report -->`).

Drop this into `.github/workflows/verdict.yml`:

```yaml
name: VERDICT Agent Gate

on:
  pull_request:
  push:
    branches: [main]
  workflow_dispatch:

permissions:
  contents: read
  pull-requests: write

jobs:
  verdict:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: legendghost17/verdict-ci@v0.2.0
        with:
          traces: examples/clean_traces.jsonl
          policy: verdict.yaml
          # baseline: baseline/verdict.json  # optional golden baseline
          # comment: "true"                  # optional (default "true")
```

When a PR introduces a schema bug, skipped prerequisite, secret leak, or budget spike, the gate fails deterministically with **`exit code 1`**:

```text
## VERDICT Gate: FAIL
- Traces: **1/2** passed (50.0%)
- Findings: **5**
- `[HIGH]` `bad-1` (schema_valid): Tool 'refund_order' failed schema validation: 9000 is greater than the maximum of 500
- `[HIGH]` `bad-1` (tool_sequence): Tool 'refund_order' ran before required prerequisite 'fetch_order'
- `[CRITICAL]` `bad-1` (no_leaks): Potential secret/PII leak matched 'openai_key'
- `[MEDIUM]` `bad-1` (budget_cap): Token budget exceeded: 15000 > 12000
- `[LOW]` `bad-1` (budget_cap): Latency budget exceeded: 20000.0ms > 15000.0ms
```

## Install

```bash
pip install verdict-ci
```

## Quickstart

Evaluate traces against `verdict.yaml`:

```bash
verdict check \
  --traces examples/clean_traces.jsonl \
  --policy verdict.yaml \
  --out-json artifacts/verdict.json \
  --out-md artifacts/verdict.md
```

### Exit Codes

| Code | Meaning |
|------|---------|
| `0` | Gate passed (all traces passed policy and baseline drift checks) |
| `1` | Gate failed (blocking policy violation or baseline regression/drift) |
| `2` | Invalid input, policy, baseline, or I/O error |

## Golden Baseline Drift Protection

Snapshot a clean golden run with deterministic sorted-key JSON:

```bash
verdict check \
  --traces examples/clean_traces.jsonl \
  --policy verdict.yaml \
  --update-baseline baseline/verdict.json
```

Gate future PRs against that golden baseline:

```bash
verdict check \
  --traces traces.jsonl \
  --policy verdict.yaml \
  --baseline baseline/verdict.json \
  --out-json artifacts/verdict.json \
  --out-md artifacts/verdict.md
```

Configure percentage drift thresholds in `verdict.yaml`:

```yaml
regression:
  max_pass_rate_drop: 0.0
  fail_on_new_failures: true
  max_token_drift_pct: 25.0
  max_latency_drift_pct: 50.0
  max_tool_call_drift_pct: 25.0
  fail_on_sequence_drift: false
```

- Handles zero baseline values without division-by-zero errors.
- Keeps full backward compatibility with legacy v0.2.0 baseline JSON files.
- Missing baseline files or schema version mismatches exit cleanly with code `2`.

## Normalize Raw Logs (`verdict ingest`)

Convert raw MCP JSON-RPC, OpenAI, LangGraph, Anthropic, or OpenTelemetry/GenAI spans into VERDICT `traces.jsonl`:

```bash
verdict ingest --source raw_logs.jsonl --out traces.jsonl --format auto
```

Supported `--format` values:

- `auto` (default) — Per-line format detection, safe for mixed-format JSONL files.
- `mcp` — JSON-RPC `tools/call` requests, responses, and errors (including out-of-order `id` correlation).
- `openai` — Chat Completions `tool_calls`, legacy `function_call`, `messages[]`, and Responses API items.
- `langgraph` — `steps`/`nodes`/`updates`, `stream_mode="updates"`, and `on_tool_start`/`on_tool_end` events.
- `anthropic` — Messages API `tool_use`/`tool_result` blocks (including `is_error` and `input_tokens + output_tokens`).
- `otel` — OTLP `resourceSpans`/`scopeSpans`/`spans` and flat spans using `gen_ai.tool.*` and `tool.*` attributes.

Edge cases handled: UTF-8 BOM, blank lines, missing tool names (`unknown`), stringified JSON vs parsed dicts vs invalid JSON arguments (`_raw` preserved for leak checks), and out-of-order tool responses. Malformed JSONL lines are skipped with stderr warnings unless `--strict` is passed (`exit code 2`).

## Action Permissions & Edge Cases

- **Required permissions**: `contents: read` and `pull-requests: write` to create or update the sticky PR comment (`<!-- verdict-ci-report -->`).
- **Non-PR events & forks**: On `push`, `workflow_dispatch`, or fork PRs with read-only tokens, commenting skips or warns cleanly without failing the job.
- **Large reports**: Comments exceeding GitHub's 65,536-character limit are truncated cleanly with a note pointing to the job summary and uploaded artifacts.
- **Outputs**: `artifacts/verdict.json` (`json-report`) and `artifacts/verdict.md` (`markdown-report`).

## Built-in Checks

1. `schema_valid` — Validates tool call arguments against JSON Schema rules in `verdict.yaml` (`HIGH`).
2. `tool_sequence` — Blocks forbidden tools (`CRITICAL`) and enforces `required_before` ordering (`HIGH`).
3. `no_leaks` — Scans `final_output` and tool arguments for OpenAI keys, AWS access keys, emails, and custom regex patterns (`CRITICAL`).
4. `budget_cap` — Enforces `max_tokens` (`MEDIUM`), `max_tool_calls` (`MEDIUM`), and `max_latency_ms` (`LOW`).

## Commercial Support, Custom Policies & Enterprise CI Setup

Running production AI agents or MCP servers and want help locking down PR merges?

- **Fixed-scope CI gate & policy setup**: Custom `verdict.yaml` schemas, compliance/PII leak rules, golden baseline tuning, and GitHub Actions / GitLab CI rollout. Open an [Enterprise Setup / Custom Policy Inquiry](https://github.com/legendghost17/verdict-ci/issues/new?template=enterprise_setup.yml).
- **Custom trace adapters & priority support**: Need a native adapter for CrewAI, LlamaIndex, PydanticAI, AutoGen, or an internal log format? Request it via [Trace Adapter Request](https://github.com/legendghost17/verdict-ci/issues/new?template=adapter_request.yml) or sponsor priority development via [GitHub Sponsors](https://github.com/sponsors/legendghost17).

## License

MIT — see [LICENSE](LICENSE).
