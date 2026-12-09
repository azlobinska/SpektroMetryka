"""Liczby opisujące jedno widmo: fotometria, kolorymetria, oddawanie barw.

Dla obserwatora CIE 1931 2°: natężenie oświetlenia, skuteczność świetlna
promieniowania, stosunek skotopowy S/P, współrzędne chromatyczności xy i uv,
temperatura barwowa metodą Ohno (2013) wraz z Duv, długość fali dominująca
i czystość wzbudzenia, wskaźniki Ra i R9, Rf i Rg z TM-30-18, położenie
i szerokość połówkowa piku oraz klasa barwy według ANSI C78.377.

Wielkość, której nie można policzyć uczciwie, zostaje `None` — zamiast wartości
zastępczej, która w tabeli wygląda jak pomiar. Temperatura barwowa poza
zakresem `CCT_MIN_K`–`CCT_MAX_K` albo przy zbyt dużym |Duv| jest co prawda
podawana, ale oznaczona jako niepewna, bo dla źródeł nasyconych wychodzą z niej
wartości rzędu setek kelwinów.

Biblioteka `colour` wczytywana jest wewnątrz funkcji, nie na początku pliku:
jej tablice kolorymetryczne ładują się kilka sekund, a okno ma się pokazać od
razu. Jej brak traktowany jest jak brak danych, więc program działa dalej.
"""
from __future__ import annotations

from dataclasses import asdict, replace
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from .compare import spectrum_labels
from .conditions import read_conditions
from .models import SpectrumMetrics, SpectrumRecord
from .parser import NOTES_KEY

# Krzywa czułości oka V(λ) wg CIE 1924, tabelarycznie co 5 nm.
# Zakres 380–780 nm, poza nim zero.
_V_LAMBDA_WL = np.array([
    380, 385, 390, 395, 400, 405, 410, 415, 420, 425,
    430, 435, 440, 445, 450, 455, 460, 465, 470, 475,
    480, 485, 490, 495, 500, 505, 510, 515, 520, 525,
    530, 535, 540, 545, 550, 555, 560, 565, 570, 575,
    580, 585, 590, 595, 600, 605, 610, 615, 620, 625,
    630, 635, 640, 645, 650, 655, 660, 665, 670, 675,
    680, 685, 690, 695, 700, 705, 710, 715, 720, 725,
    730, 735, 740, 745, 750, 755, 760, 765, 770, 775, 780,
], dtype=float)

_V_LAMBDA_VAL = np.array([
    0.000039, 0.000064, 0.000120, 0.000217, 0.000396,
    0.000640, 0.001210, 0.002180, 0.004000, 0.007300,
    0.011600, 0.016840, 0.023000, 0.029800, 0.038000,
    0.048000, 0.060000, 0.074000, 0.091000, 0.112600,
    0.139020, 0.169300, 0.208020, 0.258600, 0.323000,
    0.407300, 0.503000, 0.608200, 0.710000, 0.793200,
    0.862000, 0.914900, 0.954000, 0.980300, 0.994950,
    1.000000, 0.995000, 0.978600, 0.952000, 0.915400,
    0.870000, 0.816300, 0.757000, 0.694900, 0.631000,
    0.566800, 0.503000, 0.441200, 0.381000, 0.321000,
    0.265000, 0.217000, 0.175000, 0.138200, 0.107000,
    0.081600, 0.061000, 0.044580, 0.032000, 0.023200,
    0.017000, 0.011920, 0.008210, 0.005723, 0.004102,
    0.002929, 0.002091, 0.001484, 0.001047, 0.000740,
    0.000520, 0.000361, 0.000249, 0.000172, 0.000120,
    0.000085, 0.000060, 0.000042, 0.000030, 0.000021, 0.000015,
], dtype=float)

# Stała fotometryczna: 1 W przy 555 nm daje 683 lm
_KM = 683.0

# To samo dla widzenia nocnego. Pręciki mają maksimum przy 507 nm,
# a ich skuteczność świetlną CIE 1951 podaje jako 1700 lm/W.
_KM_SCOTOPIC = 1700.0

# Punkt biały, od którego liczę λ dominującą i czystość wzbudzenia. CIE liczy
# te wielkości od bodźca achromatycznego, a dla źródeł światła przyjmuje się
# iluminant równoenergetyczny E (x = y = 1/3). Sprawdziłam to na eksporcie
# z oprogramowania przyrządu: przy D65 czystość wychodziła zawyżona
# (0,139 zamiast 0,074), a λ dominująca przesunięta o jakieś 6 nm.
_WHITE_E_x, _WHITE_E_y = 1.0 / 3.0, 1.0 / 3.0

# Największe odchylenie od krzywej Plancka, przy którym temperatura barwowa
# jeszcze coś znaczy. Wyżej barwa światła nie odpowiada już bieli o żadnej
# temperaturze i podawanie CCT tylko myli.
#
# UWAGA, tak samo jak przy tablicy klas niżej: 0,006 to wartość powszechnie
# cytowana jako tolerancja Duv z ANSI C78.377, ale tekstu normy nie udało się
# zdobyć, więc nie jest sprawdzona u źródła. Przed powołaniem się w pracy
# należy ją zweryfikować.
#
# Drugie zastrzeżenie, ważniejsze merytorycznie: 0,006 jest tolerancją
# *produktową* dla źródeł białych (ANSI C78.377, powtarzana przez ENERGY STAR),
# a nie granicą, powyżej której temperatura barwowa przestaje być policzalna.
# Granicę stosowalności samego CCT japońska norma JIS Z 8725 stawia przy
# |Duv| ≈ 0,02, a metoda Ohno (2013) podaje dokładność 1 K dla Duv od −0,03
# do 0,03. Próg przyjęty tutaj jest więc świadomie ostrzejszy: oznacza
# „to już nie jest biel w rozumieniu normy produktowej", a nie „tego nie da
# się policzyć". Dla widm z tych pomiarów wybór jest bezpieczny w jedną
# stronę — żadna próbka nie zostanie uznana za wiarygodną niesłusznie.
_DUV_LIMIT = 0.006

# Zakres, w którym w ogóle podaję temperaturę barwową jako wiarygodną. Poza nim
# wartość nadal liczę, ale oznaczam jako niepewną. Granice obejmują z zapasem
# typowe diody „daylight" 6500 K i sam iluminant D65 (6504 K), a odcinają
# wyniki, które dla źródeł nasyconych wychodzą rzędu setek albo setek tysięcy
# kelwinów — tam temperatura barwowa nie opisuje już żadnej bieli.
CCT_MIN_K = 2000.0
CCT_MAX_K = 12500.0

# Jak daleko (w przestrzeni CIE 1931 xy) może leżeć badany punkt od barwy ciała
# doskonale czarnego o wyliczonej temperaturze. Próg działa wyłącznie na drodze
# awaryjnej, czyli przy wzorze McCamy'ego — patrz `_cct_mccamy`.
#
# Wzór McCamy potrafi dla źródła nasyconego wskazać temperaturę z zupełnie
# innego miejsca krzywej: czysta czerwień 700 nm dostawała 4270 K, a Duv tego
# nie wychwytuje, bo mierzy odległość do najbliższego punktu krzywej, a nie do
# punktu o zwróconej temperaturze. Sprawdzam więc wprost, czy ciało doskonale
# czarne o tej temperaturze ma naprawdę taką barwę.
#
# Białe diody z moich pomiarów mieszczą się poniżej 0,016, promienniki Plancka
# poniżej 0,001, a źródła nasycone przekraczają 0,37. Próg leży pośrodku,
# z dużym zapasem po obu stronach.
_MAX_PLANCKIAN_DISTANCE = 0.05

# Zapas przy sprawdzaniu, czy punkt mieści się w trójkącie chromatyczności.
# Suma x + y równa jedności jest poprawna, bo odpowiada zerowej składowej z,
# ale zaokrąglenie potrafi wypchnąć ją o ułamek 10⁻¹⁶ ponad jedność. Zapas
# obejmuje tylko ten błąd numeryczny — wartości istotnie większe znaczyłyby
# ujemne z i nadal je odrzucam.
_CHROMATICITY_EDGE_TOLERANCE = 1e-9


def _integrate(y: np.ndarray, x: np.ndarray) -> float:
    trapezoid = getattr(np, "trapezoid", None)
    if trapezoid is not None:
        return float(trapezoid(y, x))
    return float(np.trapz(y, x))


def compute_fwhm(wavelength_nm: np.ndarray, value: np.ndarray) -> float | None:
    """Szerokość połówkowa piku głównego, z interpolacją zboczy.

    Mierzę szerokość spójnego obszaru wokół najwyższego maksimum: schodzę od
    szczytu w lewo i w prawo, aż sygnał spadnie poniżej połowy wysokości.

    Ma to znaczenie dla widm z kilkoma pikami, a takie są białe diody — wąski
    pik pompy niebieskiej przy 450 nm i szerokie pasmo luminoforu przy 600 nm.
    Gdybym brała skrajne przejścia przez połowę wysokości, dostałabym
    rozpiętość między pikami: w moich pomiarach 193 nm zamiast 26 nm.
    """
    if wavelength_nm.size < 2:
        return None

    peak_idx = int(np.argmax(value))
    peak = float(value[peak_idx])
    if peak <= 0:
        return None

    half = peak / 2.0

    # Spójny obszar wokół piku: pierwsze zejście poniżej połowy w każdą stronę
    left_idx = peak_idx
    while left_idx > 0 and float(value[left_idx - 1]) >= half:
        left_idx -= 1
    right_idx = peak_idx
    while right_idx < len(value) - 1 and float(value[right_idx + 1]) >= half:
        right_idx += 1

    if left_idx == right_idx:
        return None

    def _crossing(inside_idx: int, outside_idx: int) -> float:
        """Interpoluje liniowo długość fali w miejscu przejścia przez połowę."""
        v_in, v_out = float(value[inside_idx]), float(value[outside_idx])
        w_in, w_out = float(wavelength_nm[inside_idx]), float(wavelength_nm[outside_idx])
        if v_in == v_out:
            return w_in
        frac = (half - v_in) / (v_out - v_in)
        return w_in + frac * (w_out - w_in)

    wl_left = _crossing(left_idx, left_idx - 1) if left_idx > 0 else float(wavelength_nm[left_idx])
    wl_right = (
        _crossing(right_idx, right_idx + 1)
        if right_idx < len(wavelength_nm) - 1
        else float(wavelength_nm[right_idx])
    )

    return float(wl_right - wl_left)


def compute_illuminance(wavelength_nm: np.ndarray, value: np.ndarray) -> float:
    """Natężenie oświetlenia [lx] = Km · ∫ SPD(λ) · V(λ) dλ.

    SPD(λ) w mW/m²/nm to irradiancja spektralna zmierzona przez spektrometr.
    Wynik jest natężeniem oświetlenia E_v w lm/m², czyli w luksach — nie
    luminancją w cd/m². Km = 683 lm/W.
    """
    v_interp = np.interp(wavelength_nm, _V_LAMBDA_WL, _V_LAMBDA_VAL, left=0.0, right=0.0)
    integral = _integrate(value * v_interp, wavelength_nm)  # [mW/m²]
    return float(integral * _KM * 1e-3)  # mW → W: ×1e-3; [lm/m²]


@lru_cache(maxsize=2048)
def _ohno_cct_duv(chroma_x: float, chroma_y: float) -> tuple[float, float] | None:
    """Temperatura barwowa i Duv metodą Ohno (2013); None, gdy się nie udało.

    Rachunek idzie w przestrzeni CIE 1960 uv, bo tylko tam rzutowanie punktu
    na krzywą Plancka wzdłuż krzywych izotemperaturowych jest prostopadłe —
    taki był cel, dla którego ten układ powstał. Na diagramie CIE 1931 xy te
    same krzywe przecinają krzywą Plancka pod kątem zmiennym wzdłuż niej,
    więc „najbliższy punkt" mierzony w xy nie odpowiada temperaturze barwowej.

    Wynik pamiętam, bo `compute_cct` i `compute_duv_and_uv` pytają o te same
    współrzędne jedno po drugim, a metoda Ohno przeszukuje tablicę.
    """
    try:
        import colour

        uv_1960 = colour.xy_to_UCS_uv(np.array([chroma_x, chroma_y]))
        cct, duv = colour.uv_to_CCT(uv_1960, method="Ohno 2013")
        cct, duv = float(cct), float(duv)
    except Exception:
        return None
    if not (np.isfinite(cct) and np.isfinite(duv)) or cct <= 0.0:
        return None
    return cct, duv


def compute_cct(chroma_x: float, chroma_y: float) -> tuple[float | None, bool]:
    """Temperatura barwowa. Zwraca (cct_K, czy wiarygodna).

    Liczona metodą Ohno (2013) — rzutowaniem na krzywą Plancka w przestrzeni
    CIE 1960 uv. Na pomiarach z zestawów różni się od wartości producenta
    średnio o 0,8 K, podczas gdy wcześniej używany wzór McCamy'ego mylił się
    średnio o 4,8 K, a maksymalnie o 11 K.

    Wiarygodna oznacza tu tylko, że wynik mieści się w zakresie, w którym
    temperatura barwowa cokolwiek opisuje. Drugi warunek — odchylenie Duv od
    krzywej Plancka — sprawdza `compute_metrics`.
    """
    ohno = _ohno_cct_duv(chroma_x, chroma_y)
    if ohno is not None:
        cct = ohno[0]
        return cct, bool(CCT_MIN_K <= cct <= CCT_MAX_K)
    return _cct_mccamy(chroma_x, chroma_y)


def _cct_mccamy(chroma_x: float, chroma_y: float) -> tuple[float | None, bool]:
    """Droga awaryjna: wzór McCamy'ego (1992), gdy biblioteka zawiedzie.

    Przybliżenie wielomianowe zbudowane na prostych wychodzących z jednego
    punktu diagramu xy — to tylko przybliżenie krzywych izotemperaturowych,
    i to ważne jedynie w otoczeniu krzywej Plancka. Poza nim zwraca liczby
    wyglądające sensownie, więc wynik dodatkowo sprawdzam odległością od
    punktu krzywej o zwróconej temperaturze.
    """
    try:
        n = (chroma_x - 0.3320) / (chroma_y - 0.1858)
        cct = -449.0 * n ** 3 + 3525.0 * n ** 2 - 6823.3 * n + 5520.33
        if cct <= 0:
            return None, False
    except (ZeroDivisionError, OverflowError):
        # y = 0,1858 zeruje mianownik, a punkt daleko poza wykresem daje liczby
        # spoza zakresu — w obu przypadkach temperatury barwowej nie ma
        return None, False

    cct = float(cct)
    wazna = bool(CCT_MIN_K <= cct <= CCT_MAX_K)
    return cct, wazna and _cct_describes_the_colour(chroma_x, chroma_y, cct)


def _cct_describes_the_colour(chroma_x: float, chroma_y: float, cct_K: float) -> bool:
    """Czy ciało doskonale czarne o tej temperaturze ma naprawdę taką barwę?

    Zabezpieczenie drogi awaryjnej z McCamym. Przy metodzie Ohno jest zbędne,
    bo ta rzutuje punkt tam, gdzie trzeba, a odchylenie od krzywej opisuje Duv.
    """
    from .plotting import planckian_xy

    reference = planckian_xy(cct_K)
    if reference is None:
        return False

    distance = float(np.hypot(chroma_x - reference[0], chroma_y - reference[1]))
    return distance <= _MAX_PLANCKIAN_DISTANCE


def _ray_segment_intersection(
    origin: tuple[float, float],
    direction: tuple[float, float],
    seg_start: tuple[float, float],
    seg_end: tuple[float, float],
) -> tuple[float, float] | None:
    """Przecięcie półprostej `origin + t·direction` z odcinkiem.

    Zwraca (t, u) albo None, gdy przecięcia nie ma. `t` liczy się w jednostkach
    długości wektora kierunku, `u ∈ [0, 1]` wskazuje położenie na odcinku.
    """
    sx, sy = seg_end[0] - seg_start[0], seg_end[1] - seg_start[1]
    dx, dy = direction
    denom = dx * sy - dy * sx
    if abs(denom) < 1e-12:
        return None

    ax, ay = seg_start[0] - origin[0], seg_start[1] - origin[1]
    t = (ax * sy - ay * sx) / denom
    u = (ax * dy - ay * dx) / denom
    if t <= 0.0 or not (0.0 <= u <= 1.0):
        return None
    return t, u


def compute_dominant_wavelength_and_purity(
    chroma_x: float,
    chroma_y: float,
) -> tuple[float | None, float | None]:
    """Dominująca długość fali i czystość wzbudzenia na diagramie CIE 1931.

    Prowadzę prostą od punktu bieli E (1/3, 1/3) przez punkt (x, y) aż do
    brzegu wykresu chromatyczności. Czystość wzbudzenia to udział drogi
    od bieli do próbki w całej drodze od bieli do brzegu.

    Dla punktów purpurowych prosta nie trafia w kontur widmowy po tej stronie,
    tylko po przeciwnej. Zwracam wtedy komplementarną długość fali jako liczbę
    ujemną — taka jest konwencja CIE, więc −520 nm znaczy „komplementarna
    do 520 nm".

    Czystość liczę zawsze względem brzegu po stronie próbki, a dla purpury tym
    brzegiem jest linia purpur, czyli odcinek łączący końce konturu — nie kontur
    po drugiej stronie. Kiedy odnosiłam ją do przeciwnej strony, wynik mylił się
    nawet o 59%: dla xy = 0,40/0,20 wychodziło 0,266 zamiast 0,646. Najgorsze,
    że wartość nadal mieściła się w przedziale [0, 1] i żadna kontrola tego nie
    łapała.

    Zwraca (długość fali dominującej, czystość w zakresie 0–1).
    """
    try:
        import colour
        cmfs = colour.MSDS_CMFS["CIE 1931 2 Degree Standard Observer"]
        wl_arr = cmfs.wavelengths
        xyz = cmfs.values
        total = xyz.sum(axis=1)
        locus_x = np.where(total > 0, xyz[:, 0] / total, 0.0)
        locus_y = np.where(total > 0, xyz[:, 1] / total, 0.0)

        white = (_WHITE_E_x, _WHITE_E_y)
        dx, dy = chroma_x - white[0], chroma_y - white[1]
        if abs(dx) < 1e-10 and abs(dy) < 1e-10:
            return None, None

        def _find_locus_intersection(sign: float) -> tuple[float | None, float | None]:
            """Szuka przecięcia prostej z konturem widmowym w danym kierunku."""
            direction = (sign * dx, sign * dy)
            best_t: float | None = None
            best_wl: float | None = None
            for i in range(len(locus_x) - 1):
                hit = _ray_segment_intersection(
                    white, direction,
                    (float(locus_x[i]), float(locus_y[i])),
                    (float(locus_x[i + 1]), float(locus_y[i + 1])),
                )
                if hit is None:
                    continue
                t, u = hit
                if best_t is None or abs(t - 1.0) < abs(best_t - 1.0):
                    best_t = t
                    best_wl = float(wl_arr[i] + u * (wl_arr[i + 1] - wl_arr[i]))
            return best_t, best_wl

        boundary_t, best_wl = _find_locus_intersection(sign=1.0)
        is_complementary = False

        if best_wl is None:
            # Punkt purpurowy. Długość fali biorę z przeciwnej strony konturu,
            # jako komplementarną, ale czystość z linii purpur — to ona jest
            # brzegiem wykresu po stronie próbki.
            _, best_wl = _find_locus_intersection(sign=-1.0)
            if best_wl is None:
                return None, None
            is_complementary = True

            purple = _ray_segment_intersection(
                white, (dx, dy),
                (float(locus_x[0]), float(locus_y[0])),
                (float(locus_x[-1]), float(locus_y[-1])),
            )
            boundary_t = purple[0] if purple is not None else None

        # Czystość to udział drogi od punktu achromatycznego do brzegu wykresu,
        # czyli odwrotność parametru przecięcia.
        purity = 1.0 / boundary_t if boundary_t is not None and boundary_t > 0 else None

        # Z definicji czystość mieści się w przedziale [0, 1]. Wyjście poza niego
        # oznacza, że punkt leży poza wykresem chromatyczności i wynik nie ma sensu.
        if purity is not None and not (0.0 <= purity <= 1.0 + 1e-6):
            return None, None

        # Konwencja: wartość ujemna = komplementarna dominująca długość fali
        return (-best_wl if is_complementary else best_wl), purity

    except Exception:
        return None, None


def compute_negative_area_ratio(
    wavelength_nm: np.ndarray,
    value: np.ndarray,
) -> float | None:
    """O jaki ułamek część ujemna zaniża całkę widmową.

    Zwraca ∫max(−S,0)dλ / ∫S dλ, czyli tyle, o ile wzrosłaby całka po
    wyzerowaniu odczytów ujemnych. Sam udział takich odczytów tego nie mówi:
    przesunięcie zera dotyczy obszaru poza pasmem emisji, gdzie sygnał i tak
    jest bliski zeru, więc wiele punktów poniżej zera może nic nie znaczyć.
    Na 55 pomiarach z moich zestawów udział odczytów ujemnych dochodzi do 36,6%,
    a zaniżenie całki do 10,26% — ale jedno nie przekłada się wprost na drugie:
    25% ujemnych próbek dawało 1,9%, a 34% już 6,4%. Próg 2% przekracza udział
    w 52 pomiarach na 55, a samo zaniżenie w 30; nie ma wśród nich pomiaru
    o małym udziale i dużym zaniżeniu, więc ostrzeżenie oparte na udziale
    niczego nie przepuszcza.
    """
    if value.size == 0:
        return None

    signed = _integrate(value, wavelength_nm)
    if signed <= 0:
        return None

    below_zero = _integrate(np.clip(-value, 0.0, None), wavelength_nm)
    return float(below_zero / signed)


def compute_centroid_wavelength(wavelength_nm: np.ndarray, value: np.ndarray) -> float | None:
    """Środek ciężkości widma: ∫λ·SPD(λ)dλ / ∫SPD(λ)dλ.

    W przeciwieństwie do długości fali piku bierze pod uwagę cały rozkład, więc
    lepiej opisuje widma szerokie i niesymetryczne.

    Całkuję surowe odczyty, razem z ujemnymi. Gdybym je zerowała, zostałaby sama
    dodatnia połowa szumu detektora i wynik wychodziłby systematycznie za wysoko
    — w moich pomiarach nawet o 6 nm.
    """
    denominator = _integrate(value, wavelength_nm)
    if denominator <= 0:
        return None
    return float(_integrate(wavelength_nm * value, wavelength_nm) / denominator)


def _build_spectral_distribution(record: SpectrumRecord):
    """Widmo przeliczone na siatkę 1 nm w zakresie widzialnym — dla biblioteki colour.

    Import stoi tu bez zabezpieczenia, bo oba miejsca, które wołają tę funkcję,
    robią to wewnątrz `try` i brak biblioteki zamieniają na brak wyniku. Kto
    zawoła ją skądinąd, musi zrobić tak samo — inaczej brak `colour` przestanie
    być brakiem danych, a stanie się wywrotką programu.
    """
    import colour

    grid = np.arange(380, 781, 1, dtype=float)
    # Ręczna interpolacja numpy — unika zależności od SciPy w colour.align()
    values = np.interp(grid, record.wavelength_nm, record.value, left=0.0, right=0.0)
    return colour.SpectralDistribution(
        {float(w): float(v) for w, v in zip(grid, values)},
        name=record.sample_name,
    )


def compute_duv_and_uv(
    chroma_x: float,
    chroma_y: float,
) -> tuple[float | None, float | None, float | None]:
    """Duv oraz współrzędne CIE 1976 UCS (u', v').

    Duv to odległość punktu od krzywej Plancka, mierzona w przestrzeni
    CIE 1960 uv metodą Ohno (2013). Dodatnia znaczy powyżej krzywej, czyli
    odcień zielonkawy, ujemna poniżej — różowawy.

    Sama temperatura barwowa nie opisuje barwy światła do końca. Przy |Duv|
    powyżej mniej więcej 0,006 źródło widocznie odchodzi od bieli o danej
    temperaturze.

    Zwraca (duv, u', v').
    """
    ohno = _ohno_cct_duv(chroma_x, chroma_y)
    try:
        import colour

        uv_1960 = colour.xy_to_UCS_uv(np.array([chroma_x, chroma_y]))
        # CIE 1976: u' = u, v' = 1.5 v
        u_prime, v_prime = float(uv_1960[0]), float(1.5 * uv_1960[1])
    except Exception:
        return None, None, None
    return (ohno[1] if ohno is not None else None), u_prime, v_prime


def _finite_or_none(value: object) -> float | None:
    number = float(value)
    return number if np.isfinite(number) else None


def _colour_rendering_all(
    record: SpectrumRecord,
) -> tuple[float | None, dict[int, float | None]]:
    """Ra i wszystkie wskaźniki szczegółowe z jednego rachunku.

    Wskaźnik oddawania barw liczy się najdłużej z całej analizy. Ra i R1–R14
    wychodzą z tego samego rachunku, więc wołanie go dwa razy podwajało koszt
    i nic nie dawało.
    """
    empty: dict[int, float | None] = {index: None for index in range(1, 16)}
    try:
        import colour

        result = colour.colour_rendering_index(
            _build_spectral_distribution(record), additional_data=True
        )
    except Exception:
        return None, empty

    for index in empty:
        sample = result.Q_as.get(index)
        if sample is not None:
            empty[index] = _finite_or_none(sample.Q_a)
    return _finite_or_none(result.Q_a), empty


# Nominalne temperatury barwowe wg ANSI C78.377 wraz z dopuszczalnym odchyleniem.
# Wartości środkowe nie są równe nazwie klasy: klasa 2700 K ma środek 2725 K,
# bo przedziały ustawiono tak, żeby przylegały do siebie bez luk.
#
# UWAGA: tabelę należy zweryfikować z tekstem normy przed powołaniem się na nią
# w pracy. Została wpisana z powszechnie cytowanych wartości, nie z dokumentu.
#
# Niepełna także co do zakresu: wydanie z 2015 roku dodało klasy 2200 i 2500 K,
# a wydanie z 2024 — 1800 i 2000 K. Program obsługuje osiem klas wymienionych
# niżej, więc źródło o barwie cieplejszej niż 2700 K nie dostanie klasy.
_ANSI_BINS: tuple[tuple[int, float, float], ...] = (
    (2700, 2725.0, 145.0),
    (3000, 3045.0, 175.0),
    (3500, 3465.0, 245.0),
    (4000, 3985.0, 275.0),
    (4500, 4503.0, 243.0),
    (5000, 5029.0, 283.0),
    (5700, 5667.0, 355.0),
    (6500, 6532.0, 510.0),
)

# Dopuszczalne odchylenie od krzywej Plancka: poza tym pasem barwa światła
# przestaje być biała — wpada w zieleń albo w purpurę. To ta sama tolerancja
# co przy ocenie samego CCT, więc bierze ją z `_DUV_LIMIT`, a nie z własnego
# wpisu: ta liczba leżała dotąd w trzech miejscach (tu, tam i w `reporting`),
# a poprawienie jednego zostawiłoby dwa pozostałe po staremu. Nazwa zostaje,
# bo w miejscu użycia czyta się jaśniej niż sam `_DUV_LIMIT`.
_ANSI_DUV_LIMIT = _DUV_LIMIT


def classify_ansi_bin(
    cct_K: float | None,
    duv: float | None,
) -> tuple[int | None, bool]:
    """Przypisuje źródło do klasy ANSI C78.377 i ocenia zgodność z normą.

    Zwraca (nominalną temperaturę barwową, czy mieści się w normie). Klasę
    podaję też wtedy, gdy próbka wypada poza tolerancję — wskazuję wtedy
    najbliższą nominalną temperaturę, żeby było widać, jak daleko jej do niej.

    Kryterium jest uproszczone względem normy. Norma wyznacza dla każdej klasy
    czworokąt w przestrzeni CIE 1931 xy, a ja sprawdzam przedział temperatury
    barwowej i pas |Duv| ≤ 0,006, czyli prostokąt w innym układzie współrzędnych.
    Oba kryteria pokrywają się w środku klasy i rozchodzą przy jej narożnikach,
    więc dla próbek leżących na granicy rozstrzygnięcie może się różnić od
    wyniku sprawdzenia czworokątem.

    Przedziały sąsiednich klas stykają się: koniec jednego jest początkiem
    następnego. Temperatura wypadająca dokładnie na styku spełnia więc warunek
    obu klas — jest siedem takich punktów (2870, 3220, 3710, 4260, 4746, 5312
    i 6022 K). Rozstrzyga wtedy odległość od środka klasy, bo tolerancje nie są
    symetryczne: 4260 K trafia do klasy 4500 K (odległość 243 K), a nie 4000 K
    (275 K), natomiast pozostałe sześć styków wypada do klasy niższej. Reguła
    jest deterministyczna, ale to wybór programu, nie zapis normy — dla próbki
    leżącej na styku wyniku nie należy podawać bez tego zastrzeżenia.
    """
    if cct_K is None or not np.isfinite(cct_K):
        return None, False

    within_duv = duv is not None and np.isfinite(duv) and abs(duv) <= _ANSI_DUV_LIMIT

    # Najpierw szukam klasy, której przedział faktycznie obejmuje temperaturę.
    # Wybieranie samego najbliższego środka myliło się przy granicach: 2876 K
    # leży bliżej środka klasy 2700 K (2725) niż 3000 K (3045), a mimo to mieści
    # się w przedziale tej drugiej i tylko tam jest zgodne z normą.
    containing = [
        (nominal, abs(cct_K - centre))
        for nominal, centre, tolerance in _ANSI_BINS
        if abs(cct_K - centre) <= tolerance
    ]
    if containing:
        nominal = min(containing, key=lambda pair: pair[1])[0]
        return nominal, bool(within_duv)

    # Poza wszystkimi przedziałami podaję najbliższą klasę jako punkt
    # odniesienia — widać wtedy, jak daleko próbce do najbliższej nominalnej
    nearest = min(_ANSI_BINS, key=lambda entry: abs(cct_K - entry[1]))
    return nearest[0], False


# Ile brakuje do granicy, żeby rozstrzygnięcie uznać za niepewne. Ułamek
# tolerancji klasy i ułamek pasa Duv — nasz wybór, nie zapis normy.
_ANSI_BORDERLINE_MARGIN = 0.1


def ansi_verdict_is_borderline(cct_K: float | None, duv: float | None) -> bool:
    """Czy rozstrzygnięcie ANSI wypadło tak blisko granicy, że nie wolno mu wierzyć.

    Kryterium programu to prostokąt: przedział temperatury barwowej i pas
    |Duv| ≤ 0,006. Norma rysuje w tym miejscu czworokąt na wykresie
    chromatyczności. Oba opisy pokrywają się w środku klasy i rozchodzą przy
    jej brzegach, więc tam, gdzie próbka leży blisko granicy, nasze „mieści
    się" albo „nie mieści się" może być odwrotne niż wynik sprawdzenia
    czworokątem.

    Osobne zastrzeżenie dotyczy samego pasa Duv. Program centruje go na zerze,
    bo tak podają źródła wtórne, ale tekstu normy nie udało się zdobyć i nie
    wiadomo, czy norma nie przesuwa go względem krzywej Plancka. Gdyby
    przesuwała, najbardziej myliłyby się właśnie próbki przy brzegu pasa.

    Dlatego próbki leżące w pobliżu którejkolwiek granicy oznaczam jako
    rozstrzygnięte niepewnie, zamiast podawać werdykt bez zastrzeżenia.
    """
    if cct_K is None or not np.isfinite(cct_K):
        return False
    if duv is not None and np.isfinite(duv):
        margines_duv = _ANSI_DUV_LIMIT * _ANSI_BORDERLINE_MARGIN
        if abs(abs(duv) - _ANSI_DUV_LIMIT) <= margines_duv:
            return True
    for _nominal, centre, tolerance in _ANSI_BINS:
        if abs(abs(cct_K - centre) - tolerance) <= tolerance * _ANSI_BORDERLINE_MARGIN:
            return True
    return False


def compute_scotopic_ratio(record: SpectrumRecord) -> tuple[float | None, float | None]:
    """Natężenie skotopowe [lm/m²] oraz stosunek skotopowo-fotopowy S/P.

    Nocą widzimy pręcikami, a ich czułość jest przesunięta w stronę błękitu
    względem widzenia dziennego. Iloraz obu natężeń mówi, o ile lepiej źródło
    oświetla przy małej luminancji. Liczy się to przy oświetleniu drogowym,
    gdzie wzrok pracuje w zakresie mezopowym.

    Zwraca (natężenie skotopowe, S/P).
    """
    try:
        import colour

        efficiency = colour.SDS_LEFS["CIE 1951 Scotopic Standard Observer"]
        curve = np.interp(
            record.wavelength_nm,
            efficiency.wavelengths, efficiency.values,
            left=0.0, right=0.0,
        )
    except Exception:
        return None, None

    integral = _integrate(record.value * curve, record.wavelength_nm)  # [mW/m²]
    scotopic_lux = float(integral * _KM_SCOTOPIC * 1e-3)

    photopic_lux = compute_illuminance(record.wavelength_nm, record.value)
    if photopic_lux <= 0:
        return _finite_or_none(scotopic_lux), None
    return _finite_or_none(scotopic_lux), _finite_or_none(scotopic_lux / photopic_lux)


def compute_tm30(record: SpectrumRecord) -> tuple[float | None, float | None]:
    """Wskaźniki wierności Rf i nasycenia Rg wg ANSI/IES TM-30-18.

    Nowsza metoda oceny oddawania barw. Zamiast ośmiu barw pastelowych bierze
    99 próbek z całego zakresu odcieni i nasyceń. Rf odpowiada Ra, a Rg mówi,
    czy źródło barwy wzmacnia (powyżej 100), czy wygasza (poniżej). Tego CRI
    nie mierzy wcale.

    Zwraca (Rf, Rg).
    """
    try:
        from colour.quality import colour_fidelity_index_ANSIIESTM3018

        result = colour_fidelity_index_ANSIIESTM3018(
            _build_spectral_distribution(record), additional_data=True
        )
        return _finite_or_none(result.R_f), _finite_or_none(result.R_g)
    except Exception:
        return None, None


def _compute_chromaticity_xy(record: SpectrumRecord) -> tuple[float | None, float | None, bool]:
    try:
        import colour
    except Exception:
        return None, None, False

    try:
        wl_grid = np.arange(380, 781, 1, dtype=float)
        # ręczna interpolacja numpy — unika zależności od SciPy w colour.align()
        values_interp = np.interp(wl_grid, record.wavelength_nm, record.value, left=0.0, right=0.0)
        spectral_data = {float(wl): float(v) for wl, v in zip(wl_grid, values_interp)}
        sd = colour.SpectralDistribution(spectral_data, name=record.sample_name)
        cmfs = colour.MSDS_CMFS["CIE 1931 2 Degree Standard Observer"]
        xyz = colour.sd_to_XYZ(sd, cmfs=cmfs)

        # Dla widma bez sygnału składowe trójchromatyczne są zerowe, a przeliczenie
        # na współrzędne zwraca (0, 0) zamiast zgłosić błąd. Taki punkt leży poza
        # wykresem chromatyczności i wszystkie wielkości z niego wyprowadzone —
        # temperatura barwowa, czystość, wskaźnik oddawania barw — byłyby fikcją.
        if not np.isfinite(xyz).all() or float(np.sum(xyz)) <= 0.0:
            return None, None, False

        xy = colour.XYZ_to_xy(xyz)
        chroma_x, chroma_y = float(xy[0]), float(xy[1])

        # Punkt musi leżeć w trójkącie współrzędnych chromatycznych. Brzeg do
        # niego należy: z definicji x + y + z = 1, więc x + y = 1 oznacza po
        # prostu zerową składową z. Tak wypada każde światło o długości fali
        # powyżej mniej więcej 645 nm — czerwień, dla której czułość z(λ) już
        # zanikła. Warunek ostry (x + y < 1) odrzucał takie źródła w całości:
        # bez chromatyczności nie powstawała ani temperatura barwowa, ani
        # wskaźnik oddawania barw, ani długość fali dominującej. Co gorsza
        # rozstrzygało o tym zaokrąglenie — 680 nm przechodziło, bo suma
        # wypadała o 10⁻¹⁶ poniżej jedności, a 650 nm nie.
        if not (chroma_x > 0.0 and chroma_y > 0.0
                and chroma_x + chroma_y <= 1.0 + _CHROMATICITY_EDGE_TOLERANCE):
            return None, None, False

        return chroma_x, chroma_y, True
    except Exception:
        return None, None, False


def compute_metrics(record: SpectrumRecord) -> SpectrumMetrics:
    """Wszystkie parametry opisujące jedno widmo.

    Przynależność do zestawu biorę z nazwy folderu, w którym leży plik — tak
    samo jak przy uśrednianiu widm na wykresach. Wcześniej wyznaczałam ją
    względem wspólnego katalogu nadrzędnego i przy ścieżkach bezwzględnych
    wszystkie pomiary dostawały tę samą, przypadkową nazwę.

    Widmo znormalizowane wraca tu do skali pomiaru. Normalizacja dzieli widmo
    przez stałą, więc natężenie oświetlenia, całka i wartość piku przestałyby
    być wielkościami fotometrycznymi — ta sama lampa dawała 344,52 lx bez
    przetwarzania i 0,29 „lx" po normalizacji do pola, przy niezmienionym
    nagłówku kolumny. Normalizacja służy porównaniu kształtów, a nie zmianie
    pomiaru, więc liczby fotometryczne biorę sprzed niej. Barwa, temperatura
    barwowa i wskaźniki oddawania barw i tak nie zależą od skali, więc wynik
    jest dla nich identyczny.
    """
    if record.normalization_divisor:
        record = replace(record, value=record.value * record.normalization_divisor)

    peak_idx = int(np.argmax(record.value))
    peak_wavelength_nm = float(record.wavelength_nm[peak_idx])
    peak_value = float(record.value[peak_idx])

    integrated = _integrate(record.value, record.wavelength_nm)
    fwhm = compute_fwhm(record.wavelength_nm, record.value)
    luminance = compute_illuminance(record.wavelength_nm, record.value)

    chroma_x, chroma_y, chroma_valid = _compute_chromaticity_xy(record)

    cct_K: float | None = None
    cct_valid = False
    dominant_wavelength_nm: float | None = None
    purity: float | None = None
    duv: float | None = None
    cie1976_u: float | None = None
    cie1976_v: float | None = None
    cri_ra: float | None = None
    cri_r9: float | None = None
    tm30_rf: float | None = None
    tm30_rg: float | None = None
    special: dict[int, float | None] = {index: None for index in range(1, 16)}

    # Natężenie skotopowe zależy tylko od widma, więc liczę je niezależnie od
    # tego, czy udało się wyznaczyć chromatyczność
    scotopic_lux, scotopic_ratio = compute_scotopic_ratio(record)

    # Skuteczność świetlna promieniowania: strumień świetlny na wat mocy
    # promieniowania. Dzielę natężenie oświetlenia [lx = lm/m²] przez moc
    # promieniowania w watach na metr kwadratowy — jednostki powierzchni się
    # skracają i zostaje lm/W. Mocy biorę moduł, tak samo jak przy normalizacji
    # do pola: ujemny szum poza pasmem emisji zaniżałby mianownik i zawyżał
    # wynik. Przy mocy zerowej albo ujemnym natężeniu wielkość nie ma sensu.
    #
    # Nie jest to zapis wprost z definicji, która zakłada widmo nieujemne:
    # moduł dolicza do mianownika część ujemną jako moc, której nie ma.
    # Wybór ma wymierny koszt — na 55 pomiarach tej pracy zerowanie części
    # ujemnej daje wynik inny średnio o 2,1% (najwyżej 9,3%), a całka ze
    # znakiem o 4,4% (najwyżej 20,5%). Po odjęciu tła różnice spadają do
    # 1,0% i 2,0%, więc właściwym lekarstwem jest korekta tła, a nie wybór
    # mianownika.
    moc_promieniowania_w = _integrate(np.abs(record.value), record.wavelength_nm) * 1e-3
    luminous_efficacy = (
        _finite_or_none(luminance / moc_promieniowania_w)
        if moc_promieniowania_w > 0 and luminance >= 0 else None
    )

    # Okoliczności pomiaru z nagłówka pliku. Nie wchodzą do żadnego rachunku —
    # przechodzą do wyniku, żeby dało się ocenić, czy pomiary wolno porównywać.
    conditions = read_conditions(record)

    if chroma_valid and chroma_x is not None and chroma_y is not None:
        cct_K, cct_valid = compute_cct(chroma_x, chroma_y)
        dominant_wavelength_nm, purity = compute_dominant_wavelength_and_purity(chroma_x, chroma_y)
        duv, cie1976_u, cie1976_v = compute_duv_and_uv(chroma_x, chroma_y)
        # Jeden przebieg na wszystkie wskaźniki CIE 13.3 — patrz _colour_rendering_all
        cri_ra, special = _colour_rendering_all(record)
        cri_r9 = special[9]
        tm30_rf, tm30_rg = compute_tm30(record)

        # Sam zakres temperatur nie wystarcza. Temperatura barwowa opisuje
        # barwę tylko wtedy, gdy punkt leży blisko krzywej Plancka — dla
        # źródła wyraźnie od niej odchylonego podawanie CCT wprowadza w błąd.
        # Odległość mierzy Duv, w tej samej przestrzeni uv, w której liczona
        # jest sama temperatura.
        if duv is not None and abs(duv) > _DUV_LIMIT:
            cct_valid = False

    # Klasyfikacja opiera się na temperaturze barwowej, więc dopiero po jej
    # sprawdzeniu — i tylko wtedy, gdy w ogóle opisuje ona barwę źródła
    ansi_nominal, ansi_compliant = classify_ansi_bin(
        cct_K if cct_valid else None, duv
    )

    return SpectrumMetrics(
        file_path=str(record.file_path),
        sample_name=record.sample_name,
        set_name=record.file_path.parent.name,
        min_wavelength_nm=float(record.wavelength_nm.min()),
        max_wavelength_nm=float(record.wavelength_nm.max()),
        peak_wavelength_nm=peak_wavelength_nm,
        peak_value=peak_value,
        integrated_value=integrated,
        fwhm_nm=fwhm,
        chroma_x=chroma_x,
        chroma_y=chroma_y,
        chroma_valid=chroma_valid,
        cct_K=cct_K,
        cct_valid=cct_valid,
        illuminance_lux=luminance,
        dominant_wavelength_nm=dominant_wavelength_nm,
        purity=purity,
        duv=duv,
        cri_ra=cri_ra,
        cri_r9=cri_r9,
        tm30_rf=tm30_rf,
        tm30_rg=tm30_rg,
        centroid_wavelength_nm=compute_centroid_wavelength(record.wavelength_nm, record.value),
        cie1976_u=cie1976_u,
        cie1976_v=cie1976_v,
        min_value=float(np.min(record.value)) if record.value.size else None,
        negative_share=(
            float(np.count_nonzero(record.value < 0.0) / record.value.size)
            if record.value.size else None
        ),
        negative_area_ratio=compute_negative_area_ratio(record.wavelength_nm, record.value),
        cri_r1=special[1], cri_r2=special[2], cri_r3=special[3], cri_r4=special[4],
        cri_r5=special[5], cri_r6=special[6], cri_r7=special[7], cri_r8=special[8],
        cri_r10=special[10], cri_r11=special[11], cri_r12=special[12],
        cri_r13=special[13], cri_r14=special[14],
        ansi_nominal_cct_K=ansi_nominal,
        ansi_compliant=ansi_compliant,
        scotopic_lux=scotopic_lux,
        scotopic_photopic_ratio=scotopic_ratio,
        luminous_efficacy_lm_per_w=luminous_efficacy,
        parser_notes=record.metadata.get(NOTES_KEY) or None,
        # Warunki pomiaru z nagłówka. Stoją w tym samym wierszu co wyniki, żeby
        # dały się z nimi zestawić bez łączenia dwóch plików. Daty zapisuję
        # tekstem w ISO, bo tak przechodzą przez CSV i JSON bez straty.
        measured_at=conditions.measured_at.isoformat() if conditions.measured_at else None,
        device_type=conditions.device_type,
        device_serial=conditions.device_serial,
        calibrated_at=conditions.calibrated_at.isoformat() if conditions.calibrated_at else None,
        calibration_age_days=conditions.calibration_age_days,
        detector_temperature_C=conditions.detector_temperature_C,
        integration_time_s=conditions.integration_time_s,
        signal_level_pct=conditions.signal_level_pct,
        repeat_count=conditions.repeat_count,
    )


def metrics_to_dataframe(metrics: list[SpectrumMetrics]) -> pd.DataFrame:
    rows = [asdict(m) for m in metrics]
    return pd.DataFrame(rows)


# Wielkości w statystyce zestawu: (kolumna metryk, miejsca po przecinku, klucz
# nagłówka). Nagłówki te same co w tabelach metryk w oknie i w raporcie.
SET_STATISTICS = (
    ("illuminance_lux", 1, "col_luminance"),
    ("integrated_value", 1, "col_integrated"),
    ("cct_K", 0, "col_cct"),
    ("duv", 4, "rep_col_duv"),
    ("peak_wavelength_nm", 1, "col_peak_nm"),
    ("fwhm_nm", 1, "col_fwhm"),
    ("cri_ra", 1, "rep_col_ra"),
    ("cri_r9", 1, "rep_col_r9"),
    ("tm30_rf", 1, "rep_col_rf"),
    ("tm30_rg", 1, "rep_col_rg"),
    # Skuteczność świetlna promieniowania jest cechą widma, więc jej rozrzut
    # w zestawie mówi o powtarzalności samego źródła, a nie o tym, jak mocno
    # świeciło przy kolejnych pomiarach
    ("luminous_efficacy_lm_per_w", 0, "rep_col_ler"),
)


# Wskaźniki oddawania barw odpadają ze średniej zestawu na tej samej zasadzie
# co temperatura barwowa: porównują źródło ze wzorcem dobieranym wyłącznie po
# niej, więc gdy ona nie opisuje barwy, nie ma czego uśredniać. Bez tego jedna
# próbka odstająca wnosiła do średniej liczbę bez sensu fizycznego — dla
# nasyconej czerwieni Ra wychodzi −39,6.
_RENDERING_COLUMNS = ("cri_ra", "cri_r9", "tm30_rf", "tm30_rg")


def set_statistics(metrics: list[SpectrumMetrics]) -> pd.DataFrame:
    """Średnia i odchylenie standardowe metryk osobno dla każdego zestawu.

    Zestaw to folder pliku, tak jak na wykresie widm średnich. Wyniki pracy
    podaje się zwykle jako średnią z kilku pomiarów tej samej próbki
    z odchyleniem — raport pokazywał tylko zakresy dla wszystkich widm naraz.

    Odchylenie jest z próby (n − 1): pomiary w folderze to próbka z serii,
    a nie cała populacja. Przy jednej wartości zostaje puste. Kolumna
    `<wielkość>_n` mówi, z ilu wartości policzono statystykę — nie każde widmo
    ma każdą metrykę, a CCT oraz wskaźniki oddawania barw biorę tylko z próbek,
    dla których temperatura barwowa ma sens (te same, które w tabelach stoją
    bez gwiazdki). Foldery o tej samej nazwie w różnych miejscach dostają
    nazwę z folderem nadrzędnym, zamiast zlewać się w jeden zestaw.
    """
    grupy: dict[str, list[SpectrumMetrics]] = {}
    for metryka in metrics:
        grupy.setdefault(str(Path(metryka.file_path).parent), []).append(metryka)
    nazwy = [Path(folder).name for folder in grupy]
    powtorzone = {nazwa for nazwa in nazwy if nazwy.count(nazwa) > 1}

    wiersze: list[dict[str, object]] = []
    for (folder, grupa), nazwa in zip(grupy.items(), nazwy):
        wiersz: dict[str, object] = {
            "set_name": f"{Path(folder).parent.name}/{nazwa}" if nazwa in powtorzone else nazwa,
            "n": len(grupa),
        }
        for kolumna, _miejsca, _naglowek in SET_STATISTICS:
            wartosci = [
                float(getattr(m, kolumna)) for m in grupa
                if getattr(m, kolumna) is not None and np.isfinite(getattr(m, kolumna))
                and (kolumna != "cct_K" or m.cct_valid)
                and (kolumna not in _RENDERING_COLUMNS or m.rendering_valid)
            ]
            wiersz[f"{kolumna}_mean"] = float(np.mean(wartosci)) if wartosci else np.nan
            wiersz[f"{kolumna}_sd"] = float(np.std(wartosci, ddof=1)) if len(wartosci) >= 2 else np.nan
            wiersz[f"{kolumna}_n"] = len(wartosci)
        wiersze.append(wiersz)
    return pd.DataFrame(wiersze)


def format_mean_sd(mean: float | None, sd: float | None, digits: int, empty: str = "–") -> str:
    """„średnia ± odchylenie", sama średnia przy jednej wartości, `empty` bez wartości."""
    if mean is None or not np.isfinite(mean):
        return empty
    if sd is None or not np.isfinite(sd):
        return f"{mean:.{digits}f}"
    return f"{mean:.{digits}f} ± {sd:.{digits}f}"


def spectra_to_matrix(records: list[SpectrumRecord]) -> pd.DataFrame:
    """Macierz widm na wspólnej siatce — zakres = przecięcie zakresów wszystkich widm.

    Używa przecięcia (nie unii) zakresów, żeby unikać ekstrapolacji poza zakres
    pomiarowy poszczególnych widm.
    """
    wl_min = max(float(r.wavelength_nm.min()) for r in records)
    wl_max = min(float(r.wavelength_nm.max()) for r in records)
    if wl_min >= wl_max:
        # Brak wspólnego zakresu — fallback na unię bez ekstrapolacji
        wl_min = min(float(r.wavelength_nm.min()) for r in records)
        wl_max = max(float(r.wavelength_nm.max()) for r in records)
    all_wavelengths = sorted({
        float(w) for r in records
        for w in r.wavelength_nm.tolist()
        if wl_min <= float(w) <= wl_max
    })
    matrix = pd.DataFrame(index=all_wavelengths)

    # Kolumny nazywamy tak samo jak porównanie par i macierz odległości. Sama
    # nazwa pliku nie wystarcza: przy pomiarach organizowanych partiami ten sam
    # `probka.txt` leży w kilku folderach, a wtedy drugie widmo nadpisywało
    # kolumnę pierwszego i po cichu znikało z pliku — mimo że w
    # `summary_metrics.csv` nadal miało własny wiersz.
    for record, key in zip(records, spectrum_labels(records)):
        series = pd.Series(record.value, index=record.wavelength_nm)
        # `limit_area="inside"` wypełnia wyłącznie luki otoczone pomiarami z obu
        # stron. Bez niego `interpolate` przedłuża ostatni odczyt poza koniec
        # widma: przy rozłącznych zakresach widmo kończące się na 600 nm
        # dostawało tę samą wartość aż do 900 nm, bez żadnego sygnału, że jest
        # to liczba zmyślona. Poza zmierzonym zakresem zostaje pusto.
        matrix[key] = series.reindex(all_wavelengths).interpolate(
            method="index", limit_area="inside"
        )

    matrix.index.name = "wavelength_nm"
    return matrix


def status_to_dataframe(records: list[SpectrumRecord]) -> pd.DataFrame:
    rows: list[dict[str, str]] = []

    for record in records:
        row: dict[str, str] = {
            "file_path": str(record.file_path),
            "sample_name": record.sample_name,
        }
        for key, value in record.status.items():
            row[f"status_{key}"] = value
        rows.append(row)

    return pd.DataFrame(rows)
