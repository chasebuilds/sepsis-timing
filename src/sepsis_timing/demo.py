"""Seeded generator for the synthetic demo: encounters, events, one planted story and faults.

Everything comes from one random.Random(seed) and fixed dates, so the output is the same on
every machine. No real patient, encounter or facility is described.

The planted story: inpatient-onset cases miss the antibiotic window far more often than ED
cases, and it gets worse on nights.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from sepsis_timing.model import ENCOUNTER_COLUMNS, EVENT_COLUMNS
from sepsis_timing.policy import POLICY_TOML
from sepsis_timing.timeparse import fmt

SEED = 20260101
START = datetime(2026, 1, 1)
DAYS = 120
AS_OF = datetime(2026, 5, 20)
DAY_START, DAY_END = 7, 19

# Planted data faults: rule id to how many times the demo plants it.
PLANTED = {"SP001": 3, "SP002": 3, "SP003": 3, "SP004": 4, "SP005": 3, "SP006": 4, "SP007": 3,
           "SP008": 4, "SP009": 2, "SP010": 3, "SP011": 2, "SP012": 3}

LOCATIONS = ("ED", "INPATIENT", "TRANSFER")
PER_DAY = {"ED": 5.0, "INPATIENT": 2.2, "TRANSFER": 0.8}
ED_HOURS = [3, 2, 2, 2, 2, 2, 3, 4, 5, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 5, 5, 4, 4]
# Chance the antibiotic is late or never given, by location and shift: the planted story.
P_ABX_LATE = {("ED", "day"): 0.05, ("ED", "night"): 0.08, ("TRANSFER", "day"): 0.12,
              ("TRANSFER", "night"): 0.16, ("INPATIENT", "day"): 0.28,
              ("INPATIENT", "night"): 0.55}
ABX_MEDIAN = {"ED": 75, "INPATIENT": 105, "TRANSFER": 85}
ABX_NAMES = ("cefepime", "ceftriaxone", "meropenem", "piperacillin-tazobactam", "ceftazidime",
             "levofloxacin")
SOURCES = ("pneumonia", "urinary", "abdominal", "skin")
ORGANS = ("sbp below 90", "creatinine rise", "altered mentation", "bilirubin rise")
DISPOSITIONS = (("home", 30), ("admitted", 45), ("icu", 20), ("died", 5))
CLEAN_DISPOSITIONS = ("home", "admitted", "icu")


@dataclass
class Ev:
    when: datetime
    type: str
    value: str = ""
    raw_time: str | None = None


@dataclass
class Enc:
    idx: int
    location: str
    arrival: datetime
    weight: float | None
    disposition: str
    t0: datetime
    events: list[Ev] = field(default_factory=list)
    discharge: datetime | None = None
    raw_discharge: str | None = None
    dup_of: int | None = None


def _lognormal(rng: random.Random, med: float, sigma: float) -> int:
    return max(3, round(med * math.exp(sigma * rng.gauss(0, 1))))


def _timing(rng: random.Random, p_late: float, med: float, sigma: float, window: int,
            p_never: float = 0.25) -> int | None:
    """Minutes after time zero, or None when never done. Late means past the window."""
    if rng.random() < p_late:
        return None if rng.random() < p_never else window + rng.randrange(10, 240)
    return min(window - 5, _lognormal(rng, med, sigma))


def _shift(when: datetime) -> str:
    return "day" if DAY_START <= when.hour < DAY_END else "night"


def _round50(x: float) -> int:
    return int(math.ceil(x / 50) * 50)


def _make(rng: random.Random, idx: int, day: datetime, loc: str) -> Enc:
    hour = rng.choices(range(24), weights=ED_HOURS)[0] if loc == "ED" else rng.randrange(24)
    arrival = day + timedelta(hours=hour, minutes=rng.randrange(60))
    gap = rng.randrange(240, 4300) if loc == "INPATIENT" else rng.randrange(12, 75)
    t0 = arrival + timedelta(minutes=gap)
    r = rng.random()
    dispo = "comfort_care" if r < 0.04 else "left_before_treatment" if r < 0.07 else \
        rng.choices([d for d, _ in DISPOSITIONS], [w for _, w in DISPOSITIONS])[0]
    weight = round(min(150.0, max(42.0, rng.gauss(82, 18))), 1)
    enc = Enc(idx, loc, arrival, weight, dispo, t0)
    ev = enc.events

    def add(minutes: float, etype: str, value: str = "") -> None:
        ev.append(Ev(t0 + timedelta(minutes=minutes), etype, value))

    if loc != "INPATIENT":
        ev.append(Ev(arrival + timedelta(minutes=rng.randrange(3, 10)), "triage"))
    first = rng.random() < 0.5
    other = rng.randrange(0, 90)
    add(0 if first else other, "suspicion", rng.choice(SOURCES))
    add(other if first else 0, "organ_dysfunction", rng.choice(ORGANS))
    if dispo == "left_before_treatment":
        enc.discharge = t0 + timedelta(minutes=other + rng.randrange(20, 90))
        return enc
    hypo = rng.random() < 0.3
    persistent = hypo and rng.random() < 0.35
    if hypo:
        add(rng.randrange(0, 90), "hypotension", "persistent" if persistent else "transient")
    value = round(min(18.0, max(0.5, rng.gauss(2.2, 1.8))), 1)
    lac_t = _timing(rng, 0.05, 35, 0.5, 180)
    if lac_t is not None:
        add(lac_t, "lactate", f"{value:.1f}")
    cult_t = _timing(rng, 0.05, 40, 0.5, 180)
    abx_t = _timing(rng, P_ABX_LATE[(loc, _shift(t0))], ABX_MEDIAN[loc], 0.4, 180)
    if abx_t is not None and cult_t is not None and rng.random() < (0.10 if loc ==
                                                                     "INPATIENT" else 0.05):
        cult_t = abx_t + rng.randrange(5, 40)
    elif abx_t is not None and cult_t is not None and cult_t >= abx_t:
        cult_t = max(1, abx_t - rng.randrange(2, 20))
    if cult_t is not None:
        add(cult_t, "blood_culture", "2")
    if abx_t is not None:
        add(abx_t, "antibiotic", rng.choice(ABX_NAMES))
    if value > 2.0 and lac_t is not None:
        rep = _timing(rng, 0.12, 200, 0.4, 360)
        if rep is not None:
            add(max(rep, lac_t + 45), "lactate", f"{value * 0.7:.1f}")
    if hypo or value >= 4.0:
        target = 30 * weight
        total = target * (rng.uniform(1.0, 1.3) if rng.random() > 0.1 else rng.uniform(0.4, 0.85))
        f1 = _timing(rng, 0.08, 70, 0.5, 180)
        if f1 is not None:
            part = _round50(total * 0.6)
            add(f1, "fluid", str(part))
            add(f1 + rng.randrange(15, 50), "fluid", str(_round50(total) - part))
    if persistent:
        vp = _timing(rng, 0.15, 110, 0.4, 360)
        if vp is not None:
            add(vp, "vasopressor", "norepinephrine")
    return enc


def _extra(enc: Enc, minutes: float, etype: str, value: str = "", raw: str | None = None,
           base: datetime | None = None) -> None:
    enc.events.append(Ev((base or enc.t0) + timedelta(minutes=minutes), etype, value, raw))


def build(seed: int = SEED) -> tuple[list[Enc], list[Ev], dict[str, int]]:
    rng = random.Random(seed)
    encs: list[Enc] = []
    for d in range(DAYS):
        day = START + timedelta(days=d)
        scale = 0.8 if day.weekday() >= 5 else 1.0
        for loc in LOCATIONS:
            k = PER_DAY[loc] * scale
            n = int(k) + (1 if rng.random() < k - int(k) else 0)
            for _ in range(n):
                encs.append(_make(rng, len(encs), day, loc))
    pool = [e for e in encs if e.disposition in CLEAN_DISPOSITIONS]
    kinds = ["SP002"] * 3 + ["SP003"] * 3 + ["SP004"] * 4 + ["SP005"] * 3 + ["SP006"] * 3 \
        + ["SP007"] * 3 + ["SP008"] * 4 + ["SP009"] * 2 + ["SP010"] * 3 + ["SP011"] * 2 \
        + ["SP001"] * 3
    chosen = rng.sample(pool, len(kinds))
    plant = {e.idx: k for e, k in zip(chosen, kinds, strict=True)}
    counters: dict[str, int] = {}
    for enc in chosen:
        kind = plant[enc.idx]
        n = counters[kind] = counters.get(kind, 0) + 1
        if kind == "SP004":
            enc.weight = None
            if not any(e.type == "hypotension" for e in enc.events):
                _extra(enc, 20, "hypotension", "transient")
        elif kind == "SP005":
            _extra(enc, 40, "vitals" if n == 1 else "consult" if n == 2 else "sepsis_alert")
        elif kind == "SP006":
            if n == 1:
                _extra(enc, 30, "lactate", "2.4", raw="yesterday")
            elif n == 2:
                _extra(enc, 30, "blood_culture", "2", raw="2026-02-30T09:00")
            else:
                _extra(enc, 30, "fluid", "lots")
        elif kind == "SP008":
            _extra(enc, 540, "lactate", ("high", "n/a", "145.0", "")[n - 1])
        elif kind == "SP009":
            _extra(enc, 60, "fluid", "-500")
        elif kind == "SP010":
            _extra(enc, 30, "antibiotic", "testamycin")
    for enc in encs:
        last = max(e.when for e in enc.events)
        if enc.discharge is None:
            enc.discharge = last + timedelta(minutes=rng.randrange(120, 3000))
    for enc in chosen:
        kind = plant[enc.idx]
        if kind == "SP002":
            _extra(enc, -180, "lactate", "2.1", base=enc.arrival)
        elif kind == "SP003":
            assert enc.discharge
            _extra(enc, 120, "lactate", "2.0", base=enc.discharge)
        elif kind == "SP007":
            _extra(enc, 0, "lactate", "2.2", base=AS_OF + timedelta(days=2 + enc.idx % 5))
        elif kind == "SP011":
            assert enc.discharge
            enc.raw_discharge = fmt(enc.arrival - timedelta(hours=5))
    # SP012: encounters with a lactate and a culture but no suspicion or organ dysfunction.
    for _ in range(PLANTED["SP012"]):
        day = START + timedelta(days=rng.randrange(DAYS))
        enc = Enc(len(encs), "ED", day + timedelta(hours=rng.randrange(8, 20)),
                  round(rng.gauss(80, 12), 1), "home", day)
        ev = enc.events
        ev.append(Ev(enc.arrival + timedelta(minutes=5), "triage"))
        ev.append(Ev(enc.arrival + timedelta(minutes=30), "lactate", "1.8"))
        ev.append(Ev(enc.arrival + timedelta(minutes=45), "blood_culture", "2"))
        enc.discharge = enc.arrival + timedelta(hours=rng.randrange(3, 9))
        encs.append(enc)
    encs.sort(key=lambda e: (e.arrival, e.idx))
    dups = [e for e in chosen if plant[e.idx] == "SP001"]
    for e in dups:
        e.dup_of = e.idx
    orphan = Ev(START + timedelta(days=40, hours=9), "lactate", "2.0")
    return encs, [orphan], dict(PLANTED)


def _ids(encs: list[Enc]) -> dict[int, str]:
    return {e.idx: f"E{n:06d}" for n, e in enumerate(encs, 1)}


def encounters_csv(seed: int = SEED) -> str:
    encs, _, _ = build(seed)
    ids = _ids(encs)
    lines = [",".join(ENCOUNTER_COLUMNS)]

    def row(e: Enc) -> str:
        disc = e.raw_discharge if e.raw_discharge is not None else fmt(e.discharge or e.arrival)
        w = "" if e.weight is None else f"{e.weight:.1f}"
        return ",".join([ids[e.idx], fmt(e.arrival), disc, e.location, w, e.disposition])

    lines += [row(e) for e in encs]
    # Duplicates are repeated rows; the first three planted ones go at the end of the file.
    lines += [row(e) for e in encs if e.dup_of is not None]
    return "\n".join(lines) + "\n"


def events_csv(seed: int = SEED) -> str:
    encs, orphans, _ = build(seed)
    ids = _ids(encs)
    lines = [",".join(EVENT_COLUMNS)]
    for e in encs:
        for ev in sorted(e.events, key=lambda x: x.when):
            lines.append(",".join([ids[e.idx], ev.type, ev.raw_time or fmt(ev.when), ev.value]))
    for ev in orphans:
        lines.append(",".join(["E999999", ev.type, fmt(ev.when), ev.value]))
    return "\n".join(lines) + "\n"


def write_demo(folder: str | Path, inputs_only: bool = False) -> list[Path]:
    """Write the inputs and policy, then every output unless inputs_only."""
    from sepsis_timing.analysis import analyze
    from sepsis_timing.html_report import to_html
    from sepsis_timing.loader import load_text
    from sepsis_timing.policy import load_policy_text
    from sepsis_timing.reports import issues_csv, to_json, to_text

    out = Path(folder)
    (out / "out").mkdir(parents=True, exist_ok=True)
    enc, ev = encounters_csv(), events_csv()
    files = {out / "encounters.csv": enc, out / "events.csv": ev,
             out / "policy.toml": POLICY_TOML}
    if not inputs_only:
        policy = load_policy_text(POLICY_TOML)
        an = analyze(load_text(enc, ev, policy), policy)
        files[out / "out" / "issues.csv"] = issues_csv(an)
        files[out / "out" / "report.txt"] = to_text(an)
        files[out / "out" / "report.json"] = to_json(an)
        files[out / "out" / "report.html"] = to_html(an)
    for p, t in files.items():
        p.write_text(t, encoding="utf-8", newline="\n")
    return list(files)
