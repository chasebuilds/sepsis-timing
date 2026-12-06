"""Plain data shapes shared by the loader and the analysis."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

ENCOUNTER_COLUMNS = ("encounter_id", "arrival", "discharge", "arrival_location", "weight_kg",
                     "disposition")
EVENT_COLUMNS = ("encounter_id", "event_type", "time", "value")
EVENT_TYPES = ("triage", "suspicion", "organ_dysfunction", "hypotension", "lactate",
               "blood_culture", "antibiotic", "fluid", "vasopressor")


@dataclass
class Event:
    line: int
    type: str
    time: datetime
    value: str = ""
    number: float | None = None


@dataclass
class Encounter:
    id: str
    line: int
    arrival: datetime | None
    discharge: datetime | None
    location: str
    weight: float | None
    disposition: str
    usable: bool = True
    events: list[Event] = field(default_factory=list)


@dataclass(frozen=True)
class Issue:
    file: str
    line: int
    encounter: str
    rule: str
    severity: str
    field: str
    text: str


@dataclass
class Dataset:
    encounters: list[Encounter]
    issues: list[Issue]
    encounter_rows: int
    event_rows: int
