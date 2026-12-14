"""Find the mistakes that graded measurement charts usually carry.

A grade rule is the change of one point of measure (POM) from one size to the
next. Grade rules are constant, or change at a few planned "grade breaks"
(for example 1" per size up to L and 1 1/2" above). One wrong cell does not
look like that: it pushes one increment up and the next one down by the same
amount, a +e / -e pair that no grade break produces. ``check_chart`` looks
for that signature and for the other usual faults:

* ``outlier``      a cell that breaks an otherwise regular grade (typo)
* ``unit_slip``    an outlier that is off by the cm/inch factor (2.54)
* ``decimal_slip`` an outlier that is off by a factor of 10
* ``digit_swap``   an outlier whose digits are the expected value's, reordered
* ``reversal``     a POM that grows and then shrinks across the run (or the reverse)
* ``tol_overlap``  a tolerance so wide that neighbouring sizes overlap, so a
                   garment within tolerance can pass as either size
* ``missing``      a blank cell between filled ones
* ``end_jump``     the first or last increment differs a lot from the rest;
                   reported as a warning, since it may be a deliberate break
"""

from __future__ import annotations

import statistics
from dataclasses import asdict, dataclass

from .chart import Chart, Row, fmt

SEVERITY = {"outlier": "error", "unit_slip": "error", "decimal_slip": "error", "digit_swap": "error",
            "reversal": "error", "missing": "error", "tol_overlap": "warning", "end_jump": "warning"}


@dataclass
class Finding:
    kind: str
    pom: str
    size: str | None
    line: int
    message: str
    value: float | None = None
    expected: float | None = None

    @property
    def severity(self) -> str:
        return SEVERITY[self.kind]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["severity"] = self.severity
        return d


def _min_step(unit: str) -> float:
    # smallest change worth reporting: 1/8" or 3 mm
    return 0.125 if unit == "in" else 0.3


def _classify(value: float, expected: float) -> str:
    a = f"{value:.2f}".rstrip("0").rstrip(".").replace(".", "")
    b = f"{expected:.2f}".rstrip("0").rstrip(".").replace(".", "")
    if len(a) == len(b) and a != b and sorted(a) == sorted(b):
        return "digit_swap"  # exact evidence, so it is checked first
    if expected and value:
        r = value / expected
        for factor, kind in ((2.54, "unit_slip"), (1 / 2.54, "unit_slip"), (10, "decimal_slip"), (0.1, "decimal_slip")):
            if abs(r - factor) / factor < 0.04:
                return kind
    return "outlier"


def _staircase(v: list[float]) -> bool:
    """Values that grade by a constant every two sizes but not every size
    (allowing one wrong cell), such as 3, 3, 3 1/4, 3 1/4, 3 1/2."""
    if len(v) < 4:
        return False
    d = [v[i + 1] - v[i] for i in range(len(v) - 1)]
    d2 = [v[i + 2] - v[i] for i in range(len(v) - 2)]
    g2 = statistics.median(d2)
    if abs(g2) < 1e-9:
        return False
    off = [i for i, x in enumerate(d2) if abs(x - g2) > 1e-9]
    if len(off) > 2 or (len(off) == 2 and off[1] - off[0] != 2):
        return False
    good = [x for i, x in enumerate(d) if not any(i in (o, o + 1) for o in off)]
    return len({round(x, 6) for x in good}) == 2 and any(abs(x) < 1e-9 for x in good)


def _staircase_findings(chart: Chart, row: Row, v: list[float], names: list[str]) -> list[Finding]:
    g2 = statistics.median([v[i + 2] - v[i] for i in range(len(v) - 2)])
    out = []
    for j in range(len(v)):
        preds = [p for p in ((v[j - 2] + g2) if j >= 2 else None, (v[j + 2] - g2) if j + 2 < len(v) else None) if p is not None]
        if not preds or max(preds) - min(preds) > 1e-9:
            continue  # neighbours disagree with each other: the wrong cell is one of them
        exp = preds[0]
        if abs(v[j] - exp) >= _min_step(chart.unit) - 1e-9:
            kind = _classify(v[j], exp)
            out.append(Finding(kind, row.label, names[j], row.line,
                               f"{fmt(v[j], chart.unit)} breaks the every-other-size grade; neighbours imply {fmt(exp, chart.unit)}",
                               v[j], round(exp, 4)))
    return out


def _best_guess(v: list[float], d: list[float], j: int, balanced: float) -> tuple[float, str]:
    """Expected value for an outlier at j, and what kind of slip it looks like.

    Continuing the grade from the left or from the right are both plausible
    when there is a grade break next to the cell; a candidate that explains
    the cell as a known slip (unit, decimal, swapped digits) wins."""
    cands = []
    if j - 2 >= 0:
        cands.append(v[j - 1] + d[j - 2])
    if j + 1 < len(d):
        cands.append(v[j + 1] - d[j + 1])
    cands.append(balanced)
    for c in cands:
        k = _classify(v[j], c)
        if k != "outlier":
            return c, k
    return cands[0], "outlier"


def _row_findings(chart: Chart, row: Row) -> list[Finding]:
    out: list[Finding] = []
    sizes, vals = chart.sizes, row.values
    idx = [i for i, v in enumerate(vals) if v is not None]
    if len(idx) < 2:
        return out
    # blanks between filled cells
    for i in range(idx[0], idx[-1] + 1):
        if vals[i] is None:
            out.append(Finding("missing", row.label, sizes[i], row.line, "blank cell inside the size run"))
    if len(idx) != idx[-1] - idx[0] + 1:
        return out  # gaps make increments ambiguous; report only the gap
    v = [vals[i] for i in idx]
    names = [sizes[i] for i in idx]
    d = [v[i + 1] - v[i] for i in range(len(v) - 1)]
    nonzero = [x for x in d if abs(x) > 1e-9]
    if _staircase(v):
        # e.g. 0, 1/4, 0, 1/4: a half step graded every other size, which is deliberate.
        # Check each cell against the two-size grade instead.
        out.extend(_staircase_findings(chart, row, v, names))
        d_check: list[float] = []
    else:
        d_check = d
    typical = statistics.median([abs(x) for x in d]) if d else 0.0
    thresh = max(_min_step(chart.unit), 0.2 * typical)

    flagged: set[int] = set()
    # interior cells: +e / -e signature in consecutive increments
    for j in range(1, len(v) - 1 if d_check else 1):
        e1, e2 = d[j - 1], d[j]
        # compare each increment with the one beyond it on its own side, so that a
        # grade break between the two sides is not mistaken for an outlier
        left = d[j - 2] if j - 2 >= 0 else None
        right = d[j + 1] if j + 1 < len(d) else None
        if left is None and right is None:
            continue
        dev1 = e1 - (left if left is not None else right)
        dev2 = e2 - (right if right is not None else left)
        if abs(dev1) < thresh or abs(dev2) < thresh or dev1 * dev2 >= 0:
            continue
        if abs(abs(dev1) - abs(dev2)) > 0.5 * max(abs(dev1), abs(dev2)):
            continue  # not a balanced pair: more like a grade break
        expected, kind = _best_guess(v, d, j, v[j] - (dev1 - dev2) / 2)
        out.append(Finding(kind, row.label, names[j], row.line,
                           f"{fmt(v[j], chart.unit)} breaks the grade; neighbours imply {fmt(expected, chart.unit)}",
                           v[j], round(expected, 4)))
        flagged.add(j)

    # ends: compare the end increment with the next one in
    if len(d_check) >= 3:
        for j, k, n in ((0, 1, 0), (len(d) - 1, len(d) - 2, len(v) - 1)):
            if n in flagged or (n == 0 and 1 in flagged) or (n == len(v) - 1 and len(v) - 2 in flagged):
                continue
            g = statistics.median([d[k], d[k - 1 if n else k + 1]])
            dev = d[j] - g
            if abs(dev) >= max(thresh, 0.6 * abs(g)) and abs(g) > 1e-9:
                expected = v[n] - dev if n else v[n] + dev
                kind = _classify(v[n], expected)
                if kind == "outlier":
                    out.append(Finding("end_jump", row.label, names[n], row.line,
                                       f"increment to {names[n]} is {fmt(d[j], chart.unit)} vs {fmt(g, chart.unit)} elsewhere",
                                       v[n], round(expected, 4)))
                else:
                    out.append(Finding(kind, row.label, names[n], row.line,
                                       f"{fmt(v[n], chart.unit)} looks like a {kind.replace('_', ' ')}; grade implies {fmt(expected, chart.unit)}",
                                       v[n], round(expected, 4)))
                flagged.add(n)

    # direction reversal not explained by a single flagged cell
    signs = [1 if x > 1e-9 else -1 for x in nonzero]
    if signs and len(set(signs)) > 1 and not flagged:
        out.append(Finding("reversal", row.label, None, row.line,
                           "grows and shrinks across the size run: " + ", ".join(fmt(x, chart.unit) for x in d)))

    # tolerance wider than half the grade: adjacent size windows overlap
    tol = row.tol
    if tol is not None and nonzero:
        step = min(abs(x) for x in nonzero)
        if 2 * tol > step + 1e-9:
            out.append(Finding("tol_overlap", row.label, None, row.line,
                               f"tolerance ±{fmt(tol, chart.unit)} spans {fmt(2 * tol, chart.unit)}, more than the "
                               f"{fmt(step, chart.unit)} grade, so neighbouring sizes overlap"))
    return out


def check_chart(chart: Chart) -> list[Finding]:
    findings: list[Finding] = []
    for row in chart.rows:
        findings.extend(_row_findings(chart, row))
    order = {"error": 0, "warning": 1}
    findings.sort(key=lambda f: (order[f.severity], f.line))
    return findings


def grade_rules(chart: Chart) -> list[dict]:
    """The increments of each POM, with the grade breaks marked."""
    out = []
    for row in chart.rows:
        v = row.values
        steps = []
        for i in range(len(v) - 1):
            a, b = v[i], v[i + 1]
            steps.append(None if a is None or b is None else round(b - a, 4))
        breaks = [chart.sizes[i + 1] for i in range(1, len(steps))
                  if steps[i] is not None and steps[i - 1] is not None and abs(steps[i] - steps[i - 1]) > 1e-9]
        out.append({"pom": row.label, "steps": steps, "breaks": breaks})
    return out
