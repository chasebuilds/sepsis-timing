import re
from html.parser import HTMLParser

import pytest
from helpers import POLICY, clean, enc, ev, run
from test_demo import AN  # noqa: F401

from sepsis_timing.analysis import analyze
from sepsis_timing.html_report import TABS, delay_chart, hbar, timeline_svg, to_html
from sepsis_timing.rules import RULES

HTML = to_html(AN)


class Collector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags, self.ids, self.stack, self.errors = [], [], [], []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.ids += [v for k, v in attrs if k == "id"]
        if tag not in ("meta", "line", "path", "br", "circle", "rect"):
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in ("line", "path", "circle", "rect"):
            return
        if not self.stack or self.stack.pop() != tag:
            self.errors.append(tag)


def parsed():
    c = Collector()
    c.feed(HTML)
    return c


def test_is_html_document():
    assert HTML.startswith("<!doctype html>") and HTML.endswith("</html>\n")


def test_tags_are_balanced():
    c = parsed()
    assert c.errors == [] and c.stack == []


@pytest.mark.parametrize("tab,label", TABS)
def test_each_tab_has_section_and_nav_link(tab, label):
    assert f'<section id="{tab}"' in HTML and f'<a href="#{tab}">{label}</a>' in HTML


def test_required_tabs():
    assert [t for t, _ in TABS] == ["overview", "steps", "timeline", "groups", "delays",
                                    "exclusions", "flags"]


def test_ids_are_unique():
    ids = parsed().ids
    assert len(ids) == len(set(ids))


def test_no_external_assets():
    assert not re.search(r'(src|href)="https?://', HTML) and "@import" not in HTML
    assert "<link" not in HTML and "<img" not in HTML


def test_light_dark_theme_support():
    assert "prefers-color-scheme:dark" in HTML and 'data-theme' in HTML
    assert 'id="theme"' in HTML and "backdrop-filter" in HTML


def test_inline_svg_charts_have_titles_and_labels():
    assert HTML.count("<svg") >= 14
    assert HTML.count("<svg") == HTML.count("</svg>")
    assert all('role="img"' in s and "aria-label=" in s for s in re.findall(r"<svg[^>]*>", HTML))


def test_wording_rules():
    assert "not clinical decision support" in HTML.lower()
    assert "synthetic" in HTML.lower() and "CMS specifications manual" in HTML


def test_timeline_has_one_panel_per_case_and_first_visible():
    panels = re.findall(r'<div class="tpanel" data-t="(E\d+)"( hidden)?>', HTML)
    assert len(panels) == len(AN.timeline) == 6
    assert panels[0][1] == "" and all(p[1] == " hidden" for p in panels[1:])
    assert HTML.count('data-t="') == 2 * len(panels)


def test_timeline_svg_marks_time_zero_and_late_dots():
    svg = timeline_svg(AN.timeline[0], AN)
    assert "time zero" in svg and 'class="dot late"' in svg and 'class="win"' in svg


def test_timeline_events_in_window_are_ok():
    r = run([enc()], clean())
    assert r.timeline == []
    r = run([enc()], clean(abx_at=400))
    svg = timeline_svg(r.timeline[0], r)
    assert 'dot late' in svg and 'dot ok' in svg


def test_group_panels_for_each_dimension():
    for d in ("month", "location", "shift", "weekday"):
        assert f'<div class="dpanel" data-d="{d}"' in HTML


def test_rule_filter_and_rows():
    assert HTML.count('data-rule="SP') == len(AN.issues) == 37
    for rid in RULES:
        assert f'<button data-k="{rid}">' in HTML


def test_rule_table_lists_all_rules():
    for r in RULES.values():
        assert f'<td class="">{r.id}</td>' in HTML


def test_every_step_label_appears():
    from sepsis_timing.policy import STEP_LABELS

    for label in STEP_LABELS.values():
        assert label in HTML


def test_story_callout_numbers():
    s = AN.story
    assert f'{s["inpatient"]["pct"]}% of inpatient-onset cases' in HTML
    assert f'against {s["ed"]["pct"]}% in the ED' in HTML


def test_user_text_is_escaped():
    p = POLICY.__class__(name="<script>alert(1)</script>")
    out = to_html(analyze(run([enc()], clean()).dataset, p))
    assert "<script>alert(1)</script>" not in out and "&lt;script&gt;" in out


def test_no_hex_blobs_or_base64():
    assert not re.search(r"[0-9a-fA-F]{24,}", HTML) and "base64" not in HTML


def test_empty_dataset_renders():
    out = to_html(analyze(run([], []).dataset, POLICY))
    assert "Nothing to show" in out and out.count("<section") == len(TABS)


def test_hbar_empty_and_scaling():
    assert "Nothing to show" in hbar([], "x")
    assert "Nothing to show" in hbar([("a", 0, 1)], "x")
    assert hbar([("a", 50, 1)], "x", top=100).count("<rect") == 1


def test_delay_chart_skips_untimed_steps():
    out = delay_chart(AN.delays)
    assert "Vasopressors" in out and "Cultures before antibiotics" not in out


def test_report_is_deterministic():
    assert to_html(AN) == HTML


def test_size_is_reasonable():
    assert 30_000 < len(HTML) < 300_000


def test_no_ev_helper_unused():
    assert ev
