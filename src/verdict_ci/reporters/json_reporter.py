from __future__ import annotations

import json

from verdict_ci.models import Report


def render_json(report: Report, indent: int = 2) -> str:
    return json.dumps(report.model_dump(mode="json"), indent=indent, sort_keys=True)
