"""Ta sama analiza bez okna — do wywołania z wiersza poleceń.

Przydaje się tam, gdzie okna nie ma albo nie warto go otwierać: przeliczenie
folderu pomiarów jednym poleceniem, powtórzenie analizy z zapisanymi
ustawieniami, przebieg w pętli po wielu folderach.

Liczenie w całości leży w `pipeline`, więc wyniki z wiersza poleceń i z okna są
nierozróżnialne. Opis przełączników i własne komunikaty o błędach są angielskie,
bo takie są przyjęte w wierszu poleceń. Język wyników — nagłówków tabel, raportu
PDF i meldunków z przebiegu — wybiera `--language`; bez niego wychodzą po polsku,
tak jak w oknie uruchomionym pierwszy raz.
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

from .i18n import available_languages, set_language
from .pipeline import run_pipeline
from .processing import ProcessingOptions

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_INTERRUPTED = 130  # zwyczajowy kod dla przerwania sygnałem SIGINT


def _fail(message: str) -> int:
    print(f"Error: {message}", file=sys.stderr)
    return EXIT_ERROR


def build_parser() -> argparse.ArgumentParser:
    """Buduje zestaw przełączników wiersza poleceń.

    Przełączniki odpowiadają ustawieniom z okna, bo oba wejścia wołają potem
    ten sam `run_pipeline`. Nazwy i teksty pomocy są angielskie, zgodnie ze
    zwyczajem konsoli; `--language` dotyczy wyników, nie tej pomocy.
    """
    parser = argparse.ArgumentParser(
        prog="spektrometryka",
        description="Batch analyzer for spectrophotometer TXT exports.",
    )
    parser.add_argument("--input", help="Input directory with TXT files.")
    parser.add_argument(
        "--files",
        nargs="+",
        help="Exact TXT files to process.",
    )
    parser.add_argument("--output", required=True, help="Output directory for reports.")
    parser.add_argument(
        "--pattern",
        default="*.txt",
        help="Glob pattern for files, default: *.txt",
    )
    parser.add_argument(
        "--no-plots",
        action="store_true",
        help="Skip plot generation.",
    )
    parser.add_argument(
        "--no-pdf",
        action="store_true",
        help="Skip PDF report generation.",
    )
    parser.add_argument(
        "--no-json",
        action="store_true",
        help="Skip JSON export generation.",
    )
    parser.add_argument(
        "--no-svg",
        action="store_true",
        help="Skip SVG plot export generation.",
    )
    parser.add_argument(
        "--spectral-background",
        action="store_true",
        help="Paint the visible spectrum colours behind the spectral plots "
             "and fill the CIE 1931 diagram with its chromaticity colours.",
    )
    parser.add_argument(
        "--operation",
        choices=["none", "normalize_max", "normalize_area", "baseline_subtract", "smooth"],
        default="none",
        help="Single operation applied to each spectrum before analysis (older form; "
             "combine steps with --baseline, --smooth and --normalize).",
    )
    parser.add_argument(
        "--baseline",
        action="store_true",
        help="Subtract the instrument zero error first.",
    )
    parser.add_argument(
        "--smooth",
        action="store_true",
        help="Smooth with a moving average after baseline subtraction (see --smooth-window-nm).",
    )
    parser.add_argument(
        "--normalize",
        choices=["max", "area"],
        help="Normalise as the last step: peak to 1 or area under the curve to 1.",
    )
    parser.add_argument(
        "--smooth-window-nm",
        type=float,
        default=10.0,
        help="Moving-average window width in nanometres for --smooth.",
    )
    parser.add_argument(
        "--reference",
        help=(
            "Name of the spectrum to use as reference. Every other spectrum is then "
            "compared against it and the result saved to comparison_vs_reference.csv."
        ),
    )
    parser.add_argument(
        "--unify-grid",
        action="store_true",
        help="Resample all spectra onto a common wavelength grid.",
    )
    parser.add_argument("--grid-start", type=float, help="Start wavelength for common grid.")
    parser.add_argument("--grid-end", type=float, help="End wavelength for common grid.")
    parser.add_argument(
        "--grid-step",
        type=float,
        default=1.0,
        help="Step [nm] for common grid resampling.",
    )
    # Nagłówki tabel, raport PDF i meldunki z przebiegu idą przez `t()`, więc
    # mają język taki jak okno. Wiersz poleceń nie przechodził przez wybór
    # języka i brał domyślny polski: raport zamówiony z konsoli wychodził po
    # polsku także wtedy, gdy ten sam przebieg w oknie dawał niemiecki.
    parser.add_argument(
        "--language",
        choices=sorted(available_languages()),
        help="Language of the report and progress messages: pl, en, de. Default: pl.",
    )
    return parser


def _collect_input_files(args: argparse.Namespace) -> list[Path] | str:
    """Zwraca listę plików wejściowych albo opis problemu."""
    if not args.files and not args.input:
        return "Specify input data with --input and/or --files."

    files: list[Path] = []
    missing: list[str] = []

    for raw in args.files or []:
        path = Path(raw)
        if path.is_file():
            files.append(path)
        else:
            missing.append(raw)

    if args.input:
        input_dir = Path(args.input)
        if not input_dir.is_dir():
            return f"Input directory does not exist: {input_dir}"
        files.extend(sorted(input_dir.rglob(args.pattern)))

    if missing:
        return f"File(s) not found: {', '.join(missing)}"

    unique_files = sorted({path.resolve() for path in files})
    if not unique_files:
        return (
            f"No files matching '{args.pattern}' found in {args.input}."
            if args.input
            else "No input files found."
        )
    return unique_files


def run(args: argparse.Namespace) -> int:
    """Wykonuje jeden przebieg: sprawdza argumenty i woła `run_pipeline`.

    Zwraca kod wyjścia, nie rzuca wyjątkiem — `EXIT_OK` albo `EXIT_ERROR`
    z jednym zdaniem na standardowym wyjściu błędów. Sprawdza to, czego
    argparse nie sprawdzi (`--smooth-window-nm` przyjmuje też „nan" i „inf"),
    a błędy danych i zapisu zamienia na komunikat zamiast śladu stosu: ślad
    stosu w konsoli wygląda jak awaria programu, a to zwykle zła ścieżka.
    """
    # Przed pierwszym komunikatem, bo i one są tłumaczone. Tylko gdy ktoś
    # o to poprosił: `set_language` przestawia język całemu procesowi, więc
    # wywołane bezwarunkowo kasowało wybór zrobiony przez tego, kto `run`
    # woła — bez `--language` zostaje język już ustawiony, a w zwykłym
    # uruchomieniu z konsoli jest nim domyślny polski.
    if getattr(args, "language", None):
        set_language(args.language)

    # `type=float` przyjmuje też „nan" i „inf"
    if not math.isfinite(args.smooth_window_nm) or args.smooth_window_nm < 0:
        return _fail(f"--smooth-window-nm must be a non-negative number, got {args.smooth_window_nm}.")

    collected = _collect_input_files(args)
    if isinstance(collected, str):
        return _fail(collected)

    processing_options = ProcessingOptions(
        operation=args.operation,
        baseline=args.baseline,
        smooth=args.smooth,
        normalize=args.normalize or "none",
        smooth_window_nm=args.smooth_window_nm,
        unify_grid=args.unify_grid,
        grid_start=args.grid_start,
        grid_end=args.grid_end,
        grid_step=args.grid_step,
    )

    try:
        result = run_pipeline(
            input_files=collected,
            output_dir=Path(args.output),
            generate_plots=not args.no_plots,
            generate_pdf=not args.no_pdf,
            generate_json=not args.no_json,
            generate_svg=not args.no_svg,
            processing_options=processing_options,
            reference=args.reference,
            spectral_background=args.spectral_background,
        )
    except ValueError as exc:
        # Dane wejściowe albo ustawienia przetwarzania nie pozwalają policzyć wyniku
        return _fail(str(exc))
    except OSError as exc:
        return _fail(f"Cannot write results to {args.output}: {exc}")

    if result.parse_errors:
        print(
            f"Warning: {result.parse_errors} of {len(collected)} file(s) were skipped; "
            f"see parse_errors.csv for details.",
            file=sys.stderr,
        )

    return EXIT_OK


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return run(args)
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return EXIT_INTERRUPTED


# `python -m spektrometryka.cli` kończyło się bez słowa i z kodem 0, bo moduł
# uruchamiany wprost nigdy nie wołał `main`. Wyglądało to jak przebieg, po
# którym nie powstały żadne pliki.
if __name__ == "__main__":
    raise SystemExit(main())
