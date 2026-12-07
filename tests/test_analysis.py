from datetime import datetime, timedelta

import pytest
from helpers import POLICY, T0, clean, criteria, ds, enc, ev, one, rules_of, run, with_policy

from sepsis_timing.analysis import exclusion_reason, time_zero
from sepsis_timing.policy import STEPS

NIGHT = datetime(2026, 1, 5, 22, 0)


def status(case, step):
    return case.steps[step].status


# time zero
def test_time_zero_earliest_of_criteria():
    d = ds([enc()], [ev("E1", "suspicion", 20), ev("E1", "organ_dysfunction", 50)])
    assert time_zero(d.encounters[0], POLICY) == T0 + timedelta(minutes=20)


def test_time_zero_latest_anchor():
    p = with_policy(anchor="latest")
    d = ds([enc()], [ev("E1", "suspicion", 20), ev("E1", "organ_dysfunction", 50)], p)
    assert time_zero(d.encounters[0], p) == T0 + timedelta(minutes=50)


@pytest.mark.parametrize("gap,found", [(0, True), (359, True), (360, True), (361, False)])
def test_time_zero_window(gap, found):
    d = ds([enc()], [ev("E1", "suspicion", 0), ev("E1", "organ_dysfunction", gap)])
    assert (time_zero(d.encounters[0], POLICY) is not None) is found


@pytest.mark.parametrize("types", [["suspicion"], ["organ_dysfunction"], ["triage"], []])
def test_time_zero_needs_both_criteria(types):
    d = ds([enc()], [ev("E1", t, 0) for t in types])
    assert time_zero(d.encounters[0], POLICY) is None


def test_time_zero_finds_a_later_qualifying_pair():
    evs = [ev("E1", "organ_dysfunction", 0), ev("E1", "suspicion", 600),
           ev("E1", "organ_dysfunction", 660)]
    d = ds([enc()], evs)
    assert time_zero(d.encounters[0], POLICY) == T0 + timedelta(minutes=600)


def test_time_zero_latest_anchor_uses_first_completed_pair():
    p = with_policy(anchor="latest")
    evs = [ev("E1", "suspicion", 0), ev("E1", "organ_dysfunction", 30),
           ev("E1", "organ_dysfunction", 90)]
    assert time_zero(ds([enc()], evs, p).encounters[0], p) == T0 + timedelta(minutes=30)


def test_time_zero_triage_method():
    p = with_policy(method="triage")
    d = ds([enc()], [ev("E1", "triage", -20), *criteria()], p)
    assert time_zero(d.encounters[0], p) == T0 - timedelta(minutes=20)


def test_time_zero_triage_method_ignores_criteria():
    p = with_policy(method="triage")
    assert time_zero(ds([enc()], criteria(), p).encounters[0], p) is None


def test_time_zero_criteria_then_triage_falls_back():
    p = with_policy(method="criteria_then_triage")
    d = ds([enc()], [ev("E1", "triage", -20)], p)
    assert time_zero(d.encounters[0], p) == T0 - timedelta(minutes=20)


def test_time_zero_criteria_then_triage_prefers_criteria():
    p = with_policy(method="criteria_then_triage")
    d = ds([enc()], [ev("E1", "triage", -20), *criteria()], p)
    assert time_zero(d.encounters[0], p) == T0


def test_time_zero_window_is_editable():
    p = with_policy(criteria_window_h=1)
    d = ds([enc()], [ev("E1", "suspicion", 0), ev("E1", "organ_dysfunction", 90)], p)
    assert time_zero(d.encounters[0], p) is None


# per-step basics
def test_clean_case_meets_everything_due():
    c = one(clean())
    assert c.bundle == "met" and c.t0 == T0
    assert [status(c, s) for s in STEPS] == ["met", "met", "met", "met", "na", "na", "na"]


@pytest.mark.parametrize("step,etype,value,window", [
    ("lactate", "lactate", "1.5", 180), ("blood_culture", "blood_culture", "2", 180),
    ("antibiotic", "antibiotic", "cefepime", 180)])
@pytest.mark.parametrize("delta,want", [(0, "met"), (179, "met"), (180, "met"), (181, "missed"),
                                         (500, "missed")])
def test_window_edges(step, etype, value, window, delta, want):
    base = [e for e in clean() if e["event_type"] != etype]
    c = one(base + [ev("E1", etype, delta, value)])
    assert status(c, step) == want


@pytest.mark.parametrize("etype,step", [("lactate", "lactate"), ("blood_culture", "blood_culture"),
                                        ("antibiotic", "antibiotic")])
def test_never_done_is_missed_without_delay(etype, step):
    c = one([e for e in clean() if e["event_type"] != etype])
    assert status(c, step) == "missed" and c.steps[step].delay is None
    assert c.steps[step].detail == "never done"


def test_late_antibiotic_records_its_delay():
    c = one([e for e in clean() if e["event_type"] != "antibiotic"]
            + [ev("E1", "antibiotic", 250, "cefepime")])
    assert c.steps["antibiotic"].delay == 250 and "250 min" in c.steps["antibiotic"].detail


@pytest.mark.parametrize("delta,want", [(-361, "missed"), (-360, "met"), (-60, "met")])
def test_lookback_counts_events_before_time_zero(delta, want):
    base = [e for e in clean() if e["event_type"] != "antibiotic"]
    c = one(base + [ev("E1", "antibiotic", delta, "cefepime")], arrival="2026-01-04T00:00")
    assert status(c, "antibiotic") == want


def test_event_before_time_zero_has_zero_delay():
    base = [e for e in clean() if e["event_type"] != "antibiotic"]
    c = one(base + [ev("E1", "antibiotic", -20, "cefepime")])
    assert c.steps["antibiotic"].delay == 0 and status(c, "antibiotic") == "met"


def test_antibiotic_window_is_policy_driven():
    p = with_policy(steps={**POLICY.steps, "antibiotic": POLICY.steps["antibiotic"].__class__(
        1.0, 6.0, True)})
    assert status(one(clean(abx_at=90), p), "antibiotic") == "missed"
    assert status(one(clean(abx_at=60), p), "antibiotic") == "met"


# cultures before antibiotics
@pytest.mark.parametrize("culture_at,want", [(40, "met"), (60, "met"), (61, "missed"),
                                              (100, "missed")])
def test_cultures_first(culture_at, want):
    assert status(one(clean(culture_at=culture_at)), "cultures_first") == want


def test_cultures_first_missed_when_no_culture():
    c = one([e for e in clean() if e["event_type"] != "blood_culture"])
    assert status(c, "cultures_first") == "missed" and "no culture" in c.steps[
        "cultures_first"].detail


def test_cultures_first_na_without_antibiotic_in_window():
    c = one(clean(abx_at=400))
    assert status(c, "cultures_first") == "na" and c.bundle == "missed"


# repeat lactate
@pytest.mark.parametrize("value,due", [("2.0", False), ("2.1", True), ("1.0", False),
                                        ("9.0", True)])
def test_repeat_lactate_due_above_elevated(value, due):
    c = one(clean(lactate=value))
    assert (status(c, "repeat_lactate") != "na") is due


def test_repeat_lactate_met_and_missed():
    base = clean(lactate="3.0")
    assert status(one(base + [ev("E1", "lactate", 200, "2.0")]), "repeat_lactate") == "met"
    assert status(one(base + [ev("E1", "lactate", 361, "2.0")]), "repeat_lactate") == "missed"
    c = one(base)
    assert status(c, "repeat_lactate") == "missed" and c.bundle == "missed"


def test_repeat_lactate_window_edge():
    base = clean(lactate="3.0")
    assert status(one(base + [ev("E1", "lactate", 360, "2.0")]), "repeat_lactate") == "met"


def test_unusable_lactate_value_does_not_count_as_drawn():
    c = one(clean(lactate="high"))
    assert status(c, "repeat_lactate") == "na" and status(c, "lactate") == "missed"


def test_repeat_must_follow_the_first_lactate():
    base = [e for e in clean(lactate="3.0") if e["event_type"] != "lactate"]
    c = one(base + [ev("E1", "lactate", 30, "3.0")])
    assert status(c, "repeat_lactate") == "missed"


# fluids
def hypo(value="transient", minutes=20):
    return [ev("E1", "hypotension", minutes, value)]


@pytest.mark.parametrize("weight,volume,want", [
    ("80", "2400", "met"), ("80", "2399", "missed"), ("50", "1500", "met"),
    ("100", "3000", "met"), ("100", "2999", "missed")])
def test_fluid_target_is_30_ml_per_kg(weight, volume, want):
    c = one(clean() + hypo() + [ev("E1", "fluid", 60, volume)], weight=weight)
    assert status(c, "fluids") == want


def test_fluid_volumes_add_up():
    c = one(clean() + hypo() + [ev("E1", "fluid", 60, "1200"), ev("E1", "fluid", 100, "1200")])
    assert status(c, "fluids") == "met" and c.steps["fluids"].delay == 100
    assert c.fluid_given == 2400 and c.fluid_target == 2400


def test_fluids_late_boluses_do_not_count_in_window():
    c = one(clean() + hypo() + [ev("E1", "fluid", 60, "1200"), ev("E1", "fluid", 200, "1200")])
    assert status(c, "fluids") == "missed" and c.fluid_given == 1200
    assert c.steps["fluids"].delay == 200


def test_fluids_min_fraction_is_policy_driven():
    p = with_policy(fluid_min_fraction=0.5)
    c = one(clean() + hypo() + [ev("E1", "fluid", 60, "1200")], p)
    assert status(c, "fluids") == "met"


def test_fluids_ml_per_kg_is_policy_driven():
    p = with_policy(fluid_ml_per_kg=20)
    c = one(clean() + hypo() + [ev("E1", "fluid", 60, "1600")], p)
    assert status(c, "fluids") == "met" and c.fluid_target == 1600


def test_fluids_due_for_high_lactate_without_hypotension():
    c = one(clean(lactate="4.0") + [ev("E1", "fluid", 60, "2400")])
    assert status(c, "fluids") == "met"
    assert status(one(clean(lactate="3.9")), "fluids") == "na"


def test_fluids_na_when_not_hypotensive_and_lactate_low():
    c = one(clean())
    assert status(c, "fluids") == "na" and c.fluid_target is None


def test_hypotension_outside_trigger_window_does_not_trigger():
    assert status(one(clean() + hypo(minutes=361)), "fluids") == "na"
    assert status(one(clean() + hypo(minutes=360)), "fluids") == "missed"


def test_hypotension_before_time_zero_does_not_trigger():
    assert status(one(clean() + hypo(minutes=-5)), "fluids") == "na"


def test_fluids_missed_when_never_given():
    c = one(clean() + hypo())
    assert status(c, "fluids") == "missed" and "0 of 2400" in c.steps["fluids"].detail


def test_missing_weight_makes_fluids_na_and_flags_sp004():
    r = run([enc(weight="")], clean() + hypo())
    assert r.cases[0].steps["fluids"].status == "na"
    [i] = [i for i in r.issues if i.rule == "SP004"]
    assert i.file == "encounters.csv" and i.line == 2 and i.field == "weight_kg"


def test_missing_weight_not_flagged_when_fluids_not_due():
    assert "SP004" not in rules_of([enc(weight="")], clean())


def test_unreadable_weight_also_flags_sp004_when_fluids_due():
    assert rules_of([enc(weight="heavy")], clean() + hypo()).count("SP004") == 1


def test_missing_weight_not_flagged_for_excluded_encounter():
    assert "SP004" not in rules_of([enc(weight="", dispo="comfort_care")], clean() + hypo())


# vasopressors
def test_vasopressor_due_only_for_persistent_hypotension():
    assert status(one(clean() + hypo("transient")), "vasopressor") == "na"
    assert status(one(clean() + hypo("persistent")), "vasopressor") == "missed"


@pytest.mark.parametrize("delta,want", [(100, "met"), (360, "met"), (361, "missed")])
def test_vasopressor_window(delta, want):
    c = one(clean() + hypo("persistent") + [ev("E1", "vasopressor", delta, "norepinephrine")])
    assert status(c, "vasopressor") == want


# bundle
def test_bundle_missed_if_any_due_step_missed():
    assert one(clean(abx_at=300)).bundle == "missed"


def test_step_outside_bundle_does_not_count():
    from sepsis_timing.policy import StepPolicy

    steps = {**POLICY.steps, "antibiotic": StepPolicy(3.0, 6.0, False)}
    p = with_policy(steps=steps)
    c = one(clean(abx_at=300), p)
    assert status(c, "antibiotic") == "missed" and c.bundle == "met"


def test_na_steps_do_not_fail_the_bundle():
    assert one(clean()).failing() == [] and one(clean(abx_at=300)).failing() == ["antibiotic"]


def test_all_steps_out_of_bundle_is_no_step_due():
    from sepsis_timing.policy import StepPolicy

    steps = {s: StepPolicy(sp.window_h, sp.lookback_h, False) for s, sp in POLICY.steps.items()}
    r = run([enc()], clean(), with_policy(steps=steps))
    assert r.cases[0].excluded == "no_step_due" and r.totals["assessed"] == 0


# SP012 and exclusions
def test_sp012_when_time_zero_not_determinable():
    r = run([enc()], [ev("E1", "lactate", 0, "1.0")])
    assert [i.rule for i in r.issues] == ["SP012"]
    assert r.cases[0].excluded == "time_zero_not_determinable"


def test_sp012_applies_even_to_excluded_dispositions():
    assert "SP012" in rules_of([enc(dispo="comfort_care")], [])


def test_unusable_record_has_no_sp012():
    r = run([enc(loc="MARS")], [])
    assert [i.rule for i in r.issues] == ["SP006"] and r.cases[0].excluded == "unusable_record"


@pytest.mark.parametrize("dispo", ["comfort_care", "left_before_treatment"])
def test_default_disposition_exclusions(dispo):
    c = one(clean(), dispo=dispo)
    assert c.excluded == f"disposition:{dispo}" and c.bundle is None


def test_other_dispositions_are_included():
    assert one(clean(), dispo="died").excluded is None


def test_disposition_exclusion_is_case_insensitive():
    assert one(clean(), dispo="Comfort_Care").excluded == "disposition:comfort_care"


def test_transfer_exclusion_is_configurable():
    p = with_policy(excl_locations=("TRANSFER",))
    assert one(clean(), p, loc="TRANSFER").excluded == "arrival:TRANSFER"
    assert one(clean(), p, loc="ED").excluded is None
    assert one(clean(), loc="TRANSFER").excluded is None


def test_short_stay_exclusion():
    p = with_policy(min_stay_h=24)
    short = enc(arrival="2026-01-05T08:30", discharge="2026-01-05T20:00")
    assert exclusion_reason(ds([short], [], p).encounters[0], p) == "short_stay"
    assert exclusion_reason(ds([enc()], [], p).encounters[0], p) is None


def test_exclusion_rows_list_configured_reasons_with_zeros():
    r = run([enc("E1"), enc("E2", dispo="comfort_care")], clean("E1") + clean("E2"))
    got = {x["reason"]: x["n"] for x in r.exclusions}
    assert got["disposition:comfort_care"] == 1 and got["disposition:left_before_treatment"] == 0
    assert got["assessed"] == 1 and got["short_stay"] == 0


def test_exclusions_add_up_to_encounters():
    r = run([enc("E1"), enc("E2", dispo="comfort_care"), enc("E3")],
            clean("E1") + clean("E2") + [ev("E3", "lactate", 0, "1.0")])
    assert sum(x["n"] for x in r.exclusions) == r.totals["encounters"] == 3


# groups
def mixed():
    encs, evs = [], []
    for i, (loc, abx) in enumerate([("ED", 60), ("ED", 60), ("ED", 400), ("INPATIENT", 400),
                                    ("INPATIENT", 60)]):
        eid = f"E{i}"
        encs.append(enc(eid, loc=loc))
        evs += clean(eid, abx_at=abx)
    return run(encs, evs)


def test_bundle_rate_by_location():
    g = {r["key"]: r for r in mixed().groups["location"]}
    assert (g["ED"]["n"], g["ED"]["met"], g["ED"]["pct"]) == (3, 2, 66.7)
    assert (g["INPATIENT"]["met"], g["TRANSFER"]["n"]) == (1, 0)


def test_group_rows_keep_policy_location_order():
    assert [r["key"] for r in mixed().groups["location"]] == ["ED", "INPATIENT", "TRANSFER"]


def test_per_step_rate_in_group():
    ed = next(r for r in mixed().groups["location"] if r["key"] == "ED")
    assert ed["steps"]["antibiotic"] == {"n": 3, "met": 2, "pct": 66.7}
    assert ed["steps"]["vasopressor"]["n"] == 0


def test_groups_by_month_shift_and_weekday():
    encs = [enc("E1"), enc("E2"), enc("E3")]
    night = datetime(2026, 2, 10, 22, 0)  # a Tuesday night
    evs = clean("E1") + clean("E2", t0=night) + clean("E3", t0=datetime(2026, 2, 8, 9, 0))
    encs[1] = enc("E2", arrival="2026-02-10T21:00")
    encs[2] = enc("E3", arrival="2026-02-08T08:00")
    g = run(encs, evs).groups
    assert [(r["key"], r["n"]) for r in g["month"]] == [("2026-01", 1), ("2026-02", 2)]
    assert {r["key"]: r["n"] for r in g["shift"]} == {"day": 2, "night": 1}
    w = {r["key"]: r["n"] for r in g["weekday"]}
    assert w["Mon"] == 1 and w["Tue"] == 1 and w["Sun"] == 1 and sum(w.values()) == 3


def test_weekdays_in_order():
    assert [r["key"] for r in mixed().groups["weekday"]] == [
        "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def test_groups_exclude_excluded_encounters():
    r = run([enc("E1"), enc("E2", dispo="comfort_care")], clean("E1") + clean("E2"))
    assert sum(g["n"] for g in r.groups["month"]) == 1


# failing step, delays, totals
def test_most_common_failing_step():
    f = mixed().failing
    assert f[0]["step"] == "antibiotic" and f[0]["encounters"] == 2 and f[0]["share"] == 100.0
    assert f[0]["sole"] == 2


def test_failing_ties_break_by_step_order():
    r = run([enc("E1"), enc("E2")], clean("E1", abx_at=400) + clean("E2", lactate_at=400))
    assert [x["step"] for x in r.failing[:2]] == ["lactate", "antibiotic"]


def test_failing_empty_when_nothing_missed():
    r = run([enc()], clean())
    assert all(f["encounters"] == 0 for f in r.failing) and r.failing[0]["share"] == 0.0


def test_delay_distribution():
    encs = [enc(f"E{i}") for i in range(5)]
    evs = []
    for i, a in enumerate([30, 60, 90, 120, 400]):
        evs += clean(f"E{i}", abx_at=a)
    d = next(x for x in run(encs, evs).delays if x["step"] == "antibiotic")
    assert (d["n"], d["timed"], d["never"], d["late"]) == (5, 5, 0, 1)
    assert d["median"] == 90 and d["window"] == 180
    assert d["p90"] == pytest.approx(288)


def test_delay_counts_never_done():
    r = run([enc()], [e for e in clean() if e["event_type"] != "antibiotic"])
    d = next(x for x in r.delays if x["step"] == "antibiotic")
    assert d["never"] == 1 and d["median"] is None and d["p90"] is None


def test_delay_rows_cover_every_timed_step():
    timed = [s for s in STEPS if s != "cultures_first"]
    assert [d["step"] for d in run([enc()], clean()).delays] == timed


def test_totals():
    r = mixed()
    t = r.totals
    assert (t["encounters"], t["assessed"], t["bundle_met"], t["bundle_pct"]) == (5, 5, 3, 60.0)
    assert t["issues"] == 0 and t["flagged_encounters"] == 0


def test_totals_count_findings_by_severity():
    r = run([enc(weight="")], clean() + hypo() + [ev("E1", "lactate", -300, "1.0")])
    assert (r.totals["errors"], r.totals["warnings"]) == (1, 1)
    assert r.totals["flagged_encounters"] == 1


def test_issues_sorted_by_file_then_line():
    r = run([enc("E1"), enc("E2", weight="")], [ev("E2", "hypotension", 5, "transient"),
                                                 ev("E1", "lactate", -300, "1.0")] + criteria("E2"))
    keys = [(i.file, i.line) for i in r.issues]
    assert keys == sorted(keys) and len(keys) == 3


# fluids and ordering summaries, story
def test_fluid_summary():
    encs = [enc("E1"), enc("E2"), enc("E3")]
    evs = (clean("E1") + hypo_for("E1") + [ev("E1", "fluid", 60, "2400")]
           + clean("E2") + hypo_for("E2") + [ev("E2", "fluid", 60, "800")]
           + clean("E3"))
    f = run(encs, evs).fluids
    assert (f["n"], f["met"], f["pct"]) == (2, 1, 50.0)
    assert f["median_ratio_pct"] == 66.7 and f["under_half"] == 1
    assert f["median_ml_per_kg"] == 20.0


def hypo_for(eid):
    return [ev(eid, "hypotension", 20, "transient")]


def test_ordering_summary():
    r = run([enc("E1"), enc("E2"), enc("E3")],
            clean("E1") + clean("E2", culture_at=100) + clean("E3", abx_at=400))
    assert r.ordering == {"n": 2, "met": 1, "missed": 1, "pct": 50.0}


def test_story_needs_all_four_cells():
    assert mixed().story is None


def test_story_rates():
    encs, evs = [], []
    plan = [("ED", T0, 60), ("ED", T0, 400), ("INPATIENT", T0, 400),
            ("ED", NIGHT, 60), ("INPATIENT", NIGHT, 400)]
    for i, (loc, t0, abx) in enumerate(plan):
        eid = f"E{i}"
        encs.append(enc(eid, loc=loc, arrival=(t0 - timedelta(minutes=30)).strftime(
            "%Y-%m-%dT%H:%M")))
        evs += clean(eid, t0=t0, abx_at=abx)
    s = run(encs, evs).story
    assert s["cells"]["ED/day"] == {"n": 2, "missed": 1, "pct": 50.0}
    assert s["cells"]["INPATIENT/night"]["pct"] == 100.0
    assert s["ed"]["n"] == 3 and s["inpatient"]["missed"] == 2


# timeline
def test_timeline_lists_missed_cases_with_events():
    r = mixed()
    assert len(r.timeline) == 2 and all(t["failing"] for t in r.timeline)
    t = r.timeline[0]
    assert t["location"] == "INPATIENT" and t["events"][0][1] <= t["events"][-1][1]
    assert t["steps"]["antibiotic"][0] == "missed"


def test_timeline_is_capped():
    encs = [enc(f"E{i}") for i in range(10)]
    evs = [e for i in range(10) for e in clean(f"E{i}", abx_at=400)]
    assert len(run(encs, evs).timeline) == 6
