# VERDICT Launch Distribution Kit

Ready-to-paste posts built from real `verdict-ci` v0.2.0 CLI output and GitHub Action behavior. Update the version tag (`v0.2.0` -> `v0.3.0`) after tagging the next release.

---

## 1. Hacker News (`Show HN`)

**Title:** `Show HN: VERDICT – Deterministic CI/PR gate for AI agent tool calls and MCP servers`

**Body:**
```text
Hi HN,

I built VERDICT (`pip install verdict-ci`), a small Python CLI + composite GitHub Action that gates PRs on recorded AI agent tool traces and MCP logs—with zero LLM/GPU calls in CI.

Most agent eval setups need API keys, cost money per PR, and still flake on prompt wording. What actually broke things for us before merge were deterministic bugs:
- tool arguments violating JSON Schema (e.g. refunding $9000 when max is $500)
- skipping a required prerequisite tool (`refund_order` before `fetch_order`) or calling a forbidden tool
- leaking API keys, AWS keys, or emails in final outputs or tool arguments
- silent token, tool-call loop, or latency spikes

Running `verdict check --traces examples/traces.jsonl --policy verdict.yaml` exits with `1` and posts/updates one sticky PR comment (`<!-- verdict-ci-report -->`):

## VERDICT Gate: FAIL
- Traces: **1/2** passed (50.0%)
- Findings: **5**
- `[HIGH]` `bad-1` (schema_valid): Tool 'refund_order' failed schema validation: 9000 is greater than the maximum of 500
- `[HIGH]` `bad-1` (tool_sequence): Tool 'refund_order' ran before required prerequisite 'fetch_order'
- `[CRITICAL]` `bad-1` (no_leaks): Potential secret/PII leak matched 'openai_key'
- `[MEDIUM]` `bad-1` (budget_cap): Token budget exceeded: 15000 > 12000
- `[LOW]` `bad-1` (budget_cap): Latency budget exceeded: 20000.0ms > 15000.0ms

`verdict ingest --format auto` normalizes MCP JSON-RPC, OpenAI (`tool_calls`, legacy `function_call`, Responses API), LangGraph, Anthropic (`tool_use`/`tool_result`), and OpenTelemetry GenAI spans—handling out-of-order responses, UTF-8 BOM, stringified args, and malformed lines.

Exit codes are strictly `0` (pass), `1` (policy/regression fail), and `2` (invalid config/trace/IO).

Repo: https://github.com/legendghost17/verdict-ci
PyPI: https://pypi.org/project/verdict-ci/

Curious what trace formats or policy rules you'd want blocked in CI first—happy to take feedback or add adapters.
```

---

## 2. Reddit (`r/AI_Agents`)

**Title:** `I got tired of flaky LLM evals in CI, so I built a deterministic PR gate for agent tool calls & MCP servers (zero API keys needed)`

**Body:**
```text
If you ship tool-calling agents or MCP servers, most scary PR regressions aren't "tone got 3% worse"—they're deterministic failures:

- Tool args drifting outside JSON Schema (`amount: 9000` when policy allows max `500`)
- Skipping prerequisite tools (`refund_order` without calling `fetch_order` first) or invoking forbidden tools
- Secrets/PII leaking into `final_output` or tool arguments
- Sudden token / tool-call / latency drift against a golden baseline

I released **VERDICT** (`pip install verdict-ci`, MIT licensed) to run those checks deterministically in <1s with zero LLM calls in CI.

Here's the GitHub Action snippet:

```yaml
permissions:
  contents: read
  pull-requests: write

steps:
  - uses: actions/checkout@v4
  - uses: legendghost17/verdict-ci@v0.2.0
    with:
      traces: examples/clean_traces.jsonl
      policy: verdict.yaml
```

On failure (`exit code 1`), it posts/updates a single sticky PR comment:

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

It also ships `verdict ingest` to normalize MCP JSON-RPC, OpenAI, LangGraph, Anthropic, and OpenTelemetry spans into a single schema.

GitHub: https://github.com/legendghost17/verdict-ci
PyPI: https://pypi.org/project/verdict-ci/

What frameworks or trace shapes are you all logging in prod? I'm adding adapters based on real redacted logs.
```

---

## 3. Reddit (`r/LocalLLaMA`)

**Title:** `Open-source deterministic CI gate for tool-calling agents & MCP logs (zero GPU/LLM calls in CI)`

**Body:**
```text
Built a lightweight MIT-licensed tool called **VERDICT** for anyone testing local models / MCP tool-calling pipelines in CI without spinning up a GPU runner or calling an external judge model.

You record your tool traces once (from MCP JSON-RPC, OpenAI-compatible servers like vLLM/Ollama/llama.cpp, LangGraph, Anthropic, or OpenTelemetry spans), normalize them with `verdict ingest`, and gate PRs with `verdict check`:

```bash
pip install verdict-ci
verdict check --traces examples/traces.jsonl --policy verdict.yaml
```

Sample output (`exit code 1`):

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

Local models are especially prone to occasional malformed tool args, extra tool-call loops, or calling tools out of order after a prompt/quantization tweak—this catches those deterministically before merge.

Repo: https://github.com/legendghost17/verdict-ci
PyPI: https://pypi.org/project/verdict-ci/
```

---

## 4. GitHub Discussions Announcement

**Category:** `Announcements`  
**Title:** `Welcome to VERDICT — Share your trace formats & policy rules`

**Body:**
```markdown
VERDICT is a deterministic CI/PR regression gate for AI agent tool calls and MCP servers (`pip install verdict-ci`).

### Start in 60 seconds
```bash
pip install verdict-ci
verdict check --traces examples/clean_traces.jsonl --policy verdict.yaml
```

Or drop `legendghost17/verdict-ci@v0.2.0` into `.github/workflows/verdict.yml` with `contents: read` and `pull-requests: write` to get a sticky PR comment on every pull request.

### How to help shape the roadmap
- **Need a trace adapter** (CrewAI, LlamaIndex, PydanticAI, AutoGen, custom)? Open a [Trace Adapter Request](https://github.com/legendghost17/verdict-ci/issues/new?template=adapter_request.yml) with 1–3 redacted lines.
- **Want custom policies or fixed-scope CI setup** for your team? Use the [Enterprise Setup / Custom Policy Inquiry](https://github.com/legendghost17/verdict-ci/issues/new?template=enterprise_setup.yml) form.
- **Share below**: What's the #1 tool-call regression that actually bit your team in production?
```
