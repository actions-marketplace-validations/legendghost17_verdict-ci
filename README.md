# VERDICT — Deterministic CI/PR Gate for AI Agent Tool Calls & MCP Servers

Catch broken tool schemas, unauthorized tool sequences, secret/PII leaks, budget spikes, and regressions **before** merging PRs — with zero LLM/GPU calls in CI.

## Install

```bash
pip install verdict-ci
```

## Quickstart

Evaluate existing traces against `verdict.yaml`:

```bash
verdict check \
  --traces examples/clean_traces.jsonl \
  --policy verdict.yaml \
  --out-json artifacts/verdict.json \
  --out-md artifacts/verdict.md
```

Sample failure output (`exit code 1`):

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

### Exit Codes

| Code | Meaning |
|------|---------|
| `0` | Gate passed (all traces passed policy and baseline checks) |
| `1` | Gate failed (blocking policy violation or regression vs baseline) |
| `2` | Invalid input, policy, baseline, or I/O error |

## Normalize Raw Logs (`verdict ingest`)

Convert raw MCP JSON-RPC, OpenAI (`tool_calls`, legacy `function_call`, Responses API), or LangGraph (`steps`, `nodes`, `updates`, `on_tool_start`/`on_tool_end`) logs into VERDICT `traces.jsonl`:

```bash
verdict ingest --source raw_logs.jsonl --out traces.jsonl --format auto
```

Supported `--format` values: `auto` (default), `mcp`, `openai`, `langgraph`.

- Handles UTF-8 BOM, blank lines, missing tool names (`unknown`), stringified JSON arguments vs parsed dicts, out-of-order tool responses, and mixed-format files in `auto` mode.
- Malformed JSONL lines are skipped with warnings on stderr unless `--strict` is passed (which exits with code `2`). Completely unreadable/corrupt files exit with code `2`.

## GitHub Action PR Gate

Add this workflow to `.github/workflows/verdict.yml` to gate PRs and post/update a single sticky report comment (`<!-- verdict-ci-report -->`):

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
          # baseline: baseline/verdict.json  # optional
          # comment: "true"                  # optional (default "true")
```

### Action Permissions & Edge Cases

- **Required permissions**: `contents: read` and `pull-requests: write` to create or update the sticky PR comment.
- **Non-PR events & forks**: On `push`, `workflow_dispatch`, or fork PRs with read-only tokens, the action skips or logs a warning without failing the job.
- **Large reports**: Comments exceeding GitHub's 65,536-character limit are truncated cleanly with a note pointing to the job summary and `artifacts/verdict.md` / `artifacts/verdict.json`.
- **Outputs**: `artifacts/verdict.json` (`json-report`) and `artifacts/verdict.md` (`markdown-report`).

## Built-in Checks

1. `schema_valid` — Validates tool call arguments against JSON Schema rules in `verdict.yaml` (`HIGH`).
2. `tool_sequence` — Blocks forbidden tools (`CRITICAL`) and enforces `required_before` ordering (`HIGH`).
3. `no_leaks` — Scans `final_output` and tool arguments for OpenAI keys, AWS access keys, emails, and custom regex patterns (`CRITICAL`).
4. `budget_cap` — Enforces `max_tokens` (`MEDIUM`), `max_tool_calls` (`MEDIUM`), and `max_latency_ms` (`LOW`).

## License

MIT — see [LICENSE](LICENSE).
