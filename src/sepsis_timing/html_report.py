"""Self-contained HTML report: inline SVG charts, tabs, light and dark, no external assets."""

from __future__ import annotations

from html import escape
from typing import Any

from sepsis_timing import __version__
from sepsis_timing._style import CSS as BASE_CSS
from sepsis_timing.analysis import DIMENSIONS, Analysis
from sepsis_timing.policy import STEP_LABELS, STEPS
from sepsis_timing.reports import NOTE, rule_counts
from sepsis_timing.rules import RULES

TABS = (("overview", "Overview"), ("steps", "Steps"), ("timeline", "Timeline"),
        ("groups", "By group"), ("delays", "Delays"), ("exclusions", "Exclusions"),
        ("flags", "Flags"))
EVENT_ROWS = (("hypotension", "Hypotension", None), ("lactate", "Lactate", "lactate"),
              ("blood_culture", "Blood culture", "blood_culture"),
              ("antibiotic", "Antibiotic", "antibiotic"), ("fluid", "Fluid", "fluids"),
              ("vasopressor", "Vasopressor", "vasopressor"))

EXTRA_CSS = """
.track{fill:var(--track)}
.win{fill:var(--ok);opacity:.22}
.dot{fill:var(--accent)}.dot.late{fill:var(--bad)}.dot.ok{fill:var(--ok)}
.zero{stroke:var(--ink);stroke-width:1.2}
.vtabs{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px}
.vtabs button{border:1px solid var(--edge);background:var(--pill);color:var(--ink);
border-radius:999px;padding:4px 12px;font:inherit;font-size:12px;cursor:pointer}
.vtabs button.on{background:var(--pill-on);color:var(--pill-on-ink)}
.callout{border-left:4px solid var(--accent);padding:8px 14px;margin:0 0 14px;font-size:14px}
.p90{stroke:var(--ink);stroke-width:2}
"""

JS = """
(function(){
var p=new URLSearchParams(location.search),t=p.get('theme');
if(t==='dark'||t==='light'){document.documentElement.setAttribute('data-theme',t);}
var tabs=%TABS%;
function show(id){if(tabs.indexOf(id)<0)id='overview';
tabs.forEach(function(x){var s=document.getElementById(x);if(s)s.hidden=(x!==id);
var a=document.querySelector('nav a[href="#'+x+'"]');if(a)a.classList.toggle('on',x===id);});}
window.addEventListener('hashchange',function(){show(location.hash.slice(1));});
show(location.hash.slice(1));window.scrollTo(0,0);
setTimeout(function(){window.scrollTo(0,0);},0);
document.getElementById('theme').addEventListener('click',function(){
var r=document.documentElement,d=r.getAttribute('data-theme');
var dark=d?d==='dark':matchMedia('(prefers-color-scheme: dark)').matches;
r.setAttribute('data-theme',dark?'light':'dark');});
function group(sel,attr,panel){document.querySelectorAll(sel+' button').forEach(function(b){
b.addEventListener('click',function(){var k=b.getAttribute(attr);
document.querySelectorAll(sel+' button').forEach(function(x){x.classList.toggle('on',x===b);});
document.querySelectorAll(panel).forEach(function(pn){pn.hidden=pn.getAttribute(attr)!==k;});});});}
group('#dfilter','data-d','.dpanel');
group('#tfilter','data-t','.tpanel');
document.querySelectorAll('#rfilter button').forEach(function(b){
b.addEventListener('click',function(){var r=b.getAttribute('data-k');
document.querySelectorAll('#rfilter button').forEach(function(x){x.classList.toggle('on',x===b);});
document.querySelectorAll('#issuetable tbody tr').forEach(function(tr){
tr.hidden=!(r==='all'||tr.getAttribute('data-rule')===r);});});});
})();
""".replace("%TABS%", "[" + ",".join(f"'{k}'" for k, _ in TABS) + "]")


def _e(v: object) -> str:
    return escape(str(v), quote=True)


def _g(v: float) -> str:
    return f"{v:g}"


def _tile(k: str, v: str, hi: bool = False) -> str:
    return (f'<div class="tile{" hi" if hi else ""}"><div class="k">{_e(k)}</div>'
            f'<div class="v">{_e(v)}</div></div>')


def _table(headers: list[str], rows: list[list[Any]], left: int = 1,
           ids: list[str] | None = None, table_id: str = "") -> str:
    head = "".join(f'<th scope="col" class="{"" if i < left else "n"}">{_e(h)}</th>'
                   for i, h in enumerate(headers))
    body = []
    for k, r in enumerate(rows):
        cells = "".join(f'<td class="{"" if i < left else "n"}">{_e(c)}</td>'
                        for i, c in enumerate(r))
        attr = f' data-rule="{_e(ids[k])}"' if ids else ""
        body.append(f"<tr{attr}>{cells}</tr>")
    tid = f' id="{table_id}"' if table_id else ""
    return (f'<div class="scroll"><table{tid}><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


def _svg(w: int, h: int, aria: str, body: str) -> str:
    return (f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" aria-label="{_e(aria)}" '
            f'xmlns="http://www.w3.org/2000/svg">{body}</svg>')


def hbar(items: list[tuple[str, float, int]], aria: str, left: int = 150, unit: str = "",
         top: float | None = None) -> str:
    """Horizontal bars from zero. Each item is (label, value, color index)."""
    if not items or max(v for _, v, _ in items) == 0:
        return '<p class="note">Nothing to show.</p>'
    w, right, row = 560, 56, 24
    top = top or max(v for _, v, _ in items)
    p = []
    for i, (label, v, c) in enumerate(items):
        y = 4 + row * i
        bw = (w - left - right) * v / top
        p.append(f'<text class="muted" x="{left - 8}" y="{y + 15}" text-anchor="end">'
                 f'{_e(label)}</text><rect class="bar b{c}" x="{left}" y="{y + 3}" '
                 f'width="{max(bw, 1.5):.1f}" height="{row - 8}" rx="4"><title>{_e(label)}: '
                 f'{_g(v)}{unit}</title></rect><text x="{left + bw + 6:.1f}" y="{y + 15}">'
                 f'{_g(v)}{unit}</text>')
    return _svg(w, 8 + row * len(items), aria, "".join(p))


def columns(values: list[tuple[str, float]], aria: str, top: float = 100) -> str:
    """Vertical bars, one per label, scaled to top."""
    if not values:
        return '<p class="note">Nothing to show.</p>'
    w, h, left, bottom, pad = 560, 190, 36, 24, 10
    plot = h - bottom - pad
    step = (w - left - 8) / len(values)
    p = [f'<line class="axis" x1="{left}" x2="{w - 8}" y1="{pad + plot}" y2="{pad + plot}"/>']
    for i, (label, v) in enumerate(values):
        bh = plot * v / top
        x = left + i * step
        p.append(f'<rect class="bar b1" x="{x + 6:.1f}" y="{pad + plot - bh:.1f}" '
                 f'width="{max(step - 12, 1):.1f}" height="{bh:.1f}" rx="3"><title>{_e(label)}: '
                 f'{_g(v)}%</title></rect><text x="{x + step / 2:.1f}" '
                 f'y="{pad + plot - bh - 4:.1f}" text-anchor="middle">{_g(v)}</text>'
                 f'<text class="muted" x="{x + step / 2:.1f}" y="{h - 8}" '
                 f'text-anchor="middle">{_e(label)}</text>')
    return _svg(w, h, aria, "".join(p))


def _color(pct: float) -> int:
    return 2 if pct >= 85 else 3 if pct >= 65 else 4


def delay_chart(rows: list[dict]) -> str:
    """Median bar, p90 tick and a dashed window line for each timed step."""
    rows = [r for r in rows if r["median"] is not None]
    if not rows:
        return '<p class="note">Nothing to show.</p>'
    w, left, right, row = 560, 160, 30, 28
    top = max(max(r["p90"], r["window"] or 0) for r in rows) * 1.08
    sc = (w - left - right) / top
    p = []
    for i, r in enumerate(rows):
        y = 4 + row * i
        p.append(f'<text class="muted" x="{left - 8}" y="{y + 17}" text-anchor="end">'
                 f'{_e(STEP_LABELS[r["step"]])}</text><rect class="bar b1" x="{left}" '
                 f'y="{y + 5}" width="{max(r["median"] * sc, 1.5):.1f}" height="{row - 12}" '
                 f'rx="4"><title>median {_g(r["median"])} min</title></rect>'
                 f'<line class="p90" x1="{left + r["p90"] * sc:.1f}" '
                 f'x2="{left + r["p90"] * sc:.1f}" y1="{y + 2}" y2="{y + row - 4}"><title>p90 '
                 f'{_g(r["p90"])} min</title></line>')
        if r["window"]:
            x = left + r["window"] * sc
            p.append(f'<line class="tgt" x1="{x:.1f}" x2="{x:.1f}" y1="{y + 1}" '
                     f'y2="{y + row - 3}"><title>window {_g(r["window"])} min</title></line>')
    return _svg(w, 8 + row * len(rows), "Median and p90 minutes from time zero", "".join(p))


def timeline_svg(case: dict, an: Analysis) -> str:
    """One encounter: events as dots on a minutes-from-time-zero axis, windows shaded."""
    w, left, row, top_pad = 640, 118, 30, 6
    evs = case["events"]
    lo = min(-30.0, min(m for _, m, _ in evs) - 10)
    hi = max([r["window"] for r in an.delays if r["window"]] + [m for _, m, _ in evs]) + 20
    sc = (w - left - 14) / (hi - lo)
    n = len(EVENT_ROWS)

    def x(m: float) -> float:
        return left + (m - lo) * sc

    p = []
    for i, (etype, label, step) in enumerate(EVENT_ROWS):
        y = top_pad + row * i
        p.append(f'<text class="muted" x="{left - 8}" y="{y + 19}" text-anchor="end">'
                 f'{_e(label)}</text><rect class="track" x="{left}" y="{y + 8}" '
                 f'width="{w - left - 14}" height="14" rx="7"/>')
        if step:
            sp = an.policy.steps[step]
            end = (sp.window_h or 0) * 60
            start = max(lo, -sp.lookback_h * 60)
            p.append(f'<rect class="win" x="{x(start):.1f}" y="{y + 8}" '
                     f'width="{max(x(end) - x(start), 1):.1f}" height="14" rx="7"><title>'
                     f'{_e(label)} window, {_g(-sp.lookback_h * 60)} to {_g(end)} min'
                     '</title></rect>')
        seen = 0
        for t, m, v in evs:
            if t != etype:
                continue
            # The first lactate is judged on its own window, later ones on the repeat window.
            win = step if step != "lactate" or not seen else "repeat_lactate"
            seen += 1
            late = step is not None and m > (an.policy.steps[win].window_h or 0) * 60
            cls = "late" if late else "ok" if step else ""
            p.append(f'<circle class="dot {cls}" cx="{x(m):.1f}" cy="{y + 15}" r="5"><title>'
                     f'{_e(label)} {_e(v)} at {m:+.0f} min</title></circle>')
    h = top_pad + row * n + 22
    zx = x(0)
    p.append(f'<line class="zero" x1="{zx:.1f}" x2="{zx:.1f}" y1="{top_pad}" '
             f'y2="{h - 18}"/><text x="{zx:.1f}" y="{h - 4}" text-anchor="middle">time zero</text>')
    return _svg(w, h, f"Timeline for {case['id']}", "".join(p))


def _group_panel(dim: str, rows: list[dict]) -> str:
    items = [(r["key"], r["pct"], _color(r["pct"])) for r in rows if r["n"]]
    chart = (columns([(r["key"], r["pct"]) for r in rows], f"Bundle rate by {dim}")
             if dim in ("month", "weekday") else hbar(items, f"Bundle rate by {dim}", 110, "%",
                                                      100))
    heads = [dim, "n", "Bundle met", "Rate"] + [STEP_LABELS[s] for s in STEPS]
    data = [[r["key"], r["n"], r["met"], f'{r["pct"]}%',
             *(f'{r["steps"][s]["pct"]}%' if r["steps"][s]["n"] else "-" for s in STEPS)]
            for r in rows]
    return chart + _table(heads, data, 1)


def to_html(an: Analysis) -> str:
    t, pol = an.totals, an.policy
    worst = an.failing[0]
    tiles = "".join([
        _tile("Encounters", f"{t['encounters']:,}"), _tile("Assessed", f"{t['assessed']:,}"),
        _tile("Bundle met", f"{t['bundle_pct']}%", True),
        _tile("Excluded", str(t["excluded"])),
        _tile("Top failing step", STEP_LABELS[worst["step"]], True),
        _tile("Findings", str(t["issues"]), True),
        _tile("Flagged encounters", str(t["flagged_encounters"]))])
    s = an.story
    if s:
        c = s["cells"]
        story = (f'<p class="callout"><b>Story found.</b> The antibiotic window was missed in '
                 f'{s["inpatient"]["pct"]}% of inpatient-onset cases ({s["inpatient"]["n"]}) '
                 f'against {s["ed"]["pct"]}% in the ED ({s["ed"]["n"]}). On nights it is '
                 f'{c["INPATIENT/night"]["pct"]}% inpatient against {c["ED/night"]["pct"]}% ED; '
                 f'on days {c["INPATIENT/day"]["pct"]}% against {c["ED/day"]["pct"]}%.</p>')
        story_chart = hbar([(k.replace("/", " "), v["pct"], 4 if v["pct"] >= 30 else 3)
                            for k, v in c.items()], "Antibiotic window missed, percent", 150,
                           "%", 100)
    else:
        story, story_chart = '<p class="note">Not enough cases for the story view.</p>', ""
    step_items = [(STEP_LABELS[r["step"]], r["pct"], _color(r["pct"])) for r in an.steps]
    fail_items = [(STEP_LABELS[f["step"]], f["share"], 4 if i == 0 else 3)
                  for i, f in enumerate(an.failing) if f["encounters"]]
    step_rows = [[STEP_LABELS[r["step"]], r["n"], r["met"], r["missed"], f'{r["pct"]}%',
                  "yes" if r["in_bundle"] else "no"] for r in an.steps]
    fail_rows = [[STEP_LABELS[f["step"]], f["encounters"], f'{f["share"]}%', f["sole"]]
                 for f in an.failing]
    fl, od = an.fluids, an.ordering
    fluid_note = (f'{fl["met"]} of {fl["n"]} encounters with fluids due reached the '
                  f'{_g(pol.fluid_ml_per_kg)} mL/kg target in the window ({fl["pct"]}%). Median '
                  f'given in the window is {fl["median_ml_per_kg"]} mL/kg '
                  f'({fl["median_ratio_pct"]}% of target); {fl["under_half"]} got under half.')
    order_note = (f'Cultures came before the first antibiotic in {od["met"]} of {od["n"]} '
                  f'encounters with an antibiotic in the window ({od["pct"]}%).')
    buttons = "".join(f'<button class="{"on" if i == 0 else ""}" data-t="{c["id"]}">'
                      f'{_e(c["id"])}</button>' for i, c in enumerate(an.timeline))
    tpanels = ""
    for i, c in enumerate(an.timeline):
        rows = [[STEP_LABELS[s], st, "-" if d is None else _g(d), detail]
                for s, (st, d, detail) in c["steps"].items()]
        tpanels += (f'<div class="tpanel" data-t="{c["id"]}"{"" if i == 0 else " hidden"}>'
                    f'<p class="note">{_e(c["id"])}, arrival {_e(c["location"].lower())}, time '
                    f'zero {c["t0"]:%Y-%m-%d %H:%M}. Failing: '
                    f'{_e(", ".join(STEP_LABELS[s] for s in c["failing"]))}.</p>'
                    f'{timeline_svg(c, an)}'
                    '<div class="legend"><span><span class="sw" style="background:var(--ok)">'
                    '</span>within window</span><span><span class="sw" style="background:'
                    'var(--bad)"></span>late</span></div>'
                    f'{_table(["Step", "Status", "Minutes", "Detail"], rows, 2)}</div>')
    dbuttons = "".join(f'<button class="{"on" if i == 0 else ""}" data-d="{d}">{d}</button>'
                       for i, d in enumerate(DIMENSIONS))
    dpanels = "".join(
        f'<div class="dpanel" data-d="{d}"{"" if i == 0 else " hidden"}>'
        f'{_group_panel(d, an.groups[d])}</div>' for i, d in enumerate(DIMENSIONS))
    delay_rows = [[STEP_LABELS[d["step"]], d["n"], d["timed"], d["never"],
                   "-" if d["median"] is None else _g(d["median"]),
                   "-" if d["p90"] is None else _g(d["p90"]),
                   "-" if d["window"] is None else _g(d["window"])] for d in an.delays]
    ex_items = [(x["reason"], x["n"], 5 if x["reason"] == "assessed" else 3)
                for x in an.exclusions if x["n"]]
    counts = rule_counts(an)
    rule_rows = [[r.id, r.severity, r.title, counts[r.id]] for r in RULES.values()]
    filt = '<button class="on" data-k="all">all</button>' + "".join(
        f'<button data-k="{r}">{r}</button>' for r in RULES if counts[r])
    issue_rows = [[i.file, i.line, i.encounter or "-", i.rule, i.severity, i.field, i.text]
                  for i in an.issues]
    nav = "".join(f'<a href="#{k}">{v}</a>' for k, v in TABS)
    head = ('<header><div><h1>sepsis-timing report</h1><div class="sub">Synthetic encounters, '
            f'{_e(pol.name)}, sepsis-timing {__version__}</div></div><nav>{nav}'
            '<button id="theme" type="button">Theme</button></nav></header>')
    sections = f"""
<section id="overview"><div class="panel"><h2>Overview</h2><div class="tiles">{tiles}</div></div>
<div class="panel"><h2>Story</h2>{story}{story_chart}</div>
<div class="panel"><h2>Step rates</h2><p class="note">Percent of due encounters that met each
step. Windows are illustrative policy values; set them to your own program's definitions. Not
clinical decision support.</p>{hbar(step_items, "Percent of due encounters meeting each step",
160, "%", 100)}</div></section>
<section id="steps" hidden><div class="panel"><h2>Steps</h2>
{_table(["Step", "Due", "Met", "Missed", "Rate", "In bundle"], step_rows, 1)}</div>
<div class="panel"><h2>Most common failing step</h2><p class="note">Among {t["assessed"] -
t["bundle_met"]} encounters that missed the bundle, the share that missed each step.</p>
{hbar(fail_items, "Share of bundle misses by failing step", 160, "%", 100)}
{_table(["Step", "Encounters", "Share", "Only failing step"], fail_rows, 1)}</div>
<div class="panel"><h2>Fluids and ordering</h2><p class="note">{_e(fluid_note)}</p>
<p class="note">{_e(order_note)}</p></div></section>
<section id="timeline" hidden><div class="panel"><h2>Timeline viewer</h2>
<p class="note">One missed case at a time, minutes from time zero. Shaded bands are the policy
windows.</p><div class="vtabs" id="tfilter">{buttons}</div>{tpanels}</div></section>
<section id="groups" hidden><div class="panel"><h2>Bundle rate by group</h2>
<p class="note">All-or-none bundle rate and per-step rates. Month, shift and weekday come from
time zero.</p><div class="vtabs" id="dfilter">{dbuttons}</div>{dpanels}</div></section>
<section id="delays" hidden><div class="panel"><h2>Delay from time zero</h2>
<p class="note">Minutes from time zero to the first step event, including late ones. Bar is the
median, tick is p90, dashed line is the window.</p>{delay_chart(an.delays)}
{_table(["Step", "Due", "Timed", "Never", "Median", "p90", "Window"], delay_rows,
        1)}</div></section>
<section id="exclusions" hidden><div class="panel"><h2>Exclusions</h2>
<p class="note">Set in the policy file. Excluded encounters are left out of every rate.</p>
{hbar(ex_items, "Encounters by exclusion reason", 190)}
{_table(["Reason", "Encounters"], [[x["reason"], x["n"]] for x in an.exclusions], 1)}</div>
</section>
<section id="flags" hidden><div class="panel"><h2>Rules</h2>
{_table(["Rule", "Severity", "Title", "Count"], rule_rows, 3)}</div>
<div class="panel"><h2>Every finding</h2><div class="filters" id="rfilter">{filt}</div>
{_table(["File", "Line", "Encounter", "Rule", "Severity", "Field", "Text"], issue_rows, 7,
        [i.rule for i in an.issues], "issuetable")}</div></section>"""
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>sepsis-timing report</title><style>{BASE_CSS}{EXTRA_CSS}</style></head><body>"
            f'<div class="wrap">{head}{sections}<footer>{_e(NOTE)}</footer></div>'
            f"<script>{JS}</script></body></html>\n")
