from datetime import datetime

import pytest

from sepsis_timing.policy import (
    POLICY_TOML,
    STEP_LABELS,
    STEPS,
    PolicyError,
    default_policy,
    load_policy,
    load_policy_text,
)


def patched(old, new):
    assert old in POLICY_TOML, old
    return load_policy_text(POLICY_TOML.replace(old, new, 1))


def test_default_values():
    p = default_policy()
    assert p.as_of == datetime(2026, 5, 20)
    assert (p.method, p.anchor, p.criteria_window_h) == ("criteria", "earliest", 6.0)
    assert (p.fluid_ml_per_kg, p.fluid_min_fraction, p.trigger_window_h) == (30.0, 1.0, 6.0)
    assert (p.lactate_elevated, p.lactate_high) == (2.0, 4.0)
    assert p.locations == ("ED", "INPATIENT", "TRANSFER")
    assert p.excl_dispositions == ("comfort_care", "left_before_treatment")


@pytest.mark.parametrize("step,window,back", [
    ("lactate", 3, 6), ("blood_culture", 3, 6), ("antibiotic", 3, 6), ("cultures_first", None, 0),
    ("repeat_lactate", 6, 0), ("fluids", 3, 0), ("vasopressor", 6, 0)])
def test_default_step_windows(step, window, back):
    sp = default_policy().steps[step]
    assert sp.window_h == window and sp.lookback_h == back and sp.in_bundle


def test_every_step_is_labelled_and_present():
    p = default_policy()
    assert set(p.steps) == set(STEPS) == set(STEP_LABELS)


def test_builtin_text_equals_dataclass_defaults():
    from sepsis_timing.policy import Policy

    d, p = Policy(), default_policy()
    assert d.steps == p.steps
    for f in ("fluid_ml_per_kg", "method", "anchor", "day_start", "day_end", "lactate_min",
              "lactate_max", "locations", "antibiotics", "excl_dispositions", "min_stay_h"):
        assert getattr(d, f) == getattr(p, f), f


@pytest.mark.parametrize("hour,shift", [(0, "night"), (6, "night"), (7, "day"), (12, "day"),
                                         (18, "day"), (19, "night"), (23, "night")])
def test_shift(hour, shift):
    assert default_policy().shift(datetime(2026, 1, 5, hour, 30)) == shift


def test_shift_hours_editable():
    p = patched("day_start = 7", "day_start = 8")
    assert p.shift(datetime(2026, 1, 5, 7, 30)) == "night"


def test_window_editable():
    p = patched("[steps.antibiotic]\nwindow_hours = 3", "[steps.antibiotic]\nwindow_hours = 1")
    assert p.steps["antibiotic"].window_h == 1.0


def test_step_can_leave_bundle():
    p = patched("[steps.vasopressor]\nwindow_hours = 6\nlookback_hours = 0\nin_bundle = true",
                "[steps.vasopressor]\nin_bundle = false")
    assert not p.steps["vasopressor"].in_bundle and p.steps["vasopressor"].window_h == 6.0


def test_antibiotic_names_lowercased():
    p = load_policy_text('[antibiotics]\nnames = ["Cefepime", " MEROPENEM "]')
    assert p.antibiotics == ("cefepime", "meropenem")


def test_locations_uppercased():
    assert load_policy_text('[locations]\nnames = ["ed", "ward"]').locations == ("ED", "WARD")


def test_empty_text_gives_defaults():
    p = load_policy_text("")
    assert p.method == "criteria" and p.as_of is None and set(p.steps) == set(STEPS)


@pytest.mark.parametrize("text", [
    "[policy]\nbogus = 1", "[nope]\na = 1", "[time_zero]\nmethod = 'guess'",
    "[time_zero]\nanchor = 'middle'", "[time_zero]\nwindow_hours = -1",
    "[time_zero]\nwindow_hours = 'x'", "[policy]\nas_of = '2026-02-30T00:00'",
    "[policy]\nas_of = 'soon'", "[policy]\nfluid_ml_per_kg = 0", "[policy]\nfluid_ml_per_kg = true",
    "[policy]\nfluid_min_fraction = 0", "[policy]\ntrigger_window_hours = -2",
    "[shifts]\nday_start = 19\nday_end = 7", "[shifts]\nday_start = 7.5",
    "[shifts]\nday_end = 25", "[lactate]\nmin = 5\nmax = 4", "[lactate]\nelevated = 5\nhigh = 3",
    "[lactate]\nmin = -1", "[locations]\nnames = []\nx = 1", "[locations]\nnames = 'ED'",
    "[locations]\nnames = ['ED', 'ed']", "[antibiotics]\nnames = [1]",
    "[antibiotics]\nnames = ['']",
    "[steps.nonsense]\nwindow_hours = 1", "[steps.lactate]\nwindow_hours = -1",
    "[steps.lactate]\nin_bundle = 'yes'", "[steps.lactate]\nwho = 1",
    "[steps.cultures_first]\nwindow_hours = 3", "[steps.repeat_lactate]\nlookback_hours = 1",
    "[exclusions]\nmin_stay_hours = -1", "[exclusions]\narrival_locations = ['MARS']",
    "[exclusions]\nfoo = []", "[policy\nname = 1", "steps = 3", "policy = 3",
])
def test_bad_policy_rejected(text):
    with pytest.raises(PolicyError):
        load_policy_text(text)


def test_exclusion_location_must_be_listed_case_insensitively():
    p = load_policy_text('[exclusions]\narrival_locations = ["transfer"]')
    assert p.excl_locations == ("TRANSFER",)


def test_load_policy_none_is_default():
    assert load_policy(None) == default_policy()


def test_load_policy_from_file(tmp_path):
    f = tmp_path / "p.toml"
    f.write_text('[time_zero]\nmethod = "triage"\n', encoding="utf-8")
    assert load_policy(f).method == "triage"


def test_load_policy_missing_file(tmp_path):
    with pytest.raises(PolicyError, match="cannot read"):
        load_policy(tmp_path / "nope.toml")


def test_policy_text_says_illustrative_and_not_official():
    low = " ".join(POLICY_TOML.lower().split())
    assert "illustrative" in low and "not the cms specifications manual" in low
    assert "not clinical decision support" in low
