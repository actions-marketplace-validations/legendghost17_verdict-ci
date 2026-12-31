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


def test_cli_update_baseline_and_drift_gate(tmp_path: Path):
    base_file = tmp_path / "golden" / "verdict.json"
    policy_file = tmp_path / "policy.yaml"
    policy_file.write_text(
        "\n".join(
            [
                'schema_version: "1.0"',
                "regression:",
                "  max_token_drift_pct: 10.0",
                "  max_latency_drift_pct: 10.0",
                "  max_tool_call_drift_pct: 0.0",
            ]
        ),
        encoding="utf-8",
    )

    good_traces = tmp_path / "good.jsonl"
    good_traces.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "trace_id": "t1",
                "tool_calls": [{"name": "fetch_order", "arguments": {"order_id": "123"}}],
                "tokens_total": 100,
                "latency_ms": 100.0,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    r_init = runner.invoke(
        app,
        [
            "check",
            "--traces",
            str(good_traces),
            "--policy",
            str(policy_file),
            "--update-baseline",
            str(base_file),
        ],
    )
    assert r_init.exit_code == 0
    assert base_file.exists()
    base_data = json.loads(base_file.read_text(encoding="utf-8"))
    assert base_data["total_tokens"] == 100
    assert base_data["total_tool_calls"] == 1
    assert base_data["tool_sequence_signature"]

    # Drifted run must fail with exit code 1 and show drift table
    drifted_traces = tmp_path / "drifted.jsonl"
    drifted_traces.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "trace_id": "t1",
                "tool_calls": [{"name": "fetch_order", "arguments": {"order_id": "123"}}],
                "tokens_total": 200,
                "latency_ms": 105.0,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    r_drift = runner.invoke(
        app,
        [
            "check",
            "--traces",
            str(drifted_traces),
            "--policy",
            str(policy_file),
            "--baseline",
            str(base_file),
        ],
    )
    assert r_drift.exit_code == 1
    assert "### Baseline Drift" in r_drift.output
    assert "Total tokens drifted" in r_drift.output

    # Missing baseline exits cleanly with code 2
    r_missing = runner.invoke(
        app,
        [
            "check",
            "--traces",
            str(good_traces),
            "--policy",
            str(policy_file),
            "--baseline",
            str(tmp_path / "missing.json"),
        ],
    )
    assert r_missing.exit_code == 2


def test_cli_ingest_anthropic_and_otel(tmp_path: Path):
    src = tmp_path / "raw_v3.jsonl"
    out = tmp_path / "out_v3.jsonl"
    src.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "id": "msg_1",
                        "stop_reason": "tool_use",
                        "content": [{"type": "tool_use", "id": "tu1", "name": "ping", "input": {"k": "v"}}],
                    }
                ),
                json.dumps(
                    {
                        "traceId": "abc",
                        "spanId": "s1",
                        "attributes": {"gen_ai.tool.name": "pong", "gen_ai.tool.call.arguments": '{"n":1}'},
                    }
                ),
            ]
        ),
        encoding="utf-8",
    )
    res = runner.invoke(app, ["ingest", "--source", str(src), "--out", str(out), "--format", "auto"])
    assert res.exit_code == 0
    assert "Normalized 2 trace(s)" in res.output


def test_publish_workflow_funding_and_issue_templates_valid():
    funding = yaml.safe_load((REPO_ROOT / ".github" / "FUNDING.yml").read_text(encoding="utf-8"))
    assert funding["github"] == ["legendghost17"]

    pub = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8"))
    on_cfg = pub.get("on") or pub.get(True)
    assert on_cfg["push"]["tags"] == ["v*"]
    publish_job = pub["jobs"]["publish"]
    assert publish_job["permissions"]["id-token"] == "write"
    assert publish_job["permissions"]["contents"] == "write"
    uses_list = [s.get("uses") for s in publish_job["steps"]]
    assert "pypa/gh-action-pypi-publish@release/v1" in uses_list
    assert "softprops/action-gh-release@v2" in uses_list

    for tpl_name in ("bug_report.yml", "adapter_request.yml", "enterprise_setup.yml"):
        tpl = yaml.safe_load((REPO_ROOT / ".github" / "ISSUE_TEMPLATE" / tpl_name).read_text(encoding="utf-8"))
        assert tpl["name"]
        assert tpl["description"]
        assert isinstance(tpl["body"], list) and len(tpl["body"]) >= 2
