"""Data-quality rules SP001 and up."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    id: str
    severity: str
    title: str


_ALL = (
    Rule("SP001", "error", "Duplicate encounter"),
    Rule("SP002", "error", "Event before arrival"),
    Rule("SP003", "error", "Event after discharge"),
    Rule("SP004", "warning", "Missing weight when fluids assessed"),
    Rule("SP005", "warning", "Unknown event type"),
    Rule("SP006", "error", "Unreadable timestamp or value"),
    Rule("SP007", "error", "Timestamp in the future"),
    Rule("SP008", "error", "Lactate value non-numeric or out of range"),
    Rule("SP009", "error", "Fluid volume negative"),
    Rule("SP010", "warning", "Antibiotic name not in policy list"),
    Rule("SP011", "error", "Discharge before arrival"),
    Rule("SP012", "warning", "Time zero not determinable"),
)
RULES: dict[str, Rule] = {r.id: r for r in _ALL}
