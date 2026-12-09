"""Jeden przebieg analizy: od plików wejściowych do folderu z wynikami.

Kolejno: odczyt plików, przetwarzanie, policzenie parametrów, zapis tabel CSV
(i opcjonalnie JSON), wykresy PNG i SVG, raport PDF oraz `run_info.json`
z nazwą i wersją programu, ustawieniami i listą plików.

Okno i wiersz poleceń wołają tę samą funkcję. To jedyny sposób, żeby obie drogi
dawały identyczne liczby — gdy istniały dwie implementacje, rozjeżdżały się po
każdej zmianie w liczeniu.
"""
from __future__ import annotations

import json
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

import pandas as pd

from . import APP_NAME, __version__
from .analysis import (
    compute_metrics,
    metrics_to_dataframe,
    set_statistics,
    spectra_to_matrix,
    status_to_dataframe,
)
from .compare import (
    build_distance_matrix,
    build_pairwise_deltas,
    build_reference_deltas,
    relabel_metrics,
    spectrum_labels,
)
from .i18n import t
from .image_sizes import ImageSize, format_number
from .models import SpectrumRecord
from .parser import parse_spectrosoft_txt
from .plotting import (
    DEFAULT_CHART_BACKGROUND,
    DEFAULT_PALETTE,
    PALETTES,
    chart_background_context,
    chart_grid_context,
    chart_palette_context,
    current_font_family,
    font_scale_context,
)
from .processing import ProcessingOptions, apply_processing
from .reporting import ReportContext, create_pdf_report
from .visualization import plot_all_spectra, plot_cie1931, plot_set_averages


@dataclass(slots=True)
class PipelineResult:
    """Podsumowanie przebiegu: ile plików wczytano, ile odpadło, co powstało.

    `parse_errors` liczy pliki pominięte, nie wiersze. Okno i wiersz poleceń
    mówią o nich użytkownikowi — przebieg, w którym połowa plików odpadła,
    nie może wyglądać jak udany.
    """
    parsed_files: int
    parse_errors: int
    outputs: list[Path]


_OPERATION_LABEL_KEYS = {
    "none": "rep_op_none",
    "normalize_max": "rep_op_normalize_max",
    "normalize_area": "rep_op_normalize_area",
    "baseline_subtract": "rep_op_baseline_subtract",
    "smooth": "rep_op_smooth",
}


def _resolve_reference(records: list, requested: str) -> str:
    """Dopasowuje wskazany wzorzec do etykiety wczytanego widma.

    Użytkownik podaje zwykle nazwę pliku, więc akceptujemy zarówno pełną etykietę,
    jak i samą nazwę — także z rozszerzeniem.
    """
    labels = spectrum_labels(records)
    wanted = requested.strip()

    for candidate in (wanted, Path(wanted).stem):
        if candidate in labels:
            return candidate
        matching = [label for label in labels if label.endswith(f"/{candidate}")]
        if len(matching) == 1:
            return matching[0]
        if len(matching) > 1:
            raise ValueError(t(
                "err_reference_ambiguous", reference=requested, matches=", ".join(matching),
            ))

    raise ValueError(t("err_reference_not_found", reference=requested))


def _describe_processing(options: ProcessingOptions) -> str:
    """Opis słowny zastosowanego przetwarzania — na stronę tytułową raportu.

    Kroki w kolejności wykonania, połączone strzałką, np. „korekcja linii
    bazowej → normalizacja do maksimum".
    """
    opisy = []
    for step in options.steps():
        opis = t(_OPERATION_LABEL_KEYS[step])
        if step == "smooth":
            opis += t("rep_op_smooth_window", n=options.smooth_window_nm)
        opisy.append(opis)
    label = " → ".join(opisy) if opisy else t(_OPERATION_LABEL_KEYS["none"])

    if options.unify_grid:
        label += t("rep_op_unified_grid", step=options.grid_step)
    return label


def _wypisz(komunikat: str) -> None:
    """Wypisuje komunikat na konsolę, znosząc znaki spoza jej strony kodowej.

    Polska konsola Windows pracuje w stronie kodowej 1250, w której nie ma
    strzałki z opisu kroków przetwarzania („odjęcie tła → wygładzanie → …").
    `print` zgłaszał wtedy błąd kodowania, a ten dziedziczy po `ValueError`,
    więc wiersz poleceń brał go za błąd danych i kończył przebieg komunikatem
    „Error: 'charmap' codec can't encode…" — mimo że wyniki dało się policzyć.

    Okno programu ma własny dziennik i tu nie zagląda.
    """
    try:
        print(komunikat)
    except UnicodeEncodeError:
        kodowanie = getattr(sys.stdout, "encoding", None) or "ascii"
        print(komunikat.encode(kodowanie, "replace").decode(kodowanie, "replace"))


# Wszystkie nazwy, jakie przebieg potrafi wytworzyć. Stałe nazwy są po to, żeby
# wyniki dały się czytać skryptami — a przy okazji pozwalają rozpoznać, co
# w folderze pochodzi z wcześniejszego przebiegu.
_NAZWY_WYNIKOW = (
    "summary_metrics.csv", "summary_metrics.json",
    "summary_sets.csv", "summary_sets.json",
    "spectra_matrix.csv", "spectra_matrix.json",
    "status_metadata.csv", "status_metadata.json",
    "comparison_distance_matrix_sam.csv",
    "comparison_pairwise_deltas.csv", "comparison_pairwise_deltas.json",
    "comparison_vs_reference.csv",
    "parse_errors.csv", "run_info.json", "raport_spektrometr.pdf",
    "spectra_overlay.png", "spectra_overlay.svg",
    "set_mean_spectra.png", "set_mean_spectra.svg",
    "cie1931_xy.png", "cie1931_xy.svg",
)


def _zglos_stare_pliki(output_dir: Path, outputs: list[Path], logs) -> None:
    """Mówi o plikach wyników, które zostały z poprzedniego przebiegu.

    Rozpoznaje je po nazwie: tylko te z `_NAZWY_WYNIKOW`, więc własnych plików
    użytkownika w tym folderze nie dotyczy. Niczego nie usuwa — wynik cudzej
    pracy nie jest moim do kasowania.
    """
    wytworzone = {Path(p).name for p in outputs}
    zostale = sorted(
        nazwa for nazwa in _NAZWY_WYNIKOW
        if nazwa not in wytworzone and (output_dir / nazwa).exists()
    )
    if zostale:
        logs(t("log_pipe_stale", files=", ".join(zostale)))


def run_pipeline(
    input_files: list[Path],
    output_dir: Path,
    generate_plots: bool = True,
    generate_pdf: bool = True,
    generate_json: bool = True,
    generate_svg: bool = True,
    processing_options: ProcessingOptions | None = None,
    reference: str | None = None,
    spectral_background: bool = False,
    logger: Callable[[str], None] | None = None,
    preloaded_records: dict[str, SpectrumRecord] | None = None,
    image_size: ImageSize | None = None,
    font_scale: float = 1.0,
    palette: str = DEFAULT_PALETTE,
    show_grid: bool = True,
    chart_background: str = DEFAULT_CHART_BACKGROUND,
) -> PipelineResult:
    """Przetwarza wskazane pliki i zapisuje komplet wyników.

    `preloaded_records` to widma już wczytane do pamięci, kluczowane pełną
    ścieżką. Sięgamy po nie, gdy pliku nie da się odczytać z dysku — wpis
    archiwum albo sesja przeniesione na inne stanowisko niosą widma w sobie,
    ale ścieżki wskazują tam maszynę, na której powstały. Bez tego analiza
    kończyła się komunikatem, że nie wczytano ani jednego pliku, choć dane były
    na miejscu i dawały się obejrzeć w podglądzie.

    `image_size` to rozmiar zapisywanych wykresów, wybrany pod dokument. Bez
    niego wykresy mają rozmiar standardowy, taki jak dotąd. Raport PDF
    zachowuje swój układ niezależnie od tego wyboru.

    `font_scale` to mnożnik pisma na zapisywanych wykresach, wybrany w oknie.
    Raport PDF go nie dostaje — jego strony mają stały układ. Krój pisma
    przychodzi z ustawienia całego programu (`plotting.set_font_family`)
    i obejmuje także raport: każdy krój z listy jest węższy od domyślnego,
    więc układ stron się nie rozjeżdża.

    `show_grid` i `chart_background` to siatka i kolor tła ustawione w oknie.
    Wykresy zapisywane do plików rysuje osobny moduł, więc oba — tak samo jak
    paleta i pismo — docierają tu jako ustawienie na czas rysowania.

    `palette` to paleta kolorów wykresów (`plotting.PALETTES`), wybrana
    w oknie — obejmuje także wykresy w raporcie.
    """
    logs = logger if logger is not None else _wypisz
    palette = palette if palette in PALETTES else DEFAULT_PALETTE

    in_memory = preloaded_records or {}
    records = []
    parse_errors: list[tuple[Path, str]] = []

    for file in input_files:
        try:
            records.append(parse_spectrosoft_txt(file))
            continue
        except Exception as exc:
            fallback = in_memory.get(str(file))
            if fallback is None:
                parse_errors.append((file, str(exc)))
                continue

        # Plik zniknął, ale widmo mam — mówię o tym wprost, bo wynik
        # przestaje wtedy pochodzić z tego, co leży na dysku
        logs(t("log_pipe_from_memory", name=file.name))
        records.append(fallback)

    if not records:
        raise ValueError(t("err_no_spectra_parsed", n=len(input_files)))

    options = processing_options or ProcessingOptions()
    records = apply_processing(records, options)
    # Wzorzec sprawdzam, zanim cokolwiek trafi na dysk. Sprawdzany dopiero przy
    # zapisie przerywał przebieg w połowie: w folderze zostawało pięć plików CSV
    # bez raportu i wyglądało to jak wynik.
    reference_label = _resolve_reference(records, reference) if reference is not None else None

    metrics = [compute_metrics(record) for record in records]

    # Folder dopiero teraz: błąd w danych albo w ustawieniach nie zostawia
    # po sobie pustego folderu wyników
    output_dir.mkdir(parents=True, exist_ok=True)
    outputs: list[Path] = []

    # Ta sama etykieta co w porównaniach, macierzy SAM, matrycy widm i raporcie.
    # Bez tego próbka z nagłówkiem w postaci znacznika czasu nazywała się tutaj
    # „2024-03-15T11:49:50", a w pozostałych plikach „m2024-03-15T114950" —
    # i tabel nie dawało się połączyć po nazwie.
    metrics_df = metrics_to_dataframe(relabel_metrics(metrics))
    metrics_path = output_dir / "summary_metrics.csv"
    metrics_df.to_csv(metrics_path, index=False)
    outputs.append(metrics_path)

    # Średnia i odchylenie metryk w każdym folderze — tak podaje się wyniki
    # powtarzanych pomiarów
    sets_df = set_statistics(metrics)
    sets_path = output_dir / "summary_sets.csv"
    sets_df.to_csv(sets_path, index=False)
    outputs.append(sets_path)

    matrix_df = spectra_to_matrix(records)
    matrix_path = output_dir / "spectra_matrix.csv"
    matrix_df.to_csv(matrix_path)
    outputs.append(matrix_path)

    status_df = status_to_dataframe(records)
    status_path = output_dir / "status_metadata.csv"
    status_df.to_csv(status_path, index=False)
    outputs.append(status_path)

    pairwise_df = build_pairwise_deltas(records, metrics)

    distance_df = build_distance_matrix(records, pairwise_df)
    distance_path = output_dir / "comparison_distance_matrix_sam.csv"
    distance_df.to_csv(distance_path)
    outputs.append(distance_path)

    pairwise_path = output_dir / "comparison_pairwise_deltas.csv"
    pairwise_df.to_csv(pairwise_path, index=False)
    outputs.append(pairwise_path)

    reference_df = pd.DataFrame()
    if reference_label is not None:
        reference_df = build_reference_deltas(records, metrics, reference_label)
        reference_path = output_dir / "comparison_vs_reference.csv"
        reference_df.to_csv(reference_path, index=False)
        outputs.append(reference_path)

    if generate_json:
        metrics_json_path = output_dir / "summary_metrics.json"
        metrics_df.to_json(metrics_json_path, orient="records", indent=2)
        outputs.append(metrics_json_path)

        sets_json_path = output_dir / "summary_sets.json"
        sets_df.to_json(sets_json_path, orient="records", indent=2)
        outputs.append(sets_json_path)

        matrix_json_path = output_dir / "spectra_matrix.json"
        matrix_df.to_json(matrix_json_path, orient="split", indent=2)
        outputs.append(matrix_json_path)

        status_json_path = output_dir / "status_metadata.json"
        status_df.to_json(status_json_path, orient="records", indent=2)
        outputs.append(status_json_path)

        pairwise_json_path = output_dir / "comparison_pairwise_deltas.json"
        pairwise_df.to_json(pairwise_json_path, orient="records", indent=2)
        outputs.append(pairwise_json_path)

    if parse_errors:
        errors_df = pd.DataFrame(
            [{"file_path": str(path), "error": message} for path, message in parse_errors]
        )
        errors_path = output_dir / "parse_errors.csv"
        errors_df.to_csv(errors_path, index=False)
        outputs.append(errors_path)

    plot_paths: list[Path] = []
    plot_formats: tuple[str, ...] = ("png", "svg") if generate_svg else ("png",)
    if generate_plots:
        with (
            font_scale_context(font_scale),
            chart_palette_context(palette),
            chart_grid_context(show_grid),
            chart_background_context(chart_background),
        ):
            plot_paths.extend(plot_all_spectra(
                records, output_dir, formats=plot_formats,
                spectral_background=spectral_background, size=image_size,
            ))
            plot_paths.extend(plot_set_averages(
                records, output_dir, formats=plot_formats,
                spectral_background=spectral_background, size=image_size,
            ))
            plot_paths.extend(plot_cie1931(
                metrics, output_dir, formats=plot_formats, size=image_size,
                spectral_background=spectral_background,
            ))
        outputs.extend(plot_paths)

    if generate_pdf:
        report_path = output_dir / "raport_spektrometr.pdf"
        report_context = ReportContext(
            sample_count=len(records),
            parse_errors=len(parse_errors),
            processing_label=_describe_processing(options),
            normalized=options.normalize in ("max", "area"),
            output_label=str(output_dir),
        )
        # Wykresy z innym rozmiarem albo innym pismem rysuję dla raportu osobno
        if not generate_plots or (image_size is None and font_scale == 1.0):
            png_plot_paths = [path for path in plot_paths if path.suffix.lower() == ".png"]
            create_pdf_report(report_path, pairwise_df, png_plot_paths, metrics,
                              context=report_context)
        else:
            # Raport ma stały układ stron A4, pod który dobrane są wykresy
            # standardowe. Obrazek zamówiony do dokumentu — choćby 7,7 cm z pismem
            # przyciętym pod ten wymiar — rozciągnięty na stronę raportu wyglądałby
            # jak powiększony zrzut. Dla raportu rysuję więc osobny komplet
            # w rozmiarze standardowym, w katalogu tymczasowym.
            with (
                tempfile.TemporaryDirectory() as temporary,
                font_scale_context(1.0),
                chart_palette_context(palette),
                chart_grid_context(show_grid),
                chart_background_context(chart_background),
            ):
                standard_dir = Path(temporary)
                report_plots = [
                    *plot_all_spectra(records, standard_dir,
                                      spectral_background=spectral_background),
                    *plot_set_averages(records, standard_dir,
                                       spectral_background=spectral_background),
                    *plot_cie1931(metrics, standard_dir,
                                  spectral_background=spectral_background),
                ]
                create_pdf_report(report_path, pairwise_df, report_plots, metrics,
                                  context=report_context)
        outputs.append(report_path)

    # Metryczka przebiegu. Nazwy plików wynikowych zostają stałe, żeby nie psuć
    # skryptów, które je czytają — wersję i ustawienia zapisuję obok.
    info_path = output_dir / "run_info.json"
    info_path.write_text(
        json.dumps(
            {
                # Nazwa obok wersji — po samym numerze nie dało się poznać,
                # z jakiego programu pochodzi folder z wynikami
                "app_name": APP_NAME,
                "app_version": __version__,
                "generated_at": datetime.now().isoformat(timespec="seconds"),
                "input_files": len(input_files),
                "parsed_files": len(records),
                "parse_errors": len(parse_errors),
                "processing": {
                    # Kroki połączone plusem; pojedynczy krok ma tę samą nazwę co dawniej
                    "operation": "+".join(options.steps()) or "none",
                    "steps": list(options.steps()),
                    "smooth_window_nm": options.smooth_window_nm,
                    "unify_grid": options.unify_grid,
                    # Bez granic siatki przebiegu nie dało się odtworzyć
                    "grid_start": options.grid_start,
                    "grid_end": options.grid_end,
                    "grid_step": options.grid_step,
                },
                "spectral_background": spectral_background,
                "font_scale": font_scale,
                "font_family": current_font_family(),
                "palette": palette,
                "show_grid": bool(show_grid),
                "chart_background": chart_background,
                # Bez tego z samych plików nie dało się poznać, w jakim rozmiarze
                # zamówiono wykresy — a od tego zależy wielkość pisma na nich
                "image_size": image_size.to_dict() if image_size is not None else None,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    outputs.append(info_path)

    logs(t("log_pipe_parsed", n=len(records)))
    logs(t("log_pipe_errors", n=len(parse_errors)))
    # Słowami, jak w raporcie — dziennik okna pokazywał surowe „smooth"
    # i „False", których użytkownik nie ma skąd rozumieć
    tak, nie = t("value_yes"), t("value_no")
    logs(t(
        "log_pipe_processing",
        operation=_describe_processing(options),
        grid=tak if options.unify_grid else nie,
        step=format_number(options.grid_step),
        json=tak if generate_json else nie,
        svg=tak if generate_svg else nie,
    ))
    if image_size is not None and generate_plots:
        logs(t(
            "log_pipe_image_size",
            szer=format_number(image_size.width_cm),
            wys=format_number(image_size.height_cm),
            dpi=image_size.dpi,
        ))
    for path in outputs:
        logs(t("log_pipe_saved", path=path))

    # Pliki z poprzedniego przebiegu, których ten nie nadpisał. Nazwy plików są
    # stałe, więc kolejny przebieg do tego samego folderu zwykle zastępuje
    # wszystko — ale nie te, których tym razem nie wytworzył. Przebieg bez
    # wzorca zostawiał `comparison_vs_reference.csv` z dawnymi liczbami wśród
    # świeżych wyników, gdzie wyglądał na część zestawu. Sam go nie usuwam, bo
    # to nie mój plik; mówię o nim.
    _zglos_stare_pliki(output_dir, outputs, logs)

    return PipelineResult(
        parsed_files=len(records),
        parse_errors=len(parse_errors),
        outputs=outputs,
    )
