"""Read graded measurement charts (the size-spec table of a tech pack).

A chart is a CSV with one row per point of measure (POM): a description
column, optional code and tolerance columns, then one column per size in
grading order. Values may be decimals or the fractions used in inch specs:
``20 1/2``, ``20-1/2``, ``20½``, ``1/4``, ``+/- 1/2``.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

_UNICODE_FRACTIONS = {
    "¼": "1/4", "½": "1/2", "¾": "3/4", "⅛": "1/8", "⅜": "3/8", "⅝": "5/8", "⅞": "7/8",
    "⅓": "1/3", "⅔": "2/3", "⅙": "1/6", "⅚": "5/6", "⅕": "1/5",
}
_NUM = re.compile(
    r"""^\s*(?P<sign>[+-])?\s*
        (?:(?P<whole>\d+(?:[.,]\d+)?)            # 20 or 20.5 or 20,5
           (?:\s*(?:-|\s)\s*(?P<fn>\d+)\s*/\s*(?P<fd>\d+))?   # optional " 1/2" or "-1/2"
         | (?P<on>\d+)\s*/\s*(?P<od>\d+))        # a bare fraction 3/8
        \s*(?P<unit>cm|mm|in|inch|inches|")?\s*$""",
    re.X | re.I,
)
_TOL_PREFIX = re.compile(r"^\s*(\+\s*/\s*-|±|\+-|-\s*/\s*\+)\s*")

POM_HEADERS = ("pom", "description", "point of measure", "measurement", "points of measure", "desc")
CODE_HEADERS = ("code", "pom code", "pom #", "id", "ref")
TOL_HEADERS = ("tol", "tolerance", "tol +/-", "tol (+/-)", "+/-", "tol±", "tol ±")
TOL_MINUS = ("tol -", "tol (-)", "tol-", "minus tol", "-tol")
TOL_PLUS = ("tol +", "tol (+)", "tol+", "plus tol", "+tol")


def parse_number(text: str) -> float | None:
    """Parse a spec value; return None for blanks, dashes and notes."""
    if text is None:
        return None
    s = str(text).strip()
    if not s or s.lower() in {"-", "–", "—", "n/a", "na", "x"}:
        return None
    for k, v in _UNICODE_FRACTIONS.items():
        s = s.replace(k, (" " + v) if s and s[0].isdigit() else v)
    s = _TOL_PREFIX.sub("", s)
    m = _NUM.match(s)
    if not m:
        return None
    if m.group("on"):
        val = Fraction(int(m.group("on")), int(m.group("od")))
    else:
        val = Fraction(m.group("whole").replace(",", "."))
        if m.group("fn"):
            if int(m.group("fd")) == 0:
                return None
            val += Fraction(int(m.group("fn")), int(m.group("fd")))
    if m.group("sign") == "-":
        val = -val
    unit = (m.group("unit") or "").lower()
    out = float(val)
    if unit == "mm":
        out /= 10.0
    return out


@dataclass
class Row:
    code: str
    pom: str
    tol_minus: float | None
    tol_plus: float | None
    values: list[float | None]
    raw: list[str]
    line: int

    @property
    def label(self) -> str:
        return f"{self.code} {self.pom}".strip() if self.code else self.pom

    @property
    def tol(self) -> float | None:
        ts = [t for t in (self.tol_minus, self.tol_plus) if t is not None]
        return min(ts) if ts else None


@dataclass
class Chart:
    sizes: list[str]
    rows: list[Row]
    unit: str  # "in" or "cm"
    base_size: str | None = None
    source: str = ""
    notes: list[str] = field(default_factory=list)

    def row(self, key: str) -> Row:
        k = key.strip().lower()
        for r in self.rows:
            if r.code.lower() == k or r.pom.lower() == k or r.label.lower() == k:
                return r
        raise KeyError(key)

    def value(self, key: str, size: str) -> float | None:
        return self.row(key).values[self.sizes.index(size)]


def _norm(h: str) -> str:
    return " ".join(h.strip().lower().replace("_", " ").split())


def _detect_unit(header: list[str], raw_cells: list[str], values: list[float], poms: list[str]) -> str:
    joined = " ".join(header).lower()
    if "(cm)" in joined or " cm" in joined or "cms" in joined:
        return "cm"
    if "(in)" in joined or "inch" in joined or '"' in joined:
        return "in"
    if any("/" in c or any(u in c for u in _UNICODE_FRACTIONS) for c in raw_cells):
        return "in"
    if any(c.strip().lower().endswith("cm") for c in raw_cells):
        return "cm"
    words = " ".join(poms).lower()
    if re.search(r"\d\s*cm\b", words):
        return "cm"
    if re.search(r"\d\s*(in|inch|inches)\b|\d\"", words):
        return "in"
    if values and max(values) > 75:  # no inch spec reaches 75"; 75 cm is an ordinary waist
        return "cm"
    big = sorted(v for v in values if v)
    if big and big[len(big) // 2] > 45:  # median POM over 45: centimetres is far likelier
        return "cm"
    return "in"


def read_chart(path: str | Path | None = None, *, text: str | None = None, unit: str | None = None,
               base_size: str | None = None) -> Chart:
    """Read a chart from a CSV file (or ``text``). ``unit`` overrides detection."""
    if text is None:
        p = Path(path)
        text = p.read_text(encoding="utf-8-sig")
        source = p.name
    else:
        source = "<text>"
    sample = text[:2048]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = [r for r in csv.reader(io.StringIO(text), dialect)]
    # header = first row with at least two non-empty cells
    hidx = next((i for i, r in enumerate(rows) if sum(1 for c in r if c.strip()) >= 3), None)
    if hidx is None:
        raise ValueError("no header row found (need a POM column and at least two size columns)")
    header = [h.strip() for h in rows[hidx]]
    norm = [_norm(h) for h in header]

    def find(names) -> int | None:
        for i, h in enumerate(norm):
            if h in names:
                return i
        return None

    i_pom = find(POM_HEADERS)
    i_code = find(CODE_HEADERS)
    i_tol = find(TOL_HEADERS)
    i_tm, i_tp = find(TOL_MINUS), find(TOL_PLUS)
    if i_pom is None:
        i_pom = 1 if i_code == 0 else 0
    used = {i for i in (i_pom, i_code, i_tol, i_tm, i_tp) if i is not None}
    size_cols = [i for i, h in enumerate(header) if i not in used and h and not _norm(h).startswith(("note", "comment", "how to"))]
    if len(size_cols) < 2:
        raise ValueError("need at least two size columns")
    sizes = [re.sub(r"\s*\((cm|in|inch|inches)\)\s*", "", header[i], flags=re.I).strip() or header[i] for i in size_cols]

    out_rows: list[Row] = []
    all_vals: list[float] = []
    raw_cells: list[str] = []
    for ln, r in enumerate(rows[hidx + 1 :], start=hidx + 2):
        r = r + [""] * (len(header) - len(r))
        pom = r[i_pom].strip()
        if not pom and not any(r[i].strip() for i in size_cols):
            continue
        vals = [parse_number(r[i]) for i in size_cols]
        if all(v is None for v in vals):
            continue  # section title or note line
        tm = tp = None
        if i_tol is not None:
            tm = tp = parse_number(r[i_tol])
        if i_tm is not None:
            tm = parse_number(r[i_tm])
        if i_tp is not None:
            tp = parse_number(r[i_tp])
        tm, tp = (abs(tm) if tm is not None else None), (abs(tp) if tp is not None else None)
        out_rows.append(Row(r[i_code].strip() if i_code is not None else "", pom, tm, tp, vals,
                            [r[i] for i in size_cols], ln))
        all_vals += [v for v in vals if v is not None]
        raw_cells += [r[i] for i in size_cols]
    if not out_rows:
        raise ValueError("no measurement rows found")
    u = unit or _detect_unit(header, raw_cells, all_vals, [r.pom for r in out_rows])
    if u not in ("in", "cm"):
        raise ValueError("unit must be 'in' or 'cm'")
    if base_size is not None and base_size not in sizes:
        raise ValueError(f"base size {base_size!r} is not one of {sizes}")
    return Chart(sizes, out_rows, u, base_size, source)


def fmt(v: float | None, unit: str) -> str:
    """Format a value the way the chart's unit is usually written."""
    if v is None:
        return "-"
    if unit == "in":
        f = Fraction(v).limit_denominator(16)
        if abs(float(f) - v) < 1e-6:
            whole, rem = divmod(abs(f.numerator), f.denominator)
            sign = "-" if v < 0 else ""
            if rem == 0:
                return f"{sign}{whole}"
            return f"{sign}{whole} {rem}/{f.denominator}" if whole else f"{sign}{rem}/{f.denominator}"
        return f"{v:.3f}".rstrip("0").rstrip(".")
    return f"{v:.1f}".rstrip("0").rstrip(".") if abs(v * 10 - round(v * 10)) < 1e-9 else f"{v:.2f}"
