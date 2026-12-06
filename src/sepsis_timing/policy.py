"""The local policy: windows, thresholds, lists and exclusions, read from TOML.

Every number in the policy is an illustrative example. Set the windows to your own program's
definitions; none of them is taken from a specification manual or a standard.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from sepsis_timing.timeparse import ParseError, parse_timestamp

STEPS = ("lactate", "blood_culture", "antibiotic", "cultures_first", "repeat_lactate", "fluids",
         "vasopressor")
STEP_LABELS = {
    "lactate": "Initial lactate", "blood_culture": "Blood cultures",
    "antibiotic": "Broad-spectrum antibiotic", "cultures_first": "Cultures before antibiotics",
    "repeat_lactate": "Repeat lactate", "fluids": "Crystalloid volume",
    "vasopressor": "Vasopressors"}
METHODS = ("triage", "criteria", "criteria_then_triage")
ANCHORS = ("earliest", "latest")
# Default window and lookback hours per step; None means the step has no such setting.
STEP_DEFAULTS: dict[str, tuple[float | None, float | None]] = {
    "lactate": (3, 6), "blood_culture": (3, 6), "antibiotic": (3, 6),
    "cultures_first": (None, None),
    "repeat_lactate": (6, None), "fluids": (3, 0), "vasopressor": (6, 0)}

POLICY_TOML = """\
# sepsis-timing policy. Every number here is an ILLUSTRATIVE EXAMPLE for a made-up program.
# Set the windows to your own program's definitions. This is not the CMS specifications manual,
# not an official abstraction rule set and not clinical decision support.

[policy]
name = "Example sepsis bundle timing policy"
# Timestamps after this moment are flagged as in the future (SP007). Leave it out to skip.
as_of = "2026-05-20T00:00"
# Weight-based crystalloid target and the share of it that counts as met.
fluid_ml_per_kg = 30
fluid_min_fraction = 1.0
# Hypotension documented this many hours after time zero triggers the fluid and pressor steps.
trigger_window_hours = 6

[time_zero]
# triage: the first triage event. criteria: suspicion of infection plus organ dysfunction
# documented within window_hours of each other. criteria_then_triage: criteria, else triage.
method = "criteria"
# earliest or latest of the two criteria times becomes time zero.
anchor = "earliest"
window_hours = 6

[shifts]
# Time zero from day_start up to day_end is the day shift; the rest is night.
day_start = 7
day_end = 19

[lactate]
# Readings outside this range are flagged (SP008).
min = 0.1
max = 30.0
# Repeat lactate is due above this value; fluids are due at or above the high value.
elevated = 2.0
high = 4.0

[locations]
names = ["ED", "INPATIENT", "TRANSFER"]

[antibiotics]
names = ["cefepime", "ceftriaxone", "ceftazidime", "meropenem", "ertapenem",
         "piperacillin-tazobactam", "levofloxacin"]

[steps.lactate]
window_hours = 3
lookback_hours = 6
in_bundle = true

[steps.blood_culture]
window_hours = 3
lookback_hours = 6
in_bundle = true

[steps.antibiotic]
window_hours = 3
lookback_hours = 6
in_bundle = true

[steps.cultures_first]
in_bundle = true

[steps.repeat_lactate]
window_hours = 6
in_bundle = true

[steps.fluids]
window_hours = 3
lookback_hours = 0
in_bundle = true

[steps.vasopressor]
window_hours = 6
lookback_hours = 0
in_bundle = true

[exclusions]
# Dispositions that leave an encounter out of the rates (listed in the exclusions table).
dispositions = ["comfort_care", "left_before_treatment"]
# Arrival locations to leave out, for example ["TRANSFER"] to drop transfers in.
arrival_locations = []
# Leave out encounters whose stay is shorter than this many hours (0 turns it off).
min_stay_hours = 0
"""


class PolicyError(ValueError):
    """The policy file is unreadable or has a value this tool cannot use."""


@dataclass(frozen=True)
class StepPolicy:
    window_h: float | None
    lookback_h: float
    in_bundle: bool


def _default_steps() -> dict[str, StepPolicy]:
    return {s: StepPolicy(w, b or 0.0, True) for s, (w, b) in STEP_DEFAULTS.items()}


@dataclass(frozen=True)
class Policy:
    name: str = "Example sepsis bundle timing policy"
    as_of: datetime | None = None
    fluid_ml_per_kg: float = 30.0
    fluid_min_fraction: float = 1.0
    trigger_window_h: float = 6.0
    method: str = "criteria"
    anchor: str = "earliest"
    criteria_window_h: float = 6.0
    day_start: int = 7
    day_end: int = 19
    lactate_min: float = 0.1
    lactate_max: float = 30.0
    lactate_elevated: float = 2.0
    lactate_high: float = 4.0
    locations: tuple[str, ...] = ("ED", "INPATIENT", "TRANSFER")
    antibiotics: tuple[str, ...] = ("cefepime", "ceftriaxone", "ceftazidime", "meropenem",
                                    "ertapenem", "piperacillin-tazobactam", "levofloxacin")
    steps: dict[str, StepPolicy] = field(default_factory=_default_steps)
    excl_dispositions: tuple[str, ...] = ("comfort_care", "left_before_treatment")
    excl_locations: tuple[str, ...] = ()
    min_stay_h: float = 0.0

    def shift(self, when: datetime) -> str:
        return "day" if self.day_start <= when.hour < self.day_end else "night"


def _table(data: dict[str, Any], key: str, allowed: set[str]) -> dict[str, Any]:
    sec = data.get(key, {})
    if not isinstance(sec, dict):
        raise PolicyError(f"[{key}] must be a table")
    extra = set(sec) - allowed
    if extra:
        raise PolicyError(f"[{key}] has unknown key {sorted(extra)[0]!r}")
    return sec


def _num(sec: dict[str, Any], key: str, default: float, lo: float | None = None,
         label: str = "") -> float:
    v = sec.get(key, default)
    if isinstance(v, bool) or not isinstance(v, int | float):
        raise PolicyError(f"{label or key} must be a number")
    if lo is not None and v < lo:
        raise PolicyError(f"{label or key} must be at least {lo:g}")
    return float(v)


def _names(sec: dict[str, Any], key: str, default: tuple[str, ...], lower: bool,
           label: str) -> tuple[str, ...]:
    v = sec.get(key, list(default))
    if not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v):
        raise PolicyError(f"{label} must be a list of non-empty strings")
    out = tuple(x.strip().lower() if lower else x.strip().upper() for x in v)
    if len(set(out)) != len(out):
        raise PolicyError(f"{label} has a repeated name")
    return out


def _choice(sec: dict[str, Any], key: str, default: str, options: tuple[str, ...],
            label: str) -> str:
    v = sec.get(key, default)
    if v not in options:
        raise PolicyError(f"{label} must be one of {', '.join(options)}")
    return str(v)


def load_policy_text(text: str) -> Policy:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise PolicyError(f"policy is not valid TOML: {e}") from e
    unknown = set(data) - {"policy", "time_zero", "shifts", "lactate", "locations",
                           "antibiotics", "steps", "exclusions"}
    if unknown:
        raise PolicyError(f"unknown section [{sorted(unknown)[0]}]")
    d = Policy()
    pol = _table(data, "policy", {"name", "as_of", "fluid_ml_per_kg", "fluid_min_fraction",
                                  "trigger_window_hours"})
    as_of = None
    if "as_of" in pol:
        try:
            as_of = parse_timestamp(str(pol["as_of"]))
        except ParseError as e:
            raise PolicyError(f"as_of: {e}") from e
    tz = _table(data, "time_zero", {"method", "anchor", "window_hours"})
    sh = _table(data, "shifts", {"day_start", "day_end"})
    ds, de = _num(sh, "day_start", d.day_start, 0, "day_start"), _num(
        sh, "day_end", d.day_end, 0, "day_end")
    if ds != int(ds) or de != int(de) or not (0 <= ds < de <= 24):
        raise PolicyError("shifts need whole hours with 0 <= day_start < day_end <= 24")
    lac = _table(data, "lactate", {"min", "max", "elevated", "high"})
    lo, hi = _num(lac, "min", d.lactate_min, 0, "lactate min"), _num(
        lac, "max", d.lactate_max, 0, "lactate max")
    if hi <= lo:
        raise PolicyError("lactate max must be above lactate min")
    el, high = _num(lac, "elevated", d.lactate_elevated, 0, "lactate elevated"), _num(
        lac, "high", d.lactate_high, 0, "lactate high")
    if high < el:
        raise PolicyError("lactate high must not be below lactate elevated")
    locs = _names(_table(data, "locations", {"names"}), "names", d.locations, False, "locations")
    abx = _names(_table(data, "antibiotics", {"names"}), "names", d.antibiotics, True,
                 "antibiotics")
    steps_raw = data.get("steps", {})
    if not isinstance(steps_raw, dict) or set(steps_raw) - set(STEPS):
        bad = sorted(set(steps_raw) - set(STEPS))[0] if isinstance(steps_raw, dict) else "steps"
        raise PolicyError(f"unknown step {bad!r}")
    steps: dict[str, StepPolicy] = {}
    for s in STEPS:
        sec = _table(steps_raw, s, {"window_hours", "lookback_hours", "in_bundle"})
        w0, b0 = STEP_DEFAULTS[s]
        ib = sec.get("in_bundle", True)
        if not isinstance(ib, bool):
            raise PolicyError(f"steps.{s}.in_bundle must be true or false")
        if w0 is None and ("window_hours" in sec or "lookback_hours" in sec):
            raise PolicyError(f"steps.{s} has no window or lookback")
        label = f"steps.{s}"
        window = None if w0 is None else _num(sec, "window_hours", w0, 0, f"{label}.window_hours")
        if b0 is None and "lookback_hours" in sec:
            raise PolicyError(f"steps.{s} has no lookback")
        back = 0.0 if b0 is None else _num(sec, "lookback_hours", b0, 0,
                                           f"{label}.lookback_hours")
        steps[s] = StepPolicy(window, back, ib)
    ex = _table(data, "exclusions", {"dispositions", "arrival_locations", "min_stay_hours"})
    dispo = _names(ex, "dispositions", d.excl_dispositions, True, "exclusions.dispositions")
    xloc = _names(ex, "arrival_locations", d.excl_locations, False, "exclusions.arrival_locations")
    if set(xloc) - set(locs):
        raise PolicyError("exclusions.arrival_locations names a location not in [locations]")
    return Policy(
        name=str(pol.get("name", d.name)), as_of=as_of,
        fluid_ml_per_kg=_num(pol, "fluid_ml_per_kg", d.fluid_ml_per_kg, 0.001, "fluid_ml_per_kg"),
        fluid_min_fraction=_num(pol, "fluid_min_fraction", d.fluid_min_fraction, 0.001,
                                "fluid_min_fraction"),
        trigger_window_h=_num(pol, "trigger_window_hours", d.trigger_window_h, 0,
                              "trigger_window_hours"),
        method=_choice(tz, "method", d.method, METHODS, "time_zero.method"),
        anchor=_choice(tz, "anchor", d.anchor, ANCHORS, "time_zero.anchor"),
        criteria_window_h=_num(tz, "window_hours", d.criteria_window_h, 0,
                               "time_zero.window_hours"),
        day_start=int(ds), day_end=int(de), lactate_min=lo, lactate_max=hi, lactate_elevated=el,
        lactate_high=high, locations=locs, antibiotics=abx, steps=steps,
        excl_dispositions=dispo, excl_locations=xloc,
        min_stay_h=_num(ex, "min_stay_hours", d.min_stay_h, 0, "exclusions.min_stay_hours"))


def load_policy(path: str | Path | None = None) -> Policy:
    if path is None:
        return default_policy()
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as e:
        raise PolicyError(f"cannot read policy {path}: {e.strerror or e}") from e
    return load_policy_text(text)


def default_policy() -> Policy:
    return load_policy_text(POLICY_TOML)
