from __future__ import annotations

import re
from pathlib import Path

import jsonschema
import typer
import yaml
from pydantic import ValidationError

from verdict_ci.adapters import convert_jsonl_with_report
from verdict_ci.engine import run_evaluation
from verdict_ci.exit_codes import ExitCode
from verdict_ci.loader import load_policy, load_report, load_traces
from verdict_ci.reporters.json_reporter import render_json
from verdict_ci.reporters.markdown_reporter import render_markdown

app = typer.Typer(no_args_is_help=True)


@app.callback()
def main() -> None:
    """VERDICT deterministic CI/PR gate for AI agent tool calls and MCP servers."""


@app.command("check")
def check(
    traces: Path = typer.Option(..., "--traces", exists=True, dir_okay=False),
    policy: Path = typer.Option(Path("verdict.yaml"), "--policy", exists=True, dir_okay=False),
    baseline: Path | None = typer.Option(None, "--baseline", exists=True, dir_okay=False),
    update_baseline: Path | None = typer.Option(
        None,
        "--update-baseline",
        dir_okay=False,
        help="Write golden baseline report JSON (deterministic sorted keys) to this path.",
    ),
    out_json: Path | None = typer.Option(None, "--out-json"),
    out_md: Path | None = typer.Option(None, "--out-md"),
) -> None:
    """Evaluate agent traces against a VERDICT policy and optional golden baseline."""
    try:
        cfg = load_policy(policy)
        records = load_traces(traces)
        base_report = load_report(baseline) if baseline else None
        report = run_evaluation(records, cfg, baseline=base_report)
    except (ValidationError, yaml.YAMLError, jsonschema.SchemaError, re.error, ValueError, OSError) as exc:
        typer.echo(f"Config/trace error: {exc}", err=True)
        raise typer.Exit(code=int(ExitCode.CONFIG_OR_IO_ERROR))

    rendered_json = render_json(report, indent=2) + "\n"

    if update_baseline:
        try:
            update_baseline.parent.mkdir(parents=True, exist_ok=True)
            update_baseline.write_text(rendered_json, encoding="utf-8")
        except OSError as exc:
            typer.echo(f"Baseline write error: {exc}", err=True)
            raise typer.Exit(code=int(ExitCode.CONFIG_OR_IO_ERROR))

    if out_json:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(rendered_json, encoding="utf-8")

    md = render_markdown(report)
    if out_md:
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(md, encoding="utf-8")

    typer.echo(md.rstrip("\n"))
    raise typer.Exit(code=int(ExitCode.PASS if report.passed else ExitCode.GATE_FAILED))


@app.command("ingest")
def ingest(
    source: Path = typer.Option(..., "--source", exists=True, dir_okay=False),
    out: Path = typer.Option(..., "--out"),
    fmt: str = typer.Option(
        "auto",
        "--format",
        help="Input log format: auto, mcp, openai, langgraph, anthropic, or otel.",
    ),
    strict: bool = typer.Option(
        False,
        "--strict",
        help="Fail with exit code 2 on the first malformed JSONL line.",
    ),
) -> None:
    """Normalize raw MCP, OpenAI, LangGraph, Anthropic, or OpenTelemetry logs into VERDICT traces.jsonl."""
    try:
        result = convert_jsonl_with_report(source, out, fmt=fmt, strict=strict)
    except (ValidationError, ValueError, OSError) as exc:
        typer.echo(f"Ingest error: {exc}", err=True)
        raise typer.Exit(code=int(ExitCode.CONFIG_OR_IO_ERROR))

    for warning in result.warnings:
        typer.echo(f"Warning: {warning}", err=True)

    summary = f"Normalized {result.records_written} trace(s) -> {out}"
    if result.skipped_lines:
        summary += f" (skipped {result.skipped_lines} malformed line(s))"
    typer.echo(summary)
