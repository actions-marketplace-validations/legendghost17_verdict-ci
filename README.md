# VERDICT — Deterministic CI/PR Gate for AI Agent Tool Calls & MCP Servers

Catch broken tool schemas, unauthorized tool sequences, secret/PII leaks, budget spikes, and prompt regressions **before** merging PRs—with zero LLM/GPU calls in CI.

## Quickstart

```bash
pip install -e .
verdict check --traces examples/traces.jsonl --policy verdict.yaml