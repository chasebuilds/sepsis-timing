import pytest
from helpers import POLICY, T0, clean, criteria, ds, enc, ev, with_policy

from sepsis_timing.loader import InputError, load, load_text, parse_rows
from sepsis_timing.rules import RULES


def issues(encs, evs, policy=POLICY):
    return ds(encs, evs, policy).issues


def rules_of(encs, evs, policy=POLICY):
    return [i.rule for i in issues(encs, evs, policy)]


def test_clean_encounter_has_no_findings():
    assert issues([enc()], clean()) == []


def test_events_attach_sorted_by_time():
    d = ds([enc()], [ev("E1", "antibiotic", 90, "cefepime"), ev("E1", "lactate", 10, "1.0")])
    assert [e.type for e in d.encounters[0].events] == ["lactate", "antibiotic"]


def test_counts_rows():
    d = ds([enc("E1"), enc("E2")], clean("E1"))
    assert (d.encounter_rows, d.event_rows) == (2, 5)


# SP001
def test_duplicate_encounter_flags_later_row_and_ignores_it():
    d = ds([enc("E1"), enc("E1", loc="INPATIENT")], clean())
    [i] = d.issues
    assert (i.rule, i.line, i.file) == ("SP001", 3, "encounters.csv")
    assert len(d.encounters) == 1 and d.encounters[0].location == "ED"


# SP002 / SP003
def test_event_before_arrival():
    assert rules_of([enc()], clean() + [ev("E1", "lactate", -120, "1.0")]) == ["SP002"]


def test_event_exactly_at_arrival_is_fine():
    assert issues([enc()], [ev("E1", "lactate", -30, "1.0")]) == []


def test_event_after_discharge():
    assert rules_of([enc(discharge="2026-01-05T12:00")],
                    [ev("E1", "lactate", 400, "1.0")]) == ["SP003"]


def test_event_exactly_at_discharge_is_fine():
    assert issues([enc(discharge="2026-01-05T12:00")], [ev("E1", "lactate", 180, "1.0")]) == []


def test_missing_discharge_means_no_after_discharge_check():
    assert issues([enc(discharge="")], [ev("E1", "lactate", 9000, "1.0")]) == []


# SP005
@pytest.mark.parametrize("etype", ["vitals", "", "sepsis_alert", "Lactate2"])
def test_unknown_event_type(etype):
    assert rules_of([enc()], [ev("E1", "lactate", 0, "1.0", event_type=etype)]) == ["SP005"]


def test_event_type_is_case_insensitive():
    assert issues([enc()], [ev("E1", "lactate", 0, "1.0", event_type=" LACTATE ")]) == []


# SP006
@pytest.mark.parametrize("raw", ["yesterday", "", "2026-02-30T09:00", "09:00", "2026-01-05"])
def test_unreadable_event_time(raw):
    assert rules_of([enc()], [ev("E1", "lactate", 0, "1.0", time=raw)]) == ["SP006"]


def test_orphan_event():
    [i] = issues([enc()], [ev("E9", "lactate", 0, "1.0")])
    assert i.rule == "SP006" and i.field == "encounter_id" and i.encounter == "E9"


def test_blank_event_encounter_id():
    assert rules_of([enc()], [ev("", "lactate", 0, "1.0")]) == ["SP006"]


def test_blank_encounter_id_row():
    d = ds([enc(eid="")], [])
    assert [i.rule for i in d.issues] == ["SP006"] and d.encounters == []


@pytest.mark.parametrize("raw", ["lots", "", "n/a"])
def test_fluid_volume_unreadable(raw):
    assert rules_of([enc()], [ev("E1", "fluid", 5, raw)]) == ["SP006"]


@pytest.mark.parametrize("raw", ["often", "", "yes"])
def test_hypotension_value_unreadable(raw):
    assert rules_of([enc()], [ev("E1", "hypotension", 5, raw)]) == ["SP006"]


@pytest.mark.parametrize("raw", ["persistent", "TRANSIENT", " transient "])
def test_hypotension_value_ok(raw):
    assert issues([enc()], [ev("E1", "hypotension", 5, raw)]) == []


@pytest.mark.parametrize("col,raw", [("arrival", "soon"), ("discharge", "later")])
def test_unreadable_encounter_timestamp(col, raw):
    d = ds([enc(**{col: raw})], [])
    assert [(i.rule, i.field) for i in d.issues] == [("SP006", col)]


def test_blank_arrival_is_unusable_and_flagged():
    d = ds([enc(arrival="")], [])
    assert not d.encounters[0].usable and [i.rule for i in d.issues] == ["SP006"]


def test_unreadable_arrival_marks_unusable():
    assert not ds([enc(arrival="soon")], []).encounters[0].usable


@pytest.mark.parametrize("loc", ["", "MARS", "ward"])
def test_unknown_location_is_unusable(loc):
    d = ds([enc(loc=loc)], [])
    assert not d.encounters[0].usable and [i.rule for i in d.issues] == ["SP006"]


@pytest.mark.parametrize("w", ["heavy", "0", "-4", "nan", "inf"])
def test_bad_weight(w):
    d = ds([enc(weight=w)], [])
    assert [i.rule for i in d.issues] == ["SP006"] and d.encounters[0].weight is None


def test_blank_weight_is_not_flagged_at_load():
    d = ds([enc(weight="")], [])
    assert d.issues == [] and d.encounters[0].weight is None


# SP007
def test_future_event():
    assert rules_of([enc()], [ev("E1", "lactate", 60, "1.0", t0=POLICY.as_of)]) == ["SP007"]


def test_future_event_only_one_finding_even_after_discharge():
    d = ds([enc()], [ev("E1", "lactate", 60, "1.0", t0=POLICY.as_of)])
    assert [i.rule for i in d.issues] == ["SP007"]


def test_future_arrival_and_discharge():
    d = ds([enc(arrival="2026-06-01T00:00", discharge="2026-06-02T00:00")], [])
    assert [(i.rule, i.field) for i in d.issues] == [("SP007", "arrival"), ("SP007", "discharge")]


def test_no_as_of_skips_future_check():
    p = with_policy(as_of=None)
    assert issues([enc(discharge="")], [ev("E1", "lactate", 0, "1.0", time="2030-01-01T00:00")],
                  p) == []


# SP008
@pytest.mark.parametrize("raw", ["high", "", "n/a", "145", "-2", "0.05", "30.1", "nan"])
def test_lactate_value_bad(raw):
    d = ds([enc()], [ev("E1", "lactate", 0, raw)])
    assert [i.rule for i in d.issues] == ["SP008"]
    assert d.encounters[0].events == []  # a flagged event is left out of the analysis


@pytest.mark.parametrize("raw,num", [("0.1", 0.1), ("30", 30.0), ("2.4", 2.4), (" 3 ", 3.0)])
def test_lactate_value_ok(raw, num):
    d = ds([enc()], [ev("E1", "lactate", 0, raw)])
    assert d.issues == [] and d.encounters[0].events[0].number == num


def test_lactate_range_comes_from_the_policy():
    assert rules_of([enc()], [ev("E1", "lactate", 0, "12")], with_policy(lactate_max=10)) == [
        "SP008"]


# SP009
@pytest.mark.parametrize("raw", ["-1", "-500.5"])
def test_negative_fluid(raw):
    assert rules_of([enc()], [ev("E1", "fluid", 5, raw)]) == ["SP009"]


def test_zero_fluid_is_allowed():
    assert issues([enc()], [ev("E1", "fluid", 5, "0")]) == []


# SP010
@pytest.mark.parametrize("name", ["testamycin", "", "aspirin"])
def test_antibiotic_not_in_list(name):
    assert rules_of([enc()], [ev("E1", "antibiotic", 5, name)]) == ["SP010"]


def test_antibiotic_name_case_insensitive():
    assert issues([enc()], [ev("E1", "antibiotic", 5, "CefEPime")]) == []


def test_flagged_antibiotic_is_not_kept():
    assert ds([enc()], [ev("E1", "antibiotic", 5, "testamycin")]).encounters[0].events == []


# SP011
def test_discharge_before_arrival():
    d = ds([enc(discharge="2026-01-01T00:00")], [])
    assert [i.rule for i in d.issues] == ["SP011"] and d.encounters[0].discharge is None


def test_discharge_before_arrival_disables_after_discharge_check():
    assert rules_of([enc(discharge="2026-01-01T00:00")], [ev("E1", "lactate", 10, "1.0")]) == [
        "SP011"]


def test_discharge_equal_to_arrival_is_fine():
    assert issues([enc(arrival="2026-01-05T08:00", discharge="2026-01-05T08:00")], []) == []


# precedence
def test_precedence_time_before_type():
    assert rules_of([enc()], [ev("E1", "vitals", 0, "", time="junk")]) == ["SP006"]


def test_precedence_type_before_future():
    assert rules_of([enc()], [ev("E1", "vitals", 0, "", t0=POLICY.as_of)]) == ["SP005"]


def test_precedence_before_arrival_over_bad_value():
    assert rules_of([enc()], [ev("E1", "lactate", -300, "high")]) == ["SP002"]


def test_issue_fields():
    [i] = issues([enc()], [ev("E1", "lactate", -300, "1.0")])
    assert i.file == "events.csv" and i.line == 2 and i.encounter == "E1"
    assert i.severity == RULES["SP002"].severity and i.field == "time" and i.text


@pytest.mark.parametrize("rid", list(RULES))
def test_rule_table_shape(rid):
    r = RULES[rid]
    assert r.id == rid and r.severity in ("error", "warning") and r.title


def test_rules_are_sp001_to_sp012():
    assert list(RULES) == [f"SP{n:03d}" for n in range(1, 13)]


# files
ENC_HEAD = "encounter_id,arrival,discharge,arrival_location,weight_kg,disposition\n"
EV_HEAD = "encounter_id,event_type,time,value\n"


def test_load_text():
    d = load_text(ENC_HEAD + "E1,2026-01-05T08:00,2026-01-06T08:00,ED,80,home\n",
                  EV_HEAD + "E1,lactate,2026-01-05T09:00,2.0\n", POLICY)
    assert d.issues == [] and len(d.encounters[0].events) == 1


def test_load_files_and_bom(tmp_path):
    (tmp_path / "e.csv").write_text("﻿" + ENC_HEAD + "E1,2026-01-05T08:00,,ED,,home\n",
                                    encoding="utf-8")
    (tmp_path / "v.csv").write_text(EV_HEAD, encoding="utf-8")
    d = load(tmp_path / "e.csv", tmp_path / "v.csv", POLICY)
    assert d.encounters[0].id == "E1"


def test_headers_case_and_order_insensitive():
    head = "Disposition,ARRIVAL,discharge,Arrival_Location,encounter_id,weight_kg\n"
    d = load_text(head + "home,2026-01-05T08:00,,ED,E1,70\n", EV_HEAD, POLICY)
    assert d.encounters[0].weight == 70.0


def test_missing_column():
    with pytest.raises(InputError, match="missing column"):
        load_text("encounter_id,arrival\nE1,x\n", EV_HEAD, POLICY)
    with pytest.raises(InputError, match="events.csv"):
        load_text(ENC_HEAD, "encounter_id,time\n", POLICY)


def test_missing_file(tmp_path):
    with pytest.raises(InputError, match="cannot read"):
        load(tmp_path / "a.csv", tmp_path / "b.csv", POLICY)


def test_not_utf8(tmp_path):
    (tmp_path / "e.csv").write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(InputError, match="UTF-8"):
        load(tmp_path / "e.csv", tmp_path / "e.csv", POLICY)


def test_parse_rows_accepts_generators():
    d = parse_rows((r for r in [enc()]), (r for r in clean()), POLICY)
    assert d.event_rows == 5


def test_short_rows_do_not_crash():
    d = load_text(ENC_HEAD + "E1,2026-01-05T08:00\n", EV_HEAD, POLICY)
    assert not d.encounters[0].usable


def test_criteria_helper_is_clean():
    assert issues([enc()], criteria()) == [] and T0
