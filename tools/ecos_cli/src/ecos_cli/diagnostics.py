"""Structured diagnostic fields shared by the CLI and SDK checks."""

from __future__ import annotations

from typing import Any, Optional


def diagnostic(
    code: str,
    severity: str,
    message: str,
    *,
    resource: Optional[str] = None,
    field: Optional[str] = None,
    actual: Any = None,
    expected: Any = None,
    suggestion: Optional[str] = None,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "code": code,
        "severity": severity,
        "message": message,
    }
    optional = {
        "resource": resource,
        "field": field,
        "actual": actual,
        "expected": expected,
        "suggestion": suggestion,
    }
    item.update({key: value for key, value in optional.items() if value is not None})
    return item
