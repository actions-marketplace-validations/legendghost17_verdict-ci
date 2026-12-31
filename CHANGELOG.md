# Changelog

## v0.3.0
- **Golden baseline drift protection**:
  - Added `verdict check --update-baseline <path>` to record golden run metrics (`total_tool_calls`, `total_tokens`, `total_latency_ms`, `tool_sequence_signature`) with deterministic sorted-key JSON output (`json_reporter.py`).
  - Added configurable regression drift thresholds in `verdict.yaml`: `max_token_drift_pct`, `max_latency_drift_pct`, `max_tool_call_drift_pct`, and `fail_on_sequence_drift`.
  - Added a `### Baseline Drift` Markdown table in `artifacts/verdict.md` and `drift_metrics` in `artifacts/verdict.json`.
  - Safely handles zero baseline values (no `ZeroDivisionError`), legacy v0.2.0 baseline files (optional metric fields), missing baselines (`exit code 2`), and schema version mismatches (`exit code 2`).
- **New trace adapters (`verdict ingest`)**:
  - Added `--format anthropic` (Messages API `tool_use` / `tool_result` blocks, `is_error`, out-of-order correlation, and `input_tokens + output_tokens` totals) and `--format otel` (OTLP `resourceSpans` / `scopeSpans` / `spans` and flat spans using `gen_ai.tool.*` and `tool.*` conventions with typed OTLP attribute decoding and nanosecond duration calculation).
  - Updated `auto` detection to recognize Anthropic and OpenTelemetry records alongside MCP, OpenAI, and LangGraph.
- **Growth, community & release automation**:
  - Added `.github/FUNDING.yml`, structured issue templates (`bug_report.yml`, `adapter_request.yml`, `enterprise_setup.yml`), and `.github/workflows/publish.yml` for tag-triggered PyPI OIDC Trusted Publishing and automated GitHub Releases.
  - Added `docs/LAUNCH_KIT.md` with ready-to-paste launch posts and expanded `README.md` with **Why Teams Adopt VERDICT** and **Commercial Support, Custom Policies & Enterprise CI Setup**.

## v0.2.0
- **GitHub Action hardening (`action.yml`)**: Added Marketplace branding (`shield` / `green`), declared `json-report` and `markdown-report` outputs, passed inputs safely via environment variables, appended reports to `$GITHUB_STEP_SUMMARY`, and added an optional guarded sticky PR comment step (`actions/github-script@v7`, marker `<!-- verdict-ci-report -->`) with length truncation, pagination, non-PR skipping, and graceful 403/404 handling for restricted/fork tokens.
- **Trace adapters & CLI (`verdict ingest`)**: Added `--format auto|mcp|openai|langgraph` (default `auto`) and `--strict`. Handles MCP JSON-RPC requests/responses/errors, OpenAI `tool_calls` / legacy `function_call` / `choices` / Responses API items, and LangGraph `steps` / `nodes` / `updates` / `on_tool_start` + `on_tool_end` events. Safely handles UTF-8 BOM, blank lines, malformed JSONL lines, missing tool names, stringified vs parsed vs invalid JSON arguments, out-of-order tool responses, and mixed-format files in `auto` mode.
- **Engine, loader & check fixes**:
  - Fixed `ToolSequenceCheck` to track each tool's *first* occurrence instead of its last occurrence.
  - Added floating-point epsilon tolerance and deduplicated/sorted `newly_failed` IDs in baseline drift checks.
  - Validated leak regexes and JSON schemas in `PolicyConfig` and `Report.pass_rate` bounds so invalid configs and mismatched baselines reliably return exit code `2`.
  - Updated `loader.py` to read UTF-8 BOM files and reject non-mapping YAML policies and non-object JSONL rows with clear line-numbered errors.
  - Implemented `verdict_ci.registry` for deterministic built-in check lookup and added truncation notices in Markdown reports beyond 25 findings.
- **Docs & tests**: Repaired UTF-8 formatting in `README.md` and `CHANGELOG.md`, added PR gate workflow permissions, and expanded test coverage across engine, adapters, CLI exit codes, and action/workflow YAML.

## v0.1.0
- Deterministic evaluation engine (`schema_valid`, `tool_sequence`, `no_leaks`, `budget_cap`) with JSON and Markdown reporters.
- CLI commands: `verdict check` and `verdict ingest` for MCP JSON-RPC / OpenAI-style log normalization.
- Composite GitHub Action (`action.yml`) and PR gate workflow with exit codes `0`, `1`, and `2`.
- Published to PyPI as `verdict-ci`.
