from __future__ import annotations

from pathlib import Path
import typer
from pydantic import ValidationError
import yaml

from verdict_ci.engine import run_evaluation
from verdict_ci.exit_codes import ExitCode
from verdict_ci.loader import load_policy, load_report, load_traces
from verdict_ci.reporters.markdown_reporter import render_markdown
from verdict_ci.adapters import convert_jsonl
app = typer.Typer(no_args_is_help=True)


@app.callback()
def main() -> None:
    """VERDICT deterministic CI/PR gate for AI agent tool calls and MCP servers."""


@app.command("check")
def check(
    traces: Path = typer.Option(..., "--traces", exists=True, dir_okay=False),
    policy: Path = typer.Option(Path("verdict.yaml"), "--policy", exists=True, dir_okay=False),
    baseline: Path | None = typer.Option(None, "--baseline", exists=True, dir_okay=False),
    out_json: Path | None = typer.Option(None, "--out-json"),
    out_md: Path | None = typer.Option(None, "--out-md"),
) -> None:
    try:
        cfg = load_policy(policy)
        records = load_traces(traces)
        base_report = load_report(baseline) if baseline else None
    except (ValidationError, yaml.YAMLError, ValueError, OSError) as exc:
        typer.echo(f"Config/trace error: {exc}", err=True)
        raise typer.Exit(code=int(ExitCode.CONFIG_OR_IO_ERROR))

    report = run_evaluation(records, cfg, baseline=base_report)

    if out_json:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    md = render_markdown(report)
    if out_md:
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(md, encoding="utf-8")

    typer.echo(md)
    raise typer.Exit(code=int(ExitCode.PASS if report.passed else ExitCode.GATE_FAILED))
@app.command("ingest")
def ingest(
    source: Path = typer.Option(..., "--source", exists=True, dir_okay=False),
    out: Path = typer.Option(..., "--out"),
) -> None:
    """Normalize raw MCP JSON-RPC or agent tool-call logs into VERDICT traces.jsonl."""
    try:
        count = convert_jsonl(source, out)
    except (ValueError, OSError) as exc:
        typer.echo(f"Ingest error: {exc}", err=True)
        raise typer.Exit(code=int(ExitCode.CONFIG_OR_IO_ERROR))
    typer.echo(f"Normalized {count} trace(s) -> {out}")