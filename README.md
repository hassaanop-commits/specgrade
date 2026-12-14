# specgrade

**Catch grading errors in garment measurement specs before the factory cuts them.**

[![CI](https://github.com/hassaanop-commits/specgrade/actions/workflows/ci.yml/badge.svg)](https://github.com/hassaanop-commits/specgrade/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%20%7C%203.12%20%7C%203.13-blue)
![Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen)
![License](https://img.shields.io/badge/license-MIT-green)

## The problem

Every garment order is built from a measurement spec in the tech pack. The spec is a table with one row per point of measure (POM): chest width, body length, sleeve opening and so on. It has one column per size, and each POM has a tolerance. The base size is measured on a sample, and the other sizes are *graded* from it with fixed increments, the grade rules ([Uphance](https://www.uphance.com/blog/garment-spec-sheets), [Techpacker](https://techpacker.com/blog/design/what-is-a-garment-spec-sheet/)).

These tables are usually kept in Excel and copied between the tech pack, the PLM, the factory's cutting sheet and the store's size chart. One wrong cell ends up in every unit cut in that size. A typo, two swapped digits, a centimetre value pasted into an inch chart or a lost decimal point all do this. Uphance describes a trouser sold with a 28" inseam on the product page while the tech pack and the factory said 30" ([Uphance](https://www.uphance.com/blog/what-is-a-grade-rule-and-why-it-belongs-in-pim/)). The PLM and CAD tools that check grading are commercial. No open-source checker for a plain spec table turned up while this was being written.

`specgrade` reads the CSV export of a spec and checks it in four ways:

- **`check`** finds the cell that breaks a POM's grade and works out what the value should be. It also says what kind of slip it looks like: a typo, swapped digits, cm/inch, or ×10.
- **`qc`** checks measured garments (pre-production or inline samples) against spec ± tolerance. It also reports which size each garment actually measures as, which catches mislabelled or mixed-up sizes.
- **`diff`** compares two versions of a spec and reports only the problems the new version introduced.
- **`rules`** prints the grade-rule table with each grade break marked.

It has no dependencies and runs offline. It reads fractions as factories write them: `20 1/2`, `20-1/2`, `20½`, `+/- 3/8`.

## How it decides a cell is wrong

A grade rule is constant, or it changes at a planned grade break, such as 1" per size up to XL and 1½" above. A single wrong cell leaves a different trace. It pushes the increment into its size up and the increment out of it down by the same amount, a **+e / −e pair** that a grade break never produces. specgrade compares each increment with the next one *on the same side*, so a break between two sizes is not mistaken for a typo. The pair gives the size, the size of the error and the corrected value. The corrected value then tells which kind of slip it was:

| finding | meaning | severity |
|---|---|---|
| `outlier` | a cell breaks an otherwise regular grade | error |
| `digit_swap` | the value is the expected one with its digits reordered (`12 1/2` for `21 1/2`) | error |
| `unit_slip` | off by 2.54: a cm value in an inch chart, or the reverse | error |
| `decimal_slip` | off by ×10 | error |
| `missing` | a blank cell inside the size run | error |
| `reversal` | the POM grows, then shrinks across the run (or the reverse) | error |
| `end_jump` | the first or last increment differs from the rest. It is a warning, because a planned break at the end of a run looks the same | warning |
| `tol_overlap` | ±tolerance spans more than one grade step, so a garment in tolerance can pass as the neighbouring size | warning |

Half-step POMs that grade 1/4" every other size (`3, 3, 3 1/4, 3 1/4, ...`) are recognised as deliberate. Their cells are checked against the two-size grade instead.

## Results

`python benchmarks/run_benchmark.py 200`. The benchmark builds three realistic graded specs: a tee in inches (7 sizes, with grade breaks and a half-step POM), a trouser in centimetres (7 waist sizes) and a dress in centimetres (8 sizes, larger grades above size 14). Each base-size value is randomly shifted. It injects **one** mistake per spec, 200 specs per cell of the table, and checks whether specgrade reports an error **at that exact cell**. "Errors on other POMs" counts false alarms elsewhere in the same spec.

| spec | injected mistake | error at the right cell | warning only (first/last size) | kind named correctly | errors on other POMs |
|---|---|---|---|---|---|
| tee (in) | none (clean) | - | - | - | 0 |
| tee (in) | typo | 159/200 | 34 | 158/200 | 0 |
| tee (in) | digit swap | 178/200 | 22 | 178/200 | 0 |
| tee (in) | cm value in inch spec | 200/200 | 0 | 198/200 | 0 |
| tee (in) | ×10 decimal slip | 200/200 | 0 | 200/200 | 0 |
| tee (in) | blank cell | 200/200 | 0 | 200/200 | 0 |
| trouser (cm) | none (clean) | - | - | - | 0 |
| trouser (cm) | typo | 144/200 | 48 | 144/200 | 0 |
| trouser (cm) | digit swap | 200/200 | 0 | 200/200 | 0 |
| trouser (cm) | inch value in cm spec | 200/200 | 0 | 200/200 | 0 |
| trouser (cm) | ×10 decimal slip | 200/200 | 0 | 200/200 | 0 |
| dress (cm) | none (clean) | - | - | - | 0 |
| dress (cm) | typo | 145/200 | 34 | 145/200 | 0 |
| dress (cm) | digit swap | 200/200 | 0 | 200/200 | 0 |
| dress (cm) | inch value in cm spec | 200/200 | 0 | 200/200 | 0 |
| dress (cm) | ×10 decimal slip | 200/200 | 0 | 200/200 | 0 |

- **No false errors on 600 clean specs**, including the specs with grade breaks and half-step POMs.
- Unit slips, decimal slips and blank cells are found every time. Swapped digits are found and named correctly in 578 of 600 specs.
- Most typos the checker misses are in the first or last size. Only one increment touches those cells, so a typo there cannot be told apart from a planned grade break. Those cases are still reported, as `end_jump` warnings at the right cell. The trouser chart has no grade breaks at all, and 8 of its 200 typos were not reported.
- The specs are synthetic. The rates show which mechanisms work, not how often each mistake happens in real factories.

## Install

```bash
pip install "git+https://github.com/hassaanop-commits/specgrade.git"
```

Python 3.10+, no dependencies.

## Usage

Export the spec sheet to CSV. It needs a POM (or description) column, optional `Code` and tolerance columns (`Tol`, `Tol (+/-)`, or `Tol -` / `Tol +`), and one column per size in grading order. The unit (in or cm) is detected from the headers, the POM names and the values. Use `--unit` to set it yourself.

```text
$ specgrade check examples/tee_spec_v2.csv
tee_spec_v2.csv: 10 POMs x 6 sizes (XS S M L XL 2XL), unit in
  ERROR   line 3    digit_swap   B Chest width 1in below armhole @ XL: 12 1/2 breaks the grade; neighbours imply 21 1/2
  WARNING line 6    tol_overlap  E Sleeve length from shoulder: tolerance ±3/8 spans 3/4, more than the 1/4 grade, so neighbouring sizes overlap
  ...
1 error(s), 5 warning(s)
```

Compare a revised spec with the last approved one. Only the problems the new version introduced are reported:

```text
$ specgrade diff examples/tee_spec.csv examples/tee_spec_v2.csv
2 cell(s) changed
  B Chest width 1in below armhole @ XL: 21 1/2 -> 12 1/2
  E Sleeve length from shoulder @ L: 8 3/4 -> 8 1/2
problems introduced by this version:
  ERROR   digit_swap   B Chest width 1in below armhole @ XL: 12 1/2 breaks the grade; neighbours imply 21 1/2
```

Check measured samples. The measurements file is in long format, with the columns `sample,size,pom,measured`. POMs are matched by code or by name:

```text
$ specgrade qc examples/tee_spec.csv examples/qc_measurements.csv
1/3 samples within tolerance
  PASS PP-01 (M)
  FAIL PP-02 (M)  <- measures like L, labelled M
       B Chest width 1in below armhole: 20 1/4 vs spec 19 1/2 (+3/4, tol -1/2/+1/2)
       D Shoulder to shoulder: 17 3/4 vs spec 17 1/4 (+1/2, tol -3/8/+3/8)
  FAIL PP-03 (L)  <- measures like M, labelled L
  ...
```

Every command takes `--json`. `check` exits with 1 when it finds an error (and on warnings too with `--strict`). `qc` exits with 1 when any sample fails, and `diff` exits with 1 when the new version introduces an error, so all three can gate a PLM export or a spreadsheet pipeline.

### Python API

```python
from specgrade import read_chart, check_chart, inspect, read_measurements

chart = read_chart("spec.csv")            # unit detected; read_chart(..., unit="cm") to force
for f in check_chart(chart):
    print(f.severity, f.kind, f.pom, f.size, f.value, "->", f.expected)

for sample in inspect(chart, read_measurements("measurements.csv")):
    print(sample.sample, sample.passed, sample.nearest_size)
```

## Limitations

- A typo in the first or last size can't be told apart from a planned grade break there, so it is only a warning.
- The checker assumes each POM grades smoothly. POMs that are deliberately irregular (proportional fits, a size run that changes block halfway) will be flagged. Check those by eye, or split them into separate specs.
- The checker reads CSV only. Export your Excel or PLM sheet first.

## License

MIT
