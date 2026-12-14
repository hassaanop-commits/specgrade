"""Check measured garments against the chart, and compare two charts."""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .chart import Chart, parse_number


@dataclass
class PomResult:
    pom: str
    spec: float
    measured: float
    tol_minus: float
    tol_plus: float

    @property
    def deviation(self) -> float:
        return self.measured - self.spec

    @property
    def ok(self) -> bool:
        dv = self.deviation
        return -self.tol_minus - 1e-9 <= dv <= self.tol_plus + 1e-9


@dataclass
class SampleResult:
    sample: str
    size: str
    results: list[PomResult]
    nearest_size: str | None = None
    unknown_poms: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(r.ok for r in self.results)

    @property
    def failures(self) -> list[PomResult]:
        return [r for r in self.results if not r.ok]


def read_measurements(path: str | Path | None = None, *, text: str | None = None) -> list[dict]:
    """Long format CSV: sample, size, pom, measured (header names are flexible)."""
    if text is None:
        text = Path(path).read_text(encoding="utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        raise ValueError("no measurement rows")
    keys = {k.strip().lower(): k for k in rows[0].keys() if k}

    def col(*names: str) -> str:
        for n in names:
            if n in keys:
                return keys[n]
        raise ValueError(f"measurement CSV needs one of the columns {names}")

    cs, cz, cp, cm = (col("sample", "sample_id", "garment", "piece", "id"), col("size"),
                      col("pom", "code", "point of measure", "measurement"), col("measured", "value", "actual"))
    out = []
    for r in rows:
        val = parse_number(r[cm])
        if val is None:
            continue
        out.append({"sample": r[cs].strip(), "size": r[cz].strip(), "pom": r[cp].strip(), "measured": val})
    return out


def _nearest(chart: Chart, measured: dict[str, float]) -> str | None:
    """The size whose spec the garment is closest to, in tolerance units."""
    best, best_score = None, None
    for si, size in enumerate(chart.sizes):
        score, n = 0.0, 0
        for key, m in measured.items():
            try:
                row = chart.row(key)
            except KeyError:
                continue
            spec = row.values[si]
            if spec is None:
                continue
            scale = row.tol or (0.25 if chart.unit == "in" else 0.5)
            score += ((m - spec) / scale) ** 2
            n += 1
        if n and (best_score is None or score / n < best_score):
            best, best_score = size, score / n
    return best


def inspect(chart: Chart, measurements: list[dict], default_tol: float | None = None) -> list[SampleResult]:
    by_sample: dict[tuple[str, str], dict[str, float]] = defaultdict(dict)
    for m in measurements:
        by_sample[(m["sample"], m["size"])][m["pom"]] = m["measured"]
    out = []
    for (sample, size), meas in by_sample.items():
        if size not in chart.sizes:
            raise ValueError(f"sample {sample}: size {size!r} is not in the chart ({', '.join(chart.sizes)})")
        si = chart.sizes.index(size)
        res, unknown = [], []
        for key, m in meas.items():
            try:
                row = chart.row(key)
            except KeyError:
                unknown.append(key)
                continue
            spec = row.values[si]
            if spec is None:
                continue
            tm = row.tol_minus if row.tol_minus is not None else default_tol
            tp = row.tol_plus if row.tol_plus is not None else default_tol
            if tm is None or tp is None:
                raise ValueError(f"no tolerance for {row.label}; add a Tol column or pass --tol")
            res.append(PomResult(row.label, spec, m, tm, tp))
        out.append(SampleResult(sample, size, res, _nearest(chart, meas), unknown))
    return out


@dataclass
class CellChange:
    pom: str
    size: str
    old: float | None
    new: float | None


def diff_charts(old: Chart, new: Chart) -> dict:
    """Cells, POMs and sizes that differ between two versions of a chart."""
    changes: list[CellChange] = []
    old_rows = {r.label.lower(): r for r in old.rows}
    new_rows = {r.label.lower(): r for r in new.rows}
    shared_sizes = [s for s in old.sizes if s in new.sizes]
    for key in old_rows.keys() & new_rows.keys():
        a, b = old_rows[key], new_rows[key]
        for s in shared_sizes:
            va, vb = a.values[old.sizes.index(s)], b.values[new.sizes.index(s)]
            if (va is None) != (vb is None) or (va is not None and abs(va - vb) > 1e-9):
                changes.append(CellChange(b.label, s, va, vb))
    changes.sort(key=lambda c: (c.pom, new.sizes.index(c.size)))
    return {
        "changed": changes,
        "removed_poms": sorted(old_rows[k].label for k in old_rows.keys() - new_rows.keys()),
        "added_poms": sorted(new_rows[k].label for k in new_rows.keys() - old_rows.keys()),
        "removed_sizes": [s for s in old.sizes if s not in new.sizes],
        "added_sizes": [s for s in new.sizes if s not in old.sizes],
        "unit_changed": old.unit != new.unit,
    }
