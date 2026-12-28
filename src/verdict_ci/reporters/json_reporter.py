from __future__ import annotations

from verdict_ci.models import Report


def render_json(report: Report, indent: int = 2) -> str:
    return report.model_dump_json(indent=indent)