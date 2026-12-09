"""Warstwa interpretacyjna raportu — progi ocen i wykrywanie problemów.

Raport nie tylko zestawia liczby, ale też je ocenia słownie. Błąd w tej warstwie
jest groźny, bo czytelnik dostaje gotowy wniosek i zwykle go nie weryfikuje.

Uruchomienie samodzielne:
    python tests/test_reporting.py
"""
from __future__ import annotations

import re
import sys
import tempfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from spektrometryka import reporting  # noqa: E402
from spektrometryka.i18n import get_language, set_language, t  # noqa: E402
from spektrometryka.models import SpectrumMetrics  # noqa: E402


def _metrics(**overrides) -> SpectrumMetrics:
    defaults = dict(
        file_path="/dane/w.txt", sample_name="w", set_name="zestaw",
        min_wavelength_nm=380.0, max_wavelength_nm=780.0,
        peak_wavelength_nm=550.0, peak_value=10.0, integrated_value=1000.0,
        fwhm_nm=25.0, chroma_x=0.35, chroma_y=0.36, chroma_valid=True,
        cct_K=4500.0, cct_valid=True, illuminance_lux=300.0,
        dominant_wavelength_nm=570.0, purity=0.2,
        duv=0.001, cri_ra=92.0, centroid_wavelength_nm=555.0,
        cie1976_u=0.21, cie1976_v=0.48,
    )
    defaults.update(overrides)
    return SpectrumMetrics(**defaults)


def _texts(sections) -> str:
    return "\n".join(line for _heading, lines in sections for line in lines)


def test_summary_survives_metrics_without_colour_data() -> None:
    """Zbiór, w którym żadnej próbki nie dało się scharakteryzować barwnie."""
    metrics = [
        _metrics(sample_name=f"w{i}", chroma_valid=False, chroma_x=None, chroma_y=None,
                 cct_K=None, cct_valid=False, duv=None, cri_ra=None,
                 purity=None, dominant_wavelength_nm=None, fwhm_nm=None,
                 illuminance_lux=None, centroid_wavelength_nm=None)
        for i in range(3)
    ]

    sections = reporting._build_summary_sections(metrics, pd.DataFrame())
    text = _texts(sections)

    assert text, "Podsumowanie nie może być puste"
    assert t("rep_no_cct") in text, "Brak informacji o niewyznaczonej temperaturze barwowej"


def test_homogeneity_verdicts_follow_their_thresholds() -> None:
    """Ocena słowna musi odpowiadać progowi, przy którym została wydana."""
    tight = [_metrics(sample_name="a", peak_wavelength_nm=550.0),
             _metrics(sample_name="b", peak_wavelength_nm=551.0)]
    spread = [_metrics(sample_name="a", peak_wavelength_nm=450.0),
              _metrics(sample_name="b", peak_wavelength_nm=650.0)]

    tight_text = _texts(reporting._build_summary_sections(tight, pd.DataFrame()))
    spread_text = _texts(reporting._build_summary_sections(spread, pd.DataFrame()))

    assert t("rep_peak_tight") in tight_text, "Rozrzut 1 nm powinien dać ocenę najwyższą"
    assert t("rep_peak_low") in spread_text, "Rozrzut 200 nm powinien dać ocenę najniższą"


def test_single_spectrum_reports_that_comparison_needs_two() -> None:
    sections = reporting._build_summary_sections([_metrics()], pd.DataFrame())
    assert t("rep_need_two") in _texts(sections)


def test_warnings_detect_each_kind_of_problem() -> None:
    checks = [
        (_metrics(chroma_valid=False), "rep_warn_no_chroma"),
        # Temperatura naprawdę poza zakresem, nie samo `cct_valid=False`:
        # ta flaga bywa fałszywa także przy dużym |Duv|, a wtedy zdanie
        # o „CCT poza 2000–12 500 K" jest o próbce nieprawdą
        (_metrics(cct_K=18000.0, cct_valid=False), "rep_warn_cct_range"),
        (_metrics(fwhm_nm=None), "rep_warn_no_fwhm"),
        (_metrics(peak_wavelength_nm=380.0), "rep_warn_clipped"),
        (_metrics(peak_value=0.0), "rep_warn_weak"),
        (_metrics(duv=0.02), "rep_warn_duv"),
        (_metrics(cri_ra=92.0, cri_r9=35.0), "rep_warn_r9"),
        (_metrics(min_wavelength_nm=420.0, max_wavelength_nm=680.0), "rep_warn_range"),
    ]

    for metrics, expected_key in checks:
        warnings = "\n".join(reporting._build_warnings([metrics]))
        marker = t(expected_key, n=1, samples="w", min=0, max=0, threshold=0).split("{")[0][:25]
        assert marker in warnings, (
            f"Nie wykryto problemu opisanego kluczem '{expected_key}'"
        )


def test_cct_inside_the_range_is_never_reported_as_outside_it() -> None:
    """Niepewna CCT w granicach zakresu nie może trafić do ostrzeżenia o zakresie.

    `cct_valid` bywa fałszywe z dwóch powodów: temperatura poza 2000–12 500 K
    albo |Duv| powyżej progu. Raport liczył dawniej każdy z nich jako „poza
    zakresem", więc próbka o CCT 4750 K i Duv 0,0065 — jedna taka jest w zestawie
    3 — trafiała do dwóch komunikatów naraz i jeden z nich był o niej nieprawdą.
    """
    niepewna_przez_duv = _metrics(cct_K=4750.0, cct_valid=False, duv=0.0065)
    ostrzezenia = "\n".join(reporting._build_warnings([niepewna_przez_duv]))
    poczatek = t("rep_warn_cct_range", n=1, samples="w", min=0, max=0).split("{")[0][:25]
    assert poczatek not in ostrzezenia, (
        "próbka z CCT w zakresie, niepewna przez Duv, nie może być opisana "
        "jako mająca CCT poza zakresem"
    )
    assert t("rep_warn_duv", n=1, samples="w", threshold=0.006).split("{")[0][:20] in ostrzezenia


def test_colour_rendering_means_skip_samples_with_unreliable_cct() -> None:
    """Średnie Ra i R9 na stronie podsumowania pomijają próbki o niepewnej CCT.

    Statystyka zestawów robiła tak od początku, strona podsumowania nie — ten sam
    zbiór miał przez to dwie różne średnie R9.
    """
    zbior = [_metrics(sample_name="a", cri_ra=90.0, cri_r9=80.0),
             _metrics(sample_name="b", cri_ra=90.0, cri_r9=80.0),
             _metrics(sample_name="c", cri_ra=10.0, cri_r9=10.0,
                      cct_K=4750.0, cct_valid=False, duv=0.0065)]
    tekst = _texts(reporting._build_summary_sections(zbior, pd.DataFrame()))
    assert "90.0" in tekst and "80.0" in tekst, (
        f"średnie policzono razem z próbką o niepewnej CCT:\n{tekst}"
    )


def test_duv_warning_covers_the_colour_rendering_indices() -> None:
    """Przy dużym Duv ostrzeżenie musi objąć też wskaźniki oddawania barw.

    Wzorzec, z którym porównuje je norma, dobierany jest wyłącznie według
    temperatury barwowej. Dla źródła leżącego daleko od krzywej Plancka takiego
    wzorca w istocie nie ma, więc Ra, R9, Rf i Rg tracą wiarygodność razem z CCT
    — a program liczy je i pokazuje tak samo jak dla źródeł białych.
    """
    ostrzezenia = "\n".join(reporting._build_warnings([_metrics(duv=0.02)]))
    for wskaznik in ("Ra", "R9", "Rf", "Rg"):
        assert wskaznik in ostrzezenia, (
            f"ostrzeżenie o Duv nie wspomina o wskaźniku {wskaznik}: {ostrzezenia}"
        )


def test_good_red_rendering_raises_no_warning() -> None:
    """Ostrzeżenie o czerwieni ma dotyczyć tylko próbek faktycznie słabych."""
    warnings = reporting._build_warnings([_metrics(cri_ra=92.0, cri_r9=75.0)])
    assert warnings == [t("rep_warn_none")]


def test_split_peaks_are_reported_as_groups_not_an_average() -> None:
    """Średnia z dwóch skupisk maksimów opisywałaby pomiar, którego nie ma.

    Diody białe mają maksimum przy pompie niebieskiej albo przy luminoforze.
    Dla zbioru z pikami przy 454 i 634 nm średnia wypada przy 580 nm — długości
    fali, przy której nie ma maksimum żadna próbka.
    """
    metrics = (
        [_metrics(sample_name=f"n{i}", peak_wavelength_nm=454.3) for i in range(3)]
        + [_metrics(sample_name=f"s{i}", peak_wavelength_nm=634.0) for i in range(7)]
    )
    sekcje = dict(reporting._build_summary_sections(metrics, pd.DataFrame()))
    opis = " ".join(sekcje[t("rep_sec_overview")])

    assert "454" in opis and "634" in opis, "Brak opisu obu grup maksimów"
    assert "580" not in opis and "579" not in opis, (
        "Raport nadal podaje średnią spomiędzy grup"
    )


def test_single_cluster_of_peaks_still_gets_an_average() -> None:
    """Gdy maksima leżą blisko siebie, średnia jest sensowna i ma zostać."""
    metrics = [
        _metrics(sample_name=f"n{i}", peak_wavelength_nm=630.0 + i)
        for i in range(5)
    ]
    sekcje = dict(reporting._build_summary_sections(metrics, pd.DataFrame()))
    opis = " ".join(sekcje[t("rep_sec_overview")])

    assert "632" in opis, f"Brak średniej dla jednorodnego zbioru: {opis}"


def test_peak_grouping_splits_only_on_a_real_gap() -> None:
    assert len(reporting._peak_groups([450.0, 451.0, 452.0])) == 1
    assert len(reporting._peak_groups([450.0, 630.0])) == 2
    assert len(reporting._peak_groups([450.0, 470.0, 630.0])) == 2
    assert reporting._peak_groups([]) == []


def test_colour_rendering_table_separates_both_methods() -> None:
    """Wskaźniki CIE 13.3 i TM-30 mają trafić do własnej tabeli."""
    table = reporting._colour_rendering_table([
        _metrics(sample_name="a", cri_ra=95.0, cri_r9=60.0, tm30_rf=91.0, tm30_rg=99.0)
    ])

    for kolumna in ("rep_col_sample", "rep_col_ra", "rep_col_r9",
                    "rep_col_weakest", "rep_col_rf", "rep_col_rg", "rep_col_sp"):
        assert t(kolumna) in table.columns, f"Brak kolumny {kolumna}"


def test_weakest_index_points_at_the_actual_gap() -> None:
    """Kolumna ma wskazywać najniższy wskaźnik szczegółowy, nie średnią.

    Ra uśrednia osiem barw pastelowych i wygładza pojedyncze załamania — bez tej
    kolumny nie widać, której barwy w widmie brakuje.
    """
    table = reporting._colour_rendering_table([
        _metrics(sample_name="a", cri_ra=96.0, cri_r9=72.0,
                 cri_r1=97.0, cri_r8=88.0, cri_r12=83.0)
    ])
    assert table[t("rep_col_weakest")].iloc[0] == "R9 = 72.0"

    # Gdy czerwień jest dobra, najsłabszy bywa błękit
    table = reporting._colour_rendering_table([
        _metrics(sample_name="b", cri_ra=97.0, cri_r9=87.0,
                 cri_r1=98.0, cri_r8=95.0, cri_r12=66.9)
    ])
    assert table[t("rep_col_weakest")].iloc[0] == "R12 = 66.9"


def test_colour_rendering_table_omitted_without_data() -> None:
    """Bez wyznaczonych wskaźników tabela nie wnosi nic poza nazwami."""
    empty = reporting._colour_rendering_table([
        _metrics(cri_ra=None, cri_r9=None, tm30_rf=None, tm30_rg=None)
    ])
    assert empty.empty


def test_clean_dataset_reports_no_problems() -> None:
    warnings = reporting._build_warnings([_metrics(), _metrics(sample_name="b")])
    assert warnings == [t("rep_warn_none")]


def test_photometric_table_marks_unreliable_colour_temperature() -> None:
    """Wartość spoza zakresu ważności musi być oznaczona, a nie podana wprost."""
    table = reporting._photometric_table([
        _metrics(sample_name="pewna", cct_valid=True),
        _metrics(sample_name="niepewna", cct_valid=False),
    ])
    column = table[t("rep_col_cct")].tolist()

    assert "*" not in column[0], "Wartość wiarygodna nie powinna być oznaczana"
    assert "*" in column[1], "Wartość spoza zakresu ważności musi być oznaczona"


def test_missing_values_render_as_dash_not_as_nan() -> None:
    table = reporting._photometric_table([
        _metrics(fwhm_nm=None, cri_ra=None, duv=None, purity=None)
    ])
    rendered = table.iloc[0].tolist()

    assert "nan" not in " ".join(str(v).lower() for v in rendered), (
        f"Brakujące wartości wypisane jako nan: {rendered}"
    )
    assert "–" in rendered


def test_report_is_generated_for_degenerate_dataset() -> None:
    """Pełny raport dla zbioru bez wyznaczonych parametrów barwy."""
    metrics = [
        _metrics(sample_name=f"w{i}", chroma_valid=False, chroma_x=None, chroma_y=None,
                 cct_K=None, cct_valid=False, duv=None, cri_ra=None, purity=None,
                 dominant_wavelength_nm=None, fwhm_nm=None, illuminance_lux=None)
        for i in range(2)
    ]

    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "raport.pdf"
        reporting.create_pdf_report(output, pd.DataFrame(), [], metrics)
        assert output.exists() and output.stat().st_size > 5_000


def test_every_language_produces_complete_sentences() -> None:
    """Żaden tekst nie może zawierać nierozwiniętego pola formatowania."""
    previous = get_language()
    try:
        for language in ("pl", "en", "de"):
            set_language(language)
            metrics = [_metrics(sample_name="a"), _metrics(sample_name="b", peak_wavelength_nm=600.0)]
            text = _texts(reporting._build_summary_sections(metrics, pd.DataFrame()))
            text += "\n" + "\n".join(reporting._build_warnings(metrics))

            assert "{" not in text, (
                f"Nierozwinięte pole formatowania w języku '{language}': "
                f"{[line for line in text.splitlines() if '{' in line]}"
            )
    finally:
        set_language(previous)


def test_rendering_indices_are_flagged_when_the_colour_temperature_is_unreliable() -> None:
    """Ra, R₉, Rf i Rg bez wiarygodnej CCT muszą zostać wytknięte w raporcie.

    Źródło nasycone leży blisko krzywej Plancka, ale temperatura barwowa wypada
    daleko poza zakresem, w którym cokolwiek opisuje: czysta czerwień dostaje
    587 K przy |Duv| = 0,0007. Ostrzeżenie o Duv o niej milczy, bo odchylenie
    jest małe, a tymczasem Ra wychodzi −39,6 i w tabeli wygląda jak wynik.
    """
    metryka = _metrics(
        cct_K=587.0, cct_valid=False, duv=-0.0007,
        cri_ra=-39.6, cri_r9=-431.7, tm30_rf=0.0, tm30_rg=None,
    )
    ostrzezenia = "\n".join(reporting._build_warnings([metryka]))
    assert t("rep_warn_rendering_range", n=1, samples="w") in ostrzezenia, ostrzezenia


def test_rendering_warning_does_not_repeat_what_the_duv_warning_already_said() -> None:
    """Przy dużym Duv wystarczy jedno ostrzeżenie, nie dwa o tym samym.

    `rep_warn_duv` mówi już, że wskaźniki oddawania barw tracą wtedy
    wiarygodność. Drugie zdanie o tych samych próbkach byłoby szumem.
    """
    metryka = _metrics(cct_valid=False, duv=0.02, cri_ra=55.0)
    ostrzezenia = "\n".join(reporting._build_warnings([metryka]))
    assert t("rep_warn_duv", n=1, threshold=0.006, samples="w") in ostrzezenia, ostrzezenia
    assert t("rep_warn_rendering_range", n=1, samples="w") not in ostrzezenia, (
        f"ostrzeżenie zdublowane: {ostrzezenia}"
    )


def test_colour_spread_is_reported_beside_the_spread_in_kelvins() -> None:
    """Rozrzut barwy w mierze percepcyjnej, nie tylko w kelwinach.

    Te same 100 K to Δu′v′ = 0,0047 przy 2700 K i 0,0012 przy 6500 K, więc sam
    rozrzut temperatury nie mówi, jak bardzo barwy się różnią — przy ciepłym
    końcu skali werdykt „barwa stabilna" opisuje różnicę czterokrotnie większą
    niż przy zimnym. Raport podaje obok niego największą odległość Δu′v′ między
    parami próbek.

    Współrzędne dobrane tak, że różnice 0,0030 i 0,0040 dają dokładnie 0,0050.
    """
    a = _metrics(sample_name="a", cie1976_u=0.2100, cie1976_v=0.4800)
    b = _metrics(sample_name="b", cie1976_u=0.2130, cie1976_v=0.4840)
    linie = dict(reporting._build_summary_sections([a, b], pd.DataFrame()))[
        t("rep_sec_homogeneity")
    ]
    assert t("rep_uv_spread", spread=0.005) in linie, linie


def test_printed_report_shows_the_computed_numbers() -> None:
    """Liczby wydrukowane w raporcie muszą być tymi, które policzono.

    Zgodność CSV z tabelami okna pilnuje `test_output_consistency.py`, ale do
    gotowego PDF-a nikt nigdy nie zajrzał: sprawdzane były drogi w kodzie, nie
    tekst na stronie. Ten test czyta wydruk i szuka w nim każdej liczby — jeśli
    tabela wzięłaby wartość z innej kolumny albo zaokrągliła ją inaczej niż
    deklaruje nagłówek, liczba w tekście przestałaby się zgadzać.

    Wymaga `pypdf`. Bez niego test mówi, że nic nie sprawdził, zamiast przejść
    po cichu.
    """
    try:
        from pypdf import PdfReader
    except ImportError:
        print("POMINIETO - brak pypdf, tresc raportu nie zostala sprawdzona")
        return

    from spektrometryka import APP_NAME, __version__
    from spektrometryka.analysis import compute_metrics
    from spektrometryka.compare import relabel_metrics
    from spektrometryka.parser import parse_spectrosoft_txt
    from spektrometryka.pipeline import run_pipeline

    korzen = Path(__file__).resolve().parent.parent.parent
    pliki = sorted(
        sciezka for folder in sorted(korzen.glob("zestaw *"))
        for sciezka in sorted(folder.glob("*.txt"))
        if not sciezka.name.startswith("CK")
    )[:4]
    if len(pliki) < 2:
        print("POMINIETO - brak danych pomiarowych")
        return

    poprzedni = get_language()
    set_language("pl")
    try:
        with tempfile.TemporaryDirectory() as folder:
            wyjscie = Path(folder) / "wynik"
            run_pipeline(input_files=pliki, output_dir=wyjscie, generate_plots=False,
                         generate_pdf=True, generate_json=False, generate_svg=False,
                         logger=lambda _komunikat: None)
            raport = wyjscie / "raport_spektrometr.pdf"
            assert raport.exists(), "raport nie powstał"

            caly = "\n".join((strona.extract_text() or "")
                              for strona in PdfReader(raport).pages)
            assert len(caly) > 500, f"z raportu wyszło tylko {len(caly)} znaków tekstu"

            assert APP_NAME in caly, "raport nie podaje nazwy programu"
            assert __version__ in caly, "raport nie podaje wersji programu"

            liczby = {x.replace(",", ".")
                      for x in re.findall(r"-?\d+(?:[.,]\d+)?", caly)}
            metryki = [compute_metrics(parse_spectrosoft_txt(sciezka)) for sciezka in pliki]

            def wydrukowana(wartosc: float, miejsca: int) -> bool:
                tekst = f"{wartosc:.{miejsca}f}"
                return tekst in liczby or tekst.rstrip("0").rstrip(".") in liczby

            braki = []
            for metryka in metryki:
                for pole, miejsca in (("cct_K", 0), ("illuminance_lux", 1),
                                      ("peak_wavelength_nm", 1), ("fwhm_nm", 1),
                                      ("cri_ra", 1), ("cri_r9", 1)):
                    wartosc = getattr(metryka, pole)
                    if wartosc is None:
                        continue
                    if not wydrukowana(wartosc, miejsca):
                        braki.append(f"{metryka.sample_name}:{pole}={wartosc:.{miejsca}f}")
            assert not braki, "tych liczb nie ma w wydruku raportu: " + ", ".join(braki[:6])

            # Sprawdzenie nie może przechodzić na pusto: wartość zmyślona
            # musi być w wydruku nieobecna
            zmyslone = metryki[0].cct_K + 7.0
            assert not wydrukowana(zmyslone, 0), (
                f"zmyślone CCT {zmyslone:.0f} znalazło się w raporcie — "
                "sprawdzenie nie odróżnia prawdy od przypadku"
            )

            podpisy = [m.sample_name for m in relabel_metrics(metryki)]
            bez_podpisu = [p for p in podpisy if p not in caly]
            assert not bez_podpisu, f"próbki bez podpisu w raporcie: {bez_podpisu}"
    finally:
        set_language(poprzedni)


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - warstwa interpretacyjna raportu dziala poprawnie.")
