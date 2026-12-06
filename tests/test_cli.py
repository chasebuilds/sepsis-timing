import csv
import io
import json

import pytest
from helpers import clean, enc, ev

from sepsis_timing import __version__
from sepsis_timing.cli import main
from sepsis_timing.policy import POLICY_TOML


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    d = tmp_path_factory.mktemp("cli") / "demo"
    assert main(["demo", str(d)]) == 0
    return d


def args(demo, *more):
    return [str(demo / "encounters.csv"), str(demo / "events.csv"), *more]


def test_demo_writes_seven_files(demo):
    names = sorted(p.relative_to(demo).as_posix() for p in demo.rglob("*") if p.is_file())
    assert names == ["encounters.csv", "events.csv", "out/issues.csv", "out/report.html",
                     "out/report.json", "out/report.txt", "policy.toml"]


def test_demo_inputs_only(tmp_path):
    assert main(["demo", str(tmp_path / "x"), "--inputs-only"]) == 0
    assert sorted(p.name for p in (tmp_path / "x").rglob("*") if p.is_file()) == [
        "encounters.csv", "events.csv", "policy.toml"]


def test_demo_message(tmp_path, capsys):
    main(["demo", str(tmp_path / "y")])
    assert "wrote 7 files" in capsys.readouterr().out


def test_version(capsys):
    with pytest.raises(SystemExit) as e:
        main(["--version"])
    assert e.value.code == 0 and __version__ in capsys.readouterr().out


def test_no_command_is_an_error():
    with pytest.raises(SystemExit) as e:
        main([])
    assert e.value.code == 2


def test_check_exits_1_with_errors_and_lists_csv(demo, capsys):
    assert main(["check", *args(demo)]) == 1
    rows = list(csv.DictReader(io.StringIO(capsys.readouterr().out)))
    assert len(rows) == 37 and {r["rule"] for r in rows} == {f"SP{n:03d}" for n in range(1, 13)}


def test_check_single_rule(demo, capsys):
    assert main(["check", *args(demo, "--rule", "sp004")]) == 0
    rows = list(csv.DictReader(io.StringIO(capsys.readouterr().out)))
    assert len(rows) == 4 and {r["rule"] for r in rows} == {"SP004"}


def test_check_unknown_rule(demo, capsys):
    assert main(["check", *args(demo, "--rule", "SP999")]) == 2
    assert "unknown rule" in capsys.readouterr().err


def test_check_clean_input_exits_0(tmp_path, capsys):
    from sepsis_timing.model import ENCOUNTER_COLUMNS, EVENT_COLUMNS

    e, v = tmp_path / "e.csv", tmp_path / "v.csv"
    for path, cols, rows in ((e, ENCOUNTER_COLUMNS, [enc()]), (v, EVENT_COLUMNS, clean())):
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, cols, lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
    assert main(["check", str(e), str(v)]) == 0
    assert capsys.readouterr().out.strip() == "file,line,encounter_id,rule,severity,field,text"
    assert ev


def test_report_text_default(demo, capsys):
    assert main(["report", *args(demo)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("sepsis-timing report") and "All-or-none bundle met" in out


def test_report_json(demo, capsys):
    assert main(["report", *args(demo, "--format", "json")]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["tool"] == "sepsis-timing" and data["totals"]["issues"] == 37


def test_report_html_to_file(demo, tmp_path):
    out = tmp_path / "r.html"
    assert main(["report", *args(demo, "--format", "html", "-o", str(out))]) == 0
    assert out.read_text(encoding="utf-8").startswith("<!doctype html>")


def test_output_file_has_lf_only(demo, tmp_path):
    out = tmp_path / "r.txt"
    main(["report", *args(demo, "-o", str(out))])
    assert b"\r" not in out.read_bytes()


def test_policy_prints_builtin(capsys):
    assert main(["policy"]) == 0
    assert capsys.readouterr().out == POLICY_TOML


def test_policy_to_file(tmp_path):
    out = tmp_path / "p.toml"
    main(["policy", "-o", str(out)])
    assert out.read_text(encoding="utf-8") == POLICY_TOML


def test_rules_listing(capsys):
    assert main(["rules"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 12 and lines[0].startswith("SP001") and lines[-1].startswith("SP012")


def test_custom_policy_changes_the_result(demo, tmp_path, capsys):
    p = tmp_path / "p.toml"
    p.write_text(POLICY_TOML.replace('arrival_locations = []', 'arrival_locations = ["TRANSFER"]'),
                 encoding="utf-8")
    main(["report", *args(demo, "--policy", str(p), "--format", "json")])
    ex = {x["reason"]: x["n"] for x in json.loads(capsys.readouterr().out)["exclusions"]}
    assert ex["arrival:TRANSFER"] > 50


def test_as_of_flag_flags_more_future_events(demo, capsys):
    main(["check", *args(demo, "--as-of", "2026-03-01T00:00", "--rule", "SP007")])
    rows = list(csv.DictReader(io.StringIO(capsys.readouterr().out)))
    assert len(rows) > 100


def test_bad_as_of(demo, capsys):
    assert main(["check", *args(demo, "--as-of", "soon")]) == 2
    assert "--as-of" in capsys.readouterr().err


def test_missing_input_file(tmp_path, capsys):
    assert main(["report", str(tmp_path / "a.csv"), str(tmp_path / "b.csv")]) == 2
    assert "cannot read" in capsys.readouterr().err


def test_bad_policy_file(demo, tmp_path, capsys):
    p = tmp_path / "p.toml"
    p.write_text("[bogus]\n", encoding="utf-8")
    assert main(["report", *args(demo, "--policy", str(p))]) == 2
    assert "unknown section" in capsys.readouterr().err


def test_missing_column_message(tmp_path, capsys):
    f = tmp_path / "a.csv"
    f.write_text("x,y\n1,2\n", encoding="utf-8")
    assert main(["report", str(f), str(f)]) == 2
    assert "missing column" in capsys.readouterr().err


def test_python_dash_m_works():
    import subprocess
    import sys

    r = subprocess.run([sys.executable, "-m", "sepsis_timing", "rules"], capture_output=True,
                       text=True, check=False)
    assert r.returncode == 0 and "SP012" in r.stdout
