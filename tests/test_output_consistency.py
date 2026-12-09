"""Spójność wewnętrzna wyników na rzeczywistych pomiarach.

Walidacja wobec producenta sprawdza pojedyncze wielkości, testy fizyczne — wzory.
Ten zestaw weryfikuje relacje, które muszą zachodzić *między* wynikami: czy pik
leży tam, gdzie widmo osiąga maksimum, czy różnice par zgadzają się z metrykami
pojedynczych próbek, czy plik CSV zawiera to samo, co tabela w raporcie.

Wychwytuje błędy zestawienia modułów, których nie widać, gdy każdy z osobna liczy
poprawnie.

Uruchomienie samodzielne:
    python tests/test_output_consistency.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

import pandas as pd  # noqa: E402

from spektrometryka.analysis import compute_metrics, metrics_to_dataframe  # noqa: E402
from spektrometryka.compare import build_pairwise_deltas, spectrum_labels  # noqa: E402
from spektrometryka.parser import parse_spectrosoft_txt  # noqa: E402
from spektrometryka.pipeline import run_pipeline  # noqa: E402

DATA_ROOT = Path(__file__).resolve().parent.parent.parent


def _load_records():
    records = []
    for folder in sorted(DATA_ROOT.glob("zestaw *")):
        for path in sorted(folder.glob("*.txt")):
            if path.name.startswith("CK"):
                continue
            try:
                records.append(parse_spectrosoft_txt(path))
            except ValueError:
                continue
    if not records:
        # Bez danych pomiarowych pętle w testach nie wykonują się ani razu,
        # a test kończy się sukcesem nic nie sprawdziwszy. Mówię o tym wprost,
        # bo zielony wynik bez jednej asercji jest gorszy niż czerwony.
        print("POMINIETO - brak danych pomiarowych, nie ma czego sprawdzac")
    return records


def test_peak_matches_the_actual_maximum() -> None:
    """Zgłoszony pik musi leżeć dokładnie tam, gdzie widmo osiąga maksimum."""
    for record in _load_records():
        metrics = compute_metrics(record)
        index = int(np.argmax(record.value))

        assert metrics.peak_wavelength_nm == float(record.wavelength_nm[index])
        assert metrics.peak_value == float(record.value[index])


def test_derived_wavelengths_lie_within_the_measured_range() -> None:
    """Żadna wyznaczona długość fali nie może wypaść poza zakres pomiaru."""
    for record in _load_records():
        m = compute_metrics(record)
        low, high = m.min_wavelength_nm, m.max_wavelength_nm

        assert low <= m.peak_wavelength_nm <= high
        if m.centroid_wavelength_nm is not None:
            assert low <= m.centroid_wavelength_nm <= high, (
                f"{m.sample_name}: środek ciężkości {m.centroid_wavelength_nm:.1f} nm "
                f"poza zakresem {low:.1f}–{high:.1f}"
            )
        if m.fwhm_nm is not None:
            assert 0 < m.fwhm_nm <= high - low, (
                f"{m.sample_name}: FWHM {m.fwhm_nm:.1f} nm szersze niż cały zakres"
            )


def test_colour_quantities_stay_within_their_definitions() -> None:
    """Każda wielkość barwowa musi mieścić się w przedziale wynikającym z definicji."""
    for record in _load_records():
        m = compute_metrics(record)

        if m.chroma_valid:
            assert 0 < m.chroma_x < 1 and 0 < m.chroma_y < 1
            assert m.chroma_x + m.chroma_y < 1, (
                f"{m.sample_name}: punkt poza trójkątem chromatyczności"
            )
        if m.purity is not None:
            assert 0.0 <= m.purity <= 1.0
        if m.cri_ra is not None:
            assert m.cri_ra <= 100.0, f"{m.sample_name}: Ra = {m.cri_ra:.1f} przekracza 100"
        if m.cri_r9 is not None:
            assert m.cri_r9 <= 100.0
        if m.tm30_rf is not None:
            assert 0.0 <= m.tm30_rf <= 100.0


def test_metrics_are_present_together_or_not_at_all() -> None:
    """Wielkości wyprowadzone z chromatyczności nie mogą istnieć bez niej."""
    for record in _load_records():
        m = compute_metrics(record)
        if m.chroma_valid:
            continue

        assert m.cct_K is None and m.duv is None, (
            f"{m.sample_name}: temperatura barwowa mimo braku chromatyczności"
        )
        assert m.purity is None and m.cri_ra is None
        assert not m.cct_valid


def test_pairwise_differences_match_individual_metrics() -> None:
    """Różnice w tabeli par muszą wynikać z metryk pojedynczych próbek."""
    records = _load_records()[:12]
    metrics = [compute_metrics(r) for r in records]
    labels = spectrum_labels(records)
    by_label = dict(zip(labels, metrics))

    pairwise = build_pairwise_deltas(records, metrics)

    for _, row in pairwise.iterrows():
        left, right = by_label[row["sample_left"]], by_label[row["sample_right"]]

        expected_peak = abs(left.peak_wavelength_nm - right.peak_wavelength_nm)
        assert abs(row["delta_peak_nm"] - expected_peak) < 1e-9, (
            f"{row['sample_left']} ↔ {row['sample_right']}: różnica piku niezgodna"
        )

        if left.cct_K is not None and right.cct_K is not None:
            expected_cct = abs(left.cct_K - right.cct_K)
            assert abs(row["delta_cct_K"] - expected_cct) < 1e-6

        if left.illuminance_lux is not None and right.illuminance_lux is not None:
            expected_lux = abs(left.illuminance_lux - right.illuminance_lux)
            assert abs(row["delta_illuminance_lux"] - expected_lux) < 1e-6


def test_similar_spectra_have_small_angle_and_high_correlation() -> None:
    """Miary podobieństwa muszą być ze sobą zgodne.

    Widma o niemal identycznym kształcie nie mogą jednocześnie dawać małego kąta
    i niskiej korelacji — obie miary opisują to samo z różnych stron.
    """
    records = _load_records()[:15]
    metrics = [compute_metrics(r) for r in records]
    pairwise = build_pairwise_deltas(records, metrics)

    close = pairwise[pairwise["sam_deg"] < 2.0]
    # Przy piętnastu prawdziwych widmach pary o kącie poniżej 2° muszą istnieć.
    # Pusty podzbiór oznaczałby, że test nie sprawdza niczego — a tego po
    # zielonym wyniku nie widać.
    assert records and len(close) > 0, (
        "brak par o kącie poniżej 2° — test nie miałby czego porównać"
    )
    for _, row in close.iterrows():
        assert row["corrcoef"] > 0.95, (
            f"{row['sample_left']} ↔ {row['sample_right']}: kąt {row['sam_deg']:.2f}° "
            f"sugeruje zgodność, a korelacja wynosi {row['corrcoef']:.3f}"
        )

    distant = pairwise[pairwise["sam_deg"] > 20.0]
    for _, row in distant.iterrows():
        assert row["corrcoef"] < 0.99, (
            f"{row['sample_left']} ↔ {row['sample_right']}: kąt {row['sam_deg']:.2f}° "
            f"sugeruje różnicę, a korelacja wynosi {row['corrcoef']:.3f}"
        )


def test_csv_output_matches_computed_metrics() -> None:
    """Liczby zapisane do pliku muszą być tymi samymi, które policzono."""
    records = _load_records()[:8]
    metrics = [compute_metrics(r) for r in records]
    frame = metrics_to_dataframe(metrics)

    assert len(frame) == len(metrics)
    for metric, (_, row) in zip(metrics, frame.iterrows()):
        assert row["sample_name"] == metric.sample_name
        assert abs(row["peak_wavelength_nm"] - metric.peak_wavelength_nm) < 1e-9
        if metric.cri_ra is not None:
            assert abs(row["cri_ra"] - metric.cri_ra) < 1e-9


def test_full_run_produces_mutually_consistent_files() -> None:
    """Pliki wynikowe jednego przebiegu muszą opisywać ten sam zbiór próbek."""
    source = DATA_ROOT / "zestaw 1"
    files = sorted(source.glob("*.txt"))

    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp)
        result = run_pipeline(
            files, output, generate_plots=False, generate_pdf=False,
            generate_json=False, generate_svg=False, logger=lambda _: None,
        )

        summary = pd.read_csv(output / "summary_metrics.csv")
        matrix = pd.read_csv(output / "spectra_matrix.csv", index_col=0)
        distances = pd.read_csv(output / "comparison_distance_matrix_sam.csv", index_col=0)
        pairs = pd.read_csv(output / "comparison_pairwise_deltas.csv")

        count = result.parsed_files
        assert len(summary) == count, "Zestawienie metryk ma inną liczbę wierszy niż widm"
        assert matrix.shape[1] == count, "Macierz widm ma inną liczbę kolumn niż widm"
        assert distances.shape == (count, count)
        assert len(pairs) == count * (count - 1) // 2, "Nieprawidłowa liczba par"

        # Macierz odległości musi odtwarzać wartości z tabeli par
        for _, row in pairs.iterrows():
            stored = distances.loc[row["sample_left"], row["sample_right"]]
            assert abs(stored - row["sam_deg"]) < 1e-9, (
                f"Macierz i tabela par podają różne wartości dla "
                f"{row['sample_left']} ↔ {row['sample_right']}"
            )


def test_results_say_which_program_made_them() -> None:
    """Folder z wynikami ma mówić, z jakiego programu pochodzi, nie tylko z której wersji.

    `run_info.json` zapisywał samą wersję, a strona tytułowa raportu wiersz
    „Wersja programu: 1.1.0". Po samym numerze nie dało się poznać programu —
    a nazwa zmieniła się w trakcie pracy, więc wyniki sprzed i po zmianie
    różniły się wyłącznie cyfrą.
    """
    import json

    from spektrometryka import APP_NAME, __version__

    source = DATA_ROOT / "zestaw 1"
    files = sorted(source.glob("*.txt"))[:3]

    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp)
        run_pipeline(
            files, output, generate_plots=False, generate_pdf=False,
            generate_json=False, generate_svg=False, logger=lambda _: None,
        )
        info = json.loads((output / "run_info.json").read_text(encoding="utf-8"))
        assert info.get("app_name") == APP_NAME, (
            f"run_info.json podaje nazwę programu {info.get('app_name')!r}, "
            f"a powinien {APP_NAME!r}"
        )
        assert info.get("app_version") == __version__

    # Strona tytułowa raportu składa nazwę z wersją w jednym wierszu
    from spektrometryka.reporting import ReportContext

    kontekst = ReportContext()
    assert kontekst.app_version == __version__
    from spektrometryka.i18n import t

    assert t("rep_app"), "brakuje etykiety wiersza z nazwą programu"

def test_report_table_shows_the_same_numbers_as_the_csv() -> None:
    """Raport PDF i plik CSV muszą podawać te same liczby.

    Tabela raportu powstaje osobną drogą niż eksport CSV: formatuje wartości
    do odczytu, z własną liczbą miejsc po przecinku. Gdyby brała dane z innego
    miejsca albo zaokrąglała inaczej, dwa dokumenty opisujące ten sam przebieg
    mówiłyby co innego — a nikt by tego nie zauważył, bo każdy z osobna
    wyglądałby poprawnie.
    """
    from spektrometryka.i18n import t
    from spektrometryka.reporting import _photometric_table

    source = DATA_ROOT / "zestaw 1"
    files = [p for p in sorted(source.glob("*.txt")) if not p.name.upper().startswith("CK")]
    metrics = [compute_metrics(parse_spectrosoft_txt(p)) for p in files]
    assert len(metrics) >= 5, f"za mało próbek do porównania: {len(metrics)}"

    raport = _photometric_table(metrics)
    csv = metrics_to_dataframe(metrics)

    # (nagłówek w raporcie, kolumna w CSV, miejsca po przecinku, mnożnik)
    #
    # Mnożnik jest tylko przy czystości: w pliku stoi ułamek, a kolumna raportu
    # i kolumna okna nazywają się „Czystość [%]" i niosą procenty. Raport
    # drukował tu kiedyś ułamek, więc ta sama próbka miała w oknie 7,4,
    # a w raporcie 0,074 — test porównywał wtedy raport z plikiem i obie
    # wartości uznawał za zgodne, bo sam liczył bez mnożnika.
    pary = (
        (t("rep_col_peak"), "peak_wavelength_nm", 1, 1.0),
        (t("rep_col_fwhm"), "fwhm_nm", 1, 1.0),
        (t("rep_col_integral"), "integrated_value", 2, 1.0),
        (t("rep_col_lux"), "illuminance_lux", 1, 1.0),
        (t("rep_col_duv"), "duv", 4, 1.0),
        (t("rep_col_cie_x"), "chroma_x", 4, 1.0),
        (t("rep_col_purity"), "purity", 1, 100.0),
    )
    for naglowek, kolumna, miejsca, mnoznik in pary:
        assert naglowek in raport.columns, f"raport nie ma kolumny {naglowek!r}"
        for numer in range(len(metrics)):
            z_raportu = str(raport[naglowek].iloc[numer]).replace(" *", "").strip()
            wartosc = csv[kolumna].iloc[numer]
            oczekiwane = ("–" if wartosc != wartosc
                          else f"{wartosc * mnoznik:.{miejsca}f}")
            assert z_raportu == oczekiwane, (
                f"{kolumna}, próbka {numer}: raport podaje {z_raportu!r}, "
                f"a CSV {oczekiwane!r}"
            )


def test_normalisation_reaches_the_matrix_but_never_the_photometry() -> None:
    """Normalizacja zmienia widma w `spectra_matrix.csv`, ale nie wielkości fotometryczne.

    To obietnica z README, a zarazem jedyne miejsce, w którym te same dane
    wychodzą w dwóch postaciach: wykresy i macierz dostają widmo znormalizowane,
    tabela metryk — wielkości policzone z widma sprzed normalizacji. Rozjazd
    w którąkolwiek stronę byłby trudny do wychwycenia gołym okiem.
    """
    from spektrometryka.processing import ProcessingOptions

    source = DATA_ROOT / "zestaw 1"
    files = [p for p in sorted(source.glob("*.txt")) if not p.name.upper().startswith("CK")][:4]

    wyniki = {}
    for nazwa, opcje in (("brak", None),
                         ("max", ProcessingOptions(normalize="max")),
                         ("area", ProcessingOptions(normalize="area"))):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            run_pipeline(
                files, output, generate_plots=False, generate_pdf=False,
                generate_json=False, generate_svg=False, logger=lambda _: None,
                processing_options=opcje,
            )
            matrix = pd.read_csv(output / "spectra_matrix.csv", index_col=0)
            summary = pd.read_csv(output / "summary_metrics.csv")
            wyniki[nazwa] = (
                matrix.max().to_numpy(float),
                np.trapezoid(np.abs(matrix.to_numpy(float)),
                             matrix.index.to_numpy(float), axis=0),
                summary["illuminance_lux"].to_numpy(float),
            )

    # Normalizacja do maksimum: szczyt każdego widma w macierzy równy 1
    assert np.allclose(wyniki["max"][0], 1.0, atol=1e-9), (
        f"szczyty po normalizacji do maksimum: {wyniki['max'][0]}"
    )
    # Normalizacja do pola: pole z modułu równe 1
    assert np.allclose(wyniki["area"][1], 1.0, atol=1e-6), (
        f"pola po normalizacji do pola: {wyniki['area'][1]}"
    )
    # Kontrola próby: bez normalizacji ani jedno, ani drugie nie jest jednością
    assert not np.allclose(wyniki["brak"][0], 1.0, atol=1e-3)

    # Natężenie oświetlenia identyczne we wszystkich trzech wariantach
    for nazwa in ("max", "area"):
        assert np.allclose(wyniki[nazwa][2], wyniki["brak"][2], rtol=0, atol=1e-9), (
            f"normalizacja {nazwa} zmieniła natężenie oświetlenia: "
            f"{wyniki[nazwa][2]} wobec {wyniki['brak'][2]}"
        )


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - wyniki sa wewnetrznie spojne.")
