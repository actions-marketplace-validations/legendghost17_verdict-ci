from __future__ import annotations

import json
from pathlib import Path

import yaml
from typer.testing import CliRunner

from verdict_ci.cli import app

runner = CliRunner()
REPO_ROOT = Path(__file__).resolve().parent.parent


def test_cli_check_exit_code_0_and_artifacts(tmp_path: Path):
    out_json = tmp_path / "artifacts" / "verdict.json"
    out_md = tmp_path / "artifacts" / "verdict.md"
    result = runner.invoke(
        app,
        [
            "check",
            "--traces",
            str(REPO_ROOT / "examples" / "clean_traces.jsonl"),
            "--policy",
            str(REPO_ROOT / "verdict.yaml"),
            "--out-json",
            str(out_json),
            "--out-md",
            str(out_md),
        ],
    )
    assert result.exit_code == 0
    assert "VERDICT Gate: PASS" in result.output
    assert out_json.exists()
    assert out_md.exists()
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["passed"] is True
    assert payload["schema_version"] == "1.0"


def test_cli_check_exit_code_1_on_policy_failure():
    result = runner.invoke(
        app,
        [
            "check",
            "--traces",
            str(REPO_ROOT / "examples" / "traces.jsonl"),
            "--policy",
            str(REPO_ROOT / "verdict.yaml"),
        ],
    )
    assert result.exit_code == 1
    assert "VERDICT Gate: FAIL" in result.output
    assert "openai_key" in result.output


def test_cli_check_exit_code_2_on_invalid_inputs(tmp_path: Path):
    # Invalid policy YAML mapping (list instead of dict)
    bad_policy = tmp_path / "bad_policy.yaml"
    bad_policy.write_text("- not\n- a\n- mapping\n", encoding="utf-8")
    r1 = runner.invoke(
        app,
        ["check", "--traces", str(REPO_ROOT / "examples" / "clean_traces.jsonl"), "--policy", str(bad_policy)],
    )
    assert r1.exit_code == 2

    # Invalid regex in leak policy
    bad_regex_policy = tmp_path / "bad_regex.yaml"
    bad_regex_policy.write_text('schema_version: "1.0"\nleaks:\n  patterns:\n    broken: "[unclosed"\n', encoding="utf-8")
    r2 = runner.invoke(
        app,
        ["check", "--traces", str(REPO_ROOT / "examples" / "clean_traces.jsonl"), "--policy", str(bad_regex_policy)],
    )
    assert r2.exit_code == 2

    # Invalid JSON schema in tool_schemas
    bad_schema_policy = tmp_path / "bad_schema.yaml"
    bad_schema_policy.write_text(
        'schema_version: "1.0"\ntool_schemas:\n  foo:\n    json_schema:\n      type: not-a-real-type\n',
        encoding="utf-8",
    )
    r2b = runner.invoke(
        app,
        ["check", "--traces", str(REPO_ROOT / "examples" / "clean_traces.jsonl"), "--policy", str(bad_schema_policy)],
    )
    assert r2b.exit_code == 2

    # Malformed trace JSONL
    bad_traces = tmp_path / "bad_traces.jsonl"
    bad_traces.write_text("{oops\n", encoding="utf-8")
    r3 = runner.invoke(
        app,
        ["check", "--traces", str(bad_traces), "--policy", str(REPO_ROOT / "verdict.yaml")],
    )
    assert r3.exit_code == 2

    # Baseline schema mismatch
    bad_baseline = tmp_path / "bad_baseline.json"
    bad_baseline.write_text(json.dumps({"schema_version": "2.0", "passed": True}), encoding="utf-8")
    r4 = runner.invoke(
        app,
        [
            "check",
            "--traces",
            str(REPO_ROOT / "examples" / "clean_traces.jsonl"),
            "--policy",
            str(REPO_ROOT / "verdict.yaml"),
            "--baseline",
            str(bad_baseline),
        ],
    )
    assert r4.exit_code == 2

    # Missing baseline file
    r5 = runner.invoke(
        app,
        [
            "check",
            "--traces",
            str(REPO_ROOT / "examples" / "clean_traces.jsonl"),
            "--policy",
            str(REPO_ROOT / "verdict.yaml"),
            "--baseline",
            str(tmp_path / "missing.json"),
        ],
    )
    assert r5.exit_code == 2


def test_cli_check_accepts_utf8_bom_traces(tmp_path: Path):
    bom_traces = tmp_path / "bom.jsonl"
    content = (REPO_ROOT / "examples" / "clean_traces.jsonl").read_text(encoding="utf-8")
    bom_traces.write_bytes(b"\xef\xbb\xbf" + content.encode("utf-8"))
    result = runner.invoke(
        app,
        ["check", "--traces", str(bom_traces), "--policy", str(REPO_ROOT / "verdict.yaml")],
    )
    assert result.exit_code == 0


def test_cli_ingest_formats_and_exit_codes(tmp_path: Path):
    src = tmp_path / "raw.jsonl"
    out = tmp_path / "traces.jsonl"
    src.write_text(
        "\n".join(
            [
                "{broken",
                json.dumps({"role": "assistant", "tool_calls": [{"id": "1", "function": {"name": "ping", "arguments": "{}"}}]}),
            ]
        ),
        encoding="utf-8",
    )

    # Non-strict skips bad line and warns
    res = runner.invoke(app, ["ingest", "--source", str(src), "--out", str(out), "--format", "openai"])
    assert res.exit_code == 0
    assert "Normalized 1 trace(s)" in res.output
    assert "skipped 1 malformed line(s)" in res.output

    # Strict fails with exit code 2
    res_strict = runner.invoke(
        app, ["ingest", "--source", str(src), "--out", str(out), "--format", "auto", "--strict"]
    )
    assert res_strict.exit_code == 2

    # Unsupported format fails with exit code 2
    res_fmt = runner.invoke(app, ["ingest", "--source", str(src), "--out", str(out), "--format", "bogus"])
    assert res_fmt.exit_code == 2


def test_action_yml_and_workflow_are_valid():
    action = yaml.safe_load((REPO_ROOT / "action.yml").read_text(encoding="utf-8"))
    assert action["branding"] == {"icon": "shield", "color": "green"}
    for inp in ("traces", "policy", "baseline", "comment"):
        assert inp in action["inputs"]
    assert action["inputs"]["traces"]["required"] is True
    assert action["inputs"]["policy"]["default"] == "verdict.yaml"
    assert action["inputs"]["baseline"]["default"] == ""
    assert "json-report" in action["outputs"]
    assert "markdown-report" in action["outputs"]

    steps = action["runs"]["steps"]
    comment_steps = [s for s in steps if s.get("uses") == "actions/github-script@v7"]
    assert len(comment_steps) == 1
    script = comment_steps[0]["with"]["script"]
    assert "<!-- verdict-ci-report -->" in script
    assert "artifacts/verdict.md" in script
    assert "65536" in script
    assert "always()" in comment_steps[0]["if"]
    assert "pull_request" in comment_steps[0]["if"]

    workflow = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "verdict.yml").read_text(encoding="utf-8"))
    assert workflow["permissions"]["contents"] == "read"
    assert workflow["permissions"]["pull-requests"] == "write"
