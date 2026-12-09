"""Klasyfikacja źródeł według ANSI C78.377.

Aplikacja liczyła temperaturę barwową i Duv, ale nie odpowiadała na pytanie,
które zadaje odbiorca partii diod: czy ten egzemplarz mieści się w zadeklarowanej
klasie barwy. Norma wyznacza przedziały temperatur oraz pas |Duv| ≤ 0,006, poza
którym światło przestaje być białe w jej rozumieniu.

Uruchomienie samodzielne:
    python tests/test_ansi_binning.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from spektrometryka.analysis import (  # noqa: E402
    _ANSI_BINS,
    _ANSI_DUV_LIMIT,
    ansi_verdict_is_borderline,
    classify_ansi_bin,
    compute_cct,
    compute_duv_and_uv,
)

# Współrzędne chromatyczności punktów środkowych trzech klas, wzięte z tabeli A1
# normy ANSI C78.377-2008. Nie pochodzą z tekstu normy — to wartości powszechnie
# cytowane w dokumentacji producentów diod, potwierdzone w kilku niezależnych
# źródłach. Norma definiuje te punkty jako leżące na krzywej Plancka.
#
# Służą do sprawdzenia krzyżowego: jeżeli tabela temperatur wpisana w programie
# opisuje te same klasy co norma, to policzona temperatura barwowa punktu
# środkowego musi wypaść blisko wartości docelowej tej klasy, a jego Duv blisko
# zera. Jest to jedyna weryfikacja tabeli możliwa bez dostępu do tekstu normy.
_STANDARD_CENTRE_POINTS: dict[int, tuple[float, float]] = {
    2700: (0.4578, 0.4101),
    3000: (0.4338, 0.4030),
    3500: (0.4073, 0.3917),
}

# Rozbieżność dopuszczalna przy sprawdzeniu krzyżowym. Obejmuje dokładność
# przybliżenia McCamy oraz zaokrąglenie współrzędnych do czterech miejsc —
# nie jest to tolerancja normy, która dla tych klas wynosi 145–245 K.
_CENTRE_POINT_TOLERANCE_K = 15.0


def test_bins_tile_the_range_without_gaps_or_overlaps() -> None:
    """Przedziały klas muszą przylegać do siebie dokładnie.

    Środki nie są równe nazwom klas (klasa 2700 K ma środek 2725 K), a tolerancje
    nie są symetryczne, więc jedyne, co wiąże tabelę w całość, to zgodność końca
    jednego przedziału z początkiem następnego. Luka oznaczałaby temperatury bez
    klasy. Test chroni tabelę przed literówką w którejkolwiek z szesnastu liczb.

    Przedziały są domknięte, więc w samym punkcie styku temperatura spełnia
    warunek obu klas — tego nie da się usunąć przy takim zapisie tabeli.
    Rozstrzyga wtedy odległość od środka, co pilnuje test niżej.
    """
    edges = [(centre - tolerance, centre + tolerance) for _n, centre, tolerance in _ANSI_BINS]

    for (_lower_start, previous_end), (next_start, _upper_end) in zip(edges, edges[1:]):
        assert abs(next_start - previous_end) < 1e-9, (
            f"Przedziały nie przylegają: {previous_end:.1f} K kończy jeden, "
            f"a {next_start:.1f} K zaczyna następny"
        )


def test_boundary_temperature_goes_to_the_nearer_centre() -> None:
    """Na styku dwóch klas rozstrzyga odległość od środka — deterministycznie.

    Przedziały sąsiednich klas stykają się, więc temperatura wypadająca dokładnie
    na styku spełnia warunek obu. Program wybiera klasę o bliższym środku. Przy
    niesymetrycznych tolerancjach nie zawsze jest to klasa niższa: 4260 K leży
    243 K od środka klasy 4500 K i 275 K od środka klasy 4000 K, więc trafia do
    wyższej. Test przypina tę regułę, żeby nie zmieniła się przez przypadek —
    i żeby było gdzie zajrzeć, gdy ktoś spyta, do której klasy należy 4260 K.
    """
    styki = [centre + tolerance for _n, centre, tolerance in _ANSI_BINS][:-1]
    assert len(styki) == 7, f"oczekiwano siedmiu punktow styku, jest {len(styki)}"

    for styk in styki:
        pasujace = [(nominal, abs(styk - centre))
                    for nominal, centre, tolerance in _ANSI_BINS
                    if abs(styk - centre) <= tolerance]
        assert len(pasujace) == 2, (
            f"{styk:.0f} K powinno spelniac warunek dwoch klas, spelnia {len(pasujace)}"
        )
        blizsza = min(pasujace, key=lambda para: para[1])[0]
        nominal, _zgodne = classify_ansi_bin(styk, 0.0)
        assert nominal == blizsza, (
            f"{styk:.0f} K: program wybral {nominal} K, a blizszy srodek ma {blizsza} K"
        )

    nominal, _zgodne = classify_ansi_bin(4260.0, 0.0)
    assert nominal == 4500, f"4260 K powinno trafic do klasy 4500 K, trafilo do {nominal}"


def test_nominal_centres_are_classified_as_themselves() -> None:
    """Źródło dokładnie w środku przedziału należy do swojej klasy."""
    for nominal, centre, _tolerance in _ANSI_BINS:
        klasa, zgodne = classify_ansi_bin(centre, 0.0)
        assert klasa == nominal, f"{centre} K trafiło do klasy {klasa}, nie {nominal}"
        assert zgodne, f"{centre} K uznane za niezgodne mimo środka przedziału"


def test_bin_edges_are_inclusive() -> None:
    """Krańce przedziału jeszcze do niego należą, tuż za nimi już nie."""
    for nominal, centre, tolerance in _ANSI_BINS:
        for skraj in (centre - tolerance, centre + tolerance):
            _klasa, zgodne = classify_ansi_bin(skraj, 0.0)
            assert zgodne, f"{skraj:.0f} K odrzucone mimo położenia na granicy"

        daleko = centre + tolerance * 4
        _klasa, zgodne = classify_ansi_bin(daleko, 0.0)
        if daleko > _ANSI_BINS[-1][1] + _ANSI_BINS[-1][2]:
            assert not zgodne, f"{daleko:.0f} K uznane za zgodne poza wszystkimi klasami"


def test_sample_between_bins_lands_in_the_one_that_contains_it() -> None:
    """Decyduje przynależność do przedziału, nie odległość od środka.

    2876 K leży bliżej środka klasy 2700 K (2725) niż 3000 K (3045), ale mieści
    się w przedziale tej drugiej i tylko tam jest zgodne z normą. Wybieranie
    najbliższego środka dawało tu błędne „poza normą".
    """
    klasa, zgodne = classify_ansi_bin(2876.0, 0.0)
    assert klasa == 3000, f"2876 K trafiło do klasy {klasa}"
    assert zgodne, "2876 K uznane za niezgodne mimo mieszczenia się w klasie 3000 K"


def test_duv_outside_the_white_band_fails_regardless_of_temperature() -> None:
    """Temperatura w normie nie wystarcza — barwa musi leżeć przy krzywej Plancka."""
    _klasa, zgodne = classify_ansi_bin(3045.0, _ANSI_DUV_LIMIT)
    assert zgodne, "Duv równe granicy powinno jeszcze przechodzić"

    for duv in (_ANSI_DUV_LIMIT * 1.001, 0.01, -0.01):
        _klasa, zgodne = classify_ansi_bin(3045.0, duv)
        assert not zgodne, f"Duv {duv:+.4f} uznane za zgodne"


def test_missing_inputs_give_no_classification() -> None:
    assert classify_ansi_bin(None, 0.0) == (None, False)
    assert classify_ansi_bin(float("nan"), 0.0) == (None, False)

    # Bez Duv nie da się potwierdzić bieli, więc klasa owszem, zgodność nie
    klasa, zgodne = classify_ansi_bin(3045.0, None)
    assert klasa == 3000
    assert not zgodne


def test_source_far_from_every_bin_reports_the_nearest_one() -> None:
    """Poza wszystkimi przedziałami podajemy najbliższą klasę jako odniesienie."""
    klasa, zgodne = classify_ansi_bin(2000.0, 0.0)
    assert klasa == 2700, f"Najbliższą klasą dla 2000 K miała być 2700, jest {klasa}"
    assert not zgodne


def test_real_measurements_are_classified() -> None:
    """Na prawdziwych danych klasyfikacja ma działać i coś rozstrzygać."""
    from spektrometryka.analysis import compute_metrics
    from spektrometryka.parser import parse_spectrosoft_txt

    # Ścieżka względem położenia testu — bezwzględna wskazywała na jedno konkretne
    # stanowisko, więc gdziekolwiek indziej test milczkiem nic nie sprawdzał
    folder = Path(__file__).resolve().parent.parent.parent / "zestaw 1"
    if not folder.exists():
        print("POMINIETO - brak danych pomiarowych")
        return

    sklasyfikowane = 0
    for path in sorted(folder.glob("*.txt")):
        if path.name.startswith("CK"):
            continue
        metrics = compute_metrics(parse_spectrosoft_txt(path))
        if metrics.ansi_nominal_cct_K is not None:
            sklasyfikowane += 1
            assert metrics.ansi_nominal_cct_K in {n for n, _c, _t in _ANSI_BINS}

    assert sklasyfikowane >= 8, (
        f"Sklasyfikowano tylko {sklasyfikowane} próbek — klasyfikacja nie działa"
    )


def test_bin_targets_agree_with_the_standard_centre_points() -> None:
    """Sprawdzenie krzyżowe tabeli klas względem punktów środkowych z normy.

    Test spójności przedziałów wykaże, że tabela trzyma się kupy, ale nie że
    opisuje właśnie klasy ANSI — przesunięcie wszystkich wartości o sto kelwinów
    przeszłoby przez niego bez śladu. Punkt środkowy klasy wiąże tabelę
    z zewnętrznym układem odniesienia: jego chromatyczność jest znana, więc
    policzona z niej temperatura musi trafić w wartość docelową klasy.
    """
    targets = {nominal: centre for nominal, centre, _tolerance in _ANSI_BINS}

    for nominal, (x, y) in _STANDARD_CENTRE_POINTS.items():
        cct, _valid = compute_cct(x, y)
        assert cct is not None, f"Nie policzono temperatury dla klasy {nominal} K"

        difference = abs(cct - targets[nominal])
        assert difference <= _CENTRE_POINT_TOLERANCE_K, (
            f"Klasa {nominal} K: punkt środkowy normy ({x}, {y}) daje {cct:.0f} K, "
            f"a tabela w programie zakłada {targets[nominal]:.0f} K — "
            f"różnica {difference:.0f} K przekracza {_CENTRE_POINT_TOLERANCE_K:.0f} K"
        )

        # Norma umieszcza punkty środkowe na krzywej Plancka, więc ich odchylenie
        # musi wyjść zerowe. Sprawdza to przy okazji poprawność samego Duv.
        duv, _u, _v = compute_duv_and_uv(x, y)
        assert duv is not None and abs(duv) < 1e-3, (
            f"Punkt środkowy klasy {nominal} K ma Duv = {duv}, "
            "a powinien leżeć na krzywej Plancka"
        )

    # Klasa musi też sama siebie rozpoznać
    for nominal, (x, y) in _STANDARD_CENTRE_POINTS.items():
        cct, _valid = compute_cct(x, y)
        duv, _u, _v = compute_duv_and_uv(x, y)
        assigned, compliant = classify_ansi_bin(cct, duv)
        assert assigned == nominal and compliant, (
            f"Punkt środkowy klasy {nominal} K przypisano do {assigned} "
            f"(zgodny: {compliant})"
        )


def test_verdict_near_a_boundary_is_marked_as_uncertain() -> None:
    """Przy brzegu klasy werdykt nie może być podawany bez zastrzeżenia.

    Kryterium programu to prostokąt — przedział CCT i pas |Duv| — a norma
    rysuje w tym miejscu czworokąt na wykresie chromatyczności. W środku klasy
    oba opisy się pokrywają, przy brzegu rozchodzą, więc „mieści się" może tam
    być odwrotne niż wynik sprawdzenia czworokątem. Osobno nie wiadomo, czy
    norma nie przesuwa pasa Duv względem krzywej Plancka: program centruje go
    na zerze za źródłami wtórnymi, a gdyby norma go przesuwała, najbardziej
    myliłyby się właśnie próbki przy brzegu pasa.
    """
    # Środek klasy przy Duv = 0 jest rozstrzygnięty pewnie
    for _nominal, centre, _tolerance in _ANSI_BINS:
        assert not ansi_verdict_is_borderline(centre, 0.0), (
            f"{centre:.0f} K w środku klasy uznane za graniczne"
        )

    # Granica pasa Duv — z obu jego stron
    for duv in (_ANSI_DUV_LIMIT * 0.98, _ANSI_DUV_LIMIT * 1.02,
                -_ANSI_DUV_LIMIT * 0.98, -_ANSI_DUV_LIMIT * 1.02):
        assert ansi_verdict_is_borderline(_ANSI_BINS[1][1], duv), (
            f"Duv {duv:+.4f} przy samej granicy pasa nie zostało oznaczone"
        )

    # Duv w połowie pasa nie jest graniczne
    assert not ansi_verdict_is_borderline(_ANSI_BINS[1][1], _ANSI_DUV_LIMIT * 0.5), (
        "Duv w połowie pasa uznane za graniczne"
    )

    # Granica przedziału temperatury barwowej, z obu stron każdej klasy
    for _nominal, centre, tolerance in _ANSI_BINS:
        for cct in (centre - tolerance, centre + tolerance):
            assert ansi_verdict_is_borderline(cct, 0.0), (
                f"{cct:.0f} K na granicy przedziału nie zostało oznaczone"
            )

    # Brak temperatury barwowej nie jest przypadkiem granicznym, tylko brakiem
    assert not ansi_verdict_is_borderline(None, 0.0)
    assert not ansi_verdict_is_borderline(float("nan"), 0.0)

    # Brak Duv nie przeszkadza ocenić samej granicy przedziału CCT
    nominal, centre, tolerance = _ANSI_BINS[0]
    assert ansi_verdict_is_borderline(centre + tolerance, None), (
        "bez Duv granica przedziału CCT przestała być rozpoznawana"
    )


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - klasyfikacja ANSI C78.377 dziala.")
