"""Wspólne prymitywy rysunkowe używane przez GUI i eksport wykresów do plików.

Wydzielone z `gui.py`, żeby wykresy zapisywane na dysk wyglądały tak samo jak te
prezentowane w aplikacji — wcześniej były to dwie niezależne implementacje.
"""
from __future__ import annotations

import contextlib
import functools
import math
import threading

import matplotlib
import numpy as np
from matplotlib import font_manager
from matplotlib.collections import PathCollection
from matplotlib.colors import is_color_like
from matplotlib.text import Text
from matplotlib.transforms import Bbox

from .i18n import t
from matplotlib.backends import backend_agg as _backend_agg
from matplotlib.ft2font import LoadFlags as _LoadFlags


def _bez_bitmap(pierwotna):
    def flagi():
        return pierwotna() | _LoadFlags.NO_BITMAP
    flagi._bez_bitmap = True
    return flagi


# Kroje ClearType (Calibri, Cambria) mają wbudowane bitmapy małych rozmiarów.
# Agg brał je zamiast obrysów i prawie nic z nich nie rysował — z tytułu
# „Podgląd widm" zostawało w oknie samo „ą", jedyna litera bez takiej bitmapy.
# Przy 300 dpi problemu nie było, bo bitmapy są tylko dla małych rozmiarów.
# Pozostałe kroje z listy bitmap nie mają, więc rysują się tak samo jak dotąd.
if not getattr(_backend_agg.get_hinting_flag, "_bez_bitmap", False):
    _backend_agg.get_hinting_flag = _bez_bitmap(_backend_agg.get_hinting_flag)

# Wielkość czcionki na wykresach — wybór użytkownika w ustawieniach, w punktach.
# 10 pt to pismo, pod które dobrane są wszystkie wykresy: opis osi ma wtedy
# 10 pt, tytuł trochę więcej, legenda mniej. Inna wielkość mnoży wszystkie
# napisy w tej samej proporcji. Mnożnik jest osobny dla każdego wątku: analiza
# rysuje w tle z wielkością z chwili uruchomienia, a zmiana ustawienia w trakcie
# nie może pomieszać pism w jednym komplecie plików.
FONT_SIZES_PT = (8, 9, 10, 11, 12, 14)
BASE_FONT_PT = 10
_pismo = threading.local()

# Krój pisma na wykresach. DejaVu Sans przychodzi z matplotlib, więc jest zawsze;
# pozostałe to podstawowe kroje edytorów tekstu i na liście zostają tylko te,
# które są w systemie. Każdy z nich jest węższy i niższy od DejaVu Sans, więc
# napisy, które mieszczą się w domyślnym kroju, mieszczą się i w nich.
DEFAULT_FONT_FAMILY = "DejaVu Sans"
FONT_FAMILIES = (DEFAULT_FONT_FAMILY, "Arial", "Calibri", "Cambria", "Garamond", "Georgia",
                 "Palatino Linotype", "Times New Roman")


def font_scale() -> float:
    """Mnożnik pisma bieżącego wątku — 1, dopóki nikt go nie ustawił."""
    return getattr(_pismo, "skala", 1.0)


def set_font_scale(scale: float) -> None:
    _pismo.skala = float(scale)


@contextlib.contextmanager
def font_scale_context(scale: float):
    """Mnożnik pisma na czas bloku, potem poprzedni."""
    poprzedni = font_scale()
    set_font_scale(scale)
    try:
        yield
    finally:
        set_font_scale(poprzedni)


def fs(size: float) -> float:
    """Wielkość pisma pomnożona przez wybór użytkownika."""
    return size * font_scale()


def font_scale_for_pt(size_pt: float) -> float:
    """Mnożnik pisma dla wielkości czcionki w punktach."""
    return float(size_pt) / BASE_FONT_PT


@functools.lru_cache(maxsize=1)
def available_font_families() -> tuple[str, ...]:
    """Kroje z `FONT_FAMILIES`, które matplotlib znajduje w systemie."""
    znane = {wpis.name for wpis in font_manager.fontManager.ttflist}
    return tuple(nazwa for nazwa in FONT_FAMILIES if nazwa == DEFAULT_FONT_FAMILY or nazwa in znane)


def font_family_list(family: str) -> list[str]:
    """Krój razem z zapasowym DejaVu Sans.

    Znak, którego wybrany krój nie ma — strzałkę w Georgii, indeks dolny
    w Arialu — matplotlib bierze wtedy z zapasowego, zamiast rysować pusty
    prostokąt.
    """
    return [family] if family == DEFAULT_FONT_FAMILY else [family, DEFAULT_FONT_FAMILY]


def set_font_family(family: str) -> bool:
    """Krój wszystkich napisów tworzonych od tej chwili. Zwraca, czy coś się zmieniło.

    W odróżnieniu od wielkości to ustawienie całego programu (`rcParams`), a nie
    wątku — matplotlib bierze krój nowego napisu tylko stamtąd. Zmieniać go
    wolno więc tylko wtedy, gdy w tle nic nie rysuje.
    """
    kroje = font_family_list(family)
    if list(matplotlib.rcParams["font.family"]) == kroje:
        return False
    matplotlib.rcParams["font.family"] = kroje
    return True


@contextlib.contextmanager
def font_family_context(family: str | None):
    """Krój na czas bloku, potem poprzedni. None niczego nie zmienia.

    Działa na cały program, tak jak `set_font_family` — tylko gdy w tle nic
    nie rysuje.
    """
    if family is None:
        yield
        return
    with matplotlib.rc_context({"font.family": font_family_list(family)}):
        yield


def apply_font_family(figure, family: str) -> None:
    """Krój na wszystkich napisach gotowego rysunku, także na podziałce dorysowanej później."""
    kroje = font_family_list(family)
    for axes in figure.axes:
        axes.tick_params(which="both", labelfontfamily=kroje)
    for text in figure.findobj(Text):
        text.set_fontfamily(kroje)


def current_font_family() -> str:
    """Nazwa kroju, którym matplotlib pisze w tej chwili — z nazwą ogólną już rozwiązaną."""
    return font_manager.get_font(font_manager.findfont(font_manager.FontProperties())).family_name


# Paleta kolorów wykresów — wybór użytkownika w ustawieniach, jedna dla
# wszystkich wykresów. Tak jak wielkość czcionki osobna dla każdego wątku:
# analiza rysuje w tle paletą z chwili uruchomienia.
PALETTES = ("color", "print", "colorblind")
DEFAULT_PALETTE = "color"
_paleta = threading.local()

# Barwy Okabe i Ito, rozróżnialne przy każdym rodzaju zaburzeń widzenia barw —
# bez żółtej, bo cienka żółta linia na białym tle prawie ginie (tak wyszło na
# nałożeniu dziesięciu widm). Po siedmiu seriach wraca pierwsza barwa z innym
# rodzajem linii.
_OKABE_ITO = ("#0072B2", "#E69F00", "#009E73", "#D55E00", "#56B4E9", "#CC79A7", "#000000")
# Do druku trzy odcienie szarości i cztery rodzaje linii albo pięć znaczników.
# Sąsiednie serie różnią się jednym i drugim, a powtórka wypada dopiero po
# dwunastu liniach albo piętnastu punktach.
_SZARE = ("#000000", "#555555", "#8c8c8c")
_LINIE = ("-", "--", ":", "-.")
_ZNACZNIKI = ("o", "s", "^", "D", "v")

# Barwy serii o stałym znaczeniu w każdej z palet
_BARWY_ROL = {
    "color": {
        "primary": "#4c72b0",           # Ra, całka
        "secondary": "#c0392b",         # R9, FWHM, pik widma średniego
        "secondary_marker": "#c0392b",  # romby FWHM
        "accent": "#e67e22",            # CCT
        "accent_uncertain": "#e74c3c",  # CCT spoza zakresu, w którym ją podajemy
        "focus": "#c0392b",             # widmo wyróżnione
        "mean": "#2255aa",              # średnia widm znormalizowanych
        "mean_dark": "#1a5276",         # widmo średnie
        "band": "#2980b9",              # ±1 odchylenie standardowe
        "band_wide": "#3498db",         # zakres min–max
        "neutral": "#95a5a6",           # linie odniesienia, pas odchylenia
        "neutral_dark": "#7f8c8d",
        "reference": "#2c3e50",         # wzorzec TM-30
        "marker_edge": "white",
        "note": "#a0260a", "note_face": "#fff4ec", "note_edge": "#e8a090",
        "cie_locus": "#2255aa", "cie_fill": "#4488cc", "cie_locus_label": "#334466",
        "cie_planck": "#cc6600", "cie_planck_label": "#993300",
        "cie_d65": "#cc4400", "cie_e": "#556677",
    },
    "colorblind": {
        "primary": "#0072B2", "secondary": "#D55E00", "secondary_marker": "#D55E00",
        "accent": "#E69F00", "accent_uncertain": "#CC79A7", "focus": "#D55E00",
        "mean": "#000000", "mean_dark": "#0072B2", "band": "#56B4E9", "band_wide": "#56B4E9",
        "neutral": "#999999", "neutral_dark": "#777777", "reference": "#000000",
        "marker_edge": "white",
        "note": "#8a3a00", "note_face": "#fff4ec", "note_edge": "#E69F00",
        "cie_locus": "#0072B2", "cie_fill": "#56B4E9", "cie_locus_label": "#004f7c",
        "cie_planck": "#E69F00", "cie_planck_label": "#8a5a00",
        "cie_d65": "#D55E00", "cie_e": "#555555",
    },
    "print": {
        "primary": "#404040", "secondary": "#000000", "secondary_marker": "#ffffff",
        "accent": "#000000", "accent_uncertain": "#ffffff", "focus": "#000000",
        "mean": "#000000", "mean_dark": "#000000", "band": "#7f7f7f", "band_wide": "#bfbfbf",
        "neutral": "#999999", "neutral_dark": "#7f7f7f", "reference": "#000000",
        "marker_edge": "#000000",
        "note": "#000000", "note_face": "#f2f2f2", "note_edge": "#7f7f7f",
        "cie_locus": "#000000", "cie_fill": "#000000", "cie_locus_label": "#222222",
        "cie_planck": "#555555", "cie_planck_label": "#333333",
        "cie_d65": "#000000", "cie_e": "#555555",
    },
}


def chart_palette() -> str:
    """Paleta bieżącego wątku — kolorowa, dopóki nikt jej nie zmienił."""
    return getattr(_paleta, "nazwa", DEFAULT_PALETTE)


def set_chart_palette(name: str) -> None:
    _paleta.nazwa = name if name in PALETTES else DEFAULT_PALETTE


@contextlib.contextmanager
def chart_palette_context(name: str):
    """Paleta na czas bloku, potem poprzednia."""
    poprzednia = chart_palette()
    set_chart_palette(name)
    try:
        yield
    finally:
        set_chart_palette(poprzednia)


# Siatka i kolor tla wykresow. Oba ustawia sie w oknie, a wykresy zapisywane
# przez Uruchom analize rysuje osobny modul - zeby i tam obowiazywaly, jada ta
# sama droga co paleta i pismo: ustawieniem na czas bloku, osobnym dla watku.
DEFAULT_CHART_BACKGROUND = "#ffffff"
_siatka = threading.local()
_tlo = threading.local()


def chart_grid() -> bool:
    """Czy wykresy maja miec siatke - ma, dopoki nikt jej nie zdjal."""
    return getattr(_siatka, "widoczna", True)


def set_chart_grid(visible: bool) -> None:
    _siatka.widoczna = bool(visible)


@contextlib.contextmanager
def chart_grid_context(visible: bool):
    """Siatka na czas bloku, potem poprzednia."""
    poprzednia = chart_grid()
    set_chart_grid(visible)
    try:
        yield
    finally:
        set_chart_grid(poprzednia)


def chart_background() -> str:
    """Kolor tla wykresow - bialy, dopoki nikt go nie zmienil."""
    return getattr(_tlo, "kolor", DEFAULT_CHART_BACKGROUND)


def set_chart_background(color: str) -> None:
    """Przyjmuje kolor tylko taki, ktory matplotlib umie narysowac.

    Kolor wybiera sie z palety systemowej, ale do programu wraca tez z pliku
    sesji - a tam moze byc wpisane cokolwiek. Bez tego sprawdzenia bledny wpis
    przewracalby zapis wykresu w trakcie przebiegu, czyli najpozniej, jak mozna.
    """
    _tlo.kolor = color if is_color_like(color) else DEFAULT_CHART_BACKGROUND


@contextlib.contextmanager
def chart_background_context(color: str):
    """Kolor tla na czas bloku, potem poprzedni."""
    poprzedni = chart_background()
    set_chart_background(color)
    try:
        yield
    finally:
        set_chart_background(poprzedni)


def role_color(role: str) -> str:
    """Barwa serii o stałym znaczeniu (Ra, R9, CCT, średnia…) w bieżącej palecie."""
    return _BARWY_ROL[chart_palette()][role]


def series_color(index: int, count: int):
    """Barwa kolejnej próbki. W palecie kolorowej ta sama co dotąd — z map tab10 i tab20."""
    paleta = chart_palette()
    if paleta == "colorblind":
        return _OKABE_ITO[index % len(_OKABE_ITO)]
    if paleta == "print":
        return _SZARE[index % len(_SZARE)]
    return color_from_cmap(palette_for(count), index, count)


def series_linestyle(index: int, count: int) -> str:
    """Rodzaj linii kolejnej próbki: w druku zmienia się co serię, dla daltonistów po wyczerpaniu barw."""
    paleta = chart_palette()
    if paleta == "print":
        return _LINIE[index % len(_LINIE)]
    if paleta == "colorblind" and count > len(_OKABE_ITO):
        return _LINIE[(index // len(_OKABE_ITO)) % len(_LINIE)]
    return "-"


def series_marker(index: int, count: int) -> str:
    """Znacznik punktu kolejnej próbki — odpowiednik rodzaju linii na wykresach punktowych."""
    paleta = chart_palette()
    if paleta == "print":
        return _ZNACZNIKI[index % len(_ZNACZNIKI)]
    if paleta == "colorblind" and count > len(_OKABE_ITO):
        return _ZNACZNIKI[(index // len(_OKABE_ITO)) % len(_ZNACZNIKI)]
    return "o"


def bar_style(role: str | None = None, color=None) -> dict:
    """Wypełnienie i obrys słupków serii o stałym znaczeniu (`role`) albo próbki (`color`).

    W druku słupki są szare z czarnym obrysem, a druga seria obok nich (R9)
    biała z kreskowaniem — dwa odcienie szarości obok siebie łatwo pomylić.
    """
    if chart_palette() == "print":
        if role == "secondary":
            return {"color": "#ffffff", "edgecolor": "#000000", "hatch": "////"}
        wypelnienie = {None: "#bfbfbf", "primary": "#7f7f7f"}.get(role) or role_color(role)
        return {"color": wypelnienie, "edgecolor": "#000000"}
    return {"color": role_color(role) if role is not None else color, "edgecolor": "white"}


def sequential_cmap_name() -> str:
    """Mapa barw macierzy wartości — w druku odcienie szarości."""
    return "Greys" if chart_palette() == "print" else "YlOrRd"


def cie_point_color(perceived):
    """Wypełnienie punktu próbki na diagramie CIE: barwa widziana okiem, a w druku biel."""
    return "#ffffff" if chart_palette() == "print" else perceived


def cie_point_marker(index: int, count: int) -> str:
    """Znacznik punktu próbki na diagramie CIE w plikach z analizy.

    Wypełnieniem jest barwa widziana okiem, a nie barwa z palety, więc znacznik
    zmienia się tylko w druku — tam punkty są białe i różni je tylko on. Przy
    palecie dla daltonistów dziewiąta i dziesiąta próbka dostawały kwadraty,
    choć żadna barwa się nie wyczerpała.
    """
    return _ZNACZNIKI[index % len(_ZNACZNIKI)] if chart_palette() == "print" else "o"


def mean_line_style(color: str, linewidth: float, alpha: float = 1.0) -> dict:
    """Wygląd linii średniej narysowanej nad widmami.

    W druku widma są szare i część z nich kreskowana, więc zwykła kreskowana
    średnia wyglądała jak jeszcze jedno widmo. Dostaje wtedy grubą czarną linię
    z długimi kreskami.
    """
    if chart_palette() == "print":
        return {"color": "#000000", "linewidth": max(linewidth, 2.6), "linestyle": (0, (7, 3)), "alpha": 0.9}
    return {"color": color, "linewidth": linewidth, "linestyle": "--", "alpha": alpha}

# Punkt bieli D65 — pokazywany na diagramie jako punkt odniesienia.
# Uwaga: λ dominującą i czystość wzbudzenia liczy się względem iluminantu E,
# patrz `analysis.compute_dominant_wavelength_and_purity`.
D65_xy = (0.3127, 0.3290)

# Iluminant równoenergetyczny E — odniesienie dla λ dominującej i czystości
ILLUMINANT_E_xy = (1.0 / 3.0, 1.0 / 3.0)

# Temperatury na krzywej Plancka nanoszone na diagram CIE
_PLANCKIAN_TEMPS = (1500, 2000, 2700, 3000, 3500, 4000, 5000, 6500, 8000, 10000)
_PLANCKIAN_LABELLED = (2700, 4000, 6500)

# Długości fali opisywane na locusie spektralnym. Bez 640 nm: przy długofalowym
# końcu punkty 640 i 700 nm leżą o 0,02 od siebie i po rozsunięciu podpis „700"
# stał bliżej punktu 640 nm niż własnego. 620 nm leży trzy razy dalej.
_LOCUS_LABELS = (450, 490, 520, 560, 600, 620, 700)

# Podkład pod opisami tła diagramu. Krzywa Plancka, punkty bieli i kontur widmowy
# opisywane są przed naniesieniem próbek, więc wspólny mechanizm rozsuwania
# podpisów ich nie obejmuje — jasne tło pod napisem utrzymuje go czytelnym także
# wtedy, gdy znacznik próbki wypadnie dokładnie pod nim.
_LABEL_BACKDROP = dict(
    boxstyle="round,pad=0.15", facecolor="#ffffff", edgecolor="none", alpha=0.72
)


# Kolejne miejsca próbowane dla podpisu: osiem kierunków, coraz dalej od punktu.
# Pierwsze wolne wygrywa, więc podpis odsuwa się tylko tam, gdzie to konieczne.
CALLOUT_OFFSETS: tuple[tuple[float, float], ...] = tuple(
    (
        round(radius * math.cos(math.radians(angle)), 1),
        round(radius * math.sin(math.radians(angle)), 1),
    )
    for radius in (30.0, 48.0, 68.0, 92.0)
    for angle in (45, 135, 315, 225, 90, 270, 0, 180)
)

# Podpis piku trzymam blisko wierzchołka, żeby dało się go z nim powiązać.
# Dalsze miejsca próbuję dopiero wtedy, gdy bliższe są zajęte.
NEARBY_OFFSETS: tuple[tuple[float, float], ...] = (
    (6.0, 4.0), (-6.0, 4.0), (6.0, -12.0), (-6.0, -12.0),
    (6.0, 16.0), (-6.0, 16.0), (6.0, -24.0), (-6.0, -24.0),
    (14.0, 28.0), (-14.0, 28.0), (14.0, -36.0), (-14.0, -36.0),
)

# Podpis wartości musi zostać nad swoim słupkiem, więc wolno go przesuwać
# wyłącznie w pionie — przesunięty w bok wskazywałby sąsiedni słupek.
# Krok pionowy musi przewyższać wysokość napisu powiększoną o wymagany prześwit,
# inaczej podpis przesunięty o jeden poziom nadal styka się z sąsiednim.
STACKED_OFFSETS: tuple[tuple[float, float], ...] = (
    (0.0, 3.0), (0.0, 20.0), (0.0, 37.0), (0.0, 54.0), (0.0, 71.0),
)

# Wymagany prześwit między podpisami. Mierzę obrys samego napisu, a ramka
# i marginesy wokół niego zajmują jeszcze kilka pikseli.
_LABEL_MARGIN_PX = 8.0


def renderer_for(ax):
    """Zwraca obiekt rysujący albo None, gdy płótno go nie udostępnia.

    Rysunek musi zostać raz wykonany, zanim cokolwiek zmierzymy — wcześniej
    adnotacja nie zna położenia swojego punktu zaczepienia.
    """
    try:
        ax.figure.canvas.draw()
        return ax.figure.canvas.get_renderer()
    except (AttributeError, ValueError):
        return None


def _text_box(label, renderer):
    """Obrys samego napisu, bez linii odnośnika wliczanej przez adnotację."""
    if hasattr(label, "update_positions"):
        label.update_positions(renderer)
    return Text.get_window_extent(label, renderer)


def existing_label_boxes(ax, renderer) -> list:
    """Obrysy miejsc już zajętych — podpisów, legend i znaczników punktów.

    Przeglądam wszystkie osie rysunku, nie tylko wskazaną. Wykresy z drugą
    skalą (np. natężenie oświetlenia i temperatura barwowa) mają dwie nakładające
    się osie i podpisy jednej z nich lądowały wprost na podpisach drugiej.

    Legenda liczy się tak samo jak podpis: nie jest wpisem w `axis.texts`, więc
    wcześniej podpisy pików wchodziły wprost pod nią. Widać to było przy
    szerokości 16 cm, gdzie legenda zajmuje prawy górny róg, a piki luminoforu
    wypadają dokładnie pod nią — z podpisu zostawało „63" wystające zza ramki.
    Uwzględniam ją tylko wtedy, gdy już istnieje: wykresy budujące legendę po
    podpisaniu pików muszą zrobić to w odwrotnej kolejności.
    """
    if renderer is None:
        return []

    figure = getattr(ax, "figure", None)
    axes = list(figure.axes) if figure is not None else [ax]
    if ax not in axes:
        axes.append(ax)

    zajete = [
        _text_box(label, renderer)
        for axis in axes
        for label in axis.texts
        if label.get_text()
    ]

    for axis in axes:
        legenda = axis.get_legend()
        if legenda is not None:
            try:
                zajete.append(legenda.get_window_extent(renderer))
            except (AttributeError, ValueError):
                pass

    # Znaczniki punktów też zajmują miejsce. Na wykresach z drugą osią wartość
    # nad słupkiem lądowała pod rombem CCT albo FWHM i była nie do odczytania.
    # Wykres punktowy z setkami punktów pomijam — tam i tak nikt nic nie podpisuje.
    for axis in axes:
        for zbior in axis.collections:
            if not isinstance(zbior, PathCollection) or not zbior.get_visible():
                continue
            punkty = np.asarray(zbior.get_offsets(), dtype=float)
            if not len(punkty) or len(punkty) > _MAX_MARKER_OBSTACLES:
                continue
            rozmiary = zbior.get_sizes()
            try:
                ekran = zbior.get_offset_transform().transform(punkty)
            except (AttributeError, ValueError):
                continue
            for k, (px, py) in enumerate(ekran):
                if not (np.isfinite(px) and np.isfinite(py)):
                    continue
                rozmiar = float(rozmiary[k % len(rozmiary)]) if len(rozmiary) else 36.0
                pol = math.sqrt(max(rozmiar, 0.0)) * renderer.points_to_pixels(1.0) / 2
                zajete.append(Bbox.from_extents(px - pol, py - pol, px + pol, py + pol))

    return zajete


# Powyżej tylu punktów w jednej serii nie traktuję znaczników jako przeszkód
_MAX_MARKER_OBSTACLES = 200


def _boxes_clash(a, b) -> bool:
    return (
        min(a.x1, b.x1) - max(a.x0, b.x0) > -_LABEL_MARGIN_PX
        and min(a.y1, b.y1) - max(a.y0, b.y0) > -_LABEL_MARGIN_PX
    )


def _inside(box, granice) -> bool:
    """Czy podpis mieści się w polu wykresu."""
    if granice is None:
        return True
    return (box.x0 >= granice.x0 and box.x1 <= granice.x1
            and box.y0 >= granice.y0 and box.y1 <= granice.y1)


def place_without_clashing(annotation, placed: list, renderer, offsets=None,
                           centred: bool = False, granice=None,
                           skip_if_crowded: bool = False):
    """Przesuwa podpis na pierwsze miejsce wolne od już rozstawionych.

    Zwraca zajęty obrys albo None, gdy pomiar jest niedostępny. Bez pomiaru
    rzeczywistych prostokątów podpisy sąsiednich punktów lądowały na sobie
    mimo odsunięcia w różne strony.

    `granice` to obrys pola wykresu. Odsunięcia liczą się w punktach, więc na
    niskim rysunku drabinka odsunięć wypycha podpis ponad wykres — przy 16 cm
    szerokości dwa podpisy pików lądowały nad rysunkiem, poza polem danych.
    Miejsce, które wyprowadza podpis poza wykres, odrzucam tak samo jak zajęte.

    Przy `skip_if_crowded` podpis, dla którego nie ma wolnego miejsca w polu
    wykresu, zostaje zdjęty. Tak podpisuję znaczniki: liczba odsunięta daleko
    od rombu wyglądała jak wartość zupełnie innego punktu.
    """
    if renderer is None:
        return None

    offsets = offsets or CALLOUT_OFFSETS

    def try_offset(offset: tuple[float, float]):
        dx, dy = offset
        annotation.set_position((dx, dy))
        annotation.set_ha("center" if centred else ("left" if dx >= 0 else "right"))
        annotation.set_va("bottom" if dy >= 0 else "top")
        return _text_box(annotation, renderer)

    pierwsze_wolne = None
    for offset in offsets:
        box = try_offset(offset)
        if any(_boxes_clash(box, other) for other in placed):
            continue
        if _inside(box, granice):
            return box
        # Wolne, ale poza wykresem — zapamiętuję jako gorsze wyjście awaryjne
        if pierwsze_wolne is None:
            pierwsze_wolne = offset

    # Nic nie mieści się w wykresie i zarazem obok innych podpisów. Wybieram
    # miejsce wolne, choćby wystawało, a gdy i takiego nie ma — pierwsze
    # z drabinki, żeby podpis został przy swoim punkcie zamiast przy najdalszym
    if skip_if_crowded:
        annotation.remove()
        return None
    return try_offset(pierwsze_wolne if pierwsze_wolne is not None else offsets[0])


# Znacznik podpisów wartości (liczby nad słupkami, przy rombach i pikach) — po
# nim okno zapisu obrazka chowa je, gdy wybrano obrazek bez liczb
VALUE_LABEL_GID = "spektrometryka-podpis-wartosci"


def annotate_without_overlap(ax, items, offsets=None, centred: bool = False,
                             skip_if_crowded: bool = False, offsets_for=None,
                             **text_kwargs) -> None:
    """Podpisuje punkty, rozsuwając te, których podpisy by na siebie zachodziły.

    `items` to ciąg krotek (x, y, tekst) albo (x, y, tekst, kolor).
    Przy `centred` podpis pozostaje wyśrodkowany nad punktem i przesuwa się
    wyłącznie w pionie — tak trzeba opisywać słupki.
    `offsets_for(x, y)` podaje drabinkę odsunięć osobno dla każdego punktu,
    gdy kierunek podpisu zależy od jego położenia.
    """
    # Bez punktów do opisania nie ma czego mierzyć, a pomiar to pełne narysowanie
    # rysunku. Karta Mieszanie robiła dwa takie zbędne przy każdym przeliczeniu
    # (tło diagramu CIE bez opisów i mały cały diagram) — ok. 0,45 s więcej.
    if not items:
        return
    renderer = renderer_for(ax)
    placed = existing_label_boxes(ax, renderer)
    try:
        granice = ax.get_window_extent(renderer) if renderer is not None else None
    except (AttributeError, ValueError):
        granice = None

    for item in items:
        x, y, text = item[0], item[1], item[2]
        colour = item[3] if len(item) > 3 else None
        options = dict(text_kwargs)
        if colour is not None:
            options["color"] = colour

        drabinka = offsets_for(x, y) if offsets_for is not None else offsets
        annotation = ax.annotate(
            text,
            xy=(x, y),
            xytext=(drabinka or NEARBY_OFFSETS)[0],
            textcoords="offset points",
            **options,
        )
        # Podpis nie może wchodzić do rachunku układu. Odsunięty o kilkadziesiąt
        # punktów wystaje ponad osie, a układ wiązany robi mu wtedy miejsce,
        # kurcząc samo pole wykresu — na niskim panelu zostawała z niego jedna
        # trzecia. Podpis ma leżeć na wykresie, nie odbierać mu wysokości.
        annotation.set_in_layout(False)
        annotation.set_gid(VALUE_LABEL_GID)
        box = place_without_clashing(annotation, placed, renderer, drabinka, centred,
                                     granice, skip_if_crowded)
        if box is not None:
            placed.append(box)


# Największa część pola wykresu, jaką wolno zająć legendzie. Te same progi co
# w oknie programu: powyżej nich legenda zasłania to, co ma opisywać.
LEGEND_MAX_HEIGHT_SHARE = 0.5
LEGEND_MAX_WIDTH_SHARE = 0.45


def fit_legend(ax, variants, **legend_kwargs):
    """Stawia pierwszą z legend, która nie zasłoni wykresu — albo żadnej.

    `variants` to ciąg (uchwyty, podpisy, wielkość pisma), od najpełniejszej
    do najskromniejszej. Zwraca postawioną legendę albo None. Legenda nie
    wchodzi do rachunku układu: ma leżeć na wykresie, a nie odbierać mu miejsca.
    """
    renderer = renderer_for(ax)
    for handles, labels, fontsize in variants:
        if not handles:
            continue
        legend = ax.legend(handles, labels, fontsize=fontsize, **legend_kwargs)
        legend.set_in_layout(False)
        if renderer is None:
            return legend
        box = legend.get_window_extent(renderer)
        area = ax.get_window_extent(renderer)
        if (box.height <= area.height * LEGEND_MAX_HEIGHT_SHARE
                and box.width <= area.width * LEGEND_MAX_WIDTH_SHARE):
            return legend
        legend.remove()
    return None


def get_cmap(name: str):
    """Pobiera mapę kolorów niezależnie od wersji matplotlib.

    `cm.get_cmap` zostało usunięte w matplotlib 3.9 na rzecz `colormaps`.
    """
    try:
        from matplotlib import colormaps

        return colormaps[name]
    except (ImportError, KeyError):
        from matplotlib import cm

        return cm.get_cmap(name)


def color_from_cmap(cmap, index: int, count: int):
    if count <= 1:
        return cmap(0.0)
    return cmap(index / max(1, count - 1))


def palette_for(count: int):
    """Mapa kolorów dobrana do liczby widm — tab10 do 10 serii, dalej tab20."""
    return get_cmap("tab10") if count <= 10 else get_cmap("tab20")


# Tyle znaków nazwy próbki zostawiam zawsze, choćby wspólny początek był dłuższy
SAMPLE_NAME_MIN_TAIL = 6


def shorten_sample_names(names: list[str]) -> list[str]:
    """Nazwy próbek obcięte o to, co mają wspólne.

    Nazwy w jednym zestawie różnią się środkiem: „Oprawa-30-0480" kontra
    „Oprawa-50-0480" — ten sam początek i ta sama końcówka. Ucinam więc
    wspólny początek i wspólną końcówkę, bo żadne z nich niczego nie rozróżnia.
    Tej samej reguły używa okno programu i legenda diagramu zapisywanego do pliku.
    """
    if len(names) < 2:
        return list(names)
    najkrotsza = min(len(n) for n in names)
    wzor = names[0]

    poczatek = 0
    while poczatek < najkrotsza - SAMPLE_NAME_MIN_TAIL:
        if len({n[poczatek] for n in names}) != 1:
            break
        poczatek += 1
    # Tnę tylko na granicy fragmentu nazwy. Z „2024-03-15T13:00:57"
    # i „2024-03-15T14:38:46" wspólne jest „2024-03-15T1", a ucięte w tym
    # miejscu dawało „3:00:57" — wyglądało to jak inna godzina.
    while poczatek > 0 and not _granica_poczatku(wzor, poczatek):
        poczatek -= 1
    if poczatek < 3:
        poczatek = 0

    koniec = 0
    while poczatek + koniec < najkrotsza - SAMPLE_NAME_MIN_TAIL:
        if len({n[len(n) - koniec - 1] for n in names}) != 1:
            break
        koniec += 1
    while koniec > 0 and not _granica_konca(wzor, len(wzor) - koniec):
        koniec -= 1
    if koniec < 3:
        koniec = 0

    if not poczatek and not koniec:
        return list(names)
    return [n[poczatek:len(n) - koniec] for n in names]


def _granica_poczatku(nazwa: str, i: int) -> bool:
    """Czy nazwę wolno uciąć przed znakiem `i`: po separatorze albo tam, gdzie litery przechodzą w cyfry."""
    przed, po = nazwa[i - 1], nazwa[i]
    return not przed.isalnum() or (po.isalnum() and przed.isalpha() != po.isalpha())


def _granica_konca(nazwa: str, j: int) -> bool:
    """Czy wolno odciąć końcówkę zaczynającą się od znaku `j`."""
    przed, po = nazwa[j - 1], nazwa[j]
    return not po.isalnum() or (przed.isalnum() and przed.isalpha() != po.isalpha())


def format_unit(unit: str) -> str:
    """Formatuje jednostkę z pliku do czytelnej postaci na osi Y.

    Zastępuje notację ASCII (^2) symbolami Unicode (²) i rozpoznaje irradancję
    spektralną, dodając nazwę wielkości fizycznej.
    """
    if not unit:
        return t("axis_value")

    formatted = (
        unit
        .replace("^2", "²")
        .replace("^3", "³")
        .replace("^-1", "⁻¹")
        .replace("^-2", "⁻²")
    )

    if _jest_irradiancja(unit):
        return t("axis_spectral_irradiance", unit=formatted)
    return formatted


def _jest_irradiancja(unit: str) -> bool:
    lower = unit.lower().replace(" ", "")
    return "mw" in lower and ("m2" in lower or "m^2" in lower or "m²" in lower)


def quantity_name(unit: str) -> str:
    """Nazwa wielkości na osi Y bez jednostki — „Irradiancja spektralna" albo „Wartość".

    Potrzebna tam, gdzie jednostka się zmienia, a wielkość zostaje: po
    normalizacji na osi były same słowa „znorm. do maksimum [0–1]" i nie było
    wiadomo, co znormalizowano.
    """
    return t("axis_spectral_irradiance_name") if unit and _jest_irradiancja(unit) else t("axis_value")


def y_axis_label(units) -> str:
    """Opis osi Y dla zestawu widm — jednostka tylko przy jednej wspólnej.

    Widma mogą pochodzić z różnych eksportów i mieć różne jednostki w nagłówku.
    Podpisanie osi jednostką pierwszego z nich opisywało wtedy cały wykres
    wielkością, której część krzywych nie przedstawia.

    `units` to dowolny ciąg napisów z jednostkami kolejnych widm.
    """
    distinct = set(units)
    if len(distinct) != 1:
        return t("axis_value")
    return format_unit(distinct.pop())


def spectrum_perceived_color(
    chroma_x: float | None,
    chroma_y: float | None,
) -> tuple[float, float, float] | None:
    """Przelicza chromatyczność CIE 1931 xy na kolor sRGB o wzmocnionym nasyceniu.

    Służy do kolorowania krzywych zgodnie z postrzeganą barwą źródła.
    """
    if chroma_x is None or chroma_y is None or chroma_y <= 1e-6:
        return None

    x, y = chroma_x, chroma_y
    z = max(1.0 - x - y, 0.0)
    X, Y, Z = x / y, 1.0, z / y

    # XYZ (D65) → liniowe sRGB, macierz wg IEC 61966-2-1
    r_lin = 3.2406 * X - 1.5372 * Y - 0.4986 * Z
    g_lin = -0.9689 * X + 1.8758 * Y + 0.0415 * Z
    b_lin = 0.0557 * X - 0.2040 * Y + 1.0570 * Z

    def _gamma(c: float) -> float:
        c = max(0.0, c)
        return 12.92 * c if c <= 0.0031308 else 1.055 * (c ** (1 / 2.4)) - 0.055

    r, g, b = _gamma(r_lin), _gamma(g_lin), _gamma(b_lin)

    # Normalizacja do najjaśniejszego kanału — zachowuje odcień, podnosi nasycenie
    brightest = max(r, g, b, 1e-6)
    r, g, b = min(r / brightest, 1.0), min(g / brightest, 1.0), min(b / brightest, 1.0)

    # Domieszka bieli, żeby bardzo ciemne barwy pozostały widoczne
    darkest = min(r, g, b)
    lift = 0.25
    return (
        r + (1 - r) * lift * darkest,
        g + (1 - g) * lift * darkest,
        b + (1 - b) * lift * darkest,
    )


@functools.lru_cache(maxsize=256)
def planckian_xy(temperature_K: float) -> tuple[float, float] | None:
    """Chromatyczność CIE 1931 xy ciała doskonale czarnego o zadanej temperaturze.

    Wynik zależy tylko od temperatury, a liczy się go przy każdym rysowaniu
    diagramu CIE (dziesięć temperatur) i przy każdym widmie — stąd pamięć podręczna.
    """
    try:
        import colour

        wl_nm = np.arange(360, 781, 1, dtype=float)
        wl_m = wl_nm * 1e-9
        # Stałe promieniowania wg Plancka
        C1, C2 = 3.74177e-16, 1.43878e-2
        spd = C1 / (wl_m ** 5 * (np.exp(C2 / (wl_m * temperature_K)) - 1.0))
        spd /= spd.max()

        cmfs = colour.MSDS_CMFS["CIE 1931 2 Degree Standard Observer"]
        cmf_x = np.interp(wl_nm, cmfs.wavelengths, cmfs.values[:, 0])
        cmf_y = np.interp(wl_nm, cmfs.wavelengths, cmfs.values[:, 1])
        cmf_z = np.interp(wl_nm, cmfs.wavelengths, cmfs.values[:, 2])

        integrate = getattr(np, "trapezoid", None) or np.trapz
        X = integrate(spd * cmf_x, wl_nm)
        Y = integrate(spd * cmf_y, wl_nm)
        Z = integrate(spd * cmf_z, wl_nm)

        total = X + Y + Z
        return (float(X / total), float(Y / total)) if total > 0 else None
    except ImportError:
        return None


# Zakres, w którym rysuję barwy widmowe. Poza nim oko nie widzi nic,
# więc tło pozostaje neutralne.
_VISIBLE_MIN_NM = 380.0
_VISIBLE_MAX_NM = 780.0

# Ile pasów tworzy przejście barwne. Więcej nie poprawia już wyglądu,
# a spowalnia odrysowanie.
_SPECTRUM_BANDS = 420


def spectral_colours(wavelengths: np.ndarray) -> np.ndarray:
    """Barwy sRGB światła monochromatycznego o podanych długościach fali.

    Zwraca tablicę RGBA. Kanał krycia maleje na krańcach zakresu widzialnego,
    bo czułość oka spada tam do zera — bez tego tło kończyłoby się ostrą,
    nieprawdziwą krawędzią.
    """
    try:
        import colour

        cmfs = colour.MSDS_CMFS["CIE 1931 2 Degree Standard Observer"]
        table, grid = cmfs.values, cmfs.wavelengths
    except Exception:
        return np.zeros((wavelengths.size, 4))

    X = np.interp(wavelengths, grid, table[:, 0], left=0.0, right=0.0)
    Y = np.interp(wavelengths, grid, table[:, 1], left=0.0, right=0.0)
    Z = np.interp(wavelengths, grid, table[:, 2], left=0.0, right=0.0)

    # XYZ → liniowe sRGB, macierz wg IEC 61966-2-1
    r = 3.2406 * X - 1.5372 * Y - 0.4986 * Z
    g = -0.9689 * X + 1.8758 * Y + 0.0415 * Z
    b = 0.0557 * X - 0.2040 * Y + 1.0570 * Z
    rgb = np.stack([r, g, b], axis=1)

    # Barwy widmowe leżą poza gamą sRGB, więc część składowych wychodzi ujemna.
    # Ucinamy je do zera zamiast rozjaśniać całość bielą: rozjaśnianie wprowadzało
    # do czerwieni powyżej 630 nm blisko jedną trzecią błękitu i pasmo robiło się
    # różowe. Ucięcie nieznacznie przesuwa odcień, ale zachowuje czystość barw.
    rgb = np.maximum(rgb, 0.0)

    peaks = rgb.max(axis=1, keepdims=True)
    rgb = np.divide(rgb, peaks, out=np.zeros_like(rgb), where=peaks > 0)
    rgb = np.clip(rgb, 0.0, 1.0) ** (1 / 2.2)

    # Krycie proporcjonalne do jasności — krańce zakresu wygaszają się płynnie
    luminance = Y / Y.max() if Y.max() > 0 else Y
    alpha = np.clip(luminance ** 0.35, 0.0, 1.0)
    outside = (wavelengths < _VISIBLE_MIN_NM) | (wavelengths > _VISIBLE_MAX_NM)
    alpha[outside] = 0.0

    return np.concatenate([rgb, alpha[:, None]], axis=1)


# Krycie pasa barw. Przy 0,45 pas ledwo było widać na białym tle wykresu, przy
# 0,85 zaczyna konkurować z krzywymi — niebieska linia gubi się w błękitnej
# części pasa, czerwona w czerwonej. Ta wartość zostawia pas wyraźnym, a krzywe
# czytelnymi.
_SPECTRUM_STRENGTH = 0.65


def draw_spectral_background(ax, *, strength: float = _SPECTRUM_STRENGTH) -> None:
    """Wypełnia tło wykresu barwami odpowiadającymi długościom fali.

    Pas rozciąga się na całą wysokość osi, więc czytelnik od razu widzi, w
    której części widma leży dany pik. Rysowany jest pod krzywymi i nie zmienia
    zakresów osi.
    """
    x_min, x_max = ax.get_xlim()
    y_min, y_max = ax.get_ylim()

    low = max(x_min, _VISIBLE_MIN_NM)
    high = min(x_max, _VISIBLE_MAX_NM)
    if high <= low:
        return

    wavelengths = np.linspace(low, high, _SPECTRUM_BANDS)
    rgba = spectral_colours(wavelengths)
    rgba[:, 3] *= strength

    ax.imshow(
        rgba[None, :, :],
        extent=(low, high, y_min, y_max),
        aspect="auto",
        origin="lower",
        interpolation="bilinear",
        zorder=0,
    )

    # imshow potrafi zmienić zakresy, a tło ma się dopasować do wykresu
    ax.set_xlim(x_min, x_max)
    ax.set_ylim(y_min, y_max)


# Zakresy osi diagramu CIE 1931. Podkowa sięga od 0,004 do 0,735 w poziomie
# i od 0,005 do 0,834 w pionie — margines wystarcza na znaczniki na obrysie.
# Wcześniej osie szły do 0,85 i 0,95, a w oknie jeszcze rozciągały się na boki,
# więc sam diagram zajmował ćwierć pola wykresu.
CIE1931_XLIM = (-0.02, 0.78)
CIE1931_YLIM = (-0.02, 0.87)

# Siatka, na której liczę barwy wnętrza podkowy. Przy wygładzaniu obrazu
# gęstsza nie daje już widocznej różnicy nawet na wydruku.
_CHROMATICITY_GRID = 400

# Krycie barw wnętrza podkowy. W pełnym nasyceniu znaczniki próbek w kolorach
# palety ginęły na tle tej samej barwy; lekkie przejaśnienie je ratuje, a barwy
# nadal da się nazwać.
_CHROMATICITY_STRENGTH = 0.8


def chromaticity_colours(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Barwy sRGB odpowiadające współrzędnym chromatyczności xy.

    Chromatyczność nie niesie jasności, więc każdą barwę pokazuję w najjaśniejszej
    postaci, jaką da się wyświetlić. Barwy spoza gamy sRGB — czyli prawie cały
    obrzeż podkowy — przycinam do najbliższej wyświetlanej, tak samo jak pas
    barw widmowych w `spectral_colours`.
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        X = np.where(y > 0, x / y, 0.0)
        Z = np.where(y > 0, (1.0 - x - y) / y, 0.0)
    Y = np.where(y > 0, 1.0, 0.0)

    # XYZ → liniowe sRGB, macierz wg IEC 61966-2-1
    r = 3.2406 * X - 1.5372 * Y - 0.4986 * Z
    g = -0.9689 * X + 1.8758 * Y + 0.0415 * Z
    b = 0.0557 * X - 0.2040 * Y + 1.0570 * Z
    rgb = np.maximum(np.stack([r, g, b], axis=-1), 0.0)

    peaks = rgb.max(axis=-1, keepdims=True)
    rgb = np.divide(rgb, peaks, out=np.zeros_like(rgb), where=peaks > 0)
    return np.clip(rgb, 0.0, 1.0) ** (1 / 2.2)


@functools.lru_cache(maxsize=1)
def _chromaticity_image() -> tuple[np.ndarray, tuple[float, float, float, float]]:
    """Obraz barw całej płaszczyzny xy — liczony raz, bo wykres odrysowuje się często."""
    extent = (0.0, 0.76, 0.0, 0.85)
    gx, gy = np.meshgrid(
        np.linspace(extent[0], extent[1], _CHROMATICITY_GRID),
        np.linspace(extent[2], extent[3], _CHROMATICITY_GRID),
    )
    return chromaticity_colours(gx, gy), extent


def draw_cie1931_background(ax, *, label_scale: float = 1.0,
                            with_labels: bool = True,
                            colours: bool = False) -> None:
    """Rysuje tło diagramu CIE 1931: locus spektralny, krzywą Plancka i punkty bieli.

    `label_scale` pozwala powiększyć opisy na dużych wykresach eksportowanych
    do pliku — w oknie aplikacji domyślny rozmiar jest właściwy.

    `with_labels=False` zostawia sam rysunek, bez opisów długości fali i
    temperatur. Na małym wykresie te opisy nachodzą na siebie i na dane, a sam
    kształt podkowy i krzywej Plancka czyta się bez nich.

    `colours=True` wypełnia podkowę barwami, które odpowiadają współrzędnym —
    to odpowiednik tła w barwach widma dla wykresów, na których oś pozioma nie
    jest długością fali. Zakresów osi nie zmienia.
    """
    try:
        import colour
        from matplotlib.path import Path as _Path

        cmfs = colour.MSDS_CMFS["CIE 1931 2 Degree Standard Observer"]
        xyz = cmfs.values
        totals = xyz.sum(axis=1, keepdims=True)
        totals[totals == 0] = 1.0
        xy = xyz[:, :2] / totals
        wavelengths = cmfs.wavelengths

        # Locus spektralny i jego wypełnienie (domknięte linią purpur)
        ax.plot(xy[:, 0], xy[:, 1], color=role_color("cie_locus"), linewidth=1.0, zorder=1)
        if colours:
            x_lim, y_lim = ax.get_xlim(), ax.get_ylim()
            autoscale = ax.get_autoscale_on()
            obraz, extent = _chromaticity_image()
            warstwa = ax.imshow(
                obraz, extent=extent, origin="lower", aspect="auto",
                interpolation="bilinear", alpha=_CHROMATICITY_STRENGTH, zorder=0,
            )
            # Barwy tylko wewnątrz podkowy — poza nią nie ma barw, które oko widzi
            obrys = _Path(np.vstack([xy, xy[:1]]), closed=True)
            warstwa.set_clip_path(obrys, transform=ax.transData)
            # imshow dopasowuje zakresy do obrazu, a tło ma zostawić je w spokoju
            ax.set_xlim(x_lim)
            ax.set_ylim(y_lim)
            ax.set_autoscale_on(autoscale)
        else:
            ax.fill(
                np.append(xy[:, 0], xy[0, 0]),
                np.append(xy[:, 1], xy[0, 1]),
                alpha=0.06, color=role_color("cie_fill"), zorder=0,
            )

        locus_marks: list[tuple[float, float, str]] = []
        for mark in _LOCUS_LABELS:
            idx = int(np.argmin(np.abs(wavelengths - mark)))
            ax.plot(xy[idx, 0], xy[idx, 1], "o", color=role_color("cie_locus"),
                    markersize=2.5 * label_scale, zorder=2)
            locus_marks.append((xy[idx, 0], xy[idx, 1], str(mark)))

        # Podpis prostopadle do konturu, na zewnątrz podkowy. Wspólna drabinka
        # odsunięć stawiała go w prawo albo w lewo od punktu i przy długofalowym
        # końcu „700" lądowało na znaczniku sąsiedniej długości fali. Sam kierunek
        # od punktu bieli też nie wystarczał: przy tym końcu biegnie niemal wzdłuż
        # konturu i podpis 620 nm stawał bliżej punktu 700 nm niż własnego. Tam,
        # gdzie kontur prawie stoi w miejscu (od 700 nm dalej), zostaje kierunek od
        # punktu bieli. Gdy na zewnątrz nie ma miejsca (przy prawej krawędzi
        # obrazka 16 × 10 cm), próbuję boków i środka — najpierw kierunku
        # odwróconego od najbliższego opisanego punktu. Sam kierunek do środka
        # stawiał „700" wprost obok znacznika 620 nm.
        def na_zewnatrz(px: float, py: float) -> tuple[tuple[float, float], ...]:
            idx = int(np.argmin(np.hypot(xy[:, 0] - px, xy[:, 1] - py)))
            przed, po = xy[max(idx - 5, 0)], xy[min(idx + 5, len(xy) - 1)]
            tx, ty = float(po[0] - przed[0]), float(po[1] - przed[1])
            ex, ey = px - ILLUMINANT_E_xy[0], py - ILLUMINANT_E_xy[1]
            if math.hypot(tx, ty) < 1e-3:
                kx, ky = ex, ey
            else:
                kx, ky = -ty, tx
                if kx * ex + ky * ey < 0:
                    kx, ky = -kx, -ky
            dlugosc = math.hypot(kx, ky) or 1.0
            kx, ky = kx / dlugosc, ky / dlugosc

            sasiedzi = [(mx - px, my - py) for mx, my, _ in locus_marks if (mx, my) != (px, py)]
            sx, sy = min(sasiedzi, key=lambda v: math.hypot(*v)) if sasiedzi else (0.0, 0.0)
            odleglosc = math.hypot(sx, sy) or 1.0
            sx, sy = sx / odleglosc, sy / odleglosc
            zapasowe = sorted(((ky, -kx), (-ky, kx), (-kx, -ky)),
                              key=lambda d: d[0] * sx + d[1] * sy)
            return ((10 * kx, 10 * ky), (17 * kx, 17 * ky),
                    *((10 * dx, 10 * dy) for dx, dy in zapasowe))

        if not with_labels:
            locus_marks = []
        annotate_without_overlap(
            ax, locus_marks, offsets_for=na_zewnatrz,
            fontsize=fs(5.5 * label_scale), color=role_color("cie_locus_label"),
        )

        # Krzywa Plancka
        points = [(T, planckian_xy(T)) for T in _PLANCKIAN_TEMPS]
        points = [(T, xy_pt) for T, xy_pt in points if xy_pt is not None]
        if points:
            ax.plot([p[0] for _, p in points], [p[1] for _, p in points],
                    color=role_color("cie_planck"), linewidth=1.3, linestyle="--",
                    zorder=2, alpha=0.8)
            for T, (px, py) in points:
                if T in _PLANCKIAN_LABELLED:
                    ax.plot(px, py, "D", color=role_color("cie_planck"),
                            markersize=3.5 * label_scale, zorder=3)
                    if not with_labels:
                        continue
                    # Pod krzywą, nie nad nią: próbki oświetleniowe skupiają się
                    # wzdłuż krzywej Plancka i po jej górnej stronie, więc podpis
                    # odsunięty w górę lądował wprost na znaczniku próbki. Te
                    # podpisy powstają przed naniesieniem punktów, więc wspólny
                    # mechanizm rozsuwania ich nie ochroni — musi wystarczyć
                    # kierunek odsunięcia i podkład pod napisem.
                    ax.annotate(f"{T} K", (px, py),
                                fontsize=fs(5.5 * label_scale), color=role_color("cie_planck_label"),
                                xytext=(0, -13), textcoords="offset points",
                                ha="center", va="top", zorder=5,
                                bbox=_LABEL_BACKDROP)

        # Linia purpur — przerywana, żeby odróżnić ją od locusa spektralnego
        idx_violet = int(np.argmin(np.abs(wavelengths - 380)))
        idx_red = int(np.argmin(np.abs(wavelengths - 700)))
        ax.plot(
            [xy[idx_violet, 0], xy[idx_red, 0]],
            [xy[idx_violet, 1], xy[idx_red, 1]],
            color=role_color("cie_locus"), linewidth=0.9, linestyle="--", zorder=1, alpha=0.7,
        )

        # Punkty bieli. D65 leży tuż obok punktu 6500 K na krzywej Plancka, a
        # iluminant E o kilka setnych od niego — oba podpisy odsuwamy w lewo,
        # czyli na stronę przeciwną do tej, gdzie wypadają próbki.
        ax.plot(*D65_xy, "x", color=role_color("cie_d65"),
                markersize=7 * label_scale, markeredgewidth=1.5, zorder=4)
        ax.annotate("D65", D65_xy, fontsize=fs(6.0 * label_scale), color=role_color("cie_d65"),
                    xytext=(-7, -3), textcoords="offset points",
                    ha="right", va="center", zorder=5, bbox=_LABEL_BACKDROP)

        ax.plot(*ILLUMINANT_E_xy, "+", color=role_color("cie_e"),
                markersize=7 * label_scale, markeredgewidth=1.3, zorder=4)
        ax.annotate("E", ILLUMINANT_E_xy, fontsize=fs(6.0 * label_scale), color=role_color("cie_e"),
                    xytext=(-7, 6), textcoords="offset points",
                    ha="right", va="bottom", zorder=5, bbox=_LABEL_BACKDROP)
    except ImportError:
        # Bez biblioteki colour nie ma z czego narysować podkowy. Każdy inny błąd
        # ma wyjść na wierzch — połykany zostawiał po cichu pusty diagram.
        return
