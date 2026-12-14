import json
from pathlib import Path

import pytest

from specgrade import check_chart, diff_charts, fmt, grade_rules, inspect, parse_number, read_chart, read_measurements
from specgrade.cli import main

EX = Path(__file__).resolve().parent.parent / "examples"


@pytest.mark.parametrize("text,value", [
    ("20 1/2", 20.5), ("20-1/2", 20.5), ("20½", 20.5), ("½", 0.5), ("3/8", 0.375), ("+/- 1/2", 0.5),
    ("±0.5", 0.5), ("51,5", 51.5), ("51.5 cm", 51.5), ("12 mm", 1.2), ('7 1/4"', 7.25), ("-", None),
    ("", None), ("see note", None),
])
def test_parse_number(text, value):
    assert parse_number(text) == value


def test_fmt_roundtrip():
    assert fmt(20.5, "in") == "20 1/2" and fmt(0.375, "in") == "3/8" and fmt(28, "in") == "28"
    assert fmt(51.5, "cm") == "51.5" and fmt(4, "cm") == "4"


def chart(rows, sizes=("S", "M", "L", "XL", "2XL"), unit="in", tol="1/2"):
    lines = ["POM,Tol," + ",".join(sizes)] + [f"{name},{tol}," + ",".join(vals) for name, vals in rows]
    return read_chart(text="\n".join(lines), unit=unit)


def kinds(c):
    return [(f.kind, f.pom, f.size) for f in check_chart(c)]


def test_clean_chart_with_grade_break_is_clean():
    c = chart([("Chest", ["18", "19", "20", "21", "22 1/2", "24"])], sizes=("XS", "S", "M", "L", "XL", "2XL"))
    assert [k for k in kinds(c) if k[0] != "tol_overlap"] == []
    assert grade_rules(c)[0]["breaks"] == ["XL"]


def test_interior_typo_is_found_with_its_fix():
    c = chart([("Chest", ["18", "19", "21", "21", "22"])])
    f = check_chart(c)[0]
    assert (f.kind, f.size, f.expected) == ("outlier", "L", 20.0)


@pytest.mark.parametrize("cell,kind", [("12", "digit_swap"), ("53.3", "unit_slip"), ("2.1", "decimal_slip")])
def test_slip_kinds(cell, kind):
    c = chart([("Chest", ["19", "20", cell, "22", "23"])], tol="1/4")
    f = [x for x in check_chart(c) if x.severity == "error"][0]
    assert (f.kind, f.size, f.expected) == (kind, "L", 21.0)


def test_missing_and_reversal():
    c = chart([("Chest", ["18", "19", "", "21", "22"]), ("Hip", ["20", "21", "22", "21", "20"])], tol="1/4")
    ks = kinds(c)
    assert ("missing", "Chest", "L") in ks and ("reversal", "Hip", None) in ks


def test_staircase_is_not_an_error_but_a_wrong_step_is():
    good = chart([("Neck drop", ["3", "3", "3 1/4", "3 1/4", "3 1/2"])], tol="1/8")
    assert [k for k in kinds(good) if k[0] != "tol_overlap"] == []
    bad = chart([("Neck drop", ["3", "3", "3 1/4", "3 3/4", "3 1/2"])], tol="1/8")
    assert ("outlier", "Neck drop", "XL") in kinds(bad)


def test_end_jump_is_a_warning():
    c = chart([("Length", ["26", "27", "28", "29", "32"])], tol="1/4")
    f = check_chart(c)[0]
    assert f.kind == "end_jump" and f.severity == "warning" and f.size == "2XL"


def test_tolerance_overlap():
    c = chart([("Sleeve opening", ["6", "6 1/4", "6 1/2", "6 3/4", "7"])], tol="1/4")
    assert kinds(c) == [("tol_overlap", "Sleeve opening", None)]


def test_unit_detection():
    assert read_chart(EX / "trouser_spec_cm.csv").unit == "cm"
    assert read_chart(EX / "tee_spec.csv").unit == "in"


def test_examples():
    assert [(f.kind, f.size) for f in check_chart(read_chart(EX / "tee_spec.csv")) if f.severity == "error"] == [("outlier", "L")]
    v2 = [(f.kind, f.size) for f in check_chart(read_chart(EX / "tee_spec_v2.csv")) if f.severity == "error"]
    assert v2 == [("digit_swap", "XL")]
    assert not [f for f in check_chart(read_chart(EX / "trouser_spec_cm.csv")) if f.severity == "error"]


def test_qc_and_nearest_size():
    c = read_chart(EX / "tee_spec.csv")
    res = {r.sample: r for r in inspect(c, read_measurements(EX / "qc_measurements.csv"))}
    assert res["PP-01"].passed and not res["PP-02"].passed
    assert res["PP-03"].nearest_size == "M" and res["PP-03"].size == "L"
    assert {f.pom.split()[0] for f in res["PP-02"].failures} == {"B", "D"}


def test_diff():
    d = diff_charts(read_chart(EX / "tee_spec.csv"), read_chart(EX / "tee_spec_v2.csv"))
    assert [(c.pom[0], c.size, c.old, c.new) for c in d["changed"]] == [("B", "XL", 21.5, 12.5), ("E", "L", 8.75, 8.5)]


def test_cli(capsys):
    assert main(["check", str(EX / "trouser_spec_cm.csv")]) == 0
    assert main(["check", str(EX / "trouser_spec_cm.csv"), "--strict"]) == 1
    assert main(["check", str(EX / "tee_spec.csv")]) == 1
    capsys.readouterr()
    assert main(["check", str(EX / "tee_spec_v2.csv"), "--json"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["findings"][0]["kind"] == "digit_swap"
    assert main(["diff", str(EX / "tee_spec.csv"), str(EX / "tee_spec_v2.csv")]) == 1
    assert main(["qc", str(EX / "tee_spec.csv"), str(EX / "qc_measurements.csv")]) == 1
    assert main(["rules", str(EX / "tee_spec.csv")]) == 0
    assert main(["check", str(EX / "nope.csv")]) == 2
