"""Seeded benchmark: inject one known mistake into realistic graded charts and
check that specgrade finds it at the right cell, and stays quiet on clean charts.

    python benchmarks/run_benchmark.py [n_charts_per_scenario] [seed]
"""

from __future__ import annotations

import random
import sys
from fractions import Fraction

from specgrade import check_chart, fmt, read_chart

# (pom, base value, grade, grade after the break, size index after which the break applies (None = no break), tol)
# "stair" grades 1/4" every other size.
TOPS_IN = [
    ("Body length from HPS", 28.5, 1, 1, None, 0.5),
    ("Chest width", 19.5, 1, 1.5, 4, 0.5),
    ("Sweep width", 19.5, 1, 1.5, 4, 0.5),
    ("Shoulder to shoulder", 17.25, 0.75, 0.75, None, 0.375),
    ("Sleeve length", 8.25, 0.25, 0.25, None, 0.25),
    ("Sleeve opening", 6.25, 0.25, 0.25, None, 0.25),
    ("Armhole straight", 8.5, 0.5, 0.5, None, 0.375),
    ("Neck width", 7, 0.25, 0.25, None, 0.25),
    ("Front neck drop", 3.25, "stair", "stair", None, 0.25),
    ("Neck rib height", 0.75, 0, 0, None, 0.125),
]
BOTTOMS_CM = [
    ("Waist relaxed", 82, 5, 5, None, 1),
    ("Hip", 106, 5, 5, None, 1),
    ("Front rise", 27, 0.5, 0.5, None, 0.5),
    ("Back rise", 37, 1, 1, None, 0.5),
    ("Inseam", 81, 0, 0, None, 1),
    ("Thigh", 33, 1.5, 1.5, None, 1),
    ("Knee", 24, 1, 1, None, 0.5),
    ("Leg opening", 19, 0.5, 0.5, None, 0.5),
    ("Waistband height", 4, 0, 0, None, 0.3),
]
DRESS_CM = [
    ("Bust", 92, 4, 5, 4, 1),
    ("Waist", 76, 4, 5, 4, 1),
    ("Hip", 100, 4, 5, 4, 1),
    ("Across shoulder", 37, 1, 1.2, 4, 0.5),
    ("Centre back length", 98, 0.5, 0.5, None, 1),
    ("Armhole", 44, 1.5, 2, 4, 0.5),
    ("Sleeve length", 60, 0.5, 0.5, None, 0.5),
]
TEMPLATES = [("tee (in)", "in", ["XS", "S", "M", "L", "XL", "2XL", "3XL"], 2, TOPS_IN),
             ("trouser (cm)", "cm", ["28", "30", "32", "34", "36", "38", "40"], 2, BOTTOMS_CM),
             ("dress (cm)", "cm", ["6", "8", "10", "12", "14", "16", "18", "20"], 2, DRESS_CM)]
KINDS = ["typo", "digit_swap", "unit_slip", "decimal_slip", "missing"]


def build(template, rng):
    name, unit, sizes, base_i, poms = template
    rows = []
    for pom, base, g_lo, g_hi, brk, tol in poms:
        jitter = rng.choice([0, 0.5, 1]) if unit == "in" else rng.choice([0, 1, 2])
        vals = [0.0] * len(sizes)
        vals[base_i] = base + jitter
        if g_lo == "stair":
            for i in range(len(sizes)):
                vals[i] = vals[base_i] + 0.25 * ((i // 2) - (base_i // 2))
        else:
            for i in range(base_i - 1, -1, -1):
                vals[i] = vals[i + 1] - g_lo
            for i in range(base_i + 1, len(sizes)):
                vals[i] = vals[i - 1] + (g_hi if brk is not None and i > brk else g_lo)
        rows.append([pom, tol, vals])
    return name, unit, sizes, rows


def render(unit, sizes, rows, raw_override=None):
    head = "POM,Tol (+/-)," + ",".join(sizes)
    lines = [head]
    for ri, (pom, tol, vals) in enumerate(rows):
        cells = []
        for si, v in enumerate(vals):
            if raw_override and raw_override[0] == (ri, si):
                cells.append(raw_override[1])
            else:
                cells.append(fmt(v, unit))
        lines.append(",".join([pom, fmt(tol, unit)] + cells))
    return "\n".join(lines) + "\n"


def inject(kind, unit, rows, rng):
    """Change one cell; return ((row, size) index, new cell text) or None if not applicable."""
    for _ in range(50):
        ri = rng.randrange(len(rows))
        vals = rows[ri][2]
        si = rng.randrange(len(vals))
        v = vals[si]
        if len(set(round(x, 4) for x in vals)) == 1 and kind != "missing":
            continue  # constant POM: an injected change is still an error, but keep scenarios comparable
        if kind == "missing":
            if 0 < si < len(vals) - 1:
                return (ri, si), ""
            continue
        if kind == "typo":
            step = rng.choice([0.5, 1, 1.5, 2]) if unit == "in" else rng.choice([1, 2, 3, 5])
            return (ri, si), fmt(v + rng.choice([-1, 1]) * step, unit)
        if kind == "digit_swap":
            whole = str(int(v))
            if len(whole) == 2 and whole[0] != whole[1] and whole[1] != "0":
                rest = fmt(v, unit)[len(whole):]  # keep the fraction or decimal part as written
                return (ri, si), whole[::-1] + rest
            continue
        if kind == "unit_slip":
            return (ri, si), fmt(round(v * 2.54, 1) if unit == "in" else round(v / 2.54 * 8) / 8, "cm" if unit == "in" else "in")
        if kind == "decimal_slip":
            if unit == "cm" and v >= 10:
                return (ri, si), fmt(v / 10, "cm")
            if unit == "in" and v >= 10:
                return (ri, si), f"{v / 10:.2f}"
            continue
    return None


def run(n: int, seed: int) -> None:
    rng = random.Random(seed)
    print("| chart | injected mistake | charts | error at the right cell | error on the right POM | warning only (end of run) | kind named correctly | errors on other POMs |")
    print("|---|---|---|---|---|---|---|---|")
    totals = {"clean_err": 0, "clean_n": 0, "clean_warn": 0}
    for tpl in TEMPLATES:
        for kind in ["clean"] + KINDS:
            hit = pomhit = warned = named = other = done = 0
            for _ in range(n):
                name, unit, sizes, rows = build(tpl, rng)
                ov = None if kind == "clean" else inject(kind, unit, rows, rng)
                if kind != "clean" and ov is None:
                    continue
                chart = read_chart(text=render(unit, sizes, rows, ov), unit=unit)
                errs = [f for f in check_chart(chart) if f.severity == "error"]
                done += 1
                if kind == "clean":
                    other += len(errs)
                    totals["clean_warn"] += sum(1 for f in check_chart(chart) if f.severity == "warning" and f.kind != "tol_overlap")
                    continue
                (ri, si) = ov[0]
                target = [f for f in errs if f.pom == rows[ri][0] and (f.size == sizes[si])]
                pomhit += any(f.pom == rows[ri][0] for f in errs)
                if not target and any(f.pom == rows[ri][0] and f.size == sizes[si] for f in check_chart(chart)):
                    warned += 1
                if target:
                    hit += 1
                    want = {"typo": "outlier"}.get(kind, kind)
                    named += any(f.kind == want for f in target)
                other += sum(1 for f in errs if f.pom != rows[ri][0])
            if kind == "clean":
                totals["clean_err"] += other
                totals["clean_n"] += done
                print(f"| {tpl[0]} | none (clean) | {done} | - | - | - | - | {other} |")
            else:
                print(f"| {tpl[0]} | {kind} | {done} | {hit}/{done} | {pomhit}/{done} | {warned} | {named}/{done} | {other} |")
    print(f"\nclean charts: {totals['clean_n']}, false errors: {totals['clean_err']}, non-tolerance warnings: {totals['clean_warn']}")


if __name__ == "__main__":
    run(int(sys.argv[1]) if len(sys.argv) > 1 else 200, int(sys.argv[2]) if len(sys.argv) > 2 else 7)
