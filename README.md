# SpektroMetryka

Batch analyser for spectrophotometer measurements. It reads TXT exports from a
spectroradiometer, computes photometric and colorimetric quantities for every
sample, compares the samples against each other, and writes a complete set of
tables, charts and a PDF report.

Available as a desktop application and as a command-line tool. Interface in
Polish, English and German.

## What it computes

**Photometry** — peak wavelength and value, FWHM interpolated on both slopes,
spectral integral, illuminance [lx], scotopic illuminance and the S/P ratio,
luminous efficacy of radiation [lm/W], centroid wavelength.

**Colour** — CIE 1931 *x*, *y* and CIE 1976 *u′*, *v′*; correlated colour
temperature by Ohno's method (2013) together with an assessment of whether CCT
describes the source at all; signed Duv; dominant wavelength and excitation
purity.

**Colour rendering** — general index *Ra* and special indices *R1–R14* per
CIE 13.3; fidelity *Rf* and gamut *Rg* per ANSI/IES TM-30-18.

**Conformance** — assignment to a nominal ANSI C78.377 chromaticity bin, with a
verdict on whether the sample falls inside its tolerance quadrangle and within
|Duv| ≤ 0.006.

**Comparison** — spectral angle (SAM), RMSE, MAE and NRMSE, per-pair parameter
differences, Pearson correlation over the overlapping wavelength range, and a
distance matrix across all spectra.

Spectra can also be **combined with weights** to model a mixed source, and every
run is recorded in a local **measurement archive**.

## Download

Ready-to-use Windows installer: **[Releases](../../releases/latest)**

No administrator rights and no Python installation required.

## Running from source

Requires Python 3.11 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -e .
```

Desktop application:

```powershell
spektrometryka-gui
```

Command line:

```powershell
spektrometryka --input "measurements" --output .\output
```

`spektrometryka --help` lists every option: processing steps (baseline removal,
smoothing, normalisation), a common wavelength grid, a reference sample, report
language, and switches that skip selected outputs.

## Output

| File | Contents |
| --- | --- |
| `summary_metrics.csv` / `.json` | all computed parameters per sample, plus measurement conditions read from the file header |
| `summary_sets.csv` / `.json` | mean, standard deviation and value count per folder |
| `spectra_matrix.csv` / `.json` | spectra on a common wavelength grid |
| `status_metadata.csv` / `.json` | status fields read from the file headers |
| `comparison_pairwise_deltas.csv` / `.json` | differences for every pair of samples |
| `comparison_distance_matrix_sam.csv` | spectral angle matrix |
| `comparison_vs_reference.csv` | differences against the reference sample, when one is given |
| `run_info.json` | program name and version, date, and the settings of the run |
| `spectra_overlay.png` / `.svg` | all spectra on one chart |
| `set_mean_spectra.png` / `.svg` | mean spectra per folder |
| `cie1931_xy.png` / `.svg` | samples on the chromaticity diagram |
| `raport_spektrometr.pdf` | full report with tables and charts |

File names are fixed so that the results can be read by scripts.

## Tests

```powershell
Get-ChildItem tests\test_*.py | ForEach-Object { .venv\Scripts\python.exe $_.FullName }
```

65 test files. One of them reads the generated PDF and needs `pypdf`
(`pip install -r requirements-test.txt`); without it that single test reports
itself as skipped and the rest run unchanged.

The measurement files used during development are not part of this repository,
so the integration tests that read them will not pass on a fresh clone.

## Documentation

[**Full technical documentation**](docs/README.pl.md) (in Polish) — every
computed quantity with its definition and the reasoning behind it, the
measurement-conditions checks, spectrum mixing, the archive and sessions,
processing operations, and known limitations.

## About

Written for an engineering thesis at the Faculty of Electrical Engineering,
Warsaw University of Technology, 2026.
