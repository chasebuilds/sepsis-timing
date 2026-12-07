"""Text, JSON and CSV outputs."""

from __future__ import annotations

import csv
import io
import json

from sepsis_timing import __version__
from sepsis_timing.analysis import DIMENSIONS, Analysis
from sepsis_timing.policy import STEP_LABELS
from sepsis_timing.rules import RULES

NOTE = ("All data is synthetic. Windows are illustrative policy values, not the CMS "
        "specifications manual. A timing review, not clinical decision support.")


def issues_csv(an: Analysis) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["file", "line", "encounter_id", "rule", "severity", "field", "text"])
    for i in an.issues:
        w.writerow([i.file, i.line, i.encounter, i.rule, i.severity, i.field, i.text])
    return buf.getvalue()


def rule_counts(an: Analysis) -> dict[str, int]:
    counts = dict.fromkeys(RULES, 0)
    for i in an.issues:
        counts[i.rule] += 1
    return counts


def to_json(an: Analysis) -> str:
    counts = rule_counts(an)
    tl = [{**t, "t0": t["t0"].strftime("%Y-%m-%dT%H:%M")} for t in an.timeline]
    data = {
        "tool": "sepsis-timing", "version": __version__, "note": NOTE, "policy": an.policy.name,
        "totals": an.totals,
        "rules": {r: {"severity": RULES[r].severity, "title": RULES[r].title,
                      "count": counts[r]} for r in RULES},
        "steps": an.steps, "groups": an.groups, "delays": an.delays, "failing": an.failing,
        "fluids": an.fluids, "ordering": an.ordering, "exclusions": an.exclusions,
        "story": an.story, "timeline": tl,
    }
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _table(headers: list[str], rows: list[list[object]]) -> list[str]:
    cells = [[str(c) for c in r] for r in rows]
    widths = [max(len(h), *(len(r[i]) for r in cells)) if cells else len(h)
              for i, h in enumerate(headers)]
    out = ["  ".join(h.ljust(w) for h, w in zip(headers, widths, strict=True)).rstrip()]
    for r in cells:
        out.append("  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)).rstrip())
    return out


def to_text(an: Analysis) -> str:
    t = an.totals
    out = [f"sepsis-timing report: {an.policy.name}", NOTE, "",
           f"{t['encounters']} encounters ({t['encounter_rows']} rows, {t['event_rows']} event "
           f"rows); {t['assessed']} assessed, {t['excluded']} excluded.",
           f"All-or-none bundle met: {t['bundle_met']} of {t['assessed']} ({t['bundle_pct']}%).",
           f"{t['issues']} findings ({t['errors']} error, {t['warnings']} warning) on "
           f"{t['flagged_encounters']} encounters.", "", "Steps (met of due)"]
    out += _table(["step", "due", "met", "missed", "pct"],
                  [[STEP_LABELS[s["step"]], s["n"], s["met"], s["missed"], f"{s['pct']}%"]
                   for s in an.steps])
    out += ["", "Most common failing steps (among bundle misses)"]
    out += _table(["step", "encounters", "share", "only failing"],
                  [[STEP_LABELS[f["step"]], f["encounters"], f"{f['share']}%", f["sole"]]
                   for f in an.failing])
    for dim in DIMENSIONS:
        out += ["", f"Bundle rate by {dim}"]
        out += _table([dim, "n", "met", "pct"],
                      [[g["key"], g["n"], g["met"], f"{g['pct']}%"] for g in an.groups[dim]])
    out += ["", "Delay from time zero (minutes)"]
    out += _table(["step", "timed", "never", "median", "p90", "window"],
                  [[STEP_LABELS[d["step"]], d["timed"], d["never"],
                    *("-" if d[k] is None else d[k] for k in ("median", "p90", "window"))]
                   for d in an.delays])
    f = an.fluids
    out += ["", f"Fluids: {f['met']} of {f['n']} met the weight-based target "
            f"({f['pct']}%); median {f['median_ml_per_kg']} mL/kg given in the window.",
            f"Cultures before antibiotics: {an.ordering['met']} of {an.ordering['n']} "
            f"({an.ordering['pct']}%)."]
    if an.story:
        c = an.story["cells"]
        out += ["", "Antibiotic window missed: ED "
                f"{an.story['ed']['pct']}% ({an.story['ed']['n']}), inpatient "
                f"{an.story['inpatient']['pct']}% ({an.story['inpatient']['n']}); inpatient "
                f"night {c['INPATIENT/night']['pct']}% against day "
                f"{c['INPATIENT/day']['pct']}%."]
    out += ["", "Exclusions"]
    out += _table(["reason", "encounters"], [[x["reason"], x["n"]] for x in an.exclusions])
    out += ["", "Findings by rule"]
    counts = rule_counts(an)
    out += _table(["rule", "severity", "count", "title"],
                  [[r.id, r.severity, counts[r.id], r.title] for r in RULES.values()])
    return "\n".join(out) + "\n"
