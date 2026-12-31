from __future__ import annotations

from verdict_ci.checks.base import Check
from verdict_ci.checks.budget_cap import BudgetCapCheck
from verdict_ci.checks.no_leaks import NoLeaksCheck
from verdict_ci.checks.schema_valid import SchemaValidCheck
from verdict_ci.checks.tool_sequence import ToolSequenceCheck

_BUILTIN_CHECK_FACTORIES: dict[str, type[Check]] = {
    SchemaValidCheck.check_id: SchemaValidCheck,
    ToolSequenceCheck.check_id: ToolSequenceCheck,
    NoLeaksCheck.check_id: NoLeaksCheck,
    BudgetCapCheck.check_id: BudgetCapCheck,
}


def get_default_checks() -> list[Check]:
    """Return fresh instances of all built-in checks in deterministic order."""
    return [factory() for factory in _BUILTIN_CHECK_FACTORIES.values()]


def get_check(check_id: str) -> Check:
    """Instantiate a registered check by ID."""
    factory = _BUILTIN_CHECK_FACTORIES.get(check_id)
    if factory is None:
        known = ", ".join(_BUILTIN_CHECK_FACTORIES)
        raise KeyError(f"Unknown check '{check_id}'. Registered checks: {known}")
    return factory()


def list_check_ids() -> list[str]:
    """List registered check IDs in deterministic execution order."""
    return list(_BUILTIN_CHECK_FACTORIES)
