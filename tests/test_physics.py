"""Weryfikacja obliczeń na przypadkach o wyniku wynikającym z definicji.

Walidacja wobec eksportu producenta sprawdza zgodność na rzeczywistych pomiarach.
Te testy są od niej niezależne: sprawdzają, czy aplikacja odtwarza wielkości, które
z samej definicji muszą wyjść konkretnie — bez odwoływania się do jakichkolwiek
danych zewnętrznych.

Uruchomienie samodzielne:
    python tests/test_physics.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from spektrometryka.analysis import (  # noqa: E402
    compute_dominant_wavelength_and_purity,
    compute_metrics,
)
from spektrometryka.compare import _nrmse_percent, _spectral_angle_deg  # noqa: E402
from spektrometryka.models import SpectrumRecord  # noqa: E402

GRID = np.arange(360.0, 831.0, 1.0)

# Powyżej tej temperatury norma CIE 13.3 zmienia wzorzec oddawania barw
# z ciała doskonale czarnego na iluminant dzienny
_DAYLIGHT_REFERENCE_FROM_K = 5000.0


def _record(values: np.ndarray) -> SpectrumRecord:
    return SpectrumRecord(
        file_path=Path("/t/widmo.txt"), sample_name="widmo", unit="mW/m^2/nm",
        metadata={}, status={}, wavelength_nm=GRID, value=values,
    )


def _planck(temperature_K: float) -> np.ndarray:
    """Rozkład widmowy ciała doskonale czarnego wg prawa Plancka."""
    wl_m = GRID * 1e-9
    first_constant, second_constant = 3.74177e-16, 1.43878e-2
    spd = first_constant / (
        wl_m ** 5 * (np.exp(second_constant / (wl_m * temperature_K)) - 1.0)
    )
    return spd / spd.max() * 10.0


def test_blackbody_lies_exactly_on_planckian_locus() -> None:
    """Duv ciała doskonale czarnego musi wynosić zero — ono wyznacza tę krzywą."""
    for temperature in (2700.0, 3000.0, 4000.0, 5000.0, 6500.0):
        metrics = compute_metrics(_record(_planck(temperature)))
        assert abs(metrics.duv) < 1e-4, (
            f"{temperature:.0f} K: Duv = {metrics.duv:+.6f} zamiast 0"
        )


def test_blackbody_colour_temperature_is_recovered() -> None:
    """Wyznaczona temperatura barwowa musi odtworzyć temperaturę promiennika."""
    for temperature in (2700.0, 3000.0, 4000.0, 5000.0, 6500.0):
        metrics = compute_metrics(_record(_planck(temperature)))
        error = abs(metrics.cct_K - temperature)
        assert error < temperature * 0.01, (
            f"{temperature:.0f} K: obliczono {metrics.cct_K:.0f} K (błąd {error:.0f} K)"
        )


def test_blackbody_renders_colours_perfectly_below_daylight_threshold() -> None:
    """Poniżej 5000 K wzorcem oddawania barw jest ciało czarne, więc Ra = 100."""
    for temperature in (2700.0, 3000.0, 4000.0):
        metrics = compute_metrics(_record(_planck(temperature)))
        assert metrics.cri_ra > 99.5, f"{temperature:.0f} K: Ra = {metrics.cri_ra:.1f}"

    # Powyżej progu wzorzec się zmienia, więc ciało czarne przestaje być idealne
    warm = compute_metrics(_record(_planck(6500.0)))
    assert 95.0 < warm.cri_ra < 100.0, (
        f"Ra przy 6500 K = {warm.cri_ra:.1f}; oczekiwano wartości nieco poniżej 100"
    )


def test_monochromatic_light_has_full_excitation_purity() -> None:
    """Dla światła jednobarwnego λ dominująca to jego długość fali, a czystość 1."""
    for target in (450.0, 500.0, 550.0, 600.0, 650.0):
        narrow = 10.0 * np.exp(-((GRID - target) ** 2) / (2 * 1.5 ** 2))
        metrics = compute_metrics(_record(narrow))

        assert abs(metrics.dominant_wavelength_nm - target) < 1.0, (
            f"λ dominująca {metrics.dominant_wavelength_nm:.1f} nm zamiast {target:.0f} nm"
        )
        assert metrics.purity > 0.99, f"Czystość {metrics.purity:.4f} zamiast ~1"


def _line_of_purples_ends() -> tuple[np.ndarray, np.ndarray]:
    """Skrajne punkty locusa spektralnego — końce linii purpur."""
    import colour

    cmfs = colour.MSDS_CMFS["CIE 1931 2 Degree Standard Observer"]
    xyz = cmfs.values
    total = xyz.sum(axis=1)
    locus_x = np.where(total > 0, xyz[:, 0] / total, 0.0)
    locus_y = np.where(total > 0, xyz[:, 1] / total, 0.0)
    return (
        np.array([locus_x[0], locus_y[0]]),
        np.array([locus_x[-1], locus_y[-1]]),
    )


def test_purple_region_purity_is_measured_against_the_line_of_purples() -> None:
    """W obszarze purpury brzegiem wykresu jest linia purpur, nie locus.

    Czystość wzbudzenia to udział drogi od punktu achromatycznego do brzegu
    wykresu chromatyczności. Punkt położony w ułamku `share` tej drogi ma więc
    z definicji czystość równą `share` — niezależnie od tego, przez który
    fragment brzegu prosta wychodzi.

    Wcześniej dla purpur odniesieniem był locus po przeciwnej stronie punktu
    achromatycznego, czyli odcinek o zupełnie innej długości. Dla xy = 0,40/0,20
    dawało to czystość 0,266 zamiast 0,646, a wynik mieścił się w przedziale
    [0, 1], więc żadna kontrola zakresu tego nie wychwytywała.
    """
    violet, red = _line_of_purples_ends()
    white = np.array([1.0 / 3.0, 1.0 / 3.0])

    for mix in (0.3, 0.5, 0.7):
        edge = violet + mix * (red - violet)
        for share in (0.25, 0.5, 0.75, 1.0):
            point = white + share * (edge - white)
            wavelength, purity = compute_dominant_wavelength_and_purity(
                float(point[0]), float(point[1])
            )

            assert purity is not None, f"Brak czystości dla xy = {point.round(4)}"
            assert abs(purity - share) < 1e-6, (
                f"xy = {point.round(4)}: czystość {purity:.4f} zamiast {share:.2f}"
            )
            assert wavelength is not None and wavelength < 0.0, (
                "W obszarze purpury λ dominująca podawana jest jako komplementarna "
                f"(ujemna), a wyszło {wavelength}"
            )


def test_gaussian_fwhm_matches_analytical_value() -> None:
    """Dla rozkładu Gaussa szerokość połówkowa wynosi 2·√(2·ln2)·σ."""
    sigma = 1.5
    metrics = compute_metrics(_record(10.0 * np.exp(-((GRID - 550.0) ** 2) / (2 * sigma ** 2))))
    expected = 2.0 * np.sqrt(2.0 * np.log(2.0)) * sigma
    assert abs(metrics.fwhm_nm - expected) < 0.05, (
        f"FWHM {metrics.fwhm_nm:.3f} nm zamiast {expected:.3f} nm"
    )


def test_equal_energy_spectrum_sits_at_white_point() -> None:
    """Widmo o stałej mocy widmowej ma współrzędne (1/3, 1/3) i zerową czystość."""
    metrics = compute_metrics(_record(np.full_like(GRID, 5.0)))

    assert abs(metrics.chroma_x - 1 / 3) < 0.002, f"x = {metrics.chroma_x:.5f}"
    assert abs(metrics.chroma_y - 1 / 3) < 0.002, f"y = {metrics.chroma_y:.5f}"
    assert metrics.purity < 0.01, f"Czystość = {metrics.purity:.5f} zamiast ~0"


def test_saturated_sources_have_no_valid_colour_temperature() -> None:
    """Światło silnie nasycone nie ma temperatury barwowej.

    Wzór McCamy jest dopasowaniem wielomianowym: poza otoczeniem krzywej Plancka
    zwraca wartości pozornie sensowne. Czyste światło czerwone 700 nm otrzymywało
    4270 K, a odległość Duv od krzywej nie wystarczała do wykrycia tego przypadku,
    bo mierzy ona dystans do najbliższego jej punktu, a nie do temperatury zwróconej
    przez wzór.
    """
    for centre in (450.0, 530.0, 660.0, 700.0):
        narrow = 10.0 * np.exp(-((GRID - centre) ** 2) / (2 * 20.0 ** 2))
        metrics = compute_metrics(_record(narrow))

        assert not metrics.cct_valid, (
            f"Źródło jednobarwne {centre:.0f} nm dostało ważne CCT = {metrics.cct_K:.0f} K"
        )


def test_white_sources_keep_valid_colour_temperature() -> None:
    """Kontrola nasycenia nie może odrzucać zwykłych źródeł białych."""
    for temperature in (2700.0, 4000.0, 6500.0):
        metrics = compute_metrics(_record(_planck(temperature)))
        assert metrics.cct_valid, (
            f"Promiennik Plancka {temperature:.0f} K uznany za nieważny"
        )


def test_planckian_radiator_gets_back_its_own_temperature() -> None:
    """Promiennik Plancka musi odzyskać temperaturę, z której go policzono.

    To jest sprawdzian metody, a nie samej implementacji. Rzutowanie na krzywą
    Plancka idzie wzdłuż krzywych izotemperaturowych, a te są prostopadłe do
    krzywej dopiero w przestrzeni CIE 1960 uv — i tam liczy je metoda Ohno
    (2013). Wcześniejsze przybliżenie wielomianowe McCamy'ego, oparte na
    prostych wychodzących z jednego punktu diagramu xy, mijało się tu nawet
    o 9 K, więc tolerancja 5 K rozróżnia obie drogi.
    """
    for temperature in (2700.0, 4000.0, 6500.0):
        metrics = compute_metrics(_record(_planck(temperature)))
        assert abs(metrics.cct_K - temperature) < 5.0, (
            f"Promiennik {temperature:.0f} K dostał {metrics.cct_K:.1f} K"
        )


def test_fallback_polynomial_still_rejects_saturated_sources() -> None:
    """Droga awaryjna nie może przepuścić źródła, dla którego CCT nic nie znaczy.

    Gdy biblioteka zawiedzie, temperaturę liczy wzór McCamy'ego — a ten dla
    czystej czerwieni zwracał pozornie sensowne 4270 K. Chroni przed tym
    sprawdzenie, czy ciało doskonale czarne o tej temperaturze ma naprawdę
    taką barwę.
    """
    from spektrometryka.analysis import _cct_mccamy

    for centre in (660.0, 700.0):
        narrow = 10.0 * np.exp(-((GRID - centre) ** 2) / (2 * 20.0 ** 2))
        metrics = compute_metrics(_record(narrow))
        _cct, wazna = _cct_mccamy(metrics.chroma_x, metrics.chroma_y)
        assert not wazna, f"Wzór McCamy'ego uznał {centre:.0f} nm za biel"


def test_spectral_angle_of_identical_spectra_is_exactly_zero() -> None:
    """Dwa egzemplarze tego samego widma muszą dać dokładnie zero stopni."""
    first = 10.0 * np.exp(-((GRID - 550.0) ** 2) / (2 * 40.0 ** 2))
    second = first.copy()

    assert _spectral_angle_deg(first, second) == 0.0


def test_spectral_angle_obeys_its_defining_properties() -> None:
    first = np.exp(-((GRID - 550.0) ** 2) / (2 * 30.0 ** 2))
    second = np.exp(-((GRID - 600.0) ** 2) / (2 * 30.0 ** 2))

    assert _spectral_angle_deg(first, first) < 1e-9, "Widmo z samym sobą musi dać 0°"
    assert _spectral_angle_deg(first, first * 5) < 1e-9, (
        "Miara ma być niewrażliwa na skalę — to jej główna zaleta"
    )
    assert abs(
        _spectral_angle_deg(first, second) - _spectral_angle_deg(second, first)
    ) < 1e-9, "Miara musi być symetryczna"

    # Rozłączne pasma to wektory prostopadłe — kąt dokładnie prosty
    lower = np.where(GRID < 500.0, 1.0, 0.0)
    upper = np.where(GRID >= 500.0, 1.0, 0.0)
    assert abs(_spectral_angle_deg(lower, upper) - 90.0) < 1e-9


def test_nrmse_is_independent_of_scale() -> None:
    first = np.exp(-((GRID - 550.0) ** 2) / (2 * 30.0 ** 2))
    second = np.exp(-((GRID - 600.0) ** 2) / (2 * 30.0 ** 2))

    assert abs(_nrmse_percent(first, second) - _nrmse_percent(first * 7, second * 7)) < 1e-9


def test_luminous_efficacy_at_the_peak_of_the_eye_response() -> None:
    """Wąskie widmo przy 555 nm musi dać 683 lm/W — definicję kandeli.

    Sprawdza wprost tablicę V(λ) wpisaną w kod: gdyby jej wartości albo długości
    fali się rozjechały, natężenie oświetlenia byłoby cicho błędne dla każdego
    widma. Poza walidacją względem eksportu producenta, która wymaga danych
    pomiarowych, nic innego tego nie pilnuje.
    """
    waska = 1.0 * np.exp(-((GRID - 555.0) ** 2) / (2 * 1.0 ** 2))
    metrics = compute_metrics(_record(waska))
    skutecznosc = metrics.illuminance_lux / (metrics.integrated_value * 1e-3)
    assert abs(skutecznosc - 683.0) < 2.0, f"{skutecznosc:.1f} lm/W zamiast 683"

    # V(450 nm) = 0,038 wg tablicy CIE 1924
    niebieska = 1.0 * np.exp(-((GRID - 450.0) ** 2) / (2 * 1.0 ** 2))
    m450 = compute_metrics(_record(niebieska))
    v450 = m450.illuminance_lux / (m450.integrated_value * 1e-3) / 683.0
    assert abs(v450 - 0.038) < 0.004, f"V(450) = {v450:.4f} zamiast 0,038"


def test_scotopic_efficacy_at_the_peak_of_night_vision() -> None:
    """Wąskie widmo przy 507 nm musi dać 1700 lm/W — maksimum krzywej V′(λ)."""
    waska = 1.0 * np.exp(-((GRID - 507.0) ** 2) / (2 * 1.0 ** 2))
    metrics = compute_metrics(_record(waska))
    skutecznosc = metrics.scotopic_lux / (metrics.integrated_value * 1e-3)
    assert abs(skutecznosc - 1700.0) < 10.0, f"{skutecznosc:.1f} lm/W zamiast 1700"


def test_colour_metrics_do_not_depend_on_how_much_light_arrived() -> None:
    """Przeskalowanie widma nie może zmienić barwy ani oddawania barw.

    Barwa, temperatura barwowa, wskaźniki oddawania barw i kształt zależą od
    proporcji między długościami fali, a nie od natężenia. Natężenie oświetlenia
    przeciwnie — musi urosnąć dokładnie tyle razy, ile wynosi mnożnik.
    """
    podstawa = (10.0 * np.exp(-((GRID - 450.0) ** 2) / (2 * 18.0 ** 2))
                + 4.0 * np.exp(-((GRID - 600.0) ** 2) / (2 * 55.0 ** 2)) + 0.4)
    slabe = compute_metrics(_record(podstawa))
    mocne = compute_metrics(_record(2.5 * podstawa))

    for nazwa in ("chroma_x", "chroma_y", "cct_K", "duv", "cri_ra", "cri_r9",
                  "tm30_rf", "tm30_rg", "scotopic_photopic_ratio", "purity",
                  "fwhm_nm", "peak_wavelength_nm", "dominant_wavelength_nm",
                  "centroid_wavelength_nm"):
        przed, po = getattr(slabe, nazwa), getattr(mocne, nazwa)
        assert przed is not None and po is not None, nazwa
        assert abs(po - przed) < 1e-6, f"{nazwa}: {przed} → {po} po przeskalowaniu"

    assert abs(mocne.illuminance_lux / slabe.illuminance_lux - 2.5) < 1e-9
    assert abs(mocne.integrated_value / slabe.integrated_value - 2.5) < 1e-9


def test_normalisation_gives_exactly_what_its_name_promises() -> None:
    """Po normalizacji szczyt wynosi 1, a po normalizacji do pola — pole wynosi 1."""
    from spektrometryka.processing import ProcessingOptions, apply_processing

    widmo = 7.3 * np.exp(-((GRID - 500.0) ** 2) / (2 * 25.0 ** 2))

    do_maksimum = apply_processing([_record(widmo)], ProcessingOptions(normalize="max"))[0]
    assert abs(float(do_maksimum.value.max()) - 1.0) < 1e-12

    do_pola = apply_processing([_record(widmo)], ProcessingOptions(normalize="area"))[0]
    trapez = getattr(np, "trapezoid", None) or np.trapz
    pole = float(trapez(np.abs(do_pola.value), do_pola.wavelength_nm))
    assert abs(pole - 1.0) < 1e-9, f"pole {pole} zamiast 1"


def test_normalisation_does_not_touch_photometric_quantities() -> None:
    """Normalizacja nie może zmienić natężenia oświetlenia ani całki.

    Dzieli widmo przez stałą, więc gdyby wielkości fotometryczne liczyć z widma
    po niej, ta sama lampa dawałaby 344,52 lx bez przetwarzania i 0,29 „lx" po
    normalizacji do pola — przy niezmienionym nagłówku kolumny. Normalizacja
    służy porównaniu kształtów, a nie zmianie pomiaru, więc liczby fotometryczne
    biorą się z widma sprzed niej.

    Odjęcie tła jest czym innym: to korekta samego pomiaru i zmieniać je musi.
    Wykonuje się jednak tylko wtedy, gdy wyznaczony poziom wyszedł ujemny, bo
    dopiero ujemna irradiancja dowodzi przesunięcia zera detektora — dlatego
    sprawdzam je na widmie z ujemnym przesunięciem, a przy dodatnim piedestale
    sprawdzam, że pomiar zostaje nietknięty.
    """
    from spektrometryka.processing import ProcessingOptions, apply_processing

    widmo = (10.0 * np.exp(-((GRID - 450.0) ** 2) / (2 * 18.0 ** 2))
             + 4.0 * np.exp(-((GRID - 600.0) ** 2) / (2 * 55.0 ** 2)) + 0.4)
    surowe = compute_metrics(_record(widmo))

    for normalizacja in ("max", "area"):
        przetworzone = apply_processing(
            [_record(widmo)], ProcessingOptions(normalize=normalizacja))[0]
        po = compute_metrics(przetworzone)
        for nazwa in ("illuminance_lux", "scotopic_lux", "integrated_value",
                      "peak_value", "min_value"):
            przed, teraz = getattr(surowe, nazwa), getattr(po, nazwa)
            assert abs(teraz - przed) < 1e-9 * max(abs(przed), 1.0), (
                f"normalizacja {normalizacja} zmieniła {nazwa}: {przed} na {teraz}"
            )
        # Samo widmo ma być znormalizowane — zmiana dotyczy prezentacji
        assert float(przetworzone.value.max()) < 1.01, "widmo nie zostało znormalizowane"

    # Odjęcie tła musi zmieniać wielkości fotometryczne, ale wykonuje się
    # tylko przy przesunięciu zera, czyli przy poziomie ujemnym — dodatni
    # piedestał bywa prawdziwym sygnałem i program go nie rusza. Dlatego tutaj
    # widmo z ujemnym przesunięciem zera, takim jak w rzeczywistych plikach.
    z_przesunietym_zerem = widmo - 0.8
    odniesienie = compute_metrics(_record(z_przesunietym_zerem))
    z_tlem = apply_processing(
        [_record(z_przesunietym_zerem)], ProcessingOptions(baseline=True))[0]
    assert abs(compute_metrics(z_tlem).illuminance_lux
               - odniesienie.illuminance_lux) > 1.0, (
        "odjęcie tła to korekta pomiaru i musi zmieniać natężenie oświetlenia"
    )

    # Dodatniego piedestału program nie odejmuje — z danych nie da się
    # odróżnić przesuniętego zera od słabego, ale prawdziwego promieniowania
    bez_zmian = apply_processing([_record(widmo)], ProcessingOptions(baseline=True))[0]
    assert np.array_equal(bez_zmian.value, widmo), (
        "dodatni piedestał został odjęty, a mógł być prawdziwym sygnałem"
    )


def test_smoothing_widens_the_peak_by_the_amount_convolution_predicts() -> None:
    """Wygładzanie oknem w nanometrach poszerza pik zgodnie ze splotem.

    Splot krzywej Gaussa o odchyleniu σ z oknem prostokątnym o szerokości w daje
    wariancję σ² + w²/12. Test wiąże więc szerokość okna podaną w nanometrach
    z rzeczywistym skutkiem — gdyby okno liczyło się w punktach siatki,
    poszerzenie byłoby inne.
    """
    from spektrometryka.processing import ProcessingOptions, apply_processing

    sigma, okno = 30.0, 24.0
    widmo = 10.0 * np.exp(-((GRID - 600.0) ** 2) / (2 * sigma ** 2))
    wygladzone = apply_processing(
        [_record(widmo)], ProcessingOptions(smooth=True, smooth_window_nm=okno))[0]

    oczekiwane = 2 * np.sqrt(2 * np.log(2)) * np.sqrt(sigma ** 2 + okno ** 2 / 12.0)
    policzone = compute_metrics(wygladzone).fwhm_nm
    assert abs(policzone - oczekiwane) < 0.6, (
        f"FWHM po wygładzeniu {policzone:.2f} nm zamiast {oczekiwane:.2f} nm"
    )


def test_integral_and_illuminance_are_additive() -> None:
    """Złożenie dwóch źródeł daje sumę ich strumieni — całkowanie jest liniowe."""
    first = 10.0 * np.exp(-((GRID - 550.0) ** 2) / (2 * 30.0 ** 2))
    second = 10.0 * np.exp(-((GRID - 600.0) ** 2) / (2 * 30.0 ** 2))

    a = compute_metrics(_record(first))
    b = compute_metrics(_record(second))
    combined = compute_metrics(_record(first + second))

    assert abs(a.integrated_value + b.integrated_value - combined.integrated_value) < 1e-6
    assert abs(a.illuminance_lux + b.illuminance_lux - combined.illuminance_lux) < 1e-6


def test_luminous_efficacy_is_a_property_of_the_spectrum_shape() -> None:
    """Skuteczność świetlna promieniowania: wzorce i niezależność od jasności.

    Wielkość mówi, ile lumenów daje wat promieniowania o danym kształcie widma.
    Trzy rzeczy muszą zachodzić z definicji: światło jednobarwne 555 nm osiąga
    maksimum 683 lm/W, przyciemnienie źródła nic nie zmienia (bo zmienia się
    i licznik, i mianownik), a widmo szersze niż czułość oka daje mniej.
    """
    jednobarwne = np.where(np.abs(GRID - 555.0) < 0.6, 10.0, 0.0)
    m = compute_metrics(_record(jednobarwne))
    assert abs(m.luminous_efficacy_lm_per_w - 683.0) < 0.5, (
        f"światło 555 nm dało {m.luminous_efficacy_lm_per_w} lm/W zamiast 683"
    )

    # Przyciemnienie: ten sam kształt, dziesięć razy słabszy sygnał
    widmo = 10.0 * np.exp(-((GRID - 550.0) ** 2) / (2 * 40.0 ** 2))
    jasne = compute_metrics(_record(widmo))
    ciemne = compute_metrics(_record(widmo * 0.1))
    assert abs(jasne.luminous_efficacy_lm_per_w - ciemne.luminous_efficacy_lm_per_w) < 1e-6, (
        "skuteczność zmieniła się po samym przyciemnieniu źródła"
    )
    # Kontrola próby: natężenie oświetlenia MA się zmienić dziesięciokrotnie
    assert abs(jasne.illuminance_lux / ciemne.illuminance_lux - 10.0) < 1e-6

    # Szersze widmo — więcej mocy poza obszarem czułości oka, więc mniej lm/W
    szerokie = compute_metrics(_record(10.0 * np.exp(-((GRID - 550.0) ** 2) / (2 * 120.0 ** 2))))
    assert szerokie.luminous_efficacy_lm_per_w < jasne.luminous_efficacy_lm_per_w, (
        "szersze widmo powinno dawać mniej lumenów na wat"
    )
    # Żadne widmo nie może przekroczyć maksimum teoretycznego
    for metryka in (jasne, ciemne, szerokie):
        assert metryka.luminous_efficacy_lm_per_w <= 683.0 + 1e-6, (
            f"{metryka.luminous_efficacy_lm_per_w} lm/W przekracza maksimum teoretyczne"
        )


def test_grid_unification_shifts_normalisation_only_slightly() -> None:
    """Ujednolicenie wspólnej siatki rozstraja normalizację — ale tylko nieznacznie.

    Normalizacja działa na widmie w jego własnych punktach pomiarowych, przed
    przeniesieniem na wspólną siatkę. Dzielnik z rzeczywistych odczytów jest
    dokładniejszy niż z danych zinterpolowanych, więc ta kolejność jest słuszna,
    ale skutkiem jest to, że po ujednoliceniu szczyt ani pole nie wynoszą już
    dokładnie jedności. Test pilnuje, żeby odstępstwo zostało małe: gdyby
    kolejność kroków się zmieniła albo interpolacja zaczęła gubić dane, liczby
    uciekłyby znacznie dalej.
    """
    from spektrometryka.processing import ProcessingOptions, apply_processing

    wierzchołki = (480.0, 530.0, 590.0)
    rekordy = [
        _record(10.0 * np.exp(-((GRID - środek) ** 2) / (2 * 25.0 ** 2)))
        for środek in wierzchołki
    ]

    # Bez wspólnej siatki obie normalizacje trafiają dokładnie w jedynkę
    bez_siatki = apply_processing(rekordy, ProcessingOptions(normalize="area"))
    for rekord in bez_siatki:
        pole = float(np.trapezoid(np.abs(rekord.value), rekord.wavelength_nm))
        assert abs(pole - 1.0) < 1e-9, f"pole bez wspólnej siatki wyszło {pole}"

    # Ze wspólną siatką odstępstwo musi zostać poniżej jednego procenta
    for krok, granica in ((1.0, 0.01), (2.0, 0.01), (5.0, 0.03)):
        pole_opcje = ProcessingOptions(normalize="area", unify_grid=True, grid_step=krok)
        for rekord in apply_processing(rekordy, pole_opcje):
            pole = float(np.trapezoid(np.abs(rekord.value), rekord.wavelength_nm))
            assert abs(pole - 1.0) < granica, (
                f"krok {krok} nm: pole {pole} odbiega od jedności o więcej niż {granica}"
            )
        szczyt_opcje = ProcessingOptions(normalize="max", unify_grid=True, grid_step=krok)
        for rekord in apply_processing(rekordy, szczyt_opcje):
            szczyt = float(np.max(rekord.value))
            assert abs(szczyt - 1.0) < granica, (
                f"krok {krok} nm: szczyt {szczyt} odbiega od jedności o więcej niż {granica}"
            )


def test_eye_sensitivity_table_matches_the_cie_standard() -> None:
    """Krzywa V(λ) wpisana w kod zgadza się z tablicą CIE 1924 co do zaokrąglenia.

    README twierdzi, że tablicę porównano punkt po punkcie z normą — ale samo
    twierdzenie nie było dotąd niczym zabezpieczone. Tablica w kodzie podaje
    wartości z mniejszą precyzją niż biblioteka (3–6 miejsc zależnie od punktu),
    więc test sprawdza dwie rzeczy: że każda wartość jest zaokrągleniem wartości
    normatywnej, oraz że wynikający z tego błąd natężenia oświetlenia jest
    pomijalny wobec tolerancji walidacji.
    """
    import colour

    from spektrometryka.analysis import _KM, _V_LAMBDA_VAL, _V_LAMBDA_WL, _integrate

    assert len(_V_LAMBDA_WL) == 81, f"tablica ma {len(_V_LAMBDA_WL)} wartości, nie 81"
    assert float(_V_LAMBDA_WL[0]) == 380.0 and float(_V_LAMBDA_WL[-1]) == 780.0
    assert np.allclose(np.diff(_V_LAMBDA_WL), 5.0), "tablica nie jest co 5 nm"
    # Maksimum krzywej CIE 1924 leży przy 555 nm i wynosi dokładnie 1
    assert float(_V_LAMBDA_VAL[np.argmax(_V_LAMBDA_VAL)]) == 1.0
    assert float(_V_LAMBDA_WL[np.argmax(_V_LAMBDA_VAL)]) == 555.0

    norma = colour.colorimetry.SDS_LEFS_PHOTOPIC["CIE 1924 Photopic Standard Observer"]
    niezgodne = []
    for długość, nasza in zip(_V_LAMBDA_WL, _V_LAMBDA_VAL):
        wzorzec = float(norma[float(długość)])
        # każda wartość musi być zaokrągleniem normatywnej do któregoś miejsca
        if not any(abs(round(wzorzec, miejsca) - float(nasza)) < 1e-12
                   for miejsca in range(1, 10)):
            niezgodne.append((float(długość), float(nasza), wzorzec))
    assert not niezgodne, (
        "wartości, które nie są zaokrągleniem tablicy CIE 1924: " + str(niezgodne[:5])
    )

    # Skutek zaokrągleń dla natężenia oświetlenia — ma zostać pomijalny
    siatka = np.arange(380.0, 781.0, 1.0)
    widmo = 10.0 * np.exp(-((siatka - 550.0) ** 2) / (2 * 60.0 ** 2)) + 1.0
    dokładna = np.array([float(norma[float(w)]) for w in _V_LAMBDA_WL])
    z_naszej = _integrate(widmo * np.interp(siatka, _V_LAMBDA_WL, _V_LAMBDA_VAL), siatka) * _KM * 1e-3
    z_normy = _integrate(widmo * np.interp(siatka, _V_LAMBDA_WL, dokładna), siatka) * _KM * 1e-3
    błąd_procent = abs(z_normy - z_naszej) / z_normy * 100
    assert błąd_procent < 0.01, (
        f"zaokrąglenia tablicy zmieniają natężenie oświetlenia o {błąd_procent:.4f}%"
    )


def test_high_fidelity_of_deep_red_light_is_marked_unreliable() -> None:
    """Rf światła jednobarwnego potrafi wyglądać dobrze — i musi być oznaczone.

    Dla światła jednobarwnego Rf jest bliskie zera tylko do około 650 nm. Wyżej
    rośnie: 51,8 przy 660 nm, 77,4 przy 700 nm, 87,5 przy 720 nm — bo przy tych
    długościach fali czułość oka jest minimalna, więc wszystkie próbki testowe
    wyglądają jednakowo i pod wzorcem, i pod badanym źródłem. Ujemne Ra każdy
    rozpozna jako bezsens, ale Rf równe 87 wygląda na dobry wynik, więc program
    nie może na to liczyć: takie wskaźniki muszą być oznaczone jako
    niewiarygodne, żeby nie trafiły do średnich ani do wniosków.
    """
    for długość in (660.0, 700.0, 720.0):
        jednobarwne = np.where(np.abs(GRID - długość) < 0.6, 10.0, 0.0)
        metryki = compute_metrics(_record(jednobarwne))
        assert metryki.tm30_rf is not None and metryki.tm30_rf > 40.0, (
            f"{długość:.0f} nm: Rf {metryki.tm30_rf} — test straciłby sens, "
            "gdyby wartość przestała być myląco wysoka"
        )
        assert not metryki.cct_valid, f"{długość:.0f} nm: temperatura uznana za wiarygodną"
        assert not metryki.rendering_valid, (
            f"{długość:.0f} nm: Rf = {metryki.tm30_rf:.1f} uznane za wiarygodne, "
            "choć światło jednobarwne nie oddaje żadnych barw"
        )


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - obliczenia zgodne z definicjami wielkosci fotometrycznych.")
