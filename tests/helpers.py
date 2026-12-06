"""Small builders shared by the tests."""

from dataclasses import replace
from datetime import datetime, timedelta

from sepsis_timing.analysis import analyze
from sepsis_timing.loader import parse_rows
from sepsis_timing.policy import default_policy
from sepsis_timing.timeparse import fmt

POLICY = default_policy()
T0 = datetime(2026, 1, 5, 9, 0)  # a Monday, day shift


def enc(eid="E1", arrival=None, discharge="2026-01-08T09:00", loc="ED", weight="80",
        dispo="home", **over):
    if arrival is None:
        arrival = fmt(T0 - timedelta(minutes=30))
    row = {"encounter_id": eid, "arrival": arrival,
           "discharge": discharge, "arrival_location": loc, "weight_kg": weight,
           "disposition": dispo}
    row.update(over)
    return row


def ev(eid, etype, minutes=0, value="", t0=T0, **over):
    row = {"encounter_id": eid, "event_type": etype, "time": fmt(t0 + timedelta(minutes=minutes)),
           "value": value}
    row.update(over)
    return row


def criteria(eid="E1", t0=T0):
    return [ev(eid, "suspicion", 0, "pneumonia", t0), ev(eid, "organ_dysfunction", 10, "x", t0)]


def clean(eid="E1", t0=T0, lactate="1.5", abx_at=60, culture_at=40, lactate_at=30):
    """A bundle that meets every due step: low lactate, no hypotension."""
    return criteria(eid, t0) + [ev(eid, "lactate", lactate_at, lactate, t0),
                                ev(eid, "blood_culture", culture_at, "2", t0),
                                ev(eid, "antibiotic", abx_at, "cefepime", t0)]


def ds(encs, evs, policy=POLICY):
    return parse_rows(encs, evs, policy)


def run(encs, evs, policy=POLICY):
    return analyze(ds(encs, evs, policy), policy)


def one(evs, policy=POLICY, **enc_over):
    """Analyze one encounter E1 with the given events; return its Case."""
    return run([enc(**enc_over)], evs, policy).cases[0]


def rules_of(encs, evs, policy=POLICY):
    return [i.rule for i in run(encs, evs, policy).issues]


def with_policy(**kw):
    return replace(POLICY, **kw)
