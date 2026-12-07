"""Time zero, per-step timing, bundle rates by group, delays, exclusions and the story.

Windows come from the policy and are illustrative. A step is "met" when its first qualifying
event falls inside its window, "missed" when it is due and was late or never done, and "na" when
it was not due (or cannot be assessed). The bundle is met only when every due in-bundle step
was met. This is a timing review, not a measure calculator for reporting.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sepsis_timing.model import Dataset, Encounter, Event, Issue
from sepsis_timing.policy import STEPS, Policy
from sepsis_timing.rules import RULES
from sepsis_timing.stats import median, pct, percentile

WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
DIMENSIONS = ("month", "location", "shift", "weekday")
DATA_REASONS = ("unusable_record", "time_zero_not_determinable")


@dataclass
class StepResult:
    status: str  # met, missed, na
    delay: float | None = None  # minutes from time zero to the step, when it happened at all
    detail: str = ""


@dataclass
class Case:
    enc: Encounter
    t0: datetime | None = None
    excluded: str | None = None
    steps: dict[str, StepResult] = field(default_factory=dict)
    bundle: str | None = None
    fluid_given: float = 0.0
    fluid_target: float | None = None

    @property
    def month(self) -> str:
        return f"{self.t0:%Y-%m}" if self.t0 else ""

    @property
    def weekday(self) -> str:
        return WEEKDAYS[self.t0.weekday()] if self.t0 else ""

    def failing(self) -> list[str]:
        return [s for s, r in self.steps.items() if r.status == "missed"]


@dataclass
class Analysis:
    dataset: Dataset
    policy: Policy
    cases: list[Case]
    issues: list[Issue]
    totals: dict
    steps: list[dict]
    groups: dict[str, list[dict]]
    delays: list[dict]
    failing: list[dict]
    fluids: dict
    ordering: dict
    exclusions: list[dict]
    story: dict | None
    timeline: list[dict]


def time_zero(enc: Encounter, policy: Policy) -> datetime | None:
    """Time zero from the policy method; None when it cannot be determined."""
    triage = next((e.time for e in enc.events if e.type == "triage"), None)
    if policy.method == "triage":
        return triage
    # The first moment both criteria stand within the window of each other, so an early
    # unrelated finding does not hide a later qualifying pair.
    sus = [e.time for e in enc.events if e.type == "suspicion"]
    org = [e.time for e in enc.events if e.type == "organ_dysfunction"]
    win = timedelta(hours=policy.criteria_window_h)
    pairs = [(max(s, o), min(s, o)) for s in sus for o in org if abs(s - o) <= win]
    if pairs:
        late, early = min(pairs)
        return early if policy.anchor == "earliest" else late
    return triage if policy.method == "criteria_then_triage" else None


def _minutes(a: datetime, b: datetime) -> float:
    return (a - b).total_seconds() / 60


def _first(events: list[Event], etype: str, t0: datetime, lookback_h: float,
           after: datetime | None = None, skip: Event | None = None) -> Event | None:
    floor = t0 - timedelta(hours=lookback_h)
    for e in events:
        if e.type == etype and e.time >= floor and e is not skip and (after is None
                                                                      or e.time > after):
            return e
    return None


def _timed(ev: Event | None, t0: datetime, window_h: float) -> StepResult:
    if ev is None:
        return StepResult("missed", None, "never done")
    delay = max(0.0, _minutes(ev.time, t0))
    ok = delay <= window_h * 60
    return StepResult("met" if ok else "missed", round(delay, 1),
                      "" if ok else f"{delay:.0f} min after time zero")


def exclusion_reason(enc: Encounter, policy: Policy) -> str | None:
    if not enc.usable:
        return "unusable_record"
    if enc.disposition in policy.excl_dispositions:
        return f"disposition:{enc.disposition}"
    if enc.location in policy.excl_locations:
        return f"arrival:{enc.location}"
    if (policy.min_stay_h and enc.arrival and enc.discharge
            and _minutes(enc.discharge, enc.arrival) < policy.min_stay_h * 60):
        return "short_stay"
    return None


def assess(enc: Encounter, t0: datetime, policy: Policy, issues: list[Issue]) -> Case:
    sp, ev = policy.steps, enc.events
    case = Case(enc, t0)
    r = case.steps
    for s in ("lactate", "blood_culture", "antibiotic"):
        first = _first(ev, s, t0, sp[s].lookback_h)
        r[s] = _timed(first, t0, sp[s].window_h or 0)
    first_lac = _first(ev, "lactate", t0, sp["lactate"].lookback_h)
    in_window = r["lactate"].status == "met"
    value = first_lac.number if first_lac and in_window else None
    # cultures before antibiotics
    abx = _first(ev, "antibiotic", t0, sp["antibiotic"].lookback_h)
    if abx is None or r["antibiotic"].status != "met":
        r["cultures_first"] = StepResult("na", None, "no antibiotic in window")
    else:
        cult = _first(ev, "blood_culture", t0, sp["blood_culture"].lookback_h)
        ok = cult is not None and cult.time <= abx.time
        r["cultures_first"] = StepResult("met" if ok else "missed", None,
                                         "" if ok else "no culture before the first antibiotic")
    # repeat lactate
    if value is not None and value > policy.lactate_elevated and first_lac:
        again = _first(ev, "lactate", t0, sp["lactate"].lookback_h, first_lac.time, first_lac)
        r["repeat_lactate"] = _timed(again, t0, sp["repeat_lactate"].window_h or 0)
    else:
        r["repeat_lactate"] = StepResult("na", None, "initial lactate not elevated")
    # hypotension triggers
    trig_end = t0 + timedelta(hours=policy.trigger_window_h)
    hypo = [e for e in ev if e.type == "hypotension" and t0 <= e.time <= trig_end]
    persistent = any(e.value == "persistent" for e in hypo)
    high = value is not None and value >= policy.lactate_high
    if not (hypo or high):
        r["fluids"] = StepResult("na", None, "not hypotensive and lactate not high")
    elif enc.weight is None:
        r["fluids"] = StepResult("na", None, "weight missing")
        _flag(issues, enc, "SP004", "weight_kg", "fluids are due but the weight is missing")
    else:
        fp = sp["fluids"]
        target = policy.fluid_ml_per_kg * enc.weight * policy.fluid_min_fraction
        case.fluid_target = round(policy.fluid_ml_per_kg * enc.weight, 1)
        floor = t0 - timedelta(hours=fp.lookback_h)
        total, reached = 0.0, None
        for e in ev:
            if e.type == "fluid" and e.time >= floor and e.number is not None:
                total += e.number
                if reached is None and total >= target:
                    reached = e
                if e.time <= t0 + timedelta(hours=fp.window_h or 0):
                    case.fluid_given = total
        res = _timed(reached, t0, fp.window_h or 0)
        if reached is None:
            res.detail = f"{case.fluid_given:.0f} of {target:.0f} mL in window"
        r["fluids"] = res
    # vasopressors
    if persistent:
        vp = sp["vasopressor"]
        r["vasopressor"] = _timed(_first(ev, "vasopressor", t0, vp.lookback_h), t0,
                                  vp.window_h or 0)
    else:
        r["vasopressor"] = StepResult("na", None, "no persistent hypotension")
    due = [x for s, x in r.items() if sp[s].in_bundle and x.status != "na"]
    case.bundle = None if not due else ("met" if all(x.status == "met" for x in due)
                                        else "missed")
    return case


def _flag(issues: list[Issue], enc: Encounter, rule: str, field_: str, text: str) -> None:
    issues.append(Issue("encounters.csv", enc.line, enc.id, rule, RULES[rule].severity, field_,
                        text))


def _rate_row(key: str, cases: list[Case]) -> dict:
    met = sum(1 for c in cases if c.bundle == "met")
    row: dict = {"key": key, "n": len(cases), "met": met, "pct": pct(met, len(cases)), "steps": {}}
    for s in STEPS:
        due = [c for c in cases if c.steps[s].status != "na"]
        ok = sum(1 for c in due if c.steps[s].status == "met")
        row["steps"][s] = {"n": len(due), "met": ok, "pct": pct(ok, len(due))}
    return row


def group_rows(cases: list[Case], dim: str, keys: list[str] | None = None) -> list[dict]:
    def key(c: Case) -> str:
        return {"month": c.month, "location": c.enc.location,
                "weekday": c.weekday}[dim]
    buckets: dict[str, list[Case]] = {}
    for c in cases:
        buckets.setdefault(key(c), []).append(c)
    order = keys if keys is not None else sorted(buckets)
    return [_rate_row(k, buckets.get(k, [])) for k in order]


def _delay_rows(cases: list[Case], policy: Policy) -> list[dict]:
    out = []
    for s in STEPS:
        if policy.steps[s].window_h is None:
            continue  # an ordering check, not a timed step: it has no delay
        due = [c for c in cases if c.steps[s].status != "na"]
        ds =[c.steps[s].delay for c in due if c.steps[s].delay is not None]
        w = policy.steps[s].window_h
        out.append({
            "step": s, "n": len(due), "timed": len(ds), "never": len(due) - len(ds),
            "median": round(median(ds), 1) if ds else None,
            "p90": round(percentile(ds, 90), 1) if ds else None,
            "window": None if w is None else w * 60,
            "late": sum(1 for c in due if c.steps[s].status == "missed" and
                        c.steps[s].delay is not None)})
    return out


def analyze(ds: Dataset, policy: Policy) -> Analysis:
    issues = list(ds.issues)
    cases: list[Case] = []
    for enc in ds.encounters:
        reason = exclusion_reason(enc, policy)
        t0 = time_zero(enc, policy) if enc.usable else None
        if enc.usable and t0 is None:
            _flag(issues, enc, "SP012", "time_zero",
                  f"no time zero by method {policy.method!r}")
        if reason is None and t0 is None:
            reason = "time_zero_not_determinable"
        if reason or t0 is None:
            cases.append(Case(enc, t0, reason))
            continue
        cases.append(assess(enc, t0, policy, issues))
    issues.sort(key=lambda i: (i.file, i.line, i.rule))
    done = [c for c in cases if c.excluded is None and c.bundle is not None]
    for c in cases:
        if c.excluded is None and c.bundle is None:
            c.excluded = "no_step_due"
    met = sum(1 for c in done if c.bundle == "met")
    steps = []
    for s in STEPS:
        due = [c for c in done if c.steps[s].status != "na"]
        ok = sum(1 for c in due if c.steps[s].status == "met")
        steps.append({"step": s, "n": len(due), "met": ok, "missed": len(due) - ok,
                      "pct": pct(ok, len(due)), "in_bundle": policy.steps[s].in_bundle})
    groups = {
        "month": group_rows(done, "month"),
        "location": group_rows(done, "location", list(policy.locations)),
        "shift": [_rate_row(sh, [c for c in done if c.t0 and policy.shift(c.t0) == sh])
                  for sh in ("day", "night")],
        "weekday": group_rows(done, "weekday", list(WEEKDAYS))}
    missed = [c for c in done if c.bundle == "missed"]
    failing = []
    for s in STEPS:
        n = sum(1 for c in missed if c.steps[s].status == "missed")
        sole = sum(1 for c in missed if c.failing() == [s])
        failing.append({"step": s, "encounters": n, "share": pct(n, len(missed)), "sole": sole})
    failing.sort(key=lambda r: (-r["encounters"], STEPS.index(r["step"])))
    an = Analysis(
        ds, policy, cases, issues,
        {"encounter_rows": ds.encounter_rows, "event_rows": ds.event_rows,
         "encounters": len(ds.encounters), "assessed": len(done), "excluded":
         len(cases) - len(done), "bundle_met": met, "bundle_pct": pct(met, len(done)),
         "issues": len(issues), "errors": sum(1 for i in issues if i.severity == "error"),
         "warnings": sum(1 for i in issues if i.severity == "warning"),
         "flagged_encounters": len({i.encounter for i in issues if i.encounter})},
        steps, groups, _delay_rows(done, policy), failing, _fluids(done), _ordering(done),
        _exclusions(cases, policy), _story(done, policy), _timeline(done))
    return an


def _fluids(done: list[Case]) -> dict:
    due = [c for c in done if c.fluid_target]
    ratios = [100 * c.fluid_given / c.fluid_target for c in due if c.fluid_target]
    given = [c.fluid_given / c.enc.weight for c in due if c.enc.weight]
    full = sum(1 for c in due if c.steps["fluids"].status == "met")
    return {"n": len(due), "met": full, "pct": pct(full, len(due)),
            "median_ratio_pct": round(median(ratios), 1) if ratios else None,
            "median_ml_per_kg": round(median(given), 1) if given else None,
            "under_half": sum(1 for r in ratios if r < 50)}


def _ordering(done: list[Case]) -> dict:
    due = [c for c in done if c.steps["cultures_first"].status != "na"]
    ok = sum(1 for c in due if c.steps["cultures_first"].status == "met")
    return {"n": len(due), "met": ok, "missed": len(due) - ok, "pct": pct(ok, len(due))}


def _exclusions(cases: list[Case], policy: Policy) -> list[dict]:
    reasons = [f"disposition:{d}" for d in policy.excl_dispositions]
    reasons += [f"arrival:{loc}" for loc in policy.excl_locations]
    reasons += ["short_stay", "unusable_record", "time_zero_not_determinable", "no_step_due"]
    rows = []
    for r in reasons:
        n = sum(1 for c in cases if c.excluded == r)
        rows.append({"reason": r, "n": n})
    rows.append({"reason": "assessed", "n": sum(1 for c in cases if c.excluded is None)})
    return rows


def _story(done: list[Case], policy: Policy) -> dict | None:
    """Antibiotic window miss rate for inpatient against ED encounters, split by shift."""
    cells: dict[str, dict] = {}
    for loc in ("ED", "INPATIENT"):
        for sh in ("day", "night"):
            sel = [c for c in done if c.enc.location == loc and c.t0
                   and policy.shift(c.t0) == sh and c.steps["antibiotic"].status != "na"]
            miss = sum(1 for c in sel if c.steps["antibiotic"].status == "missed")
            cells[f"{loc}/{sh}"] = {"n": len(sel), "missed": miss, "pct": pct(miss, len(sel))}
    if not all(v["n"] for v in cells.values()):
        return None
    ed_n = cells["ED/day"]["n"] + cells["ED/night"]["n"]
    ed_m = cells["ED/day"]["missed"] + cells["ED/night"]["missed"]
    ip_n = cells["INPATIENT/day"]["n"] + cells["INPATIENT/night"]["n"]
    ip_m = cells["INPATIENT/day"]["missed"] + cells["INPATIENT/night"]["missed"]
    return {"cells": cells, "ed": {"n": ed_n, "missed": ed_m, "pct": pct(ed_m, ed_n)},
            "inpatient": {"n": ip_n, "missed": ip_m, "pct": pct(ip_m, ip_n)}}


def _timeline(done: list[Case], limit: int = 6) -> list[dict]:
    """A few missed cases for the viewer, inpatient night antibiotic misses first."""
    missed = [c for c in done if c.bundle == "missed"]
    abx_missed = [c for c in missed if c.enc.location == "INPATIENT"
                 and c.steps["antibiotic"].status == "missed"]
    rest = [c for c in missed if c not in abx_missed]
    out = []
    for c in (abx_missed + rest)[:limit]:
        assert c.t0
        out.append({
            "id": c.enc.id, "location": c.enc.location, "t0": c.t0, "failing": c.failing(),
            "steps": {s: (r.status, r.delay, r.detail) for s, r in c.steps.items()},
            "events": [(e.type, _minutes(e.time, c.t0), e.value) for e in c.enc.events]})
    return out
