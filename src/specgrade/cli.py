"""specgrade command line: check | rules | qc | diff."""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .chart import fmt, read_chart
from .checks import check_chart, grade_rules
from .qc import diff_charts, inspect, read_measurements


def _chart(args, path=None):
    return read_chart(path or args.chart, unit=args.unit)


def cmd_check(args) -> int:
    chart = _chart(args)
    findings = check_chart(chart)
    if args.json:
        print(json.dumps({"sizes": chart.sizes, "unit": chart.unit, "findings": [f.to_dict() for f in findings]}, indent=2))
    else:
        errs = sum(f.severity == "error" for f in findings)
        print(f"{chart.source}: {len(chart.rows)} POMs x {len(chart.sizes)} sizes ({' '.join(chart.sizes)}), unit {chart.unit}")
        if not findings:
            print("no problems found")
        for f in findings:
            where = f"{f.pom} @ {f.size}" if f.size else f.pom
            print(f"  {f.severity.upper():7} line {f.line:<4} {f.kind:12} {where}: {f.message}")
        print(f"{errs} error(s), {len(findings) - errs} warning(s)")
    fail = any(f.severity == "error" for f in findings) or (args.strict and findings)
    return 1 if fail else 0


def cmd_rules(args) -> int:
    chart = _chart(args)
    rules = grade_rules(chart)
    if args.json:
        print(json.dumps(rules, indent=2))
        return 0
    steps = [f"{a}>{b}" for a, b in zip(chart.sizes, chart.sizes[1:])]
    width = max(len(r["pom"]) for r in rules)
    print(f"{'POM':<{width}}  " + "  ".join(f"{s:>8}" for s in steps))
    for r in rules:
        cells = "  ".join(f"{fmt(x, chart.unit):>8}" for x in r["steps"])
        brk = f"   break at {', '.join(r['breaks'])}" if r["breaks"] else ""
        print(f"{r['pom']:<{width}}  {cells}{brk}")
    return 0


def cmd_qc(args) -> int:
    chart = _chart(args)
    results = inspect(chart, read_measurements(args.measurements), args.tol)
    if args.json:
        print(json.dumps([{
            "sample": s.sample, "size": s.size, "passed": s.passed, "nearest_size": s.nearest_size,
            "unknown_poms": s.unknown_poms,
            "results": [{"pom": r.pom, "spec": r.spec, "measured": r.measured, "deviation": round(r.deviation, 4), "ok": r.ok}
                        for r in s.results],
        } for s in results], indent=2))
    else:
        u = chart.unit
        npass = sum(s.passed for s in results)
        print(f"{npass}/{len(results)} samples within tolerance")
        fail_count: dict[str, int] = {}
        for s in results:
            tag = "PASS" if s.passed else "FAIL"
            size_note = "" if s.nearest_size in (None, s.size) else f"  <- measures like {s.nearest_size}, labelled {s.size}"
            print(f"  {tag} {s.sample} ({s.size}){size_note}")
            for r in s.failures:
                fail_count[r.pom] = fail_count.get(r.pom, 0) + 1
                print(f"       {r.pom}: {fmt(r.measured, u)} vs spec {fmt(r.spec, u)} "
                      f"({'+' if r.deviation >= 0 else ''}{fmt(r.deviation, u)}, tol -{fmt(r.tol_minus, u)}/+{fmt(r.tol_plus, u)})")
            if s.unknown_poms:
                print(f"       not in chart: {', '.join(s.unknown_poms)}")
        if fail_count:
            print("most failed POMs: " + ", ".join(f"{k} ({v})" for k, v in sorted(fail_count.items(), key=lambda kv: -kv[1])[:5]))
    return 0 if all(s.passed for s in results) else 1


def cmd_diff(args) -> int:
    old, new = _chart(args, args.old), _chart(args, args.new)
    d = diff_charts(old, new)
    after = check_chart(new)
    before_keys = {(f.kind, f.pom, f.size) for f in check_chart(old)}
    introduced = [f for f in after if (f.kind, f.pom, f.size) not in before_keys]
    if args.json:
        print(json.dumps({
            "changed": [vars(c) for c in d["changed"]],
            **{k: v for k, v in d.items() if k != "changed"},
            "introduced_findings": [f.to_dict() for f in introduced],
        }, indent=2))
    else:
        u = new.unit
        print(f"{len(d['changed'])} cell(s) changed")
        for c in d["changed"]:
            print(f"  {c.pom} @ {c.size}: {fmt(c.old, u)} -> {fmt(c.new, u)}")
        for k in ("added_poms", "removed_poms", "added_sizes", "removed_sizes"):
            if d[k]:
                print(f"{k.replace('_', ' ')}: {', '.join(d[k])}")
        if d["unit_changed"]:
            print(f"unit changed: {old.unit} -> {new.unit}")
        if introduced:
            print("problems introduced by this version:")
            for f in introduced:
                print(f"  {f.severity.upper():7} {f.kind:12} {f.pom}{' @ ' + f.size if f.size else ''}: {f.message}")
    return 1 if any(f.severity == "error" for f in introduced) else 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="specgrade", description="Catch grading errors in garment measurement specs before the factory cuts them.")
    p.add_argument("--version", action="version", version=f"specgrade {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--unit", choices=["in", "cm"], help="override unit detection")
        sp.add_argument("--json", action="store_true")

    c = sub.add_parser("check", help="find grading errors in a chart")
    c.add_argument("chart")
    c.add_argument("--strict", action="store_true", help="exit 1 on warnings too")
    common(c)
    c.set_defaults(fn=cmd_check)

    r = sub.add_parser("rules", help="show the grade rule (increment) table")
    r.add_argument("chart")
    common(r)
    r.set_defaults(fn=cmd_rules)

    q = sub.add_parser("qc", help="check measured samples against the chart")
    q.add_argument("chart")
    q.add_argument("measurements", help="CSV with sample, size, pom, measured")
    q.add_argument("--tol", type=float, help="tolerance for POMs without one in the chart")
    common(q)
    q.set_defaults(fn=cmd_qc)

    d = sub.add_parser("diff", help="compare two versions of a chart")
    d.add_argument("old")
    d.add_argument("new")
    common(d)
    d.set_defaults(fn=cmd_diff)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except (ValueError, FileNotFoundError, KeyError) as e:
        print(f"specgrade: error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
