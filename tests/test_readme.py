"""README claims are backed by real output: demo numbers, links, counts, rule table."""

import re
import subprocess
import sys
from pathlib import Path

import pytest
from test_demo import AN, COUNTS

from sepsis_timing.demo import PLANTED
from sepsis_timing.rules import RULES

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
FLAT = " ".join(README.split())
STATED_TESTS = 700
T = AN.totals


def step(name):
    return next(s for s in AN.steps if s["step"] == name)


def group(dim, key):
    return next(g for g in AN.groups[dim] if g["key"] == key)


def delay(name):
    return next(d for d in AN.delays if d["step"] == name)


def test_first_line():
    assert README.splitlines()[0] == "# sepsis-timing"


def test_badge_line_is_second_block():
    badge = README.split("\n\n")[1]
    assert badge.startswith("[![ci](https://github.com/chasebuilds/sepsis-timing/actions/"
                            "workflows/ci.yml/badge.svg)](https://github.com/chasebuilds/"
                            "sepsis-timing/actions)")
    assert "python-3.11%2B-blue" in badge and "license-MIT-green" in badge


def test_top_section_order():
    order = ["**Who it's for:**", "**All data in this repository is synthetic.**",
             "**Not clinical decision support.**",
             "![Overview of the sepsis-timing report, light theme](docs/overview-light.png)",
             "![Timeline viewer for one missed case, dark theme](docs/timeline-dark.png)",
             "[Live example report](https://chasebuilds.github.io/sepsis-timing/"
             "example-report.html)", "## What it answers"]
    at_ = [README.index(s) for s in order]
    assert at_ == sorted(at_)


def test_who_its_for_names_the_audience():
    who = README.split("**Who it's for:**")[1].split("\n\n")[0].lower()
    assert "quality-improvement analysts" in who and "health data teams" in who


@pytest.mark.parametrize("name", ["overview-light.png", "timeline-dark.png"])
def test_screenshots_exist_and_are_png(name):
    data = (ROOT / "docs" / name).read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 20_000


def test_related_repos_line():
    for repo in ("ed-flow", "lab-tat", "hai-rates"):
        assert f"https://github.com/chasebuilds/{repo}" in README


def test_urls_use_the_allowed_prefixes():
    for url in re.findall(r"https?://[^\s)\]>\"'`]+", README):
        assert url.startswith(("https://github.com/chasebuilds/", "https://img.shields.io/",
                               "https://chasebuilds.github.io/")), url


def test_totals_claims():
    assert f"{T['encounters']} encounters ({T['encounter_rows']} rows, " \
        f"{T['event_rows']:,} event rows) leave {T['assessed']} assessed and " \
        f"{T['excluded']} excluded" in FLAT
    assert f"{T['issues']} findings ({T['errors']} error, {T['warnings']} warning) sit on " \
        f"{T['flagged_encounters']} encounters" in FLAT


def test_every_rule_fires_exactly_planted():
    assert dict(COUNTS) == PLANTED


def test_bundle_rate_claim():
    assert f"{T['bundle_met']} of {T['assessed']} assessed encounters ({T['bundle_pct']}%)" in FLAT


def test_failing_step_claims():
    f = AN.failing
    assert [x["step"] for x in f[:3]] == ["antibiotic", "fluids", "repeat_lactate"]
    misses = T["assessed"] - T["bundle_met"]
    assert f"{f[0]['encounters']} of the {misses} bundle misses ({f[0]['share']}%)" in FLAT
    assert f"({f[1]['encounters']}, {f[1]['share']}%)" in FLAT
    assert f"({f[2]['encounters']}, {f[2]['share']}%)" in FLAT


def test_location_and_shift_claims():
    ed, tr, ip = group("location", "ED"), group("location", "TRANSFER"), group(
        "location", "INPATIENT")
    assert f"ED is {ed['pct']}% ({ed['n']} encounters), transfer {tr['pct']}% ({tr['n']}) and " \
        f"inpatient-onset {ip['pct']}% ({ip['n']})" in FLAT
    day, night = group("shift", "day"), group("shift", "night")
    assert f"Nights are {night['pct']}% against {day['pct']}% on days" in FLAT


def test_story_claims():
    s, c = AN.story, AN.story["cells"]
    assert f"missed in {s['inpatient']['pct']}% of inpatient-onset cases ({s['inpatient']['n']}) " \
        f"against {s['ed']['pct']}% in the ED ({s['ed']['n']})" in FLAT
    assert f"{c['INPATIENT/night']['pct']}% of inpatient cases against " \
        f"{c['INPATIENT/day']['pct']}% on days" in FLAT


def test_delay_claim():
    d = delay("antibiotic")
    assert (f"median antibiotic goes in {d['median']:g} minutes after time zero and the p90 is "
            f"{d['p90']:g}, against a {d['window']:g}-minute") in FLAT


def test_fluid_claim():
    f = AN.fluids
    assert f"{f['met']} of {f['n']} encounters with fluids due ({f['pct']}%) reached the " \
        f"30 mL/kg target in the window; the median given was {f['median_ml_per_kg']} mL/kg" in FLAT


def test_ordering_claim():
    o = AN.ordering
    assert f"{o['met']} of {o['n']} encounters with an antibiotic in the window ({o['pct']}%)" \
        in FLAT


def test_exclusion_claim():
    ex = {x["reason"]: x["n"] for x in AN.exclusions}
    assert f"{ex['disposition:comfort_care']} comfort care and " \
        f"{ex['disposition:left_before_treatment']} left-before-treatment encounters are " \
        f"excluded, and {ex['time_zero_not_determinable']} have no determinable time zero" in FLAT


def test_antibiotic_is_the_most_missed_step_by_count():
    assert max(AN.steps, key=lambda s: s["missed"])["step"] == "antibiotic"


def test_test_count_is_stated_and_true():
    assert f"{STATED_TESTS}+ tests" in README
    r = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p",
                        "no:cacheprovider", str(ROOT / "tests")], capture_output=True, text=True,
                       cwd=ROOT, check=False)
    m = re.search(r"(\d+) tests? collected", r.stdout)
    assert m and int(m.group(1)) >= STATED_TESTS


@pytest.mark.parametrize("rid", list(RULES))
def test_rule_table_matches_rules(rid):
    m = re.search(rf"\| {rid} \| (\w+) \| (.+?) \|", README)
    assert m and m.group(1) == RULES[rid].severity


def test_rule_range_stated():
    assert "`SP001` to `SP012`" in FLAT


@pytest.mark.parametrize("cmd", ["demo", "check", "report", "policy", "rules"])
def test_quickstart_commands_exist(cmd):
    assert f"sepsis-timing {cmd}" in README


def test_scope_wording():
    for s in ("modeled on SEP-1-style bundle steps", "not an official abstraction tool",
              "not the CMS specifications manual", "not a measure calculator for reporting",
              "Not clinical decision support", "your own program's definitions"):
        assert s in FLAT, s


def test_definitions_name_the_percentile_method():
    assert "R type 7" in README and "PERCENTILE.INC" in README


@pytest.mark.parametrize("name", ["encounters.csv", "events.csv", "policy.toml",
                                  "out/report.html"])
def test_readme_mentions_committed_example_paths(name):
    assert (ROOT / "examples" / "demo" / name).exists()
    assert name.split("/")[-1] in README


def test_readme_input_columns_match_the_loader():
    from sepsis_timing.model import ENCOUNTER_COLUMNS, EVENT_COLUMNS, EVENT_TYPES

    section = README.split("## Input")[1].split("## Definitions")[0]
    for col in (*ENCOUNTER_COLUMNS, *EVENT_COLUMNS, *EVENT_TYPES):
        assert col in section, col


@pytest.mark.parametrize("term", ["time zero", "met", "missed", "not applicable", "bundle",
                                  "cultures before antibiotics", "repeat lactate",
                                  "crystalloid volume", "vasopressors", "delay", "failing step",
                                  "exclusions"])
def test_definitions_table_has_term(term):
    assert f"| {term}" in README or f"| {term.split()[0]}" in README
