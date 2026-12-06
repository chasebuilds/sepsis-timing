import csv
import io
import re
from collections import Counter

import pytest

from sepsis_timing.analysis import analyze
from sepsis_timing.demo import AS_OF, DAYS, PLANTED, SEED, START, encounters_csv, events_csv
from sepsis_timing.loader import load_text
from sepsis_timing.policy import default_policy
from sepsis_timing.rules import RULES

POLICY = default_policy()
ENC, EV = encounters_csv(), events_csv()
AN = analyze(load_text(ENC, EV, POLICY), POLICY)
COUNTS = Counter(i.rule for i in AN.issues)


def rows(text):
    return list(csv.DictReader(io.StringIO(text)))


@pytest.mark.parametrize("rid", list(RULES))
def test_every_rule_fires_exactly_its_planted_count(rid):
    assert COUNTS[rid] == PLANTED[rid] > 0


def test_nothing_else_fires():
    assert set(COUNTS) == set(PLANTED) == set(RULES)
    assert sum(COUNTS.values()) == sum(PLANTED.values()) == len(AN.issues)


def test_generator_is_deterministic():
    assert encounters_csv(SEED) == ENC and events_csv(SEED) == EV


def test_a_different_seed_differs_but_still_plants_exactly():
    other = encounters_csv(7), events_csv(7)
    assert other != (ENC, EV)
    an = analyze(load_text(*other, POLICY), POLICY)
    assert dict(Counter(i.rule for i in an.issues)) == PLANTED


def test_seed_is_an_int_and_dates_are_fixed():
    assert isinstance(SEED, int) and START.year == 2026 and DAYS == 120
    assert AS_OF > START


def test_ids_look_synthetic_and_sequential():
    ids = [r["encounter_id"] for r in rows(ENC)]
    assert all(re.fullmatch(r"E\d{6}", i) for i in ids)
    first = ids[: len(set(ids))]
    assert first == [f"E{n:06d}" for n in range(1, len(first) + 1)]


def test_encounters_are_in_arrival_order():
    first = rows(ENC)[: len(set(r["encounter_id"] for r in rows(ENC)))]
    arrivals = [r["arrival"] for r in first]
    assert arrivals == sorted(arrivals)


def test_locations_and_mix():
    c = Counter(r["arrival_location"] for r in rows(ENC))
    assert set(c) == {"ED", "INPATIENT", "TRANSFER"}
    assert c["ED"] > c["INPATIENT"] > c["TRANSFER"]


def test_dispositions_include_the_exclusions():
    d = {r["disposition"] for r in rows(ENC)}
    assert {"comfort_care", "left_before_treatment", "home", "admitted", "icu", "died"} == d


def test_scale():
    assert 800 < len(rows(ENC)) < 1100 and 5000 < len(rows(EV)) < 9000


def test_event_types_are_known_except_the_planted_unknowns():
    types = Counter(r["event_type"] for r in rows(EV))
    unknown = {t for t in types if t not in (
        "triage", "suspicion", "organ_dysfunction", "hypotension", "lactate", "blood_culture",
        "antibiotic", "fluid", "vasopressor")}
    assert unknown == {"vitals", "consult", "sepsis_alert"}


def test_headers():
    assert ENC.splitlines()[0] == (
        "encounter_id,arrival,discharge,arrival_location,weight_kg,disposition")
    assert EV.splitlines()[0] == "encounter_id,event_type,time,value"


def test_files_end_with_newline_and_have_no_carriage_return():
    for t in (ENC, EV):
        assert t.endswith("\n") and "\r" not in t


def test_no_patient_columns():
    for head in (ENC.splitlines()[0], EV.splitlines()[0]):
        for word in ("name", "mrn", "dob", "birth", "address", "phone", "patient"):
            assert word not in head.lower()


def test_weights_are_plausible():
    ws = [float(r["weight_kg"]) for r in rows(ENC) if r["weight_kg"]]
    assert 40 <= min(ws) and max(ws) <= 150


def test_four_encounters_have_no_weight():
    assert sum(1 for r in rows(ENC) if not r["weight_kg"]) == PLANTED["SP004"]


def test_antibiotic_names_come_from_the_policy_list():
    names = {r["value"] for r in rows(EV) if r["event_type"] == "antibiotic"}
    assert names - set(POLICY.antibiotics) == {"testamycin"}


# the planted story
def cell(loc, shift):
    return AN.story["cells"][f"{loc}/{shift}"]["pct"]


def test_story_inpatient_far_worse_than_ed():
    assert AN.story["inpatient"]["pct"] > 4 * AN.story["ed"]["pct"]


def test_story_worsens_on_nights():
    assert cell("INPATIENT", "night") > cell("INPATIENT", "day") > cell("ED", "day")
    assert cell("ED", "night") > cell("ED", "day")
    assert cell("INPATIENT", "night") > 50


def test_story_makes_inpatient_the_weak_location_for_the_bundle():
    g = {r["key"]: r["pct"] for r in AN.groups["location"]}
    assert g["INPATIENT"] < g["ED"] - 20 and g["INPATIENT"] < g["TRANSFER"]


def test_antibiotic_is_the_most_common_failing_step():
    assert AN.failing[0]["step"] == "antibiotic"


def test_timeline_starts_with_an_inpatient_antibiotic_miss():
    t = AN.timeline[0]
    assert t["location"] == "INPATIENT" and "antibiotic" in t["failing"]


def test_exclusions_and_time_zero():
    ex = {x["reason"]: x["n"] for x in AN.exclusions}
    assert ex["disposition:comfort_care"] > 10 and ex["disposition:left_before_treatment"] > 10
    assert ex["time_zero_not_determinable"] == PLANTED["SP012"]


def test_every_step_is_due_for_someone():
    assert all(s["n"] > 0 for s in AN.steps)


def test_all_clean_events_are_before_as_of():
    bad = [r for r in rows(EV) if re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d", r["time"])
           and r["time"] > AS_OF.strftime("%Y-%m-%dT%H:%M")]
    assert len(bad) == PLANTED["SP007"]
