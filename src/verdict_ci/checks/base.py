from __future__ import annotations

from typing import Protocol
from verdict_ci.models import Finding, PolicyConfig, TraceRecord


class Check(Protocol):
    check_id: str

    def evaluate(self, trace: TraceRecord, policy: PolicyConfig) -> list[Finding]:
        ...