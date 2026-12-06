"""Read encounters.csv and events.csv, check every row, and keep only what can be trusted.

Each event gets at most one finding, the first that applies: unreadable time or unmatched id
(SP006), unknown type (SP005), future (SP007), before arrival (SP002), after discharge (SP003),
then the value checks (SP006, SP008, SP009, SP010). A flagged event is left out of the analysis.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Mapping
from pathlib import Path

from sepsis_timing.model import (
    ENCOUNTER_COLUMNS,
    EVENT_COLUMNS,
    EVENT_TYPES,
    Dataset,
    Encounter,
    Event,
    Issue,
)
from sepsis_timing.policy import Policy
from sepsis_timing.rules import RULES
from sepsis_timing.timeparse import ParseError, parse_timestamp

ENC_FILE = "encounters.csv"
EV_FILE = "events.csv"
PERSISTENCE = ("persistent", "transient")


class InputError(ValueError):
    """The input file is missing, unreadable or lacks required columns."""


def _issue(out: list[Issue], file: str, line: int, enc: str, rule: str, field: str,
           text: str) -> None:
    out.append(Issue(file, line, enc, rule, RULES[rule].severity, field, text))


def _number(text: str) -> float | None:
    try:
        v = float(text.strip())
    except ValueError:
        return None
    return v if v == v and abs(v) != float("inf") else None


def parse_rows(enc_rows: Iterable[Mapping[str, str]], ev_rows: Iterable[Mapping[str, str]],
               policy: Policy) -> Dataset:
    issues: list[Issue] = []
    encs: dict[str, Encounter] = {}
    order: list[Encounter] = []
    n_enc = 0
    for n_enc, row in enumerate(enc_rows, 1):
        line = n_enc + 1
        eid = (row.get("encounter_id") or "").strip()
        if not eid:
            _issue(issues, ENC_FILE, line, "", "SP006", "encounter_id", "blank encounter id")
            continue
        if eid in encs:
            _issue(issues, ENC_FILE, line, eid, "SP001", "encounter_id",
                   f"already listed on line {encs[eid].line}; this row is ignored")
            continue
        usable = True
        times = {}
        for col in ("arrival", "discharge"):
            raw = (row.get(col) or "").strip()
            if not raw:
                times[col] = None
                continue
            try:
                times[col] = parse_timestamp(raw)
            except ParseError:
                times[col] = None
                _issue(issues, ENC_FILE, line, eid, "SP006", col, f"{raw!r} is not a timestamp")
        if times["arrival"] is None:
            usable = False
            if not (row.get("arrival") or "").strip():
                _issue(issues, ENC_FILE, line, eid, "SP006", "arrival", "arrival is blank")
        loc = (row.get("arrival_location") or "").strip().upper()
        if loc not in policy.locations:
            usable = False
            _issue(issues, ENC_FILE, line, eid, "SP006", "arrival_location",
                   f"{loc or 'blank'!r} is not a location in the policy")
        weight = None
        raw_w = (row.get("weight_kg") or "").strip()
        if raw_w:
            weight = _number(raw_w)
            if weight is None or weight <= 0:
                weight = None
                _issue(issues, ENC_FILE, line, eid, "SP006", "weight_kg",
                       f"{raw_w!r} is not a positive number")
        arrival, discharge = times["arrival"], times["discharge"]
        for col, when in (("arrival", arrival), ("discharge", discharge)):
            if when and policy.as_of and when > policy.as_of:
                _issue(issues, ENC_FILE, line, eid, "SP007", col, f"{when:%Y-%m-%dT%H:%M} is "
                       "after the as-of time")
        if arrival and discharge and discharge < arrival:
            _issue(issues, ENC_FILE, line, eid, "SP011", "discharge",
                   "discharge is before arrival; it is ignored")
            discharge = None
        enc = Encounter(eid, line, arrival, discharge, loc, weight,
                        (row.get("disposition") or "").strip().lower(), usable)
        encs[eid] = enc
        order.append(enc)
    n_ev = 0
    for n_ev, row in enumerate(ev_rows, 1):
        line = n_ev + 1
        eid = (row.get("encounter_id") or "").strip()
        etype = (row.get("event_type") or "").strip().lower()
        raw_t = (row.get("time") or "").strip()
        value = (row.get("value") or "").strip()
        enc = encs.get(eid)
        if enc is None:
            _issue(issues, EV_FILE, line, eid, "SP006", "encounter_id",
                   f"{eid or 'blank'!r} is not in {ENC_FILE}")
            continue
        try:
            when = parse_timestamp(raw_t)
        except ParseError:
            _issue(issues, EV_FILE, line, eid, "SP006", "time", f"{raw_t!r} is not a timestamp")
            continue
        if etype not in EVENT_TYPES:
            _issue(issues, EV_FILE, line, eid, "SP005", "event_type",
                   f"{etype or 'blank'!r} is not a known event type")
            continue
        if policy.as_of and when > policy.as_of:
            _issue(issues, EV_FILE, line, eid, "SP007", "time",
                   f"{when:%Y-%m-%dT%H:%M} is after the as-of time")
            continue
        if enc.arrival and when < enc.arrival:
            _issue(issues, EV_FILE, line, eid, "SP002", "time",
                   f"{etype} at {when:%Y-%m-%dT%H:%M} is before arrival")
            continue
        if enc.discharge and when > enc.discharge:
            _issue(issues, EV_FILE, line, eid, "SP003", "time",
                   f"{etype} at {when:%Y-%m-%dT%H:%M} is after discharge")
            continue
        number = None
        if etype == "lactate":
            number = _number(value)
            if number is None or not policy.lactate_min <= number <= policy.lactate_max:
                _issue(issues, EV_FILE, line, eid, "SP008", "value",
                       f"lactate {value!r} is not a number from {policy.lactate_min:g} to "
                       f"{policy.lactate_max:g}")
                number = None
        elif etype == "fluid":
            number = _number(value)
            if number is None:
                _issue(issues, EV_FILE, line, eid, "SP006", "value",
                       f"fluid volume {value!r} is not a number")
                continue
            if number < 0:
                _issue(issues, EV_FILE, line, eid, "SP009", "value",
                       f"fluid volume {value} is negative")
                continue
        elif etype == "antibiotic" and value.lower() not in policy.antibiotics:
            _issue(issues, EV_FILE, line, eid, "SP010", "value",
                   f"{value or 'blank'!r} is not in the policy list")
            continue
        elif etype == "hypotension" and value.lower() not in PERSISTENCE:
            _issue(issues, EV_FILE, line, eid, "SP006", "value",
                   f"hypotension value {value!r} is not persistent or transient")
            continue
        enc.events.append(Event(line, etype, when, value.lower(), number))
    for enc in order:
        enc.events.sort(key=lambda e: (e.time, e.line))
    return Dataset(order, issues, n_enc, n_ev)


def _read(path: str | Path, required: tuple[str, ...]) -> list[dict[str, str]]:
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except OSError as e:
        raise InputError(f"cannot read {path}: {e.strerror or e}") from e
    except UnicodeDecodeError as e:
        raise InputError(f"{path} is not UTF-8 text") from e
    return _rows(text, required, str(path))


def _rows(text: str, required: tuple[str, ...], label: str) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(text, newline=""))
    names = [n.strip().lower() for n in reader.fieldnames or []]
    missing = [c for c in required if c not in names]
    if missing:
        raise InputError(f"{label} is missing column(s): {', '.join(missing)}")
    reader.fieldnames = names
    return [{k: (v or "") for k, v in row.items() if k} for row in reader]


def load(enc_path: str | Path, ev_path: str | Path, policy: Policy) -> Dataset:
    return parse_rows(_read(enc_path, ENCOUNTER_COLUMNS), _read(ev_path, EVENT_COLUMNS), policy)


def load_text(enc_text: str, ev_text: str, policy: Policy) -> Dataset:
    return parse_rows(_rows(enc_text, ENCOUNTER_COLUMNS, ENC_FILE),
                      _rows(ev_text, EVENT_COLUMNS, EV_FILE), policy)
