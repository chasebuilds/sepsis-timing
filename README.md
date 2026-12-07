# sepsis-timing

[![ci](https://github.com/chasebuilds/sepsis-timing/actions/workflows/ci.yml/badge.svg)](https://github.com/chasebuilds/sepsis-timing/actions) ![python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue) ![license MIT](https://img.shields.io/badge/license-MIT-green)

Sepsis bundle timing review on synthetic encounters, modeled on SEP-1-style bundle steps. It
reads two CSV files, encounters and a long-format event list, finds a time zero for each
encounter, and checks seven steps against editable windows: initial lactate, blood cultures,
broad-spectrum antibiotics, cultures drawn before antibiotics, repeat lactate when the first is
elevated, a weight-based crystalloid volume when the patient is hypotensive or the lactate is
high, and vasopressors for persistent hypotension. Each encounter gets a timeline from time zero
to every step, marked met, missed or not applicable, and the all-or-none bundle rate and the
per-step rates are broken out by month, arrival location (ED, inpatient, transfer), shift and
weekday. It also gives the delay distribution (median and p90) per step, the most common failing
step, the fluid volume against the weight-based target, an exclusions table, and twelve
data-quality rules `SP001` to `SP012`. The output is text, JSON, CSV, and a single-file HTML
report with inline SVG charts, tabs, a timeline viewer for one missed case, and light and dark
themes.

**Who it's for:** quality-improvement analysts and health data teams who have an encounter and
event export and want to see where the bundle timing slips, and which rows cannot be trusted,
before building a dashboard.

**All data in this repository is synthetic.** The demo encounters come from a seeded generator in
the repo. They describe no real patient, encounter, clinician or facility, and no protected
health information (PHI) is used, stored or needed. The files have no patient columns at all, the
encounter ids are invented, and every value is made up. Do not put real encounters into the demo
folders, an issue or a pull request.

**Not clinical decision support.** This is a timing review of past records for quality
improvement. It does not look at a live patient, recommend care, or tell anyone what to do. It is
modeled on SEP-1-style bundle steps but is not an official abstraction tool, not the CMS
specifications manual, and not a measure calculator for reporting. The windows in `policy.toml`
are illustrative examples: set them to your own program's definitions.

![Overview of the sepsis-timing report, light theme](docs/overview-light.png)

![Timeline viewer for one missed case, dark theme](docs/timeline-dark.png)

[Live example report](https://chasebuilds.github.io/sepsis-timing/example-report.html) (the committed demo, rendered from synthetic data).

## What it answers

Numbers below are from the committed synthetic demo (`examples/demo/`, 120 days, three arrival locations).

- How clean is the feed? 905 encounters (908 rows, 6,472 event rows) leave 841 assessed and 64 excluded; 37 findings (24 error, 13 warning) sit on 37 encounters. Every rule fires exactly the number of times the generator planted it, and nothing else fires.
- How often is the whole bundle met? 487 of 841 assessed encounters (57.9%) met every due step.
- Which step fails most? The broad-spectrum antibiotic window: 153 of the 354 bundle misses (43.2%), then the crystalloid volume (86, 24.3%) and the repeat lactate (64, 18.1%).
- Where does the bundle slip? ED is 66.4% (524 encounters), transfer 69.2% (78) and inpatient-onset 35.6% (239). Nights are 54.0% against 60.8% on days.
- What changed, and when? The planted story: the antibiotic window was missed in 43.9% of inpatient-onset cases (239) against 7.4% in the ED (524), and it worsens on nights, 62.1% of inpatient cases against 26.8% on days.
- How late is late? The median antibiotic goes in 88 minutes after time zero and the p90 is 256.8, against a 180-minute example window.
- Is the fluid volume right? 229 of 315 encounters with fluids due (72.7%) reached the 30 mL/kg target in the window; the median given was 33.2 mL/kg.
- Are cultures drawn first? 635 of 688 encounters with an antibiotic in the window (92.3%) had cultures drawn before it.
- Who is left out? 32 comfort care and 29 left-before-treatment encounters are excluded, and 3 have no determinable time zero.

- Stdlib only at runtime (Python 3.11+). No dependencies.
- 700+ tests (the suite collects at least 700), ruff clean.
- Everything is deterministic: the generator is seeded with `random.Random(int)` and every check is plain code.
- Related: [ed-flow](https://github.com/chasebuilds/ed-flow), ED throughput analytics,
  [lab-tat](https://github.com/chasebuilds/lab-tat), lab turnaround times, and
  [hai-rates](https://github.com/chasebuilds/hai-rates), infection surveillance, built the same way.

## Quickstart

```text
pip install -e ".[dev]"
sepsis-timing demo examples/demo
sepsis-timing check examples/demo/encounters.csv examples/demo/events.csv
sepsis-timing check examples/demo/encounters.csv examples/demo/events.csv --rule SP004
sepsis-timing report examples/demo/encounters.csv examples/demo/events.csv
sepsis-timing report examples/demo/encounters.csv examples/demo/events.csv --format html -o report.html
sepsis-timing report examples/demo/encounters.csv examples/demo/events.csv --format json
sepsis-timing policy -o my-policy.toml
sepsis-timing report encounters.csv events.csv --policy my-policy.toml --as-of 2026-06-01T00:00
sepsis-timing rules
```

`check` exits 1 when any error-level finding exists. `--as-of` sets the moment after which a
timestamp counts as in the future (`SP007`); without it, the policy value is used, and with
neither the check is skipped.

## Input

`encounters.csv`, one row per encounter: `encounter_id, arrival, discharge, arrival_location,
weight_kg, disposition`. Arrival location is matched against the policy list (ED, INPATIENT,
TRANSFER by default). Discharge, weight and disposition may be blank.

`events.csv`, long format, one row per event: `encounter_id, event_type, time, value`. Event
types: `triage`, `suspicion` (documented suspicion of infection), `organ_dysfunction`,
`hypotension` (value `persistent` or `transient`), `lactate` (mmol/L), `blood_culture`,
`antibiotic` (drug name), `fluid` (mL given), `vasopressor`. Timestamps are `YYYY-MM-DDTHH:MM`
(a space works too, seconds are optional, no time zones).

## Definitions

| Term | Meaning |
| --- | --- |
| time zero | set by `[time_zero]` in the policy: `triage` (first triage event), `criteria` (suspicion of infection and organ dysfunction documented within the window of each other; the first such pair to be complete is used, and its earliest or latest time becomes time zero), or `criteria_then_triage`. The example policy anchors on the earliest criterion; SEP-1-style programs usually anchor on the later one, so set `anchor = "latest"` to match yours. No time zero means the encounter is flagged `SP012` and left out |
| met | the first qualifying event falls from the step's lookback before time zero to its window after |
| missed | the step was due and was late or never done; late events still count toward the delay |
| not applicable | the step was not due, or cannot be assessed (for example fluids with no weight) |
| bundle | met only when every due in-bundle step was met; steps can be taken out of the bundle in the policy |
| cultures before antibiotics | due when a listed antibiotic is in its window; met when a culture is at or before it |
| repeat lactate | due when the initial lactate is above the elevated value; met by a later lactate inside its window |
| crystalloid volume | due when hypotension is documented within the trigger window or the initial lactate is at or above the high value; met when the running total reaches the mL/kg target times the weight |
| vasopressors | due only for persistent hypotension |
| delay | minutes from time zero to the first step event, never negative; median and p90 use linear interpolation (R type 7, Excel PERCENTILE.INC). Cultures before antibiotics is an ordering check and has no delay |
| shift, month, weekday | taken from time zero; the day shift hours are set in the policy |
| failing step | among encounters that missed the bundle, the share that missed each step |
| exclusions | encounters left out of every rate: dispositions and arrival locations named in the policy, short stays, unusable records, and no time zero |

Windows, lookbacks, thresholds, the antibiotic list and exclusions all live in the policy TOML
(`sepsis-timing policy` prints it). The defaults are illustrative examples; set them to your own
program's definitions.

A flagged event is left out of the analysis. Each event gets at most one finding, the first that
applies, so a count of findings is a count of bad rows.

## Rules

| Rule | Severity | What it flags |
| --- | --- | --- |
| SP001 | error | Duplicate encounter (the later row is ignored) |
| SP002 | error | Event before arrival |
| SP003 | error | Event after discharge |
| SP004 | warning | Missing weight when fluids are assessed |
| SP005 | warning | Unknown event type |
| SP006 | error | Unreadable timestamp or value, or an event for an encounter that is not listed |
| SP007 | error | Timestamp after the as-of time |
| SP008 | error | Lactate value non-numeric or out of range |
| SP009 | error | Fluid volume negative |
| SP010 | warning | Antibiotic name not in the policy list |
| SP011 | error | Discharge before arrival (the discharge is ignored) |
| SP012 | warning | Time zero not determinable |

## Scope

This is a quality-improvement sketch built from general knowledge of how sepsis bundle timing is
reviewed. It is modeled on SEP-1-style bundle steps, but it is not an official abstraction tool,
not the CMS specifications manual, not a measure calculator for reporting, and not clinical
decision support. Do not use its numbers to report to any program or to make a care decision.

## Development

```text
python -m venv .venv
.venv/bin/pip install -e ".[dev]"     # on Windows: .venv\Scripts\pip
ruff check .
python -m pytest
```

The demo is regenerated byte for byte by `sepsis-timing demo examples/demo`; a test compares it
with the committed files, and `docs/example-report.html` is the same file as
`examples/demo/out/report.html`.
