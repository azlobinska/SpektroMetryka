"""Okno programu: wczytywanie widm, wykresy, analiza, raport.

Lewa strona to lista plików, miniatury i Ustawienia; prawa — Podgląd, Analiza,
Porównanie i Mieszanie. Dochodzą do tego sesja (zapis i odtworzenie pracy),
archiwum przebiegów oraz eksport wykresów w zadanym rozmiarze.

Samo liczenie nie dzieje się tutaj. Okno zbiera ustawienia, woła `pipeline`
albo wprost `analysis` i pokazuje wynik — dzięki temu te same liczby wychodzą
z wiersza poleceń. Przebieg analizy idzie w osobnym wątku, a odwołania do
widgetów wracają do wątku okna przez kolejkę (`_run_on_ui_thread`), bo tkinter
nie znosi dotykania okna z innego wątku.
"""
from __future__ import annotations

import json
import math
import os
import queue
import re
import sqlite3
import tempfile
import threading
import tkinter as tk
import traceback
import warnings
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk
from tkinter import font as tkfont

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle
from matplotlib.text import Text
from matplotlib.transforms import Bbox
import numpy as np

# Ostrzeżenia biblioteki colour wyciszam przed importem modułów, które ją wczytują
warnings.filterwarnings("ignore", category=UserWarning, module="colour")

from . import APP_NAME
from .analysis import (
    SET_STATISTICS as _STATYSTYKA_ZESTAWOW,
    _DUV_LIMIT as _GRANICA_DUV,
    compute_metrics,
    format_mean_sd as _srednia_i_odchylenie,
    metrics_to_dataframe,
    set_statistics,
)
from .archive import ArchiveEntry, ArchiveStore
from .compare import (
    build_distance_matrix,
    build_pairwise_deltas,
    build_reference_deltas,
    spectrum_labels,
)
from .conditions import (
    MeasurementConditions,
    conditions_from_metrics,
    conditions_sections,
)
from .models import SpectrumMetrics, SpectrumRecord
from .parser import NOTES_KEY, parse_spectrosoft_txt
from .pipeline import _describe_processing as _opis_przetwarzania, run_pipeline
from .processing import NORMALIZATIONS as _NORMALIZACJE, ProcessingOptions, apply_processing
from . import image_sizes as _rozmiary
from .i18n import t
from .image_sizes import ImageSize
from .mixing import (
    fit_weights,
    mix_spectra,
    mixture_table,
    mixture_to_text,
    spectral_angle_between,
    weights_for_cct,
)
from .plotting import (
    STACKED_OFFSETS as _STACKED_OFFSETS,
    VALUE_LABEL_GID as _GID_PODPISU,
    BASE_FONT_PT as _PISMO_BAZOWE,
    DEFAULT_FONT_FAMILY as _KROJ_DOMYSLNY,
    DEFAULT_PALETTE as _PALETA_DOMYSLNA,
    FONT_SIZES_PT as _WIELKOSCI_PISMA,
    PALETTES as _PALETY,
    apply_font_family as _kroj_na_rysunku,
    available_font_families as _dostepne_kroje,
    bar_style as _styl_slupkow,
    mean_line_style as _styl_sredniej,
    role_color as _barwa,
    sequential_cmap_name as _mapa_wartosci,
    series_color as _barwa_serii,
    series_linestyle as _linia_serii,
    series_marker as _znacznik_serii,
    set_chart_palette as _ustaw_palete,
    font_family_context as _kroj_na_czas,
    font_scale as _skala_pisma,
    font_scale_context as _skala_pisma_na_czas,
    font_scale_for_pt as _skala_dla_pt,
    fs as _fs,
    set_font_family as _ustaw_kroj,
    set_font_scale as _ustaw_skale_pisma,
    _boxes_clash,
    annotate_without_overlap as _annotate_without_overlap,
    existing_label_boxes as _existing_label_boxes,
    draw_spectral_background as _draw_spectral_background,
    CIE1931_XLIM as _CIE1931_XLIM,
    CIE1931_YLIM as _CIE1931_YLIM,
    draw_cie1931_background as _draw_cie1931_background,
    _PLANCKIAN_LABELLED,
    planckian_xy as _planckian_xy,
    renderer_for as _renderer_for,
    shorten_sample_names as _shorten_sample_names,
    y_axis_label as _y_axis_label,
)


# Jak często wątek okna sprawdza, czy wątki robocze zleciły mu jakieś zadanie
_UI_QUEUE_INTERVAL_MS = 80

# Zapas na obramowanie okna doliczany do wyliczonej szerokości minimalnej
_WINDOW_WIDTH_MARGIN = 16

# Ile wierszy proszą dla siebie listy plików. Rozciągają się, gdy jest miejsce,
# ale na niskim ekranie liczy się ta wartość: przy domyślnych dziesięciu
# pierwsza lista brała całą wysokość, a druga dostawała jeden piksel.
_LIST_ROWS = 5

# Wielkość pisma w sesjach zapisanych, zanim czcionkę wybierało się w punktach
_DAWNE_WIELKOSCI_PISMA = {"small": 9, "normal": 10, "large": 12}


def _valid_date(text: str) -> tuple[str, bool]:
    """Zwraca datę do filtrowania oraz informację, czy dało się ją odczytać.

    Puste pole jest poprawne i oznacza brak ograniczenia.
    """
    stripped = text.strip()
    if not stripped:
        return "", True
    try:
        datetime.strptime(stripped, "%Y-%m-%d")
    except ValueError:
        return "", False
    return stripped, True

# Powyżej tylu punktów podpisy przestają się mieścić w polu wykresu i zasłaniają
# same dane — zostaje wtedy skala osi albo pasek barwny
_MAX_POINT_LABELS = 6

# Poniżej tylu cali wysokości pola wykresu przechodzę w tryb ciasny: bez
# podpisów pików i z legendą w kilku kolumnach. Próg wyszedł z pomiaru — w oknie
# na ekranie 1280×720 pole ma około 1,8 cala i wtedy podpisy lądują poza wykresem,
# a przy 2,6 cala jeszcze się mieszczą
_TIGHT_CHART_INCHES = 2.6

# Powyżej tej wysokości rysunku dwa wykresy stoją jeden pod drugim. Niżej
# ustawiam je obok siebie — zmierzone na tym samym rysunku wysokości 2 cali:
# jeden pod drugim daje na wykres 13% wysokości, obok siebie 58%
_TWO_CHART_MIN_INCHES = 2.4

# Poniżej tej wysokości nawet układ obok siebie zostawia mniej niż pół cala
# na sam wykres — wtedy zamiast rysunku mówię wprost, że brakuje miejsca
_TWO_CHART_SIDE_MIN_INCHES = 1.35

# Od tylu widm przerysowanie panelu Analiza trwa na tyle długo, że warto
# pokazać, iż coś się dzieje. Zmierzone przy piętnastu widmach: 0,5–0,8 s
_SLOW_REDRAW_SPECTRA = 8

# Tu trafiają błędy, które w okienkowym programie nie mają dokąd się wypisać
_PLIK_BLEDOW = "bledy.log"

# Po tych polach poznaję plik sesji. Wystarczy jedno — starsze pliki nie mają
# wszystkich, ale żaden obcy JSON nie ma ich przypadkiem
_POLA_SESJI = frozenset({
    "files", "selected_files", "spectra_data", "processing_operation",
    "plot_type", "spectrum_styles",
})


class _NicDoOdtworzenia(Exception):
    """Zapis sesji albo wpis archiwum wskazuje widma, z których żadnego nie da się odtworzyć."""

    def __init__(self, wszystkich: int) -> None:
        super().__init__(wszystkich)
        self.wszystkich = wszystkich


# Największa część wykresu, jaką wolno zająć legendzie diagramu. Powyżej tego
# zasłania to, co ma opisywać — przy piętnastu widmach zostawała sama lista
_LEGEND_MAX_SHARE = 0.5
_LEGEND_MAX_WIDTH_SHARE = 0.45

# Legenda podglądu może sięgać całej wysokości wykresu — widma leżą zwykle
# w jego dolnej części — ale nie więcej niż połowy szerokości. Przy czterdziestu
# widmach w dwóch kolumnach zajmowała dwie trzecie pola i zasłaniała wszystko.
_PREVIEW_LEGEND_MAX_WIDTH_SHARE = 0.5

# Ile szerokości musi przypaść na słupek, żeby zmieściła się nad nim wartość
_MIN_INCHES_PER_BAR_LABEL = 0.40

# Krócej niż tyle znaków podpis przestaje rozróżniać próbki — zamiast ciąć
# dalej, pokazuję co drugi albo co trzeci
_MIN_TICK_CHARS = 6


# Ile z szerokości osi zostaje po tym, jak układ wiązany zabierze swoje
_PRE_LAYOUT_SHRINK = 0.78

# Szerokość jednego wpisu legendy przy najmniejszym używanym rozmiarze pisma:
# symbol, odstęp i skrócona nazwa próbki. Dzielę przez to szerokość pola,
# żeby wiedzieć, ile kolumn legendy się zmieści
_LEGEND_ENTRY_INCHES = 1.05

# Wysokość, którą przyjmuję, gdy nie da się zmierzyć rzeczywistej — tyle mają
# rysunki zapisywane do plików, czyli miejsca jest wtedy dość
_COMFORTABLE_CHART_INCHES = 6.0

# Ile znaków ma pomieścić zwinięte pole wyboru wykresu. Najdłuższa nazwa liczy
# 28 znaków („Wierność i nasycenie (TM-30)"), a niemieckie i angielskie po 27
_CHART_NAME_WIDTH = 28

# Jasna poduszka pod podpisem. Wartości FWHM stoją tuż nad swoimi znacznikami
# i przy niskich wartościach częściowo na nie wchodziły — czerwona cyfra na
# czerwonym rombie jest nie do odczytania
_MARKER_LABEL_BACKDROP = dict(
    boxstyle="round,pad=0.12", facecolor="#ffffff", edgecolor="none", alpha=0.8
)

# Miejsca na podpis rombu: tuż nad nim, tuż pod nim i o wiersz dalej. Dalej
# nie odsuwam — liczba kilka wierszy nad rombem wyglądała jak wartość innego
# punktu, więc gdy tu nie ma miejsca, podpis znika, a wartość zostaje na skali.
_PODPISY_ZNACZNIKOW = ((0.0, 6.0), (0.0, -8.0), (0.0, 18.0), (0.0, -20.0))

# Miejsca, w których legenda może stanąć, gdy w wybranym zasłania znaczniki
# albo podpisy
_MIEJSCA_LEGENDY = ("upper right", "upper left", "upper center", "center right",
                    "center left", "lower right", "lower left", "lower center")

# Tyle wysokości rysunku ma zostać na samą macierz SAM, zanim zrezygnuję
# z pochylonych nazw pod kolumnami na rzecz numerów
_MACIERZ_MIN_UDZIAL = 0.45

# Karta Mieszanie: pola składników na starcie i najwięcej (kolejne dokłada
# przycisk), szerokość pola nazwy w znakach i najmniejszy wycinek diagramu
# chromatyczności wokół punktów (w jednostkach x, y). Dopasowanie wag liczy do
# ośmiu składników, ale przy tylu podobnych widmach wagi przestają być
# jednoznaczne — sześć wystarcza na oprawy RGBW, RGBA i wielokanałowe.
_MIX_START_COMPONENTS = 2
_MIX_MAX_COMPONENTS = 6
_MIX_NAME_WIDTH = 20
_MIX_CIE_MIN_SPAN = 0.03

# Poniżej tego rozmiaru opisu osi nie zmniejszam — łamię go albo chowam
_NAJMNIEJSZE_PISMO_OPISU = 6.5

# Najwięcej kolejnych przerysowań z poprawkami po ułożeniu. Każda poprawka
# tylko skraca, zmniejsza, przerzedza albo przestawia, więc łańcuch się kończy,
# ale kroków bywa kilka: opis osi (pismo, dwa wiersze), tytuł, podpisy próbek,
# legenda. Przy trzech łańcuch urywał się przed przestawieniem legendy.
_NAJWIECEJ_POPRAWEK = 8

# Tyle wysokości wykresu słupkowego może zająć legenda postawiona nad słupkami.
# Przy 40% w najmniejszym oknie nie mieściła się nawet w jednym wierszu (Ra i R9
# jeden pod drugim mają około 70 px) i wracała na wierzchołki słupków.
_LEGENDA_NAD_SLUPKAMI_MAX = 0.5

# Odstęp między wierzchołkami słupków a dolnym brzegiem legendy postawionej nad
# nimi [px]. Musi przekraczać margines, z jakim sprawdzam zasłanianie — przy
# mniejszym legenda dalej uchodziła za zasłaniającą i była przestawiana bez końca.
_ODSTEP_LEGENDY_PX = 12

# Wykresy zakładki Analiza jako klucze tłumaczeń — sesja zapisuje klucz, bo nazwa
# zależy od języka i sesja zapisana po polsku nie wczytałaby się po angielsku
_WYKRESY_ANALIZY = (
    "chart_overlay", "chart_normalized", "chart_mean_std", "chart_cie1931",
    "chart_luminance_cct", "chart_tm30", "chart_ra_r9", "chart_integral_fwhm",
)

# Operacje przetwarzania w kolejności listy rozwijanej; ich nazwy to klucze `op_*`
# Dawna pojedyncza operacja przetwarzania z sesji i wpisów archiwum sprzed
# łączenia kroków: (odejmowanie tła, wygładzanie, normalizacja)
_DAWNE_OPERACJE = {
    "none": (False, False, "none"),
    "baseline_subtract": (True, False, "none"),
    "smooth": (False, True, "none"),
    "normalize_max": (False, False, "max"),
    "normalize_area": (False, False, "area"),
}


def _kolor_hex(rgba, zapasowy: str = "#4c72b0") -> str:
    """Kolor z palety matplotliba (krotka albo tablica numpy) zapisany jako #rrggbb."""
    try:
        return "#" + "".join(f"{int(float(skladowa) * 255):02x}" for skladowa in rgba[:3])
    except (TypeError, ValueError, IndexError):
        return zapasowy


# Na tyle krótko, żeby po dołożeniu katalogu, przedrostka i rozszerzenia
# zmieścić się w ograniczeniu długości ścieżki Windows
_MAKS_DLUGOSC_NAZWY = 80


def _nazwa_pliku(tekst: str, zapasowa: str = "archiwum") -> str:
    """Tekst nadający się na nazwę pliku: bez spacji i znaków, których Windows nie dopuszcza.

    Nazwa wpisu archiwum jest dowolna, a trafia do okna zapisu jako
    proponowana nazwa pliku — „Seria 3/4" czy „LED: 2700 K" nią nie są.

    Długość jest ucinana, bo ścieżka w Windowsie ma ograniczenie: nazwa wpisu
    licząca trzysta znaków dawała nazwę, której system odmawiał przyjęcia, i to
    dopiero w oknie zapisu, już po wybraniu miejsca. Nazw dawnych urządzeń
    (`CON`, `NUL`, `COM1`) nie ruszam: sprawdzone na Windows 11, plik `CON.png`
    w zwykłym katalogu powstaje normalnie, a jedyne wywołanie tej funkcji i tak
    dokłada przedrostek.
    """
    nazwa = re.sub(r'[\\/:*?"<>|\s]+', "_", tekst).strip("._")
    if len(nazwa) > _MAKS_DLUGOSC_NAZWY:
        nazwa = nazwa[:_MAKS_DLUGOSC_NAZWY].rstrip("._")
    return nazwa or zapasowa


def _zakres_slupkow(wartosci) -> tuple[float, float]:
    """Górna i dolna granica wykresu słupkowego — zakres zawsze obejmuje zero.

    Zero jest granicą zakresu, a nie jego środkiem: dla samych wartości
    dodatnich wypada na dole, dla samych ujemnych na górze. Chodzi o to, żeby
    słupki wyrastały z linii zera, a nie z przypadkowego poziomu, bo inaczej
    stosunek ich wysokości nie odpowiada stosunkowi wartości.

    Same zera dawały granice osi 0–0, na które matplotlib odpowiada
    ostrzeżeniem i osią bez skali, a słupek ujemny przy dolnej granicy
    przyklejonej do zera w ogóle nie był widoczny.
    """
    skonczone = [float(v) for v in wartosci if v is not None and math.isfinite(float(v))]
    gora = max(skonczone + [0.0])
    dol = min(skonczone + [0.0])
    if gora == dol:
        gora = 1.0
    return gora, dol


def _nachodza(a, b) -> bool:
    """Czy dwa obrysy na rysunku zachodzą na siebie o więcej niż piksel."""
    return (min(a.x1, b.x1) - max(a.x0, b.x0) > 1
            and min(a.y1, b.y1) - max(a.y0, b.y0) > 1)

# Największa część wysokości ekranu, jaką wolno zająć oknu
_MAX_SCREEN_FRACTION = 0.92


def _ustaw_okno_domyslne(root: tk.Tk) -> None:
    """Czyni podane okno oknem domyślnym biblioteki tkinter.

    `tk.StringVar()` i pokrewne, tworzone bez wskazania okna, sięgają po okno
    domyślne. Wskaźnik na nie znika, gdy zamknie się okno, które powstało jako
    pierwsze — u nas jest nim ekran powitalny. Bez tego wszystko, co program
    tworzy po jego zamknięciu, kończyło się błędem.
    """
    if getattr(tk, "_default_root", None) is None:
        tk._default_root = root


def _katalog_zapisywalny(katalog: Path) -> bool:
    """Czy da się w tym katalogu utworzyć plik.

    Samo `os.access` nie wystarcza: w systemie Windows potrafi zwrócić prawdę
    dla folderu, w którym zapis i tak kończy się odmową dostępu. Sprawdzam więc
    zapisem próbnym.
    """
    try:
        katalog.mkdir(parents=True, exist_ok=True)
        proba = katalog / ".proba_zapisu"
        proba.touch()
        proba.unlink()
        return True
    except OSError:
        return False


def _katalog_danych() -> Path:
    """Gdzie trzymać archiwum pomiarów.

    Zainstalowany program startuje z katalogiem roboczym ustawionym na folder
    instalacji. Gdy da się w nim pisać — tak jest przy instalacji na pulpicie —
    baza powstaje obok programu. Gdy nie, bo program trafił na przykład do
    „Program Files", próba założenia `archive` kończyłaby się odmową dostępu,
    zanim okno zdążyłoby się pojawić, więc baza idzie do profilu użytkownika.
    Uruchomiony z własnego folderu (z rozpakowanego archiwum albo ze źródeł)
    pisze obok siebie.
    """
    biezacy = Path.cwd()
    if _katalog_zapisywalny(biezacy):
        return biezacy
    lokalne = os.environ.get("LOCALAPPDATA")
    profil = Path(lokalne) / "SpektroMetryka" if lokalne else Path.home() / ".spektrometryka"
    if _katalog_zapisywalny(profil):
        return profil
    # Ostatnia deska ratunku. Archiwum przestaje wtedy przechowywać cokolwiek
    # między uruchomieniami, ale program się otwiera — a brak miejsca na bazę
    # nie jest powodem, żeby nie dało się obejrzeć widm.
    return Path(tempfile.gettempdir()) / "SpektroMetryka"


def _katalog_wynikow() -> Path:
    """Gdzie proponować zapis wyników analizy.

    Ta sama zasada co przy archiwum, ale wyniki ogląda człowiek, więc gdy nie
    da się pisać obok programu, proponuję Dokumenty, a nie ukryty folder
    z danymi aplikacji.
    """
    biezacy = Path.cwd()
    if _katalog_zapisywalny(biezacy):
        return biezacy / "output"
    dokumenty = Path.home() / "Documents"
    baza = dokumenty if dokumenty.is_dir() else Path.home()
    return baza / "SpektroMetryka" / "output"

# Pola, w których skróty klawiszowe muszą ustąpić wpisywanemu tekstowi
_TEXT_INPUT_CLASSES = frozenset({"TEntry", "Entry", "Text", "TSpinbox", "Spinbox"})

_DEFAULT_SMOOTH_NM = 10.0

# Przybliżony krok siatki spektrometru — służy wyłącznie do przeliczenia okna
# wygładzania z zapisanych wcześniej sesji, w których podawano je w punktach.
_LEGACY_STEP_NM = 2.0

# Zmiana przybliżenia na jeden skok kółka. 0,85 daje wrażenie płynnego
# przybliżania — przy 0,5 jeden skok wyrzucał poza interesujący fragment.
_ZOOM_KROK = 0.85


def _calka(y: np.ndarray, x: np.ndarray) -> float:
    """Pole pod krzywą metodą trapezów.

    `np.trapz` znika w numpy 2.0 na rzecz `np.trapezoid`, a instalacje bywają
    starsze — stąd wybór w czasie działania, taki sam jak w `analysis`.
    """
    trapezoid = getattr(np, "trapezoid", None) or np.trapz
    return float(trapezoid(y, x))


def _z_ctrl(zdarzenie: object) -> bool:
    """Czy zdarzenie myszy przyszło z wciśniętym klawiszem Ctrl.

    Pole `modifiers` matplotlib bierze wprost ze stanu klawiatury zgłoszonego
    przez system, więc działa zawsze. Pole `key` pochodzi z osobnego śledzenia
    klawiszy na kanwie i bywa puste, dopóki użytkownik nie kliknie wykresu —
    samo nie wystarcza, ale zostawiam je dla starszych wersji biblioteki.
    """
    modyfikatory = getattr(zdarzenie, "modifiers", None) or ()
    if "ctrl" in modyfikatory or "control" in modyfikatory:
        return True
    return (getattr(zdarzenie, "key", None) or "") == "control"


def _osie_w_tym_miejscu(ax) -> list:
    """Osie zajmujące ten sam prostokąt rysunku — czyli wykres i jego druga oś Y.

    Wykresy „Natężenie oświetlenia i CCT" oraz „Całka i FWHM" to dwa układy
    współrzędnych leżące jeden na drugim. Ustawienia widoku muszą obejmować
    oba, inaczej na przykład siatka znika spod słupków, a zostaje pod rombami.
    """
    figura = getattr(ax, "figure", None)
    if figura is None:
        return [ax]
    polozenie = ax.get_position().bounds
    return [osie for osie in figura.axes if osie.get_position().bounds == polozenie] or [ax]


def _miesci_sie_w_rysunku(ramka, figura, zapas: float = 1.0) -> bool:
    """Czy prostokąt leży w całości w obrębie rysunku (z zapasem w pikselach)."""
    brzeg = figura.bbox
    return (ramka.x0 >= brzeg.x0 - zapas and ramka.x1 <= brzeg.x1 + zapas
            and ramka.y0 >= brzeg.y0 - zapas and ramka.y1 <= brzeg.y1 + zapas)


def _zakres_po_zoomie(
    zakres: tuple[float, float], ulamek: float, skala: float, typ_skali: str,
) -> tuple[float, float]:
    """Nowe granice osi po przybliżeniu, z punktem pod kursorem w miejscu.

    `ulamek` to położenie kursora na osi liczone od jej początku (0) do końca
    (1). Przy skali logarytmicznej ściskam zakres w logarytmach, bo tam równym
    odstępom na ekranie odpowiadają równe odstępy logarytmu, a nie wartości.
    """
    dol, gora = float(zakres[0]), float(zakres[1])
    logarytm = typ_skali == "log"
    if logarytm:
        if dol <= 0.0 or gora <= 0.0:
            return float(zakres[0]), float(zakres[1])
        dol, gora = math.log10(dol), math.log10(gora)

    punkt = dol + ulamek * (gora - dol)
    nowy_dol = punkt - (punkt - dol) * skala
    nowa_gora = punkt + (gora - punkt) * skala
    if logarytm:
        nowy_dol, nowa_gora = 10.0 ** nowy_dol, 10.0 ** nowa_gora
    return nowy_dol, nowa_gora


def _kroki_z_zapisu(payload: dict[str, object]) -> tuple[bool, bool, str] | None:
    """Kroki przetwarzania z sesji albo wpisu archiwum; None, gdy zapis ich nie podaje.

    Nowszy zapis ma osobne pole dla każdego kroku, starszy — jedną operację.
    """
    if any(klucz in payload for klucz in ("processing_baseline", "processing_smooth", "processing_normalize")):
        normalizacja = payload.get("processing_normalize")
        return (payload.get("processing_baseline") is True,
                payload.get("processing_smooth") is True,
                normalizacja if normalizacja in _NORMALIZACJE else "none")
    dawna = payload.get("processing_operation")
    return _DAWNE_OPERACJE.get(dawna) if isinstance(dawna, str) else None


def _smooth_width_from_payload(payload: dict[str, object]) -> float:
    """Odczytuje szerokość wygładzania z sesji, obsługując starszy zapis.

    Do wersji z oknem punktowym w pliku zapisywany był klucz `smooth_window`
    (liczba próbek). Przeliczamy go na nanometry, żeby wczytane sesje dawały
    zbliżony efekt zamiast skrajnie wąskiego okna.
    """
    if "smooth_window_nm" in payload:
        try:
            return max(0.0, float(payload["smooth_window_nm"]))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return _DEFAULT_SMOOTH_NM

    try:
        return max(0.0, float(payload["smooth_window"]) * _LEGACY_STEP_NM)  # type: ignore[arg-type]
    except (KeyError, TypeError, ValueError):
        return _DEFAULT_SMOOTH_NM


# Znaki przy prawym brzegu list plików: w spoczynku szare, żeby nie przekrzykiwały
# nazw, a w kolorze akcji pod kursorem i — na liście wczytanych — przy plikach już
# dodanych do wybranych
_ZNACZNIK_SPOCZYNEK = "#9aa3ad"
_ZNACZNIK_DODAJ = "#1e8449"
_ZNACZNIK_USUN = "#c0392b"
# Kolor nazwy pliku wybranego do analizy — na liście wczytanych i na liście wybranych
_TEKST_WYBRANEGO = "#1e8449"
_RAMKA_LISTY = "#abadb3"
_RAMKA_LISTY_AKTYWNA = "#0078d7"


def _obszar_monitora(widget, x: int, y: int) -> tuple[int, int, int, int]:
    """Obszar roboczy monitora, na którym leży punkt: (lewo, góra, prawo, dół), bez paska zadań.

    `winfo_screenwidth` zna tylko monitor główny. Okno przesunięte na drugi,
    większy monitor dostawało podpowiedzi i okno rozmiaru przerzucane z powrotem
    na główny, bo ich położenie było przycinane do jego szerokości.
    """
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class _InfoMonitora(ctypes.Structure):
                """Odpowiednik struktury MONITORINFO z WinAPI — obszar monitora i obszar
                roboczy (bez paska zadań).
                """
                _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                            ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

            user32 = ctypes.windll.user32
            user32.MonitorFromPoint.restype = wintypes.HMONITOR
            user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
            monitor = user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2)  # najbliższy monitor
            info = _InfoMonitora()
            info.cbSize = ctypes.sizeof(_InfoMonitora)
            if monitor and user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                obszar = info.rcWork
                return obszar.left, obszar.top, obszar.right, obszar.bottom
        except Exception:
            # Pytanie o monitor idzie wprost do WinAPI, więc zawieść może na
            # każdym kroku: innej wersji Windowsa, zdalnym pulpicie, pustym
            # wskaźniku. Rozmiar okna to nie powód, żeby program nie wstał —
            # niżej zostaje cały ekran, czyli to, co było przed tą funkcją.
            pass
    return 0, 0, widget.winfo_screenwidth(), widget.winfo_screenheight()


class _Podpowiedz:
    """Podpowiedź przy przycisku: pogrubiony tytuł, pod nim wiersze z pogrubioną etykietą.

    Tekst to tytuł i wiersze „etykieta: opis", rozdzielone znakiem nowego
    wiersza. Podpowiedź matplotliba to jedna etykieta jednym pismem — nie da
    się w niej pogrubić „Lewy przycisk:", a bez tego trzy zdania zlewały się
    w jeden blok, w którym trzeba było szukać, co robi który przycisk myszy.
    """

    _OPOZNIENIE_MS = 400
    _TLO = "#ffffff"

    def __init__(self, widget: tk.Widget, tekst: str) -> None:
        self.widget = widget
        self.tekst = tekst
        self._okno: tk.Toplevel | None = None
        self._zaplanowane: str | None = None
        widget.bind("<Enter>", self._zaplanuj, add="+")
        widget.bind("<Leave>", self._schowaj, add="+")
        widget.bind("<ButtonPress>", self._schowaj, add="+")

    def _zaplanuj(self, _event: object = None) -> None:
        self._anuluj()
        self._zaplanowane = self.widget.after(self._OPOZNIENIE_MS, self._pokaz)

    def _anuluj(self) -> None:
        if self._zaplanowane is not None:
            try:
                self.widget.after_cancel(self._zaplanowane)
            except tk.TclError:
                pass
            self._zaplanowane = None

    def _pokaz(self) -> None:
        self._zaplanowane = None
        try:
            if self._okno is not None or not self.widget.winfo_exists():
                return
        except tk.TclError:
            return
        okno = tk.Toplevel(self.widget)
        okno.overrideredirect(True)
        ramka = tk.Frame(okno, background=self._TLO, borderwidth=1, relief=tk.SOLID)
        ramka.pack()
        tytul, *wiersze = self.tekst.split("\n")
        tk.Label(ramka, text=tytul, font=("Segoe UI", 9, "bold"), background=self._TLO,
                 anchor="w").grid(row=0, column=0, columnspan=2, sticky="w", padx=6, pady=(4, 2))
        for numer, wiersz in enumerate(wiersze, start=1):
            etykieta, dwukropek, opis = wiersz.partition(": ")
            dol = 4 if numer == len(wiersze) else 1
            if dwukropek:
                tk.Label(ramka, text=f"{etykieta}:", font=("Segoe UI", 9, "bold"), background=self._TLO,
                         anchor="w").grid(row=numer, column=0, sticky="w", padx=(6, 4), pady=(1, dol))
                tk.Label(ramka, text=opis, font=("Segoe UI", 9), background=self._TLO,
                         anchor="w").grid(row=numer, column=1, sticky="w", padx=(0, 6), pady=(1, dol))
            else:
                tk.Label(ramka, text=wiersz, font=("Segoe UI", 9), background=self._TLO,
                         anchor="w").grid(row=numer, column=0, columnspan=2, sticky="w", padx=6, pady=(1, dol))
        okno.update_idletasks()
        # Pasek stoi na dole okna, więc podpowiedź idzie nad przycisk — pod nim
        # wychodziłaby poza ekran
        x = self.widget.winfo_rootx() + self.widget.winfo_width() + 4
        y = self.widget.winfo_rooty() - okno.winfo_reqheight() - 4
        lewo, gora, prawo, _dol = _obszar_monitora(self.widget, self.widget.winfo_rootx(), self.widget.winfo_rooty())
        if y < gora:
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        x = max(lewo, min(x, prawo - okno.winfo_reqwidth() - 4))
        okno.geometry(f"+{x}+{y}")
        self._okno = okno

    def _schowaj(self, _event: object = None) -> None:
        self._anuluj()
        if self._okno is not None:
            try:
                self._okno.destroy()
            except tk.TclError:
                pass
            self._okno = None


class _PasekWykresu(NavigationToolbar2Tk):
    """Pasek pod wykresem: podpowiedzi w języku okna i bez okna marginesów.

    Podpowiedzi matplotliba są po angielsku i nie mówią, jak oddalić
    powiększenie — po „Zoom to rectangle" nie było wiadomo, że wraca się
    domkiem albo prostokątem zaznaczonym prawym przyciskiem. Przycisk
    „Configure subplots" otwierał okno z polami left, bottom, wspace, hspace,
    które przy układzie wiązanym nic nie robi: matplotlib tylko ostrzega, że
    układ jest z nim niezgodny, a wykres zostaje bez zmian. Tego przycisku
    więc nie ma.

    `zapis=False` — bez przycisku zapisu. W zakładce Analiza wykres zapisuje
    „Eksportuj PNG", z wyborem rozmiaru i tytułów; drugi przycisk zapisujący
    ten sam wykres bez tych możliwości tylko mylił.
    """

    def __init__(self, canvas, window, zapis: bool = True) -> None:
        # Pozycje ustawiam na obiekcie przed konstruktorem — to on buduje z nich
        # przyciski. Bez podpowiedzi matplotliba: dokładam własne, niżej.
        pozycje = [
            ("Home", None, "home", "home"),
            ("Back", None, "back", "back"),
            ("Forward", None, "forward", "forward"),
            (None, None, None, None),
            ("Pan", None, "move", "pan"),
            ("Zoom", None, "zoom_to_rect", "zoom"),
        ]
        if zapis:
            pozycje += [(None, None, None, None), ("Save", None, "filesave", "save_figure")]
        self.toolitems = tuple(pozycje)
        super().__init__(canvas, window)
        self._podpowiedzi = {
            nazwa: _Podpowiedz(self._buttons[nazwa], tekst)
            for nazwa, tekst in (
                ("Home", t("toolbar_home")), ("Back", t("toolbar_back")),
                ("Forward", t("toolbar_forward")), ("Pan", t("toolbar_pan")),
                ("Zoom", t("toolbar_zoom")), ("Save", t("toolbar_save")),
            )
            if nazwa in self._buttons
        }


class _ListaZPrzyciskiem(tk.Listbox):
    """Lista plików z wąską kolumną klikalnych znaków przy prawym brzegu.

    Dodawanie dwuklikiem i usuwanie klawiszem Delete były niewidoczne — nic na
    liście nie mówiło, że da się to zrobić. Przy każdym wpisie stoi więc znak:
    + albo ✓ na liście wczytanych (dodaj do wybranych / już wybrany), ✕ na liście
    wybranych (usuń).

    `tk.Listbox` nie umie narysować niczego przy prawym brzegu wiersza, więc znaki
    leżą w bliźniaczej liście obok. Wstawianie, usuwanie, przewijanie i zaznaczenie
    przechodzą przez tę klasę, dzięki czemu obie mają zawsze te same wiersze, a
    kilkanaście miejsc wypełniających listę nie musi wiedzieć o drugiej kolumnie.
    """

    def __init__(self, master, *, znak: str, kolor_aktywny: str,
                 akcja, po_zmianie=None, znak_nieaktywny: str | None = None,
                 tekst_aktywny: str | None = None, **opcje) -> None:
        super().__init__(master, **opcje)
        self._znak = znak
        # Na liście wczytanych stan pliku widać po znaku i po kolorze nazwy:
        # zielona nazwa z ✓ przy wybranym, + przy niewybranym. Dawniej różnił je
        # tylko kolor małego haczyka i łatwo było tego nie zauważyć. Zielone tło
        # wiersza za bardzo rzucało się w oczy i wyglądało na zaznaczenie listy.
        self._znak_nieaktywny = znak_nieaktywny or znak
        self._tekst_aktywny = tekst_aktywny
        self._kolor_aktywny = kolor_aktywny
        self._akcja = akcja
        self._po_zmianie = po_zmianie
        self._aktywne: set[int] = set()
        self._pod_kursorem: int | None = None
        self._wcisniety: int | None = None
        # Wiersz właśnie kliknięty: do zjechania z niego kursorem nie pokazuje
        # podglądu. Inaczej po kliknięciu szarego haczyka podgląd „po kliknięciu"
        # dalej odwracał kolor i wyglądało, jakby kliknięcie nic nie zrobiło.
        self._wyciszony: int | None = None

        self.znaczniki = tk.Listbox(
            master, width=2, justify=tk.CENTER, activestyle="none",
            exportselection=False, takefocus=0, cursor="hand2",
            height=opcje.get("height", 10), font=self.cget("font"),
            borderwidth=0, highlightthickness=0,
            background=self.cget("background"), foreground=_ZNACZNIK_SPOCZYNEK,
            selectbackground=self.cget("selectbackground"),
            selectforeground=self.cget("selectforeground"),
        )
        self.bind("<<ListboxSelect>>", lambda _e: self._przepisz_zaznaczenie(), add="+")
        # Własna obsługa myszy zamiast domyślnej: klik w znak ma wykonać akcję,
        # a nie zaznaczać wiersza w kolumnie znaków
        self.znaczniki.bind("<Button-1>", self._wcisnij)
        self.znaczniki.bind("<ButtonRelease-1>", self._pusc)
        self.znaczniki.bind("<B1-Motion>", lambda _e: "break")
        # Dwuklik w ✕ usuwałby dwa wiersze: po pierwszym na miejsce usuniętego
        # wskakuje następny
        self.znaczniki.bind("<Double-Button-1>", lambda _e: "break")
        self.znaczniki.bind("<Motion>", self._najedz)
        self.znaczniki.bind("<Leave>", lambda _e: self._najedz(None))
        self.znaczniki.configure(yscrollcommand=self._znaczniki_przewiniete)

    # --- operacje na wierszach, powielane w kolumnie znaków ---

    def insert(self, index, *elements):
        super().insert(index, *elements)
        self.znaczniki.insert(index, *([self._znak_nieaktywny] * len(elements)))
        self._zmieniono()

    def delete(self, first, last=None):
        super().delete(first, last)
        self.znaczniki.delete(first, last)
        self._pod_kursorem = None
        self._przepisz_zaznaczenie()
        self._zmieniono()

    def selection_set(self, first, last=None):
        super().selection_set(first, last)
        self._przepisz_zaznaczenie()

    def selection_clear(self, first, last=None):
        super().selection_clear(first, last)
        self._przepisz_zaznaczenie()

    def ustaw_aktywne(self, indeksy) -> None:
        """Wiersze, których znak stale ma kolor akcji — np. plik już dodany."""
        self._aktywne = set(indeksy)
        zmienione = False
        for wiersz in range(self.znaczniki.size()):
            znak = self._znak if wiersz in self._aktywne else self._znak_nieaktywny
            if self.znaczniki.get(wiersz) != znak:
                # Listbox nie zmienia tekstu wpisu — wymieniam cały wpis
                self.znaczniki.delete(wiersz)
                self.znaczniki.insert(wiersz, znak)
                zmienione = True
            self._pokoloruj(wiersz)
        if zmienione:
            self._przepisz_zaznaczenie()

    # --- wewnętrzne ---

    def _zmieniono(self) -> None:
        if self._po_zmianie is not None:
            self._po_zmianie()

    def _przepisz_zaznaczenie(self) -> None:
        self.znaczniki.selection_clear(0, tk.END)
        for indeks in self.curselection():
            self.znaczniki.selection_set(indeks)

    def _znaczniki_przewiniete(self, first: str, _last: str) -> None:
        # Kółko myszy nad kolumną znaków przewija tylko ją — lista idzie za nią
        if abs(self.yview()[0] - float(first)) > 1e-9:
            self.yview_moveto(first)

    def _pokoloruj(self, wiersz: int) -> None:
        # Pod kursorem znak pokazuje stan po kliknięciu: szary haczyk
        # zazielenia się, zielony szarzeje, a ✕ robi się czerwony
        podglad = wiersz == self._pod_kursorem and wiersz != self._wyciszony
        aktywny = (wiersz in self._aktywne) != podglad
        self.znaczniki.itemconfigure(
            wiersz, foreground=self._kolor_aktywny if aktywny else _ZNACZNIK_SPOCZYNEK
        )
        if self._tekst_aktywny is not None:
            kolor = self._tekst_aktywny if wiersz in self._aktywne else self.cget("foreground")
            self.itemconfigure(wiersz, foreground=kolor)

    def _wiersz(self, event) -> int | None:
        """Wiersz pod kursorem albo None, gdy kursor jest poniżej ostatniego."""
        ile = self.znaczniki.size()
        if ile == 0:
            return None
        wiersz = int(self.znaczniki.nearest(event.y))
        ramka = self.znaczniki.bbox(wiersz)
        if not ramka or not (ramka[1] - 1 <= event.y <= ramka[1] + ramka[3] + 1):
            return None
        return wiersz

    def _najedz(self, event) -> None:
        wiersz = None if event is None else self._wiersz(event)
        if wiersz != self._wyciszony and self._wyciszony is not None:
            wyciszony, self._wyciszony = self._wyciszony, None
            if wyciszony < self.znaczniki.size():
                self._pokoloruj(wyciszony)
        if wiersz == self._pod_kursorem:
            return
        poprzedni, self._pod_kursorem = self._pod_kursorem, wiersz
        for w in (poprzedni, wiersz):
            if w is not None and w < self.znaczniki.size():
                self._pokoloruj(w)

    def _wcisnij(self, event) -> str:
        self._wcisniety = self._wiersz(event)
        return "break"

    def _pusc(self, event) -> str:
        wiersz = self._wiersz(event)
        wcisniety, self._wcisniety = self._wcisniety, None
        # Akcja tylko wtedy, gdy przycisk puszczono nad tym samym znakiem —
        # jak przy zwykłym przycisku, zjechanie kursorem odwołuje kliknięcie
        if wiersz is not None and wiersz == wcisniety:
            self._akcja(wiersz)
            # Usunięcie wiersza zeruje stan kursora — przywracam go, ale bez
            # podglądu, bo na to miejsce mógł wskoczyć sąsiedni wpis
            self._pod_kursorem = self._wyciszony = wiersz
            if wiersz < self.znaczniki.size():
                self._pokoloruj(wiersz)
        return "break"


class SpektroMetrykaApp:
    """Całe okno programu: stan, elementy sterujące i wykresy.

    Trzyma wczytane widma (`records_by_path`), wybór użytkownika
    (`_selected_list_keys`) oraz ustawienia widoku jako zmienne tkinter —
    z nich powstaje potem zapis sesji i wpis archiwum.

    Liczenia nie prowadzi: woła `pipeline` albo wprost `analysis` i pokazuje
    wynik. Przebieg analizy idzie w osobnym wątku, więc wszystko, co dotyka
    widgetów, wraca do wątku okna przez `_run_on_ui_thread`.
    """
    def __init__(self, root: tk.Tk) -> None:
        """Zbiera stan okna i ustawienia, a na końcu buduje interfejs.

        Przechwytywanie błędów (`report_callback_exception`) ustawiane jest
        pierwszą instrukcją, żeby objąć także samo budowanie interfejsu.
        Rozmiar okna bierze się z rozmiaru ekranu; najmniejszy dopuszczalny
        ustala później `_zastosuj_rozmiar_minimalny`, bo wymaga gotowego układu.
        """
        self.root = root
        # Zaraz na starcie, żeby objąć również budowanie interfejsu
        self._blad_pokazany = False
        self.root.report_callback_exception = self._zglos_blad_okna
        # Nazwa programu przed tłumaczonym opisem: pasek okna i pasek zadań
        # były jedynym miejscem, gdzie program się przedstawia, a nie padała
        # w nich żadna nazwa — po samym „Analiza danych spektralnych" nie dało
        # się poznać, z czego pochodzi zrzut ekranu. Sama nazwa zostaje
        # nieprzetłumaczona, bo jest nazwą własną.
        self.root.title(f"{APP_NAME} — {t('window_title')}")
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        width = min(1240, int(screen_w * 0.9))
        height = min(820, int(screen_h * 0.9))
        self.root.geometry(f"{width}x{height}")
        # Minimum ustalane po zbudowaniu interfejsu — patrz _zastosuj_rozmiar_minimalny

        self.selected_files: list[Path] = []
        self.records_by_path: dict[str, SpectrumRecord] = {}
        # Słownik stylów: {path_str: {"color": "#rrggbb" | None, "width": float}}
        self._spectrum_styles: dict[str, dict] = {}
        self._chart_bg_color = tk.StringVar(master=self.root, value="#ffffff")
        self.preview_path: str | None = None
        self._files_list_keys: list[str] = []
        self.file_filter = tk.StringVar(master=self.root, value="")
        self._filter_summary_var = tk.StringVar(master=self.root, value="")
        self.reference_var = tk.StringVar(master=self.root, value="")
        self._reference_df = None
        self.archive_store = ArchiveStore(_katalog_danych() / "archive" / "spektrometryka_archive.db")
        self.archive_window: tk.Toplevel | None = None
        self.archive_search = tk.StringVar(master=self.root, value="")
        self.archive_date_from = tk.StringVar(master=self.root, value="")
        self.archive_date_to = tk.StringVar(master=self.root, value="")
        self.archive_tree: ttk.Treeview | None = None
        self.thumbnail_widgets: list[tuple[FigureCanvasTkAgg, tk.Widget]] = []
        # Policzone metryki — patrz _metrics_for
        self._metrics_cache: dict[tuple, SpectrumMetrics] = {}
        # Czy trwa przebieg analizy — patrz run_analysis
        self._analysis_running = False
        self.focused_path: str | None = None
        # Obszary przewijane kółkiem myszy — patrz _on_mousewheel
        self._scrollable_canvases: list[tk.Canvas] = []
        # Zadania zlecone przez wątki robocze — patrz _run_on_ui_thread
        self._ui_queue: queue.Queue = queue.Queue()
        self._ui_queue_after_id: str | None = None

        self.output_dir = tk.StringVar(master=self.root, value=str(self._default_output_dir()))
        self.generate_plots = tk.BooleanVar(master=self.root, value=True)
        self.generate_pdf = tk.BooleanVar(master=self.root, value=True)
        self.generate_json = tk.BooleanVar(master=self.root, value=True)
        self.generate_svg = tk.BooleanVar(master=self.root, value=True)
        self.auto_refresh_plot = tk.BooleanVar(master=self.root, value=True)
        self.show_grid = tk.BooleanVar(master=self.root, value=True)
        # Pas barw widmowych pod krzywymi. Domyślnie wyłączony — przy porównywaniu
        # kilkunastu widm barwne tło utrudnia odczyt cienkich linii.
        self.spectral_background = tk.BooleanVar(master=self.root, value=False)
        # Czcionka na wykresach i zapisywanych obrazkach: krój i wielkość
        # w punktach. Wielkość to mnożnik pisma wątku okna (`plotting.font_scale`),
        # krój — ustawienie całego programu (`plotting.set_font_family`). Oba
        # ustawiają się razem ze zmienną, więc odświeżenie wykresu już je widzi.
        self.font_family = tk.StringVar(master=self.root, value=_KROJ_DOMYSLNY)
        self.font_size = tk.StringVar(master=self.root, value=str(_PISMO_BAZOWE))
        self._kroj_czeka = False
        _ustaw_skale_pisma(1.0)
        _ustaw_kroj(_KROJ_DOMYSLNY)
        self.font_size.trace_add("write", lambda *_: _ustaw_skale_pisma(self._skala_z_ustawien()))
        self.font_family.trace_add("write", lambda *_: self._zastosuj_kroj())
        # Paleta kolorów wykresów — tak jak wielkość czcionki osobna dla wątku
        # okna, patrz `plotting.chart_palette`
        self.chart_palette = tk.StringVar(master=self.root, value=_PALETA_DOMYSLNA)
        _ustaw_palete(_PALETA_DOMYSLNA)
        self.chart_palette.trace_add("write", lambda *_: self._po_zmianie_palety())
        self.plot_type = tk.StringVar(master=self.root, value="line")
        self.y_scale = tk.StringVar(master=self.root, value="linear")
        self.focus_mode = tk.BooleanVar(master=self.root, value=True)
        # Kroki przetwarzania — łączone, w stałej kolejności (`processing.PROCESSING_STEPS`)
        self.processing_baseline = tk.BooleanVar(master=self.root, value=False)
        self.processing_smooth = tk.BooleanVar(master=self.root, value=False)
        self.processing_normalize = tk.StringVar(master=self.root, value="none")
        self.smooth_window_nm = tk.DoubleVar(master=self.root, value=10.0)
        self.unify_grid = tk.BooleanVar(master=self.root, value=False)
        self.grid_start = tk.StringVar(master=self.root, value="")
        self.grid_end = tk.StringVar(master=self.root, value="")
        self.grid_step = tk.StringVar(master=self.root, value="1.0")

        self.x_min = tk.StringVar(master=self.root, value="")
        self.x_max = tk.StringVar(master=self.root, value="")
        self.y_min = tk.StringVar(master=self.root, value="")
        self.y_max = tk.StringVar(master=self.root, value="")
        self.status_var = tk.StringVar(master=self.root, value=t("status_initial"))

        # Układ wiązany: matplotlib przelicza marginesy przy każdej zmianie rozmiaru
        # okna. Przy stałych marginesach zwężenie okna ucinało opisy osi.
        self.figure = Figure(figsize=(5.0, 3.2), dpi=100, layout="constrained")
        self.ax = self.figure.add_subplot(111)
        self.canvas: FigureCanvasTkAgg | None = None
        self.analysis_figure: Figure | None = None
        self.analysis_canvas: FigureCanvasTkAgg | None = None
        # Odwzorowanie elementów legendy na widma — pozwala klikać po legendzie
        self._legend_targets: dict[object, str] = {}

        self._build_ui()

    def _build_ui(self) -> None:
        """Buduje cały układ okna.

        Jedna długa metoda, bo to jedna lista elementów stawianych po kolei, bez
        rozgałęzień: tytuł i pasek stanu, lewy notatnik (Lista plików, Miniatury,
        Ustawienia), prawy notatnik (Podgląd, Analiza, Porównanie, Mieszanie)
        i dziennik pod nimi. Widgety zapamiętane na `self` są potem używane przez
        metody odświeżające — stąd ich nazwy, a nie zmienne lokalne.
        """
        frame = ttk.Frame(self.root, padding=6)
        frame.pack(fill=tk.BOTH, expand=True)

        title = ttk.Label(
            frame,
            text=t("main_title"),
            font=("Segoe UI", 12, "bold"),
        )
        title.pack(anchor="w", pady=(0, 2))

        ttk.Label(frame, textvariable=self.status_var, foreground="#555555").pack(anchor="w", pady=(0, 4))

        style = ttk.Style()
        style.configure("Run.TButton", font=("Segoe UI", 10, "bold"), padding=(12, 8))
        style.configure("RunHint.TLabel", font=("Segoe UI", 9, "italic"), foreground="#444444")
        style.configure("Primary.TButton", font=("Segoe UI", 9, "bold"), padding=(8, 5))
        style.configure("Section.TLabelframe.Label", font=("Segoe UI", 10, "bold"))
        # Przełącznik wystawiony nad wykres — ma się rzucać w oczy, bo po to
        # został stamtąd wyjęty
        style.configure("Prominent.TCheckbutton", font=("Segoe UI", 9, "bold"))
        # Przycisk stojący w jednym rzędzie z przełącznikami. Zwykły ma 25 px
        # wysokości, przełącznik 21 px, więc rząd rósł o 4 px i zabierał je
        # liście wczytanych plików na niskim ekranie. Bez pionowego marginesu
        # przycisk ma 23 px — mniej motyw Windows nie pozwala.
        style.configure("Compact.TButton", padding=(6, 0))

        top_options = ttk.LabelFrame(frame, text=t("section_input"), style="Section.TLabelframe")
        top_options.pack(fill=tk.X, pady=(0, 4))

        add_button = tk.Menubutton(top_options, text=t("btn_add_files"), relief=tk.RAISED, font=("Segoe UI", 10, "bold"))
        add_menu = tk.Menu(add_button, tearoff=0)
        add_menu.add_command(label=t("btn_load_txt"), command=self.add_files)
        add_menu.add_command(label=t("btn_load_folder"), command=self.add_folder)
        add_button.configure(menu=add_menu)
        add_button.pack(side=tk.LEFT, padx=(6, 4), pady=5)
        ttk.Button(top_options, text=t("btn_load_from_archive"), command=self.open_archive_window).pack(side=tk.LEFT, padx=4, pady=5)
        ttk.Button(top_options, text=t("btn_import_session"), command=self.load_view_config).pack(side=tk.LEFT, padx=4, pady=5)
        # Wczytywanie sesji było dostępne, a zapisywanie nie — plik do wczytania
        # nie miał skąd powstać
        ttk.Button(top_options, text=t("btn_export_session"), command=self.zapisz_sesje).pack(side=tk.LEFT, padx=4, pady=5)
        self._btn_clear_list = ttk.Button(
            top_options, text=t("btn_clear_list"), command=self.clear_files)
        self._btn_clear_list.pack(side=tk.LEFT, padx=4, pady=5)

        body = ttk.Panedwindow(frame, orient=tk.HORIZONTAL)
        # Panel dzielony pakuję na samym końcu, po dolnych sekcjach — pakowany
        # wcześniej zabierałby im wysokość w niskim oknie

        left_panel = ttk.Frame(body, padding=(0, 0, 10, 0))
        right_panel = ttk.Frame(body)
        body.add(left_panel, weight=2)
        body.add(right_panel, weight=5)
        # Zapamiętane do ustawienia podziału — patrz _place_divider_once
        self._body = body
        self._left_panel = left_panel
        self._divider_binding: str | None = None

        left_notebook = ttk.Notebook(left_panel)
        left_notebook.pack(fill=tk.BOTH, expand=True)

        list_frame = ttk.Frame(left_notebook)
        thumbnails_frame = ttk.Frame(left_notebook)
        settings_frame = ttk.Frame(left_notebook)
        left_notebook.add(list_frame, text=t("tab_list"))
        left_notebook.add(thumbnails_frame, text=t("tab_thumbnails"))
        left_notebook.add(settings_frame, text=t("tab_settings"))

        # Obie listy dzielą wysokość po równo. Przy `pack` z expand=True brakujące
        # miejsce schodziło tylko z dolnej ramki, bo górna potrzebuje więcej na
        # filtr, podsumowanie i przyciski — lista wybranych zostawała z jednym
        # wierszem.
        list_frame.columnconfigure(0, weight=1)
        # Górna ramka dostaje więcej, bo mieści dodatkowo filtr i przyciski —
        # dzięki temu same listy wychodzą podobnej wysokości.
        list_frame.rowconfigure(0, weight=8, uniform="listy")
        list_frame.rowconfigure(1, weight=5, uniform="listy")

        list_box_frame = ttk.LabelFrame(list_frame, text=t("section_loaded"))
        list_box_frame.grid(row=0, column=0, sticky="nsew")
        ttk.Label(list_box_frame, text=t("hint_file_list"), foreground="#888888", font=("Segoe UI", 8)).pack(anchor="w", padx=8, pady=(4, 0))

        filter_row = ttk.Frame(list_box_frame)
        filter_row.pack(fill=tk.X, padx=8, pady=(4, 0))
        ttk.Label(filter_row, text=t("lbl_filter")).pack(side=tk.LEFT)
        self._filter_entry = ttk.Entry(filter_row, textvariable=self.file_filter)
        self._filter_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 4))
        ttk.Button(
            filter_row, text=t("btn_clear_filter"), width=8,
            command=lambda: self.file_filter.set(""),
        ).pack(side=tk.LEFT)
        # Lista przebudowuje się na bieżąco przy każdej zmianie tekstu
        self.file_filter.trace_add("write", lambda *_: self._odswiez_liste_plikow())
        ttk.Label(
            list_box_frame, textvariable=self._filter_summary_var,
            foreground="#666666", font=("Segoe UI", 8),
        ).pack(anchor="w", padx=8)

        # Przyciski pakuję przed listą i od dołu. `pack` rozdaje miejsce po
        # kolei, więc w ciasnym oknie ucina to, co ostatnie — a wcześniej były
        # to właśnie przyciski. Lista może się kurczyć, one nie.
        list_btn_row = ttk.Frame(list_box_frame)
        list_btn_row.pack(side=tk.BOTTOM, fill=tk.X, padx=8, pady=(0, 6))
        self._btn_select_all = ttk.Button(
            list_btn_row, text=t("btn_select_all"), command=self.select_all)
        self._btn_select_all.pack(side=tk.LEFT, padx=(0, 4))
        self._btn_deselect = ttk.Button(
            list_btn_row, text=t("btn_deselect"), command=self.clear_selection)
        self._btn_deselect.pack(side=tk.LEFT, padx=(0, 4))

        self.files_list = self._make_scrollable_list(
            list_box_frame, pady=(2, 4), znak="✓", kolor_aktywny=_ZNACZNIK_DODAJ,
            akcja=self._przelacz_wybor_wczytanego, znak_nieaktywny="+",
            tekst_aktywny=_TEKST_WYBRANEGO,
        )
        self.files_list.bind("<ButtonRelease-1>", self._on_loaded_click)
        self.files_list.bind("<Double-Button-1>", self._on_loaded_double_click)

        selected_box_frame = ttk.LabelFrame(list_frame, text=t("section_selected"))
        selected_box_frame.grid(row=1, column=0, sticky="nsew", pady=(8, 0))
        ttk.Label(selected_box_frame, text=t("hint_selected_list"), foreground="#888888", font=("Segoe UI", 8)).pack(anchor="w", padx=8, pady=(4, 0))
        self.selected_list = self._make_scrollable_list(
            selected_box_frame, pady=(2, 8), znak="✕", kolor_aktywny=_ZNACZNIK_USUN,
            akcja=self._usun_z_wybranych,
            # Wszystko na tej liście jest wybrane — nazwy w tym samym zielonym
            # co wybrane pliki na liście wczytanych
            foreground=_TEKST_WYBRANEGO,
        )
        self.selected_list.bind("<ButtonRelease-1>", self._on_selected_click)
        self.selected_list.bind("<Delete>", self._on_selected_delete)
        self._selected_list_keys: list[str] = []

        thumb_header = ttk.Frame(thumbnails_frame)
        thumb_header.pack(fill=tk.X, pady=(0, 4))
        ttk.Label(thumb_header, text=t("hint_thumbnails"), foreground="#666666", font=("Segoe UI", 8)).pack(side=tk.LEFT)
        ttk.Button(thumb_header, text=t("btn_refresh_thumbnails"), command=self.odswiez_miniatury).pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Button(thumb_header, text=t("btn_deselect"), command=self.clear_selection).pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Button(thumb_header, text=t("btn_select_all"), command=self.select_all).pack(side=tk.RIGHT, padx=(4, 0))

        thumbs_container = ttk.Frame(thumbnails_frame)
        thumbs_container.pack(fill=tk.BOTH, expand=True)

        self.thumbnails_canvas = tk.Canvas(thumbs_container, highlightthickness=0)
        thumb_scroll = ttk.Scrollbar(thumbs_container, orient=tk.VERTICAL, command=self.thumbnails_canvas.yview)
        self.thumbnails_canvas.configure(yscrollcommand=thumb_scroll.set)
        self._scrollable_canvases.append(self.thumbnails_canvas)
        thumb_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.thumbnails_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.thumbnails_inner = ttk.Frame(self.thumbnails_canvas)
        self.thumbnails_canvas_window = self.thumbnails_canvas.create_window((0, 0), window=self.thumbnails_inner, anchor="nw")
        self.thumbnails_inner.bind(
            "<Configure>",
            lambda _: self.thumbnails_canvas.configure(scrollregion=self.thumbnails_canvas.bbox("all")),
        )
        self.thumbnails_canvas.bind(
            "<Configure>",
            lambda event: self.thumbnails_canvas.itemconfigure(self.thumbnails_canvas_window, width=event.width),
        )

        settings_container = ttk.Frame(settings_frame)
        settings_container.pack(fill=tk.BOTH, expand=True)
        self.settings_canvas = tk.Canvas(settings_container, highlightthickness=0)
        settings_scroll = ttk.Scrollbar(settings_container, orient=tk.VERTICAL, command=self.settings_canvas.yview)
        self.settings_canvas.configure(yscrollcommand=settings_scroll.set)
        self._scrollable_canvases.append(self.settings_canvas)
        settings_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.settings_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.settings_inner = ttk.Frame(self.settings_canvas)
        self.settings_canvas_window = self.settings_canvas.create_window((0, 0), window=self.settings_inner, anchor="nw")
        self.settings_inner.bind(
            "<Configure>",
            lambda _: self.settings_canvas.configure(scrollregion=self.settings_canvas.bbox("all")),
        )
        self.settings_canvas.bind(
            "<Configure>",
            lambda event: self.settings_canvas.itemconfigure(self.settings_canvas_window, width=event.width),
        )

        list_actions = ttk.Frame(self.settings_inner)
        list_actions.pack(fill=tk.X, pady=(8, 0))
        ttk.Button(list_actions, text=t("btn_refresh_plot"), command=self.odswiez_wykres).pack(side=tk.LEFT)

        options = ttk.LabelFrame(self.settings_inner, text=t("section_plot_view"))
        options.pack(fill=tk.X, pady=(10, 0))

        ttk.Label(options, text=t("lbl_plot_type")).grid(row=0, column=0, sticky="w", padx=8, pady=6)
        plot_type_box = self._make_translated_combobox(
            options,
            variable=self.plot_type,
            keys=("line", "scatter"),
            labels=(t("plot_type_line"), t("plot_type_scatter")),
        )
        plot_type_box.grid(row=0, column=1, sticky="w", padx=8, pady=6)

        ttk.Label(options, text=t("lbl_y_scale")).grid(row=1, column=0, sticky="w", padx=8, pady=6)
        y_scale_box = self._make_translated_combobox(
            options,
            variable=self.y_scale,
            keys=("linear", "log"),
            labels=(t("y_scale_linear"), t("y_scale_log")),
        )
        y_scale_box.grid(row=1, column=1, sticky="w", padx=8, pady=6)

        ttk.Checkbutton(options, text=t("chk_show_grid"), variable=self.show_grid, command=self.odswiez_wykres).grid(
            row=2,
            column=0,
            sticky="w",
            padx=8,
            pady=4,
        )
        ttk.Checkbutton(options, text=t("chk_auto_refresh"), variable=self.auto_refresh_plot).grid(
            row=2,
            column=1,
            sticky="w",
            padx=8,
            pady=4,
        )
        ttk.Checkbutton(options, text=t("chk_focus_mode"), variable=self.focus_mode, command=self.odswiez_wykres).grid(
            row=3,
            column=0,
            columnspan=2,
            sticky="w",
            padx=8,
            pady=(0, 4),
        )
        ttk.Checkbutton(
            options, text=t("chk_spectral_background"),
            variable=self.spectral_background, command=self.odswiez_wykres,
        ).grid(
            row=4,
            column=0,
            columnspan=2,
            sticky="w",
            padx=8,
            pady=(0, 6),
        )
        # Czcionka wykresów jak w edytorze tekstu: krój i wielkość w punktach
        ttk.Label(options, text=t("lbl_font_family")).grid(row=5, column=0, sticky="w", padx=8, pady=(0, 6))
        kroje = _dostepne_kroje()
        self._pole_kroju = self._make_translated_combobox(
            options,
            variable=self.font_family,
            keys=kroje,
            labels=self._nazwy_krojow(kroje),
            width=20,
        )
        self._pole_kroju.grid(row=5, column=1, sticky="w", padx=8, pady=(0, 6))
        ttk.Label(options, text=t("lbl_font_size")).grid(row=6, column=0, sticky="w", padx=8, pady=(0, 6))
        self._make_translated_combobox(
            options,
            variable=self.font_size,
            keys=tuple(str(punkty) for punkty in _WIELKOSCI_PISMA),
            labels=tuple(f"{punkty} pt" for punkty in _WIELKOSCI_PISMA),
            width=8,
        ).grid(row=6, column=1, sticky="w", padx=8, pady=(0, 6))
        # Jedna paleta dla wszystkich wykresów: kolorowa, do druku albo dla daltonistów
        ttk.Label(options, text=t("lbl_chart_palette")).grid(row=7, column=0, sticky="w", padx=8, pady=(0, 6))
        self._make_translated_combobox(
            options,
            variable=self.chart_palette,
            keys=_PALETY,
            labels=(t("palette_color"), t("palette_print"), t("palette_colorblind")),
            width=24,
        ).grid(row=7, column=1, sticky="w", padx=8, pady=(0, 6))

        axes_frame = ttk.LabelFrame(self.settings_inner, text=t("section_axes"))
        axes_frame.pack(fill=tk.X, pady=(10, 0))

        ttk.Label(axes_frame, text=t("lbl_x_min")).grid(row=0, column=0, padx=8, pady=6, sticky="w")
        ttk.Label(axes_frame, text=t("lbl_x_max")).grid(row=0, column=1, padx=8, pady=6, sticky="w")
        ttk.Entry(axes_frame, textvariable=self.x_min, width=10).grid(row=1, column=0, padx=8, pady=(0, 8), sticky="w")
        ttk.Entry(axes_frame, textvariable=self.x_max, width=10).grid(row=1, column=1, padx=8, pady=(0, 8), sticky="w")

        ttk.Label(axes_frame, text=t("lbl_y_min")).grid(row=2, column=0, padx=8, pady=6, sticky="w")
        ttk.Label(axes_frame, text=t("lbl_y_max")).grid(row=2, column=1, padx=8, pady=6, sticky="w")
        ttk.Entry(axes_frame, textvariable=self.y_min, width=10).grid(row=3, column=0, padx=8, pady=(0, 8), sticky="w")
        ttk.Entry(axes_frame, textvariable=self.y_max, width=10).grid(row=3, column=1, padx=8, pady=(0, 8), sticky="w")

        ttk.Button(axes_frame, text=t("btn_reset_axes"), command=self.reset_axes).grid(
            row=4,
            column=0,
            columnspan=2,
            padx=8,
            pady=(4, 8),
            sticky="ew",
        )

        processing_frame = ttk.LabelFrame(self.settings_inner, text=t("section_processing"))
        processing_frame.pack(fill=tk.X, pady=(10, 0))

        # Kroki łączone zamiast jednej operacji: w danych bywa przesunięcie zera,
        # więc do porównania kształtów trzeba najpierw odjąć tło, a dopiero potem
        # znormalizować. Kolejność jest stała — patrz `processing.PROCESSING_STEPS`.
        kroki = ttk.Frame(processing_frame)
        kroki.grid(row=0, column=0, columnspan=2, padx=8, pady=(6, 2), sticky="w")
        ttk.Checkbutton(kroki, text=t("chk_baseline"), variable=self.processing_baseline,
                        command=self.odswiez_wykres).grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Checkbutton(kroki, text=t("chk_smooth"), variable=self.processing_smooth,
                        command=self.odswiez_wykres).grid(row=1, column=0, columnspan=2, sticky="w", pady=(2, 0))
        ttk.Label(kroki, text=t("lbl_normalize")).grid(row=2, column=0, sticky="w", padx=(0, 8), pady=(6, 0))
        self._make_translated_combobox(
            kroki,
            variable=self.processing_normalize,
            keys=_NORMALIZACJE,
            labels=(t("normalize_none"), t("normalize_max"), t("normalize_area")),
            width=20,
        ).grid(row=2, column=1, sticky="w", pady=(6, 0))
        ttk.Label(kroki, text=t("hint_processing_order"), foreground="#666666",
                  font=("Segoe UI", 8), wraplength=260, justify="left").grid(
            row=3, column=0, columnspan=2, sticky="w", pady=(4, 0))

        ttk.Label(processing_frame, text=t("lbl_smooth_width")).grid(row=1, column=0, padx=8, pady=6, sticky="w")
        smooth_spin = ttk.Spinbox(
            processing_frame,
            from_=1.0,
            to=100.0,
            increment=1.0,
            textvariable=self.smooth_window_nm,
            width=8,
            command=self.odswiez_wykres,
        )
        smooth_spin.grid(row=1, column=1, padx=8, pady=6, sticky="w")
        smooth_spin.bind("<Return>", self.odswiez_wykres)

        ttk.Checkbutton(
            processing_frame,
            text=t("chk_unify_grid"),
            variable=self.unify_grid,
            command=self.odswiez_wykres,
        ).grid(row=2, column=0, columnspan=2, padx=8, pady=4, sticky="w")

        ttk.Label(processing_frame, text=t("lbl_grid_start")).grid(row=3, column=0, padx=8, pady=6, sticky="w")
        ttk.Entry(processing_frame, textvariable=self.grid_start, width=10).grid(
            row=3,
            column=1,
            padx=8,
            pady=6,
            sticky="w",
        )

        ttk.Label(processing_frame, text=t("lbl_grid_end")).grid(row=4, column=0, padx=8, pady=6, sticky="w")
        ttk.Entry(processing_frame, textvariable=self.grid_end, width=10).grid(
            row=4,
            column=1,
            padx=8,
            pady=6,
            sticky="w",
        )

        ttk.Label(processing_frame, text=t("lbl_grid_step")).grid(row=5, column=0, padx=8, pady=6, sticky="w")
        ttk.Entry(processing_frame, textvariable=self.grid_step, width=10).grid(
            row=5,
            column=1,
            padx=8,
            pady=6,
            sticky="w",
        )
        ttk.Button(
            processing_frame, text=t("btn_apply_refresh"), command=self.odswiez_wykres,
        ).grid(row=6, column=0, columnspan=2, padx=8, pady=(4, 8), sticky="ew")

        # --- Tło wykresu ---
        bg_frame = ttk.LabelFrame(self.settings_inner, text=t("section_chart_bg"))
        bg_frame.pack(fill=tk.X, padx=8, pady=(8, 4))
        bg_row = ttk.Frame(bg_frame)
        bg_row.pack(fill=tk.X, padx=8, pady=6)
        ttk.Label(bg_row, text=t("lbl_chart_bg"), font=("Segoe UI", 8)).pack(side=tk.LEFT)
        self._bg_swatch = tk.Button(
            bg_row, width=4, relief="solid", cursor="hand2",
            bg=self._chart_bg_color.get(), activebackground=self._chart_bg_color.get(),
        )
        self._bg_swatch.pack(side=tk.LEFT, padx=(8, 4), ipady=3)

        def _zastosuj_tlo(color: str) -> None:
            self._chart_bg_color.set(color)
            self._bg_swatch.configure(bg=color, activebackground=color)
            self.odswiez_wykres()
            self.root.update_idletasks()

        def _pick_bg():
            result = colorchooser.askcolor(color=self._chart_bg_color.get(), title=t("dlg_pick_color"))
            if result and result[1]:
                _zastosuj_tlo(result[1])

        self._bg_swatch.configure(command=_pick_bg)

        def _reset_bg():
            _zastosuj_tlo("#ffffff")

        ttk.Button(bg_row, text=t("btn_reset_bg"), command=_reset_bg).pack(side=tk.LEFT, padx=(4, 0))

        # --- Styl widm ---
        spectrum_style_frame = ttk.LabelFrame(self.settings_inner, text=t("section_spectrum_style"))
        spectrum_style_frame.pack(fill=tk.X, padx=8, pady=(8, 8))
        style_top_row = ttk.Frame(spectrum_style_frame)
        style_top_row.pack(fill=tk.X, padx=6, pady=(4, 2))
        ttk.Label(style_top_row, text=t("hint_style"), foreground="#888888",
                  font=("Segoe UI", 8), wraplength=200).pack(side=tk.LEFT, anchor="w")
        ttk.Button(style_top_row, text=t("btn_style_reset"),
                   command=self._reset_all_styles).pack(side=tk.RIGHT)
        # Lista stylów rozwija się w całości wewnątrz przewijanych ustawień.
        # Własny pasek dawałby przewijanie w przewijaniu, a wtedy trudno trafić
        # kółkiem w ten właściwy.
        self._style_inner = ttk.Frame(spectrum_style_frame)
        self._style_inner.pack(fill=tk.X, expand=True, padx=(4, 4), pady=(0, 4))

        plot_notebook = ttk.Notebook(right_panel)
        plot_notebook.pack(fill=tk.BOTH, expand=True)
        self.plot_notebook = plot_notebook

        plot_frame = ttk.Frame(plot_notebook)
        analysis_frame = ttk.Frame(plot_notebook)
        comparison_frame = ttk.Frame(plot_notebook)
        mixing_frame = ttk.Frame(plot_notebook)
        plot_notebook.add(plot_frame, text=t("tab_preview"))
        plot_notebook.add(analysis_frame, text=t("tab_analysis"))
        plot_notebook.add(comparison_frame, text=t("tab_comparison"))
        plot_notebook.add(mixing_frame, text=t("tab_mixing"))

        def _on_tab_change(event=None):
            tab = plot_notebook.index(plot_notebook.select())
            if tab == 1:
                self._odswiez_widok_analizy()
            elif tab == 2:
                self.odswiez_karte_porownania()
            elif tab == 3:
                self.odswiez_karte_mieszania()

        plot_notebook.bind("<<NotebookTabChanged>>", _on_tab_change)

        # Pasek nad wykresem. Tła w barwach widma używam ciągle, a schowane
        # w zakładce ustawień było nie do znalezienia. To ten sam przełącznik
        # co tam — dzielą jedną zmienną, więc stan zgadza się sam, bez
        # dodatkowej synchronizacji.
        preview_bar = ttk.Frame(plot_frame, padding=(8, 4))
        preview_bar.pack(fill=tk.X)
        ttk.Checkbutton(
            preview_bar,
            text=t("chk_spectral_background"),
            variable=self.spectral_background,
            command=self.odswiez_wykres,
            style="Prominent.TCheckbutton",
        ).pack(side=tk.LEFT)

        self.canvas = FigureCanvasTkAgg(self.figure, master=plot_frame)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        # Wiązanie zakładane raz — mapa pozycji legendy odświeża się przy rysowaniu
        self.canvas.mpl_connect("pick_event", self._on_legend_pick)
        self.canvas.mpl_connect("draw_event", self._po_narysowaniu_podgladu)
        self.canvas.mpl_connect("scroll_event", self._zoom_kolkiem)

        toolbar = _PasekWykresu(self.canvas, plot_frame)
        toolbar.update()
        toolbar.pack(fill=tk.X)

        # Zakładka Analiza — wybór wykresów
        def _get_chart_names() -> list[str]:
            return [
                t("chart_overlay"),
                t("chart_normalized"),
                t("chart_mean_std"),
                t("chart_cie1931"),
                # Bez „Całek widmowych" — tę samą całkę pokazuje „Całka i FWHM"
                t("chart_luminance_cct"),
                t("chart_tm30"),
                t("chart_ra_r9"),
                t("chart_integral_fwhm"),
            ]
        self.chart1_var = tk.StringVar(master=self.root, value=t("chart_overlay"))
        self.chart2_var = tk.StringVar(master=self.root, value=t("chart_none"))

        selector_bar = ttk.Frame(analysis_frame, padding=(8, 5))
        selector_bar.pack(fill=tk.X)

        # Oba pola wyboru w jednym rzędzie. Zmierzone szerokości: para pól
        # z podpisami to 516 px po polsku, 498 po angielsku i 552 po niemiecku,
        # a najwęższy z paneli ma 591 px — mieści się wszędzie. Przyciski już
        # nie, dlatego schodzą do rzędu niżej razem z przełącznikiem tła.
        chart_row = ttk.Frame(selector_bar)
        chart_row.pack(fill=tk.X)
        ttk.Label(chart_row, text=t("lbl_chart1")).pack(side=tk.LEFT)
        # Szerokość dobrana do najdłuższej nazwy z listy. Przy 24 znakach
        # „Natężenie oświetlenia i CCT" nie mieściło się w zwiniętym polu
        ttk.Combobox(chart_row, textvariable=self.chart1_var,
                     values=_get_chart_names(), state="readonly", width=_CHART_NAME_WIDTH
                     ).pack(side=tk.LEFT, padx=(4, 0))
        ttk.Label(chart_row, text=t("lbl_chart2")).pack(side=tk.LEFT, padx=(18, 0))
        ttk.Combobox(chart_row, textvariable=self.chart2_var,
                     values=[t("chart_none")] + _get_chart_names(), state="readonly",
                     width=_CHART_NAME_WIDTH).pack(side=tk.LEFT, padx=(4, 0))

        action_row = ttk.Frame(selector_bar)
        action_row.pack(fill=tk.X, pady=(6, 0))
        # Tło działa również na wykresach tej zakładki, więc przełącznik jest
        # też tutaj — znów ta sama zmienna, więc wszystkie trzy miejsca
        # pokazują jeden stan. Odświeżam wszystko, nie tylko tę zakładkę:
        # przerysowanie samej Analizy zostawiało podgląd i miniatury ze starym
        # tłem, choć przełącznik mówił już co innego.
        self._tlo_analizy_chk = ttk.Checkbutton(
            action_row,
            text=t("chk_spectral_background"),
            variable=self.spectral_background,
            command=self.odswiez_wykres,
            style="Prominent.TCheckbutton",
        )
        self._tlo_analizy_chk.pack(side=tk.LEFT)
        # Pas barw znaczy coś tylko tam, gdzie oś pozioma jest długością fali,
        # a diagram chromatyczności ma własną wersję tej opcji. Na pozostałych
        # wykresach przełącznik nie robił nic i nie mówił o tym ani słowa —
        # stąd wyszarzenie i wyjaśnienie obok.
        self._tlo_analizy_info = ttk.Label(
            action_row, text=t("hint_background_wavelength_only"),
            foreground="#777777", font=("Segoe UI", 8),
        )
        # Bez wybranych widm wykres pokazuje tylko komunikat „brak plików",
        # więc eksport zapisałby pusty obrazek — przycisk jest wtedy wyszarzony
        # (patrz `_update_action_states`)
        self._btn_export_png = ttk.Button(action_row, text=t("btn_export_png"),
                                          command=self.eksportuj_panel)
        self._btn_export_png.pack(side=tk.RIGHT)
        # Rozmiar zapisywanego obrazka wybiera się w oknie, które otwiera ten
        # przycisk. Wcześniej stało pole wyboru obok niego: łatwo je było
        # przeoczyć, zapisać wykres w proporcjach okna i skalować go potem
        # w Wordzie. Przy kliknięciu wyboru nikt nie ominie, a okno pamięta,
        # co wybrano ostatnio.
        self._rozmiar_eksportu_klucz = _rozmiary.SCREEN_KEY
        self._rozmiar_eksportu_wlasny: ImageSize | None = None
        # Wygląd zapisywanego obrazka wybrany w oknie zapisu — pamiętany do końca
        # pracy. Czcionka None to czcionka z ustawień.
        self._wyglad_obrazka = {"legenda": "na_wykresie", "siatka": True, "liczby": True,
                                "przezroczyste": False, "czcionka": None, "pismo": None}
        ttk.Button(action_row, text=t("btn_refresh_analysis"),
                   command=self._odswiez_widok_analizy).pack(side=tk.RIGHT, padx=(0, 6))

        self.chart1_var.trace_add("write", lambda *_: self._odswiez_widok_analizy())
        self.chart2_var.trace_add("write", lambda *_: self._odswiez_widok_analizy())

        # Nazwy wykresów pokazuję na samych rysunkach, a nie na pasku nad nimi.
        # Pasek zabierał 38 pikseli wysokości i powtarzał to, co i tak widać
        # w polu wyboru tuż nad nim — a przy niskim oknie każdy piksel schodził
        # z wykresu. Podpis na rysunku ma tę przewagę, że zostaje też w pliku
        # zapisanym przyciskiem „Eksportuj PNG".

        self.analysis_figure = Figure(figsize=(5.0, 4.0), dpi=110, layout="constrained")
        self.analysis_canvas = FigureCanvasTkAgg(self.analysis_figure, master=analysis_frame)
        # Kanwa pakowana pierwsza, więc bierze całą wolną wysokość, a pasek
        # narzędzi dostaje to, co zostanie — na niskim ekranie nie zostaje nic
        # i pasek się nie pokazuje. Zostawiam tę kolejność świadomie: pasek
        # pakowany od dołu zabierał 50 z 170 pikseli wykresu, a przyciski
        # powiększania są mniej potrzebne niż sam wykres.
        self.analysis_canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        self.analysis_canvas.mpl_connect("draw_event", self._po_narysowaniu_analizy)
        self.analysis_canvas.mpl_connect("scroll_event", self._zoom_kolkiem)
        # Wykresy układam pod rozmiar rysunku: jeden pod drugim czy obok siebie,
        # ciasno czy nie, ile podpisów się zmieści. Po zmianie rozmiaru okna
        # zostawały ułożone pod stary — po maksymalizacji dwa spłaszczone wykresy
        # jeden pod drugim, z podpisami w szczelinie między nimi. Porównanie
        # i Mieszanie rysowały się od nowa, Analiza nie.
        self._rozmiar_analizy: tuple[float, ...] | None = None
        self._analiza_po_zmianie_rozmiaru: str | None = None
        self.analysis_canvas.mpl_connect("resize_event", self._po_zmianie_rozmiaru_analizy)
        analysis_toolbar = _PasekWykresu(self.analysis_canvas, analysis_frame, zapis=False)
        analysis_toolbar.update()
        analysis_toolbar.pack(fill=tk.X)

        # Zakładka Porównanie
        self._comparison_body: ttk.Frame | None = None
        # Pasek akcji w dwóch rzędach. W jednym wymuszałby okno szersze niż
        # 1100 pikseli i przycinał zawartość na mniejszych ekranach.
        comp_action = ttk.Frame(comparison_frame, padding=(8, 5))
        comp_action.pack(fill=tk.X)

        comp_row_top = ttk.Frame(comp_action)
        comp_row_top.pack(fill=tk.X)
        self._comparison_summary_var = tk.StringVar(master=self.root, value=t("comparison_initial"))
        # Przycisk pakujemy przed etykietą, inaczej długi opis zabiera całą
        # szerokość i napis na przycisku zostaje ucięty.
        ttk.Button(
            comp_row_top, text=t("btn_refresh_comparison"), command=self.odswiez_karte_porownania
        ).pack(side=tk.RIGHT)
        podsumowanie = ttk.Label(
            comp_row_top, textvariable=self._comparison_summary_var, foreground="#555555"
        )
        podsumowanie.pack(side=tk.LEFT, fill=tk.X, expand=True)
        # Opis kończy się nazwami dwóch najbardziej różnych widm i nie mieścił
        # się obok przycisku — druga nazwa była ucięta. Zawijam go do szerokości,
        # jaką etykieta dostała.
        podsumowanie.bind(
            "<Configure>",
            lambda zdarzenie: podsumowanie.configure(wraplength=max(zdarzenie.width - 4, 120)),
        )

        # Wybór wzorca i eksporty mają sens dopiero przy dwóch widmach, więc
        # `odswiez_karte_porownania` chowa oba rzędy przy mniejszej liczbie.
        # Wcześniej zostawały na ekranie — z nazwami z poprzedniego zestawu
        # i z przyciskami, które nie miały czego zapisać. Rząd z podsumowaniem
        # zostaje, bo to w nim stoi komunikat „wybierz co najmniej dwa widma".
        # Wybór wzorca mieszkał kiedyś tutaj, w nagłówku nad kartami, i przez to
        # wyglądał, jakby dotyczył wszystkiego — macierzy, metryk, zestawów.
        # Napędza zaś jedną kartę, więc stoi teraz w niej. Zmienna zostaje tu,
        # bo zapisuje się do sesji i steruje też plikiem wynikowym analizy.
        self._comp_row_reference = None
        self._reference_box = None
        self.reference_var.set(t("reference_none"))

        # Osobny rząd na eksporty. Dzielone z listą odniesienia nie mieściły się
        # w językach o dłuższych napisach — ostatni przycisk zostawał z kilkoma
        # pikselami szerokości.
        comp_row_exports = ttk.Frame(comp_action)
        comp_row_exports.pack(fill=tk.X, pady=(6, 0))
        self._comp_row_exports = comp_row_exports
        # Klucze wypisane wprost — przekazane przez zmienną znikają z pola
        # widzenia testu pilnującego kompletności tłumaczeń.
        ttk.Button(
            comp_row_exports, text=t("btn_export_metrics_csv"),
            command=self._zapisz_csv_parametrow,
        ).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(
            comp_row_exports, text=t("btn_export_pairwise_csv"),
            command=self._zapisz_csv_roznic_parami,
        ).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(
            comp_row_exports, text=t("btn_export_sets_csv"),
            command=self._zapisz_csv_zestawow,
        ).pack(side=tk.LEFT, padx=(0, 6))
        # Ten jeden eksport zależy nie od liczby widm, a od wybranego wzorca:
        # bez niego nie ma czego zapisać. Pozostałe trzy tabele istnieją zawsze,
        # gdy pasek jest widoczny. Trzymam przycisk, żeby móc go wyszarzyć —
        # program wszędzie indziej mówi „nie teraz" wyglądem kontrolki, a tu
        # pozwalał kliknąć i dopiero potem tłumaczył w okienku.
        # Eksport wzorca stoi w karcie „Względem wzorca", razem z jego wyborem —
        # pozostałe trzy tabele istnieją zawsze, więc ich przyciski zostają tu.
        self._btn_export_reference = None
        # Baner z tytułem powtarzał nazwę zakładki, a zabierał 38 px wysokości,
        # której brakowało wykresom pod nim — dlatego go tu nie ma.
        self._comparison_container = ttk.Frame(comparison_frame)
        self._comparison_container.pack(fill=tk.BOTH, expand=True)

        self._zbuduj_karte_mieszania(mixing_frame)

        self.ax.set_title(t("chart_title_preview"), fontsize=_fs(9.5), fontweight="bold", color="#2c3e50", pad=6)
        self.ax.set_xlabel(t("axis_wavelength"))
        self.ax.set_ylabel(t("axis_value"))
        self.ax.grid(True, alpha=0.2)
        self.canvas.draw_idle()
        # Dolne sekcje pakuję od dołu i przed panelem dzielonym, żeby w niskim
        # oknie to on oddawał wysokość. Kolejność pakowania jest odwrotna do
        # widocznej: na ekranie od góry Analiza, przycisk uruchomienia, dziennik.

        log_frame = ttk.LabelFrame(frame, text=t("section_log"))
        log_frame.pack(fill=tk.X, side=tk.BOTTOM, pady=(2, 0))
        # Log ma trzy wiersze i własny pasek — bez niego widać było wyłącznie
        # ogon ostatniego komunikatu, często urwany w połowie ścieżki do pliku.
        log_holder = ttk.Frame(log_frame)
        log_holder.pack(fill=tk.BOTH, expand=True, padx=6, pady=4)
        log_scroll = ttk.Scrollbar(log_holder, orient=tk.VERTICAL)
        log_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.log_text = tk.Text(log_holder, height=3, wrap=tk.WORD, yscrollcommand=log_scroll.set)
        self.log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        log_scroll.configure(command=self.log_text.yview)

        run_frame = ttk.Frame(frame)
        run_frame.pack(fill=tk.X, side=tk.BOTTOM, pady=(2, 0))
        self.run_button = ttk.Button(run_frame, text=t("btn_run_analysis"), style="Run.TButton", command=self.uruchom_analize)
        self.run_button.pack(fill=tk.X, padx=6, pady=4)

        output_frame = ttk.LabelFrame(frame, text=t("section_analysis"), style="Section.TLabelframe")
        output_frame.pack(fill=tk.X, side=tk.BOTTOM, pady=(2, 0))

        output_row = ttk.Frame(output_frame)
        output_row.pack(fill=tk.X, padx=6, pady=(4, 2))
        ttk.Label(output_row, text=t("section_output_dir")).pack(side=tk.LEFT)
        ttk.Entry(output_row, textvariable=self.output_dir).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6)
        ttk.Button(output_row, text=t("btn_select_output"), command=self.pick_output_dir).pack(side=tk.LEFT)

        export_row = ttk.Frame(output_frame)
        export_row.pack(fill=tk.X, padx=6, pady=(0, 2))
        ttk.Checkbutton(export_row, text=t("chk_generate_pdf"), variable=self.generate_pdf).pack(side=tk.LEFT, padx=(0, 10))
        ttk.Checkbutton(export_row, text=t("chk_generate_csv_json"), variable=self.generate_json).pack(side=tk.LEFT, padx=(0, 10))
        ttk.Checkbutton(export_row, text=t("chk_generate_png"), variable=self.generate_plots).pack(side=tk.LEFT, padx=(0, 10))
        ttk.Checkbutton(export_row, text=t("chk_generate_svg"), variable=self.generate_svg).pack(side=tk.LEFT, padx=(0, 10))
        # Wykresy zapisywane przez analizę mają własny rozmiar, osobny od zapisu
        # z zakładki Analiza. Pytam o niego po naciśnięciu „Uruchom analizę" —
        # patrz `uruchom_analize`.
        self._rozmiar_analizy_klucz = _rozmiary.STANDARD_KEY
        self._rozmiar_analizy_wlasny: ImageSize | None = None

        archive_row = ttk.Frame(output_frame)
        archive_row.pack(fill=tk.X, padx=6, pady=(0, 4))
        # Otwieranie archiwum jest już w górnym pasku („Wczytaj z archiwum"),
        # więc tutaj zostaje tylko zapis i wymiana plików ZIP
        self._btn_save_archive = ttk.Button(
            archive_row, text=t("btn_save_archive"), command=self.zapisz_w_archiwum)
        self._btn_save_archive.pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(archive_row, text=t("btn_export_archive_zip"), command=self.eksportuj_archiwum_zip).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(archive_row, text=t("btn_import_archive_zip"), command=self.import_archive_zip).pack(side=tk.LEFT)

        # Panel dzielony zajmuje całą wysokość, która została nad dolnymi sekcjami
        body.pack(fill=tk.BOTH, expand=True)

        self._bind_mousewheel()
        self._bind_shortcuts()
        self._drain_ui_queue()
        # Bez tego pierwszy widok pokazuje domyślne osie matplotliba od 0 do 1
        # z podpisem „Długość fali [nm]" — wygląda to jak zepsuty wykres
        self.odswiez_wykres()
        self._odswiez_widok_analizy()
        self.odswiez_miniatury()
        self._update_action_states()
        self._zastosuj_rozmiar_minimalny()

    def _make_scrollable_list(
        self, parent: tk.Misc, pady: tuple[int, int], *,
        znak: str, kolor_aktywny: str, akcja, **wyglad,
    ) -> _ListaZPrzyciskiem:
        """Lista plików z paskiem przewijania pojawiającym się w razie potrzeby.

        Bez paska widać było tylko tyle pozycji, ile zmieściło się w oknie —
        przy kilkunastu plikach reszta była nieosiągalna wzrokowo. Pasek chowa
        się, gdy wszystko i tak widać, żeby nie zabierać miejsca bez powodu.

        Ramkę rysuje pojemnik, a nie sama lista: w jej obrębie ma leżeć także
        kolumna znaków przy prawym brzegu, inaczej ✓ i ✕ wyglądałyby na coś
        spoza listy.
        """
        holder = tk.Frame(
            parent, borderwidth=0, highlightthickness=1,
            highlightbackground=_RAMKA_LISTY, highlightcolor=_RAMKA_LISTY,
        )
        holder.pack(fill=tk.BOTH, expand=True, padx=8, pady=pady)

        listbox = _ListaZPrzyciskiem(
            holder, znak=znak, kolor_aktywny=kolor_aktywny, akcja=akcja,
            po_zmianie=self._zaplanuj_znaczniki_wczytanych, **wyglad,
            selectmode=tk.BROWSE, exportselection=False, height=_LIST_ROWS,
            borderwidth=0, highlightthickness=0,
        )
        holder.configure(background=listbox.cget("background"))
        scrollbar = ttk.Scrollbar(holder, orient=tk.VERTICAL, command=listbox.yview)

        # Pasek pakujemy jako pierwszy, żeby przy ciasnym oknie miejsce
        # zabierała lista, a nie on — `pack` ucina to, co ostatnie w kolejności.
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        listbox.znaczniki.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 2))
        listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(3, 0))

        # Bez własnej obwódki lista nie pokazywała, że ma fokus klawiatury —
        # a od tego zależy, czy Delete coś usunie
        def pokaz_fokus(aktywna: bool) -> None:
            kolor = _RAMKA_LISTY_AKTYWNA if aktywna else _RAMKA_LISTY
            holder.configure(highlightbackground=kolor, highlightcolor=kolor)

        listbox.bind("<FocusIn>", lambda _e: pokaz_fokus(True), add="+")
        listbox.bind("<FocusOut>", lambda _e: pokaz_fokus(False), add="+")

        def on_scroll(first: str, last: str) -> None:
            everything_fits = float(first) <= 0.0 and float(last) >= 1.0
            if everything_fits:
                scrollbar.pack_forget()
            elif not scrollbar.winfo_ismapped():
                scrollbar.pack(side=tk.RIGHT, fill=tk.Y, before=listbox.znaczniki)
            scrollbar.set(first, last)
            listbox.znaczniki.yview_moveto(first)

        listbox.configure(yscrollcommand=on_scroll)
        return listbox

    def _zaplanuj_znaczniki_wczytanych(self) -> None:
        """Odświeża haczyki listy wczytanych raz, po całej serii zmian.

        Zaznaczenie zmienia się w kilkunastu miejscach, zawsze przez wstawienie
        albo usunięcie wiersza listy wybranych — stąd wywołanie. Odkładam je do
        chwili bezczynności, bo „Zaznacz wszystkie" przy stu plikach wstawia sto
        wierszy, a przebudowa po każdym dałaby dziesięć tysięcy przemalowań.
        """
        if getattr(self, "_znaczniki_zaplanowane", False):
            return
        self._znaczniki_zaplanowane = True
        self.root.after_idle(self._odswiez_znaczniki_wczytanych)

    def _odswiez_znaczniki_wczytanych(self) -> None:
        self._znaczniki_zaplanowane = False
        wybrane = set(getattr(self, "_selected_list_keys", []))
        klucze = getattr(self, "_files_list_keys", [])
        try:
            self.files_list.ustaw_aktywne(
                indeks for indeks, klucz in enumerate(klucze) if klucz in wybrane
            )
        except (tk.TclError, AttributeError):
            # Okno zamknięte, zanim przyszła kolej na odświeżenie
            pass

    def _zastosuj_rozmiar_minimalny(self) -> None:
        """Ustala najmniejsze okno, w którym wszystko jeszcze widać.

        Wartość liczona jest z rzeczywistego zapotrzebowania widgetów, a nie
        wpisana na sztywno — długości napisów zależą od wybranego języka.
        Wysokość pozostaje umowna, bo w pionie układ ściska się łagodnie:
        maleje obszar wykresu, a paski przycisków zachowują rozmiar.
        """
        self.root.update_idletasks()

        # Minimum nie może przekroczyć ekranu — na niskim wyświetlaczu okno
        # dostosowuje się, a obszar wykresu zmniejsza się jako pierwszy
        max_width = int(self.root.winfo_screenwidth() * _MAX_SCREEN_FRACTION)
        max_height = int(self.root.winfo_screenheight() * _MAX_SCREEN_FRACTION)

        self.root.minsize(
            min(self.root.winfo_reqwidth() + _WINDOW_WIDTH_MARGIN, max_width),
            min(self.root.winfo_reqheight(), max_height),
        )

        # Podział ustawiam dopiero, gdy okno faktycznie zostanie rozłożone —
        # wcześniej panel dzielony nie zna jeszcze swojej szerokości
        self._divider_binding = self._body.bind("<Configure>", self._place_divider_once)

    def show_shortcuts(self) -> None:
        """Okno ze spisem skrótów klawiszowych.

        Bez niego skróty pozostawały niewidoczne: aplikacja nie ma paska menu,
        więc nie było gdzie się o nich dowiedzieć.
        """
        if getattr(self, "_shortcuts_window", None) is not None:
            try:
                self._shortcuts_window.lift()
                return
            except tk.TclError:
                pass

        window = tk.Toplevel(self.root)
        window.title(t("shortcuts_title"))
        window.transient(self.root)
        window.resizable(False, False)
        self._shortcuts_window = window

        def close(_event: object = None) -> None:
            self._shortcuts_window = None
            window.destroy()

        window.protocol("WM_DELETE_WINDOW", close)
        window.bind("<Escape>", close)

        body = ttk.Frame(window, padding=16)
        body.pack(fill=tk.BOTH, expand=True)
        ttk.Label(body, text=t("shortcuts_title"),
                  font=("Segoe UI", 12, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))

        for row, (keys, description) in enumerate(self._shortcut_help(), start=1):
            ttk.Label(body, text=keys, font=("Consolas", 10)).grid(
                row=row, column=0, sticky="w", padx=(0, 18), pady=2)
            ttk.Label(body, text=description).grid(row=row, column=1, sticky="w", pady=2)

        ttk.Button(body, text=t("btn_close"), command=close).grid(
            row=len(self._shortcut_help()) + 1, column=0, columnspan=2, pady=(14, 0))

        window.update_idletasks()
        window.geometry(
            f"+{self.root.winfo_rootx() + 60}+{self.root.winfo_rooty() + 60}"
        )

    def _shortcut_help(self) -> tuple[tuple[str, str], ...]:
        return (
            ("Ctrl+O", t("btn_add_files")),
            ("Ctrl+Shift+O", t("btn_load_folder")),
            ("Ctrl+A", t("btn_select_all")),
            ("Ctrl+F", t("shortcut_focus_filter")),
            ("Ctrl+S", t("btn_save_archive")),
            ("Ctrl+R / F5", t("btn_run_analysis")),
            ("Delete", t("shortcut_delete")),
            ("Esc", t("shortcut_escape")),
            ("F1", t("shortcuts_title")),
            # Bez wpisu w tym oknie nikt by na to nie wpadł — przybliżanie
            # kółkiem nie ma własnego przycisku ani pozycji w menu
            (t("shortcut_wheel_keys"), t("shortcut_zoom_wheel")),
        )

    def _place_divider_once(self, _event: object = None) -> None:
        """Ustawia podział między listą plików a wykresami, raz po rozłożeniu okna.

        Panel dzielony rozdziela szerokość według wag, nie oglądając się na to,
        ile miejsca widgety naprawdę potrzebują. Przy proporcji 2:5 lewa strona
        dostawała mniej, niż wynosi szerokość jej przycisków, i były przycięte.
        Po ustawieniu zwalniamy wiązanie, żeby nie blokować ręcznej zmiany podziału.
        """
        try:
            if self._body.winfo_width() <= 1:
                return

            required = self._left_panel.winfo_reqwidth()
            if required > 0:
                self._body.sashpos(0, required)

            if self._divider_binding is not None:
                self._body.unbind("<Configure>", self._divider_binding)
                self._divider_binding = None
        except tk.TclError:
            pass

    def _make_translated_combobox(
        self,
        parent: tk.Widget,
        *,
        variable: tk.StringVar,
        keys: tuple[str, ...],
        labels: tuple[str, ...],
        width: int = 12,
    ) -> ttk.Combobox:
        """Lista rozwijana pokazująca przetłumaczone etykiety, przechowująca klucze.

        Wartości w `variable` pozostają niezależne od języka, dzięki czemu reszta
        kodu i zapisane sesje porównują je bez oglądania się na tłumaczenie.
        """
        key_to_label = dict(zip(keys, labels))
        label_to_key = dict(zip(labels, keys))

        display = tk.StringVar(master=self.root, value=key_to_label.get(variable.get(), labels[0]))
        box = ttk.Combobox(
            parent, textvariable=display, values=list(labels), width=width, state="readonly"
        )

        def _on_select(_event: object = None) -> None:
            variable.set(label_to_key.get(display.get(), keys[0]))
            self.odswiez_wykres()

        box.bind("<<ComboboxSelected>>", _on_select)

        def _sync_display(*_args: object) -> None:
            display.set(key_to_label.get(variable.get(), labels[0]))

        variable.trace_add("write", _sync_display)

        # Utrzymuje referencję, żeby zmienna pomocnicza nie została usunięta
        box._display_var = display  # type: ignore[attr-defined]
        return box

    # ------------------------------------------------------------------
    # Skróty klawiszowe i przewijanie kółkiem myszy
    # ------------------------------------------------------------------

    def _bind_shortcuts(self) -> None:
        """Podpina skróty klawiszowe na poziomie całego okna.

        Wiązanie globalne działa niezależnie od tego, który element ma fokus —
        wcześniej klawisz Delete reagował dopiero po kliknięciu w listę wybranych
        plików. Skróty są wyciszane podczas pisania w polach tekstowych, żeby nie
        przechwytywać znaków wpisywanych do filtra czy ścieżki folderu.
        """
        for sequence, action in (
            ("<Control-o>", self.add_files),
            ("<Control-Shift-O>", self.add_folder),
            ("<Control-a>", self.select_all),
            ("<Control-f>", self._focus_filter),
            ("<Control-s>", self.zapisz_w_archiwum),
            ("<Control-r>", self.uruchom_analize),
            ("<F5>", self.uruchom_analize),
            ("<F1>", self.show_shortcuts),
            ("<Escape>", self._clear_focus_and_selection),
            ("<Delete>", self._delete_selected_spectrum),
        ):
            self.root.bind_all(sequence, self._shortcut(action))

    def _shortcut(self, action: Callable[[], None]) -> Callable[[object], str | None]:
        """Opakowuje akcję tak, aby nie przeszkadzała przy wpisywaniu tekstu ani w innych oknach."""
        def handler(event: object = None) -> str | None:
            if self._is_typing() or not self._klawisz_z_okna_glownego(event):
                return None
            action()
            return "break"

        return handler

    def _klawisz_z_okna_glownego(self, event: object) -> bool:
        """Czy klawisz wciśnięto w oknie głównym, a nie w oknie archiwum, skrótów czy rozmiaru.

        Skróty są przypięte do całego programu, więc odpalały się też w oknach
        pobocznych: Esc zamykające okno rozmiaru obrazka odznaczało przy okazji
        wszystkie widma, Delete w archiwum usuwało widmo z listy wybranych,
        a Ctrl+A w archiwum zaznaczało wszystkie.
        """
        widget = getattr(event, "widget", None)
        if widget is None:
            # Wywołanie bez zdarzenia — polecenie wprost, nie klawisz
            return True
        try:
            return widget.winfo_toplevel() is self.root
        except (AttributeError, tk.TclError):
            # Okno, w którym wciśnięto klawisz, zdążyło zniknąć — tak kończy się
            # Esc zamykające okno poboczne; tkinter podaje wtedy samą nazwę
            return False

    def _is_typing(self) -> bool:
        """Czy fokus znajduje się w polu, do którego użytkownik wpisuje tekst."""
        try:
            focused = self.root.focus_get()
        except (KeyError, tk.TclError):
            return False
        return focused is not None and focused.winfo_class() in _TEXT_INPUT_CLASSES

    def _focus_filter(self) -> None:
        """Przenosi kursor do pola filtrowania listy plików."""
        try:
            self._filter_entry.focus_set()
            self._filter_entry.select_range(0, tk.END)
        except tk.TclError:
            pass

    def _clear_focus_and_selection(self) -> None:
        """Zdejmuje wyróżnienie widma, a przy powtórzeniu czyści zaznaczenie."""
        if self.focused_path is not None:
            self.focused_path = None
            self.odswiez_wykres()
        else:
            self.clear_selection()

    def _delete_selected_spectrum(self) -> None:
        """Usuwa widmo wskazane na liście wybranych plików."""
        if self.selected_list.curselection():
            self._on_selected_delete(None)

    def _bind_mousewheel(self) -> None:
        """Podpina kółko myszy globalnie, dla wszystkich obszarów przewijalnych.

        Wiązanie na poziomie całej aplikacji jest konieczne, bo zdarzenie trafia
        do widgetu pod kursorem — etykiety czy pola tekstowego wewnątrz obszaru,
        a nie do samego płótna. Znaczniki wiązań („all") przetwarzane są na końcu,
        więc listy i pola tekstowe zachowują własne przewijanie.
        """
        self.root.bind_all("<MouseWheel>", self._on_mousewheel)
        # Systemy uniksowe zgłaszają kółko jako przyciski 4 i 5
        self.root.bind_all("<Button-4>", self._on_mousewheel)
        self.root.bind_all("<Button-5>", self._on_mousewheel)

    def _scrollable_under_pointer(self, x_root: int, y_root: int) -> tk.Canvas | None:
        """Znajduje najbliższy przewijalny obszar pod kursorem.

        Idziemy w górę hierarchii widgetów, dzięki czemu obszar zagnieżdżony
        (lista stylów wewnątrz ustawień) przechwytuje zdarzenie przed obszarem
        nadrzędnym.
        """
        # Nad rozwiniętą listą wyboru kursor stoi na jej wewnętrznym oknie, którego
        # tkinter nie zna — `winfo_containing` rzucało wtedy KeyError 'popdown'
        try:
            widget = self.root.winfo_containing(x_root, y_root)
        except (KeyError, tk.TclError):
            return None
        while widget is not None:
            if any(widget is canvas for canvas in self._scrollable_canvases):
                return widget  # type: ignore[return-value]
            widget = getattr(widget, "master", None)
        return None

    def _on_mousewheel(self, event: object) -> str | None:
        canvas = self._scrollable_under_pointer(
            int(getattr(event, "x_root", 0)), int(getattr(event, "y_root", 0))
        )
        if canvas is None:
            return None

        # Gdy zawartość mieści się w całości, przewijanie tylko by ją przesunęło
        first, last = canvas.yview()
        if first <= 0.0 and last >= 1.0:
            return None

        delta = int(getattr(event, "delta", 0))
        if delta:
            # Windows zgłasza wielokrotność 120; przy mniejszych krokach
            # zaokrąglenie dałoby zero, więc wymuszamy jeden krok
            steps = -int(delta / 120) or (-1 if delta > 0 else 1)
        else:
            steps = -1 if int(getattr(event, "num", 5)) == 4 else 1

        canvas.yview_scroll(steps, "units")
        return "break"

    def _zoom_kolkiem(self, zdarzenie: object) -> None:
        """Przybliża wykres kółkiem myszy z klawiszem Ctrl, wokół kursora.

        Samo kółko zostaje przy przewijaniu paneli, więc nic z dotychczasowej
        obsługi nie znika. Punkt pod kursorem zostaje w miejscu — stąd liczenie
        przez ułamek szerokości i wysokości osi, a nie przez wartości danych.
        Do widoku początkowego wraca się przyciskiem „dom" na pasku narzędzi.
        """
        osie = getattr(zdarzenie, "inaxes", None)
        if osie is None or not _z_ctrl(zdarzenie):
            return

        ramka = osie.get_window_extent()
        if ramka.width <= 0 or ramka.height <= 0:
            return
        skala = _ZOOM_KROK if getattr(zdarzenie, "button", None) == "up" else 1.0 / _ZOOM_KROK
        ulamek_x = (float(getattr(zdarzenie, "x", 0)) - ramka.x0) / ramka.width
        ulamek_y = (float(getattr(zdarzenie, "y", 0)) - ramka.y0) / ramka.height

        # Wykres z drugą osią Y skaluję w całości — inaczej słupki zostałyby
        # przybliżone, a romby nad nimi nie
        for a in _osie_w_tym_miejscu(osie):
            a.set_xlim(_zakres_po_zoomie(a.get_xlim(), ulamek_x, skala, a.get_xscale()))
            a.set_ylim(_zakres_po_zoomie(a.get_ylim(), ulamek_y, skala, a.get_yscale()))

        kanwa = getattr(zdarzenie, "canvas", None)
        if kanwa is not None:
            kanwa.draw_idle()

    def _default_output_dir(self) -> Path:
        return _katalog_wynikow() / datetime.now().strftime("%Y-%m-%d_%H-%M")

    def _prepare_output_dir(self) -> Path:
        current_raw = self.output_dir.get().strip()
        current = Path(current_raw) if current_raw else self._default_output_dir()

        if current.name.lower() == "output" or not current.name:
            current = current / datetime.now().strftime("%Y-%m-%d_%H-%M")

        if messagebox.askyesno(t("dlg_output_folder_title"), t("dlg_output_folder_confirm")):
            chosen_name = simpledialog.askstring(
                t("dlg_output_folder_title"),
                t("dlg_output_folder_prompt"),
                initialvalue=current.name,
                parent=self.root,
            )
            if chosen_name is not None and chosen_name.strip():
                current = current.parent / chosen_name.strip()

        self.output_dir.set(str(current))
        return current

    def _safe_float(self, value: str) -> float | None:
        raw = value.strip().replace(",", ".")
        if not raw:
            return None
        try:
            liczba = float(raw)
        except ValueError:
            return None
        # „nan" i „inf" to dla `float` poprawne liczby. Wpisane w krok siatki
        # albo granice osi dawały błąd numpy albo wywracały rysowanie.
        return liczba if math.isfinite(liczba) else None

    def _current_plot_records(self) -> list[SpectrumRecord]:
        if self.preview_path is not None and not self._selected_list_keys:
            record = self.records_by_path.get(self.preview_path)
            return [record] if record is not None else []
        records: list[SpectrumRecord] = []
        for key in self._selected_list_keys:
            record = self.records_by_path.get(key)
            if record is not None:
                records.append(record)
        return records

    def _focus_record_index(self, records: list[SpectrumRecord]) -> int | None:
        if not records:
            return None
        if not self.focus_mode.get():
            return None
        if len(records) == 1:
            return 0
        if self.focused_path is not None:
            for index, record in enumerate(records):
                if str(record.file_path) == self.focused_path:
                    return index
        return None

    def _on_loaded_click(self, event: object) -> None:
        try:
            index = int(self.files_list.nearest(event.y))  # type: ignore[attr-defined]
        except Exception:
            return
        if not (0 <= index < self.files_list.size()):
            return
        key = self._files_list_keys[index]
        if self.preview_path == key and not self._selected_list_keys:
            # Drugie kliknięcie tego samego pliku = odznacz podgląd
            self.preview_path = None
            self.focused_path = None
            self.files_list.selection_clear(0, tk.END)
        else:
            self.preview_path = key
            self.focused_path = key
        self._update_status()
        self._after_selection_change()

    def _on_loaded_double_click(self, event: object) -> None:
        try:
            index = int(self.files_list.nearest(event.y))  # type: ignore[attr-defined]
        except Exception:
            return
        self._przelacz_wybor_wczytanego(index)

    def _przelacz_wybor_wczytanego(self, index: int) -> None:
        """Dodaje wczytany plik do wybranych albo zdejmuje go z nich.

        Wywołują to znak przy wpisie (+ albo ✓) i dwuklik na liście wczytanych.
        """
        if not (0 <= index < self.files_list.size()):
            return
        key = self._files_list_keys[index]
        if key in self._selected_list_keys:
            pos = self._selected_list_keys.index(key)
            self._selected_list_keys.pop(pos)
            self.selected_list.delete(pos)
            if self.focused_path == key:
                # Usunięto wyróżnione widmo — wyróżnienie znika, nie przeskakuje dalej
                self.focused_path = None
        else:
            self._selected_list_keys.append(key)
            self.selected_list.insert(tk.END, Path(key).name)
            self.focused_path = key
        self.preview_path = None
        self._update_status()
        self._after_selection_change()

    def _on_selected_click(self, event: object) -> None:
        try:
            index = int(self.selected_list.nearest(event.y))  # type: ignore[attr-defined]
        except Exception:
            return
        if not (0 <= index < self.selected_list.size()):
            return
        self.preview_path = None
        self._toggle_focus(self._selected_list_keys[index])

    def _on_selected_delete(self, _event: object = None) -> None:
        try:
            index = int(self.selected_list.curselection()[0])
        except Exception:
            return
        self._usun_z_wybranych(index)

    def _usun_z_wybranych(self, index: int) -> None:
        """Usuwa widmo z listy wybranych — znakiem ✕ przy wpisie albo klawiszem Delete."""
        if not (0 <= index < self.selected_list.size()):
            return
        removed = self._selected_list_keys.pop(index)
        self.selected_list.delete(index)

        # Wyróżnienie zdejmujemy tylko wtedy, gdy dotyczyło usuwanego widma
        if self.focused_path == removed:
            self.focused_path = None

        self._update_status()
        self._after_selection_change()

    def _toggle_focus(self, key: str) -> None:
        """Wyróżnia widmo albo zdejmuje wyróżnienie, gdy było już aktywne."""
        self.focused_path = None if self.focused_path == key else key
        if self.focused_path is None:
            self.selected_list.selection_clear(0, tk.END)
        # Ramka podświetlonej miniatury też zależy od wyróżnienia
        self._after_selection_change()

    def _on_legend_pick(self, event: object) -> None:
        """Kliknięcie pozycji legendy wyróżnia odpowiadające jej widmo."""
        key = self._legend_targets.get(getattr(event, "artist", None))
        if key is not None:
            self.preview_path = None
            self._toggle_focus(key)

    def _make_legend_clickable(self, legend, records: list[SpectrumRecord]) -> None:
        """Wiąże pozycje legendy z widmami i włącza ich wskazywanie myszą."""
        self._legend_targets.clear()
        if legend is None:
            return

        handles = getattr(legend, "legend_handles", None) or legend.get_lines()
        # Dwa osobne dopasowania, a nie jedno po zlepionych listach. Przy
        # zlepieniu `zip(uchwyty + teksty, widma + widma)` całość trzymała się
        # wyłącznie tym, że uchwytów jest dokładnie tyle co widm: jeden wpis
        # legendy więcej albo mniej przesuwałby przypisanie tekstów o tę samą
        # liczbę pozycji, więc kliknięcie podpisu wyróżniałoby inne widmo.
        # Dziś żadna droga tego nie wywołuje, ale nic tego nie pilnuje.
        for elementy in (list(handles), list(legend.get_texts())):
            for artist, record in zip(elementy, records):
                try:
                    artist.set_picker(6)
                except Exception:
                    # Nie każdy element legendy przyjmuje kliknięcie (matplotlib
                    # wstawia tam też elementy pomocnicze). Taki po prostu nie
                    # będzie klikalny — reszta legendy działa dalej.
                    continue
                self._legend_targets[artist] = str(record.file_path)

    def _current_processing_options(self) -> ProcessingOptions:
        try:
            smooth = float(self.smooth_window_nm.get())
            if not math.isfinite(smooth):
                raise ValueError(smooth)
            smooth = max(0.0, smooth)
        except Exception:
            # W polu stoi coś, co nie jest liczbą — program wpisuje tam 10 nm
            # i liczy dalej. Podmiana szła dotąd bez słowa: pole zmieniało się
            # samo, a wygładzanie pracowało szerokością, której nikt nie podał.
            # Mówię o tym w dzienniku, zanim poprawię wpis — potem nie da się
            # już odczytać, co użytkownik wpisał.
            self.log(t("log_smooth_width_replaced",
                       wpis=self._wpisana_szerokosc_wygladzania(), szerokosc="10"))
            smooth = 10.0
            self.smooth_window_nm.set(smooth)
        normalizacja = self.processing_normalize.get()
        return ProcessingOptions(
            baseline=bool(self.processing_baseline.get()),
            smooth=bool(self.processing_smooth.get()),
            normalize=normalizacja if normalizacja in _NORMALIZACJE else "none",
            smooth_window_nm=smooth,
            unify_grid=self.unify_grid.get(),
            grid_start=self._safe_float(self.grid_start.get()),
            grid_end=self._safe_float(self.grid_end.get()),
            grid_step=self._safe_float(self.grid_step.get()) or 1.0,
        )

    def _wpisana_szerokosc_wygladzania(self) -> str:
        """Treść pola „szerokość wygładzania" tak, jak ją widać na ekranie.

        `DoubleVar.get()` przy wpisie nieliczbowym sam rzuca wyjątkiem, więc
        w komunikacie o podmianie nie dałoby się powtórzyć tego, co użytkownik
        wpisał. Zmienną Tk czytam tu po nazwie, bez przeliczania na liczbę.
        """
        try:
            return str(self.root.getvar(str(self.smooth_window_nm)))
        except Exception:
            return "?"

    def _zglos_watpliwa_szerokosc(self, records: list[SpectrumRecord]) -> None:
        """Mówi w dzienniku, gdy szerokość wygładzania nie nadaje się do użycia.

        Przy złym zakresie osi i przy skali logarytmicznej program tłumaczy, co
        się stało. Szerokość wygładzania jako jedyna milczała: wpisana ujemna
        zostawała w polu, przełącznik „Wygładzanie" był zaznaczony, a widmo
        wracało nietknięte — zupełnie jak kontrolka, która nic nie robi. Okno
        szersze niż zmierzony zakres spłaszczało z kolei widmo do prostej,
        też bez słowa.
        """
        if not self.processing_smooth.get() or not records:
            return
        try:
            szerokosc = float(self.smooth_window_nm.get())
        except Exception:
            return
        if not math.isfinite(szerokosc) or szerokosc <= 0:
            self.log(t("log_smooth_width_ignored"))
            return
        zakres = max((float(r.wavelength_nm[-1] - r.wavelength_nm[0])
                      for r in records if r.wavelength_nm.size > 1), default=0.0)
        if zakres > 0 and szerokosc > zakres:
            self.log(t("log_smooth_width_wider_than_range",
                       szerokosc=f"{szerokosc:g}", zakres=f"{zakres:.0f}"))

    def _dawna_operacja(self) -> str:
        """Pojedyncza operacja dla starszych wersji programu: jedyny wybrany krok albo „none"."""
        kroki = self._current_processing_options().steps()
        return kroki[0] if len(kroki) == 1 else "none"

    def _zastosuj_zakres_osi(self, ax=None, *, zglos_bledy: bool = True) -> None:
        """Ręczne granice osi z zakładki Ustawienia.

        Z osiami podanymi wprost służy też wykresom Analizy — tam oś pozioma
        jest długością fali tak samo jak w podglądzie, więc zakres znaczy to
        samo. Komunikat o błędnym zakresie zgłasza wtedy tylko podgląd,
        odświeżany w tym samym przebiegu: inaczej trafiałby do dziennika
        dwa razy przy każdym odrysowaniu.
        """
        osie = self.ax if ax is None else ax
        x_min = self._safe_float(self.x_min.get())
        x_max = self._safe_float(self.x_max.get())
        y_min = self._safe_float(self.y_min.get())
        y_max = self._safe_float(self.y_max.get())

        if x_min is not None and x_max is not None and x_min < x_max:
            osie.set_xlim(x_min, x_max)
        elif (x_min is not None or x_max is not None) and zglos_bledy:
            self.log(t("dlg_invalid_x_range"))

        if y_min is not None and y_max is not None and y_min < y_max:
            osie.set_ylim(y_min, y_max)
        elif (y_min is not None or y_max is not None) and zglos_bledy:
            self.log(t("dlg_invalid_y_range"))

    def _seria_widma(self, ax, x, y, *, kolor, grubosc, linia, znacznik,
                     przezroczystosc, etykieta, zorder=None) -> None:
        """Jedno widmo na wykresie: linią albo punktami, zależnie od ustawień.

        Wielkość znacznika liczona tak samo jak w podglądzie, żeby ten sam
        zestaw wyglądał w obu miejscach jednakowo.
        """
        dodatkowe = {} if zorder is None else {"zorder": zorder}
        if self.plot_type.get() == "scatter":
            ax.scatter(x, y, s=max(6, int(grubosc * 5)), color=kolor, marker=znacznik,
                       alpha=przezroczystosc, label=etykieta, **dodatkowe)
        else:
            ax.plot(x, y, color=kolor, linewidth=grubosc, linestyle=linia,
                    alpha=przezroczystosc, label=etykieta, **dodatkowe)

    def _zastosuj_siatke(self, ax) -> None:
        """Zdejmuje siatkę z wykresu Analizy, gdy przełącznik jest wyłączony.

        Włączoną zostawiam w stylu dobranym przez sam wykres — każdy ma inną
        przezroczystość, a słupkowe rysują ją tylko wzdłuż jednej osi.
        Wcześniej wykresy tej zakładki rysowały siatkę na sztywno i przełącznik
        ich nie dotyczył.
        """
        if self.show_grid.get():
            return
        for osie in _osie_w_tym_miejscu(ax):
            osie.grid(False)

    def _zastosuj_skale_y(self, ax, records) -> None:
        """Logarytmiczna skala osi Y, gdy wybrano ją w ustawieniach.

        Logarytm wymaga wartości dodatnich, a widma mają poza pasmem emisji
        szum schodzący poniżej zera — wtedy skala zostaje liniowa. Komunikat
        o tym wypisuje podgląd, odświeżany w tym samym przebiegu.
        """
        if self.y_scale.get() != "log" or not records:
            return
        if all((record.value > 0).all() for record in records):
            ax.set_yscale("log")

    def _update_status(self, note: str | None = None) -> None:
        loaded = len(self.selected_files)
        selected = len(self._selected_list_keys) if hasattr(self, "_selected_list_keys") else 0
        if selected == 0:
            hint = t("status_no_selection")
        elif selected == 1:
            hint = t("status_one")
        else:
            hint = t("status_many", n=selected)
        if loaded == 0:
            # „Kliknij plik" nie ma sensu, dopóki nie ma czego kliknąć
            summary = t("status_initial")
        else:
            summary = t("status_info", loaded=loaded, selected=selected, extra=hint)
        if note:
            summary = f"{summary} | {note}"
        # Bez tej wzmianki nikt nie odkryje, że aplikacja ma skróty klawiszowe —
        # nie ma paska menu, więc nie ma gdzie się o nich dowiedzieć
        summary = f"{summary} | {t('status_shortcuts_hint')}"
        self.status_var.set(summary)
        self._update_action_states()
        # Zakładka Styl pokazuje wybrane widma, więc idzie za wyborem. Przebudowuję
        # ją tylko przy zmianie zestawu — przy każdym odświeżeniu wykresu znikałoby
        # pole grubości linii, w którym właśnie się pisze.
        if (hasattr(self, "_style_inner")
                and list(getattr(self, "_selected_list_keys", [])) != getattr(self, "_klucze_stylu", None)):
            self._odswiez_karte_stylu()

    def _update_action_states(self) -> None:
        """Wyszarza polecenia, które nie mają na czym zadziałać.

        Aktywny przycisk, po którym nic się nie dzieje, jest gorszy od
        wyszarzonego: użytkownik nie wie, czy pomylił się on, czy program.
        """
        loaded = bool(getattr(self, "_files_list_keys", []))
        selected = bool(getattr(self, "_selected_list_keys", []))

        for widget, enabled in (
            (getattr(self, "_btn_select_all", None), loaded),
            (getattr(self, "_btn_deselect", None), selected),
            (getattr(self, "_btn_clear_list", None), loaded),
            (getattr(self, "_btn_save_archive", None), selected),
            (getattr(self, "_btn_export_png", None), selected),
            (getattr(self, "run_button", None),
             selected and not getattr(self, "_analysis_running", False)),
            # Krój czcionki stoi na czas analizy — patrz `_zastosuj_kroj`
            (getattr(self, "_pole_kroju", None), not getattr(self, "_analysis_running", False)),
        ):
            if widget is not None:
                widget.state(["!disabled"] if enabled else ["disabled"])
        # Krój wczytany z sesji w trakcie analizy trafia do wykresów po jej końcu
        if getattr(self, "_kroj_czeka", False) and not getattr(self, "_analysis_running", False):
            if self._zastosuj_kroj():
                self.odswiez_wykres()

    def _metrics_for(self, records: list[SpectrumRecord]) -> list[SpectrumMetrics]:
        """Metryki widm z pamięcią podręczną.

        Podgląd przelicza je przy każdym odrysowaniu, a najdroższe składniki —
        wskaźnik oddawania barw i TM-30 — kosztują około 80 ms na widmo. Przy stu
        widmach każde kliknięcie kazało czekać osiem sekund. Wynik zależy wyłącznie
        od zawartości widma, więc wystarczy policzyć go raz.
        """
        # Klucz musi opisywać dokładnie to, od czego zależy wynik, czyli samą
        # zawartość widma. Wcześniej składał się z sumy wartości zaokrąglonej do
        # sześciu miejsc i z sygnatury ustawień przetwarzania — i to było za
        # mało. Wygładzanie zachowuje sumę co do zaokrąglenia, gdy widmo schodzi
        # do zera na obu brzegach, czyli przy zwykłym poprawnym pomiarze.
        # Karta Mieszanie podaje tu widma surowe (miesza się widma bez
        # przetwarzania), a Analiza i Porównanie przetworzone — przy tych samych
        # ustawieniach obie trafiały więc na ten sam klucz. Otwarcie Mieszania
        # przed Porównaniem podstawiało tam metryki sprzed wygładzenia: FWHM
        # 58,9 nm zamiast 66,1 nm. Skrót bajtów rozróżnia je dokładnie i nie
        # wymaga już oglądania się na ustawienia.
        results: list[SpectrumMetrics] = []
        for record in records:
            key = (
                str(record.file_path),
                hash(record.wavelength_nm.tobytes()),
                hash(record.value.tobytes()),
            )
            cached = self._metrics_cache.get(key)
            if cached is None:
                cached = compute_metrics(record)
                self._metrics_cache[key] = cached
            results.append(cached)
        return results

    def _comparison_records(self) -> list[SpectrumRecord]:
        raw_records = self._current_plot_records()
        if len(raw_records) < 2:
            return []

        try:
            return apply_processing(raw_records, self._current_processing_options())
        except Exception as exc:
            self.log(t("log_comparison_error", exc=exc))
            return raw_records

    def _load_paths(self, paths: list[Path]) -> int:
        added = 0
        for path in paths:
            if self._add_file_path(path):
                added += 1
        if added:
            self._odswiez_liste_plikow()
        return added

    def _clear_thumbnail_gallery(self) -> None:
        if not hasattr(self, "thumbnails_inner"):
            return

        for widget in self.thumbnails_inner.winfo_children():
            widget.destroy()
        self.thumbnail_widgets.clear()

    def _wybierz_sciezki_i_odswiez(self, paths: set[str], additive: bool = False) -> None:
        if additive:
            existing = set(self._selected_list_keys)
            for path in paths:
                if path in existing:
                    existing.remove(path)
                else:
                    existing.add(path)
            self._set_selection_from_paths(existing)
        else:
            self._set_selection_from_paths(paths)
        self._update_status()
        self._after_selection_change()

    def _podswietl_miniature(self, key: str) -> None:
        """Klik w miniaturę: podświetla widmo albo zdejmuje podświetlenie, jak klik na liście wybranych."""
        self.preview_path = None
        self._toggle_focus(key)
        if self.focused_path == key and key in self._selected_list_keys:
            wiersz = self._selected_list_keys.index(key)
            self.selected_list.selection_clear(0, tk.END)
            self.selected_list.selection_set(wiersz)
            self.selected_list.see(wiersz)

    def odswiez_miniatury(self) -> None:
        """Odbudowuje galerię miniatur dla wybranych plików.

        Każdy kafelek to osobny mały wykres z nazwą i przyciskiem — dodaj albo
        usuń z wybranych. Pokazuje najwyżej dwanaście pierwszych plików, a gdy
        jest ich więcej, mówi wprost ile pominięto. Stare kafelki niszczy przed
        budową nowych, bo inaczej narastałyby przy każdym odświeżeniu.
        """
        if not hasattr(self, "thumbnails_inner"):
            return

        self._clear_thumbnail_gallery()

        if not self.selected_files:
            placeholder = ttk.Label(self.thumbnails_inner, text=t("hint_no_files_thumbnails"), padding=12)
            placeholder.pack(fill=tk.X, pady=8)
            return

        preview_paths = self.selected_files[:12]
        if len(self.selected_files) > len(preview_paths):
            info = ttk.Label(
                self.thumbnails_inner,
                text=t("files_shown_limit", shown=len(preview_paths), total=len(self.selected_files)),
                padding=(8, 4),
                foreground="#666666",
            )
            info.pack(fill=tk.X)

        for index, path in enumerate(preview_paths):
            record = self.records_by_path.get(str(path))
            if record is None:
                continue

            is_focus = self.focused_path == str(path)
            # Podświetlone widmo ma wyraźną ramkę, tak jak podświetlony wpis na liście
            thumb_frame = ttk.Frame(self.thumbnails_inner, padding=6,
                                    relief="solid" if is_focus else "groove",
                                    borderwidth=2 if is_focus else 1)
            thumb_frame.pack(fill=tk.X, expand=True, padx=8, pady=6)

            header = ttk.Frame(thumb_frame)
            header.pack(fill=tk.X, pady=(0, 4))
            is_selected = str(path) in self._selected_list_keys
            if is_selected:
                def _remove(p=str(path)):
                    # Ta sama droga co ✕ na liście wybranych, razem z odświeżeniem widoków
                    if p in self._selected_list_keys:
                        self._usun_z_wybranych(self._selected_list_keys.index(p))
                ttk.Button(header, text=t("btn_thumbnail_remove"), width=8,
                           command=_remove).pack(side=tk.RIGHT)
            else:
                ttk.Button(
                    header, text=t("btn_thumbnail_select"), width=8,
                    command=lambda p=str(path): self._wybierz_sciezki_i_odswiez({p}, additive=True),
                ).pack(side=tk.RIGHT)
            # Nazwa podświetlonego widma w kolorze jego linii na wykresie — sama
            # ramka kafelka w motywie Windows ledwo się zmienia
            ttk.Label(header, text=path.stem, font=("Segoe UI", 9, "bold"),
                      **({"foreground": "#c0392b"} if is_focus else {})).pack(side=tk.LEFT)

            col, lw = self._get_style(str(path), index, len(preview_paths), is_focus)
            bg = self._chart_bg_color.get()
            thumb_figure = Figure(figsize=(3.0, 1.35), dpi=100)
            thumb_figure.patch.set_facecolor(bg)
            thumb_ax = thumb_figure.add_subplot(111)
            thumb_ax.set_facecolor(bg)
            thumb_ax.plot(record.wavelength_nm, record.value, color=col, linewidth=max(lw * 0.7, 0.8))
            thumb_ax.set_title("", pad=1)
            thumb_ax.set_xlabel("")
            thumb_ax.set_ylabel("")
            thumb_ax.grid(True, alpha=0.15)
            # Przełącznik siatki obowiązuje bez wyjątków — także tutaj,
            # żeby reguła „na każdym wykresie" nie miała wyjątku, którego
            # trzeba by opisywać w instrukcji
            self._zastosuj_siatke(thumb_ax)
            thumb_ax.tick_params(labelsize=7)
            if self.spectral_background.get():
                _draw_spectral_background(thumb_ax)
            thumb_figure.tight_layout(pad=0.4)

            thumb_canvas = FigureCanvasTkAgg(thumb_figure, master=thumb_frame)
            thumb_widget = thumb_canvas.get_tk_widget()
            thumb_widget.pack(fill=tk.X, expand=True)
            thumb_canvas.draw_idle()

            # Klik podświetla widmo, tak jak klik na liście wybranych, a wybór
            # zmieniają przyciski Wybierz i Usuń. Klik przełączał wybór, więc
            # kliknięcie w wybraną miniaturę po cichu zdejmowało widmo z wykresu.
            # Niewybranego widma nie ma na wykresie — nie ma czego podświetlać.
            if is_selected:
                for target in (thumb_widget, header, thumb_frame):
                    target.bind("<Button-1>",
                                lambda _event, p=str(path): self._podswietl_miniature(p))

            self.thumbnail_widgets.append((thumb_canvas, thumb_widget))

    # ------------------------------------------------------------------
    # Styl widm
    # ------------------------------------------------------------------

    def _get_style(self, path_key: str, index: int, total: int, is_focus: bool) -> tuple[str, float]:
        """Zwraca (kolor hex, grubość) dla danego widma — własne ustawienie lub domyślne."""
        style = self._spectrum_styles.get(path_key, {})
        if is_focus:
            color = style.get("color") or _barwa("focus")
            width = style.get("width", 2.6)
        else:
            # Miejsce w palecie wynika z kolejności wczytania, a nie z miejsca na
            # liście wybranych. Wcześniej usunięcie jednego widma przestawiało
            # kolory wszystkich za nim, a widmo dodane z powrotem lądowało na
            # końcu listy w innym kolorze niż przedtem. Kolejność wczytania ma
            # też zakładka Styl, więc jej próbki kolorów zgadzają się z wykresem.
            index, total = self._miejsce_w_palecie(path_key, index, total)
            saved = style.get("color")
            if saved:
                color = saved
            else:
                kolor = _barwa_serii(index, total)
                color = kolor if isinstance(kolor, str) else _kolor_hex(kolor)
            width = style.get("width", 1.4)
        return color, float(width)

    def _miejsce_w_palecie(self, path_key: str, index: int, total: int) -> tuple[int, int]:
        """Pozycja widma wśród wczytanych i ich liczba — od nich zależy kolor z palety."""
        for pozycja, sciezka in enumerate(self.selected_files):
            if str(sciezka) == path_key:
                return pozycja, len(self.selected_files)
        # Widmo spoza listy wczytanych zostaje przy miejscu podanym przez wywołującego
        return index, total

    def _rodzaj_serii(self, path_key: str, index: int, total: int) -> tuple[str, str]:
        """Rodzaj linii i znacznik widma. W palecie do druku to one, a nie barwy, odróżniają widma."""
        index, total = self._miejsce_w_palecie(path_key, index, total)
        return _linia_serii(index, total), _znacznik_serii(index, total)

    def _po_zmianie_palety(self) -> None:
        """Paleta z ustawień trafia do wykresów, a próbki kolorów w zakładce Styl budują się od nowa."""
        _ustaw_palete(self.chart_palette.get())
        # Zakładka Styl przebudowuje się sama tylko przy zmianie zestawu widm —
        # jej próbki kolorów zostałyby z poprzedniej palety
        if hasattr(self, "_style_inner"):
            self._odswiez_karte_stylu()

    def _odswiez_karte_stylu(self) -> None:
        """Odświeża zakładkę Styl — jeden wiersz na każde wybrane widmo.

        Wiersz dostawało dotąd każde wczytane widmo. Po zawężeniu wyboru do
        trzech lista dalej pokazywała wszystkie dziesięć i trzeba było szukać
        tych, które naprawdę są na wykresie.
        """
        for widget in self._style_inner.winfo_children():
            widget.destroy()
        wybrane = list(getattr(self, "_selected_list_keys", []))
        self._klucze_stylu = list(wybrane)
        klucze = [klucz for klucz in wybrane if klucz in self.records_by_path]

        if not klucze:
            ttk.Label(
                self._style_inner,
                text=t("hint_no_selected_style") if self.selected_files else t("hint_no_files_style"),
                foreground="#888888", font=("Segoe UI", 8), wraplength=220,
            ).pack(padx=8, pady=8)
            return

        # Nazwy przycięte tak, żeby różne pliki zostały różne. Samo ucięcie do
        # szesnastu znaków dawało jednakowy podpis plikom różniącym się końcówką.
        podpisy = self._przytnij_rozroznialnie([Path(klucz).stem for klucz in klucze], 16)

        for idx, (key, podpis) in enumerate(zip(klucze, podpisy)):
            style = self._spectrum_styles.setdefault(key, {})

            # Ten sam kolor co na wykresie — z miejsca widma w palecie
            current_color = self._get_style(key, idx, len(klucze), False)[0]
            current_width = style.get("width", 1.4)

            row = ttk.Frame(self._style_inner)
            row.pack(fill=tk.X, padx=4, pady=2)

            # Guzik-swatch z kolorem
            swatch = tk.Button(
                row, width=3, relief="solid", cursor="hand2",
                bg=current_color, activebackground=current_color,
            )
            swatch.pack(side=tk.LEFT, padx=(0, 6), ipady=4)

            def _pick_color(k=key, sw=swatch) -> None:
                # Okno wyboru otwiera się na kolorze, który widmo naprawdę ma —
                # dotąd na stałym niebieskim, także przy widmie w kolorze palety
                init = self._spectrum_styles.get(k, {}).get("color") or sw.cget("background")
                result = colorchooser.askcolor(color=init, title=t("dlg_pick_color"))
                if result and result[1]:
                    chosen = result[1]
                    self._spectrum_styles.setdefault(k, {})["color"] = chosen
                    sw.configure(bg=chosen, activebackground=chosen)
                    self.odswiez_wykres()

            swatch.configure(command=_pick_color)

            # Nazwa pliku
            ttk.Label(row, text=podpis, font=("Segoe UI", 8),
                      width=16, anchor="w").pack(side=tk.LEFT)

            # Szerokość linii
            ttk.Label(row, text=t("lbl_line_width"), font=("Segoe UI", 8)).pack(side=tk.LEFT, padx=(4, 2))
            width_var = tk.DoubleVar(master=self.root, value=current_width)

            def _on_width(*_args, _var=width_var, _k=key) -> None:
                # Wywoływane po każdym znaku, więc wpis niedokończony („0.”,
                # puste pole) jest tu normalny i po prostu go pomijam. Łapię
                # wyłącznie odczyt wartości: gdy obejmowało to całą funkcję,
                # błąd z `odswiez_wykres` znikał bez śladu, a to już nie jest
                # niedokończone wpisywanie, tylko usterka do pokazania.
                try:
                    surowa = float(_var.get())
                except (ValueError, tk.TclError):
                    return
                self._spectrum_styles.setdefault(_k, {})["width"] = round(
                    max(0.5, min(8.0, surowa)), 1
                )
                self.odswiez_wykres()

            width_spin = ttk.Spinbox(
                row, from_=0.5, to=8.0, increment=0.5,
                textvariable=width_var, width=5, format="%.1f",
            )
            width_spin.pack(side=tk.LEFT)
            width_var.trace_add("write", _on_width)

    def _reset_all_styles(self) -> None:
        """Usuwa wszystkie ręczne style — wraca do kolorów z palety."""
        self._spectrum_styles.clear()
        self._odswiez_karte_stylu()
        self.odswiez_wykres()

    def odswiez_wykres(self, *_: object) -> None:
        """Rysuje od nowa wykres w zakładce Podgląd.

        Bierze widma po przetworzeniu, kolory i grubości z zakładki Styl oraz
        ustawienia widoku: siatkę, skalę osi Y, zakres osi i tło w barwach widma.
        Przy pustej liście nie zostawia osi 0–1 z podpisami, bo to wygląda jak
        usterka — pokazuje zdanie o tym, co zrobić.
        """
        self.ax.clear()
        self._pismo_osi_podgladu()
        bg = self._chart_bg_color.get()
        self.ax.set_facecolor(bg)
        self.figure.patch.set_facecolor(bg)

        raw_records = self._current_plot_records()
        if not raw_records:
            self.ax.set_title(t("chart_title_preview"), fontsize=_fs(9.5), fontweight="bold", color="#2c3e50", pad=6)
            self.ax.set_xlabel(t("axis_wavelength"))
            self.ax.set_ylabel(t("axis_value"))
            # Puste osie 0–1 z podpisem „Długość fali [nm]" wyglądają jak usterka,
            # więc zamiast nich pokazuję, co użytkownik ma zrobić
            self.ax.set_xticks([])
            self.ax.set_yticks([])
            self.ax.text(
                0.5, 0.5, t("chart_empty_hint"),
                ha="center", va="center", transform=self.ax.transAxes,
                fontsize=_fs(10.5), color="#7a8a9a",
            )
            self._siatka_podgladu()
            if self.canvas is not None:
                self.canvas.draw_idle()
            self._update_status()
            # Pozostałe widoki też muszą pokazać, że nic nie jest wybrane. Zakładka
            # Analiza zostawała z wykresami ostatnio wybranych widm, a miniatury —
            # z kafelkami plików usuniętych z listy i przyciskami „Usuń"
            self._odswiez_widok_analizy()
            self.odswiez_miniatury()
            self._odswiez_widoczne_porownanie()
            self._odswiez_widoczne_mieszanie()
            return

        try:
            records = apply_processing(raw_records, self._current_processing_options())
        except Exception as exc:
            self.log(t("log_processing_error", exc=exc))
            records = raw_records

        self._zglos_watpliwa_szerokosc(raw_records)

        focus_index = self._focus_record_index(records)
        # Nazwy jak na liście plików, a przy dwóch plikach o tej samej nazwie
        # z dopisanym folderem — inaczej legenda miała dwa identyczne wpisy
        etykiety_widm = spectrum_labels(records)

        for index, record in enumerate(records):
            label = etykiety_widm[index]
            is_focus = focus_index is not None and index == focus_index
            color, linewidth = self._get_style(str(record.file_path), index, len(records), is_focus)
            # Przygaszamy pozostałe widma tylko wtedy, gdy któreś jest wyróżnione.
            # Bez wyróżnienia wszystkie mają być jednakowo widoczne.
            dim_others = self.focus_mode.get() and focus_index is not None
            alpha = 0.45 if (dim_others and not is_focus) else 1.0
            marker_size = max(6, int(linewidth * 5))
            linia, znacznik = self._rodzaj_serii(str(record.file_path), index, len(records))
            if self.plot_type.get() == "scatter":
                self.ax.scatter(record.wavelength_nm, record.value, s=marker_size, alpha=alpha, label=label,
                                color=color, marker=znacznik)
            else:
                self.ax.plot(record.wavelength_nm, record.value, linewidth=linewidth, alpha=alpha, label=label,
                             color=color, linestyle=linia)

        unit = _y_axis_label(record.unit for record in records)
        # Dopisek w języku okna, a nie zawsze „focus:", i z tą samą nazwą co w legendzie
        title_suffix = (
            " | " + t("focus_annotation", name=etykiety_widm[focus_index])
            if focus_index is not None and len(records) > 1 else ""
        )
        self.ax.set_title(t("preview_files_count", n=len(records)) + title_suffix, fontsize=_fs(9.5), fontweight="bold", color="#2c3e50", pad=6)
        self.ax.set_xlabel(t("axis_wavelength"))
        self.ax.set_ylabel(self._opis_osi_y(self.ax, unit, False))
        self._siatka_podgladu()

        legend = self._legenda_podgladu(len(records))
        self._make_legend_clickable(legend, records)
        self._rekordy_podgladu = records

        scale_mode = self.y_scale.get()
        if scale_mode == "log":
            all_positive = all((record.value > 0).all() for record in records)
            if all_positive:
                self.ax.set_yscale("log")
            else:
                self.ax.set_yscale("linear")
                self.log(t("log_log_scale_error"))
        else:
            self.ax.set_yscale("linear")

        self._zastosuj_zakres_osi()

        # Po ustaleniu zakresów, żeby pas barw pokrył dokładnie obszar wykresu
        if self.spectral_background.get():
            _draw_spectral_background(self.ax)

        if self.canvas is not None:
            self.canvas.draw_idle()
        self._update_status()
        self._odswiez_widok_analizy()
        self.odswiez_miniatury()
        self._odswiez_widoczne_porownanie()
        self._odswiez_widoczne_mieszanie()

    def _siatka_podgladu(self) -> None:
        """Siatka podglądu według przełącznika „Pokaż siatkę".

        `ax.grid(False, alpha=0.2)` siatki nie wyłącza: matplotlib, dostając
        właściwości linii, uznaje, że siatka ma być widoczna — przełącznik
        nic nie robił.
        """
        if self.show_grid.get():
            self.ax.grid(True, alpha=0.2)
        else:
            self.ax.grid(False)

    def _pismo_osi_podgladu(self) -> None:
        """Opisy osi i podziałka podglądu w wybranej wielkości pisma.

        Podgląd bierze domyślne 10 pt matplotliba, które nie rosłyby razem
        z resztą. Wołane zaraz po wyczyszczeniu osi — opisy ustawiane później
        zachowują tę wielkość.
        """
        self.ax.xaxis.label.set_size(_fs(10))
        self.ax.yaxis.label.set_size(_fs(10))
        self.ax.tick_params(labelsize=_fs(10))

    def _skala_z_ustawien(self) -> float:
        """Mnożnik pisma dla wielkości czcionki wybranej w ustawieniach."""
        try:
            punkty = int(self.font_size.get())
        except (TypeError, ValueError, tk.TclError):
            return 1.0
        return _skala_dla_pt(punkty) if punkty in _WIELKOSCI_PISMA else 1.0

    def _pismo_z_ustawien(self) -> int:
        """Wielkość czcionki z ustawień w punktach."""
        return round(self._skala_z_ustawien() * _PISMO_BAZOWE)

    def _zastosuj_kroj(self) -> bool:
        """Krój z ustawień trafia do wykresów. Zwraca, czy coś się zmieniło.

        Krój jest ustawieniem całego programu, a analiza w tym samym czasie rysuje
        swoje pliki w innym wątku — zmiana w trakcie pomieszałaby kroje w jednym
        komplecie wyników. Pole kroju jest wtedy wyszarzone, a krój wczytany
        w tym czasie z sesji czeka na koniec analizy (`_update_action_states`).
        """
        if getattr(self, "_analysis_running", False):
            self._kroj_czeka = True
            return False
        self._kroj_czeka = False
        return _ustaw_kroj(self.font_family.get())

    @staticmethod
    def _nazwy_krojow(kroje: tuple[str, ...]) -> tuple[str, ...]:
        """Nazwy krojów na liście — domyślny z dopiskiem, żeby było wiadomo, do czego wrócić."""
        return tuple(t("font_family_default", name=kroj) if kroj == _KROJ_DOMYSLNY else kroj
                     for kroj in kroje)

    @staticmethod
    def _czcionka_obrazka(wyglad: dict | None) -> tuple[str | None, int | None]:
        """Krój i wielkość wybrane w oknie zapisu obrazka. None to „jak w ustawieniach"."""
        wyglad = wyglad or {}
        kroj = wyglad.get("czcionka")
        punkty = wyglad.get("pismo")
        return (kroj if kroj in _dostepne_kroje() else None,
                punkty if punkty in _WIELKOSCI_PISMA and not isinstance(punkty, bool) else None)

    def _odswiez_widoczne_porownanie(self) -> None:
        """Przebudowuje zakładkę Porównanie, gdy jest akurat otwarta.

        Zakładka odświeżała się tylko przy wejściu na nią i na przycisk. Kto
        zmieniał wybór widm, mając ją przed oczami, oglądał dalej porównanie
        poprzedniego zestawu — łącznie z eksportem CSV, który zapisałby właśnie
        ten nieaktualny zestaw. Ukrytej nie przebudowuję: kosztuje to kilkaset
        milisekund, a i tak odświeży się przy wejściu.
        """
        try:
            otwarta = self.plot_notebook.index(self.plot_notebook.select()) == 2
        except (AttributeError, tk.TclError):
            return
        if otwarta:
            self.odswiez_karte_porownania()

    def _legenda_podgladu(self, ile_widm: int):
        """Legenda podglądu, która nie zasłoni widm — albo zamiast niej podpowiedź.

        Powyżej dwudziestu widm legenda przechodziła na dwie kolumny i przy
        czterdziestu zajmowała dwie trzecie pola: widm nie było spod niej widać.
        Przymierzam kolejno jedną, dwie i trzy kolumny i mierzę, ile zajmują.
        Gdy żadna wersja się nie mieści, legendy nie ma, a napis mówi dlaczego
        i jak wyróżnić widmo bez niej.
        """
        # Sam obiekt rysujący płótna, bez rysowania całego wykresu. Pełne
        # przerysowanie przed pomiarem kosztowało przy pięćdziesięciu widmach
        # dodatkową sekundę przy każdym kliknięciu, a do zmierzenia legendy
        # wystarcza położenie osi z poprzedniego rysowania.
        try:
            rysownik = self.figure.canvas.get_renderer()
        except (AttributeError, ValueError):
            rysownik = None
        for pismo, kolumny in ((7.5, 1), (6.5, 1), (6.5, 2), (6.0, 3)):
            legenda = self.ax.legend(
                loc="upper right", fontsize=_fs(pismo), framealpha=0.9, edgecolor="#dddddd",
                labelspacing=0.3 if kolumny == 1 else 0.2, ncol=kolumny, columnspacing=0.8,
            )
            legenda.set_in_layout(False)
            if rysownik is None:
                return legenda
            ramka = legenda.get_window_extent(rysownik)
            pole = self.ax.get_window_extent(rysownik)
            if (ramka.height <= pole.height
                    and ramka.width <= pole.width * _PREVIEW_LEGEND_MAX_WIDTH_SHARE):
                return legenda
            legenda.remove()

        napis = self.ax.text(
            0.99, 0.98, t("legend_hidden_many", n=ile_widm),
            transform=self.ax.transAxes, ha="right", va="top",
            fontsize=_fs(7.5), color="#556677", bbox=_MARKER_LABEL_BACKDROP,
        )
        napis.set_in_layout(False)
        if rysownik is not None:
            # Po niemiecku podpowiedź była szersza niż wykres i przykrywała
            # liczby na osi. Łamię ją po myślniku, a gdy to nie wystarcza,
            # zmniejszam pismo.
            szerokosc_pola = self.ax.get_window_extent(rysownik).width * 0.97
            if napis.get_window_extent(rysownik).width > szerokosc_pola:
                napis.set_text(napis.get_text().replace(" — ", "\n", 1))
            if napis.get_window_extent(rysownik).width > szerokosc_pola:
                napis.set_fontsize(_fs(6.0))
        return None

    def _oznacz_rysowanie(self) -> None:
        """Pokazuje, że wykres jest w trakcie powstawania.

        Przygotowanie dwóch wykresów z kilkunastu widm trwa około pół sekundy,
        a przez ten czas w oknie stał poprzedni rysunek — wyglądało to tak,
        jakby wybór nowego wykresu nic nie dał.
        """
        self.analysis_figure.clear()
        ax = self.analysis_figure.add_subplot(111)
        ax.set_facecolor(self._chart_bg_color.get())
        ax.set_axis_off()
        napis = ax.text(0.5, 0.5, t("chart_drawing"), ha="center", va="center",
                        transform=ax.transAxes, color="#7a8a9a", fontsize=_fs(11))
        napis.set_in_layout(False)
        self.analysis_canvas.draw()

    def _dane_do_wykresow(
        self, raw_records: list[SpectrumRecord] | None = None
    ) -> tuple[list[SpectrumRecord], list[SpectrumMetrics]]:
        """Widma po przetworzeniu wraz z metrykami — wspólne dla okna i eksportu."""
        if raw_records is None:
            raw_records = self._current_plot_records()
        records: list[SpectrumRecord] = []
        if raw_records:
            try:
                records = apply_processing(raw_records, self._current_processing_options())
            except Exception as exc:
                self.log(t("log_preview_error", exc=exc))
                records = raw_records
        return records, self._metrics_for(records)

    def _rysuj_panel_analizy(self, figura, records, metrics) -> None:
        """Rysuje wybrane wykresy na podanym rysunku.

        Wydzielone z `_odswiez_widok_analizy`, żeby eksport do pliku mógł
        narysować to samo na własnym rysunku o innym rozmiarze. Podmienianie
        rozmiaru rysunku stojącego w oknie psuło jego układ, a wybór wykresu
        „ciasny czy nie" zapada przy rysowaniu i zależy właśnie od rozmiaru —
        więc obrazek do dokumentu musi powstać od nowa, a nie przez przeskalowanie.
        """
        none_label = t("chart_none")
        c1 = self.chart1_var.get() if hasattr(self, "chart1_var") else t("chart_overlay")
        c2 = self.chart2_var.get() if hasattr(self, "chart2_var") else none_label

        figura.clear()
        bg = self._chart_bg_color.get()
        figura.patch.set_facecolor(bg)

        if c2 == none_label:
            ax1 = figura.add_subplot(111)
            ax1.set_facecolor(bg)
            self._rysuj_wykres_o_nazwie(ax1, c1, records, metrics, show_subtitle=True)
            return

        # Dwa wykresy jeden pod drugim potrzebują wysokości, której w oknie
        # na niskim ekranie nie ma: przy 2 calach na oba na każdy zostaje
        # 13% wysokości rysunku i widmo zamienia się w smugę. Ustawione obok
        # siebie w tej samej przestrzeni dostają 58% i dają się czytać —
        # szerokości jest pod dostatkiem, bo panel wykresu jest szeroki.
        wysokosc = float(figura.get_size_inches()[1])
        if wysokosc < _TWO_CHART_SIDE_MIN_INCHES:
            ax = figura.add_subplot(111)
            ax.set_facecolor(bg)
            ax.set_axis_off()
            # Komunikat łamię po pierwszym zdaniu i wyjmuję z rachunku układu:
            # w jednej linii jest szerszy niż rysunek, a wtedy układ wiązany
            # próbuje mu zrobić miejsce i sam się poddaje
            napis = ax.text(
                0.5, 0.5, t("chart_two_need_space").replace(". ", ".\n", 1),
                ha="center", va="center", transform=ax.transAxes,
                color="#7a8a9a", fontsize=_fs(10), linespacing=1.5,
            )
            napis.set_in_layout(False)
            return

        if wysokosc >= _TWO_CHART_MIN_INCHES:
            ax1 = figura.add_subplot(211)
            ax2 = figura.add_subplot(212)
        else:
            ax1 = figura.add_subplot(121)
            ax2 = figura.add_subplot(122)
        ax1.set_facecolor(bg)
        ax2.set_facecolor(bg)
        self._rysuj_wykres_o_nazwie(ax1, c1, records, metrics, show_subtitle=True)
        self._rysuj_wykres_o_nazwie(ax2, c2, records, metrics, show_subtitle=True)

    def _odswiez_widok_analizy(self) -> None:
        if self.analysis_figure is None or self.analysis_canvas is None:
            return

        self._aktualizuj_dostepnosc_tla()

        raw_records = self._current_plot_records()
        # Przy kilku widmach rysowanie trwa tyle, że komunikat zdążyłby tylko
        # mignąć — pokazuję go dopiero wtedy, gdy czekanie jest odczuwalne
        if len(raw_records) >= _SLOW_REDRAW_SPECTRA:
            self._oznacz_rysowanie()

        records, metrics = self._dane_do_wykresow(raw_records)
        self._rysuj_panel_analizy(self.analysis_figure, records, metrics)
        self._poprawki_analizy = 0
        self.analysis_canvas.draw_idle()

    def _po_zmianie_rozmiaru_analizy(self, _zdarzenie: object = None) -> None:
        """Zamawia narysowanie wykresów Analizy od nowa, gdy rysunek zmienił rozmiar.

        Z opóźnieniem i raz na serię zmian: przeciąganie brzegu okna zgłasza
        rozmiar kilkadziesiąt razy, a narysowanie kilkunastu widm trwa pół
        sekundy — każde zgłoszenie z osobna zamroziłoby okno.
        """
        rozmiar = tuple(round(float(v), 2) for v in self.analysis_figure.get_size_inches())
        if rozmiar == self._rozmiar_analizy:
            return
        self._rozmiar_analizy = rozmiar
        if self._analiza_po_zmianie_rozmiaru is not None:
            try:
                self.root.after_cancel(self._analiza_po_zmianie_rozmiaru)
            except tk.TclError:
                pass
        self._analiza_po_zmianie_rozmiaru = self.root.after(250, self._rysuj_analize_po_zmianie_rozmiaru)

    def _rysuj_analize_po_zmianie_rozmiaru(self) -> None:
        self._analiza_po_zmianie_rozmiaru = None
        self._odswiez_widok_analizy()

    def _po_narysowaniu_analizy(self, zdarzenie) -> None:
        """Poprawki zakładki Analiza na ułożonym rysunku — patrz `_dopracuj_po_ulozeniu`.

        Po poprawce rysunek rysuje się jeszcze raz. Każda poprawka tylko skraca
        albo ukrywa, więc po najwyżej kilku przebiegach nie ma już czego zmieniać;
        licznik pilnuje tego na wypadek, gdyby jednak było.
        """
        if getattr(self, "_poprawki_analizy", 0) >= _NAJWIECEJ_POPRAWEK:
            self._poprawki_analizy = 0
            return
        if self._dopracuj_po_ulozeniu(self.analysis_figure, zdarzenie.renderer):
            self._poprawki_analizy = getattr(self, "_poprawki_analizy", 0) + 1
            self._przerysuj_po_rysowaniu(self.analysis_canvas)
        else:
            self._poprawki_analizy = 0

    def _po_narysowaniu_podgladu(self, zdarzenie) -> None:
        """Poprawki podglądu na ułożonym rysunku.

        Legendę mierzę na położeniu osi z poprzedniego rysowania — pełne
        przerysowanie przed pomiarem kosztowało przy pięćdziesięciu widmach
        sekundę. Gdy od tamtej pory pole wykresu zmalało, legenda siedemnastu
        widm schodziła poniżej osi i przykrywała liczby 700 i 800. Wtedy stawiam
        ją od nowa, już na prawdziwym położeniu osi.
        """
        if getattr(self, "_poprawki_podgladu", 0) >= _NAJWIECEJ_POPRAWEK:
            self._poprawki_podgladu = 0
            return
        rysownik = zdarzenie.renderer
        zmiany = self._dopracuj_po_ulozeniu(self.figure, rysownik)
        legenda = self.ax.get_legend()
        rekordy = getattr(self, "_rekordy_podgladu", [])
        if legenda is not None and rekordy:
            ramka = legenda.get_window_extent(rysownik)
            pole = self.ax.get_window_extent(rysownik)
            if ramka.y0 < pole.y0 - 1 or ramka.x0 < pole.x0 - 1:
                legenda.remove()
                self._make_legend_clickable(self._legenda_podgladu(len(rekordy)), rekordy)
                zmiany = True
        if zmiany:
            self._poprawki_podgladu = getattr(self, "_poprawki_podgladu", 0) + 1
            self._przerysuj_po_rysowaniu(self.canvas)
        else:
            self._poprawki_podgladu = 0

    def _wavelength_axis_charts(self) -> tuple[str, ...]:
        """Wykresy, na których oś pozioma jest długością fali.

        Tylko na nich pas barw widmowych cokolwiek znaczy. Na wykresach, gdzie
        oś X to numer próbki albo współrzędna chromatyczności, byłby mylący.
        Diagram chromatyczności ma własną wersję tej opcji — barwy wewnątrz
        podkowy — rysowaną razem z jego tłem.
        """
        return (
            t("chart_overlay"),
            t("chart_normalized"),
            t("chart_mean_std"),
        )

    def _wykresy_z_tlem(self) -> tuple[str, ...]:
        """Wykresy Analizy, na których przełącznik tła cokolwiek zmienia.

        Pas barw widmowych plus diagram chromatyczności, który tym samym
        przełącznikiem wypełnia wnętrze podkowy barwami.
        """
        return self._wavelength_axis_charts() + (t("chart_cie1931"),)

    def _aktualizuj_dostepnosc_tla(self) -> None:
        """Wyszarza przełącznik tła, gdy żaden z widocznych wykresów go nie używa.

        Wcześniej pole dawało się zaznaczyć zawsze, a na słupkach Ra i R9 czy
        na macierzy SAM nie działo się po tym nic — wyglądało to na błąd.
        """
        przelacznik = getattr(self, "_tlo_analizy_chk", None)
        if przelacznik is None:
            return
        obslugiwane = self._wykresy_z_tlem()
        dziala = any(zmienna.get() in obslugiwane
                     for zmienna in (self.chart1_var, self.chart2_var))
        przelacznik.state(["!disabled"] if dziala else ["disabled"])

        wyjasnienie = getattr(self, "_tlo_analizy_info", None)
        if wyjasnienie is None:
            return
        if dziala:
            wyjasnienie.pack_forget()
        else:
            wyjasnienie.pack(side=tk.LEFT, padx=(8, 0))

    def _axes_height_inches(self, ax) -> float:
        """Ile cali wysokości ma pole rysowania tej osi.

        Odsunięcia podpisów i wysokość legendy liczą się w punktach, czyli w
        wartościach bezwzględnych, a pole wykresu w oknie bywa bardzo niskie —
        na ekranie 1280×720 zostaje na nie niecałe dwa cale. Podpis odsunięty
        o 92 punkty wychodzi wtedy poza wykres, a legenda dziesięciu widm jest
        wyższa niż cały rysunek. Dlatego pytam o wysokość, zamiast zakładać ją.
        """
        figure = getattr(ax, "figure", None)
        if figure is None:
            return _COMFORTABLE_CHART_INCHES
        try:
            return float(figure.get_size_inches()[1] * ax.get_position().height)
        except Exception:
            return _COMFORTABLE_CHART_INCHES

    def _axes_width_inches(self, ax) -> float:
        """Ile cali szerokości ma pole rysowania tej osi.

        Przy dwóch wykresach obok siebie każdy dostaje połowę szerokości i to
        ona decyduje, ile kolumn legendy się zmieści.
        """
        figure = getattr(ax, "figure", None)
        if figure is None:
            return _COMFORTABLE_CHART_INCHES
        try:
            return float(figure.get_size_inches()[0] * ax.get_position().width)
        except Exception:
            return _COMFORTABLE_CHART_INCHES

    @staticmethod
    def _short_sample_names(names: list[str], ciasno: bool) -> list[str]:
        """Nazwy próbek obcięte o to, co mają wspólne.

        Nazwy w jednym zestawie różnią się środkiem: „Oprawa-30-0480" kontra
        „Oprawa-50-0480" — ten sam początek i ta sama końcówka. Pochylone pod
        kątem zajmują tyle wysokości, że w oknie na niskim ekranie na sam wykres
        zostawała jedna szósta cala. Ucinam więc wspólny początek i wspólną
        końcówkę, bo żadne z nich niczego nie rozróżnia.
        """
        if not ciasno or len(names) < 2:
            return names
        # Ta sama reguła skraca nazwy w legendzie diagramu zapisywanego do pliku
        return _shorten_sample_names(names)

    @staticmethod
    def _short_label(label: str, ciasno: bool) -> str:
        """Skrót opisu osi na potrzeby niskiego wykresu.

        „Irradiancja spektralna [mW/m²/nm]" obrócona o 90 stopni jest wyższa niż
        pole wykresu w oknie na małym ekranie i wychodziła poza rysunek ucięta
        z lewej. Zostawiam wtedy samą jednostkę z nawiasu — mniej mówi, ale da
        się to przeczytać.
        """
        if not ciasno or "[" not in label or not label.rstrip().endswith("]"):
            return label
        return label[label.index("["):].strip()

    @staticmethod
    def _dwa_wiersze(opis: str) -> str:
        """Opis osi w dwóch wierszach: nazwa wielkości nad resztą.

        „Irradiancja spektralna [mW/m²/nm]" dzielę przed nawiasem, a opis
        z dopiskiem („…, znorm. do maksimum [0–1]") po przecinku. Opis bez
        jednego i drugiego zostaje bez zmian.
        """
        if "\n" in opis:
            return opis
        if ", " in opis:
            nazwa, reszta = opis.split(", ", 1)
        elif " [" in opis:
            indeks = opis.index(" [")
            nazwa, reszta = opis[:indeks], opis[indeks + 1:]
        else:
            return opis
        return f"{nazwa}\n{reszta}" if nazwa.strip() and reszta.strip() else opis

    def _opis_osi_y(self, ax, opis: str, ciasno: bool) -> str:
        """Opis osi Y mieszczący się w wysokości pola wykresu — z nazwą wielkości, dopóki się da.

        Po niemiecku „Spektrale Bestrahlungsstärke [mW/m²/nm]" obrócony wzdłuż
        osi bywa wyższy niż pole wykresu i wystawał poza rysunek. Mierzę więc
        po kolei: cały opis w jednym wierszu, nazwę nad jednostką w dwóch,
        a dopiero gdy i to się nie mieści — samą jednostkę. Sama jednostka
        zostawała dotąd od razu, więc w podglądzie zwykłej wysokości zamiast
        „Irradiancja spektralna" było tylko „[mW/m²/nm]".
        """
        try:
            rysownik = ax.figure.canvas.get_renderer()
        except (AttributeError, ValueError):
            return self._short_label(opis, True) if ciasno else opis
        pole = ax.get_window_extent(rysownik).height
        for wariant in (opis, self._dwa_wiersze(opis)):
            ax.set_ylabel(wariant)
            if ax.yaxis.label.get_window_extent(rysownik).height <= pole:
                return wariant
        return self._short_label(opis, True)

    def _zmiesc_legende(self, ax, uchwyty, etykiety, krotkie=None, tytul=None,
                        loc: str = "upper right"):
        """Stawia legendę i pilnuje, żeby nie zasłoniła wykresu.

        Próbuje po kolei: pełne podpisy, podpisy skrócone, mniejsze pismo. Gdy
        nic z tego nie mieści się w przyjętych granicach, zdejmuje legendę —
        wykres bez legendy wciąż coś pokazuje, legenda bez wykresu nie.
        """
        rysownik = _renderer_for(ax)
        warianty = [(7.5, etykiety)]
        if krotkie is not None:
            warianty.append((6.5, krotkie))
        warianty.append((5.5, krotkie if krotkie is not None else etykiety))

        def postaw(pismo: float, podpisy, miejsce: str):
            return ax.legend(uchwyty, podpisy, loc=miejsce, fontsize=_fs(pismo),
                             framealpha=0.9, edgecolor="#dddddd",
                             labelspacing=0.25, borderpad=0.3, handletextpad=0.5,
                             title=tytul, title_fontsize=_fs(pismo))

        if rysownik is None:
            return postaw(*warianty[0], loc)

        # Znaczniki punktów i podpisy, które już stoją na wykresie. „best"
        # omija tylko to, co leży na osiach legendy — na wykresie z drugą osią
        # legenda całki i FWHM przykrywała romb FWHM narysowany na tej drugiej.
        poprzednia = ax.get_legend()
        if poprzednia is not None:
            poprzednia.remove()
        przeszkody = _existing_label_boxes(ax, rysownik)
        # Wierzchołki słupków też. Legenda całki i FWHM w lewym górnym rogu
        # zakrywała szczyty trzech najwyższych słupków, czyli właśnie to, co
        # słupek pokazuje — jego wysokość.
        for osie in ax.figure.axes:
            for prostokat in osie.patches:
                if not isinstance(prostokat, Rectangle) or not prostokat.get_visible():
                    continue
                obrys = prostokat.get_window_extent(rysownik)
                if np.all(np.isfinite(obrys.extents)) and obrys.width > 0 and obrys.height > 0:
                    przeszkody.append(Bbox.from_extents(obrys.x0, obrys.y1 - 3, obrys.x1, obrys.y1 + 3))
        miejsca = [loc] + [m for m in _MIEJSCA_LEGENDY if m != loc]

        pierwsza_mieszczaca = None
        for pismo, podpisy in warianty:
            for miejsce in miejsca:
                legenda = postaw(pismo, podpisy, miejsce)
                ramka = legenda.get_window_extent(rysownik)
                pole = ax.get_window_extent(rysownik)
                miesci_sie = (ramka.height <= pole.height * _LEGEND_MAX_SHARE
                              and ramka.width <= pole.width * _LEGEND_MAX_WIDTH_SHARE)
                if miesci_sie and not any(_boxes_clash(ramka, p) for p in przeszkody):
                    return legenda
                legenda.remove()
                if not miesci_sie:
                    # Za duża w każdym miejscu — kolej na mniejsze pismo
                    break
                if pierwsza_mieszczaca is None:
                    pierwsza_mieszczaca = (pismo, podpisy)
        # Mieści się, ale wszędzie coś przykrywa. Na wykresie słupkowym, na
        # którym słupki sięgają pod górną krawędź, robię miejsce nad nimi —
        # legenda Ra i R9 stała inaczej na trzech ostatnich próbkach. Gdy i to
        # nie pomoże, legenda może przykryć podpis albo znacznik — ich wartości
        # są na osiach — ale nie wierzchołek słupka, bo to on pokazuje wartość.
        # Przy czcionce 14 pt w niskim panelu legenda całki i FWHM stawała na
        # dwóch słupkach. Gdy żadne miejsce ich nie omija, wykres zostaje bez
        # legendy, tak jak wtedy, gdy legenda nigdzie się nie mieści.
        if pierwsza_mieszczaca is not None:
            legenda = self._legenda_nad_slupkami(ax, uchwyty, pierwsza_mieszczaca, rysownik, tytul)
            if legenda is not None:
                return legenda
            wierzcholki = self._wierzcholki_slupkow(ax.figure, rysownik)
            for miejsce in miejsca:
                legenda = postaw(*pierwsza_mieszczaca, miejsce)
                if not any(_boxes_clash(legenda.get_window_extent(rysownik), w) for w in wierzcholki):
                    return legenda
                legenda.remove()
        return None

    def _legenda_nad_slupkami(self, ax, uchwyty, wariant, rysownik, tytul=None):
        """Legenda w prawym górnym rogu, nad słupkami, po podniesieniu górnej granicy osi.

        Zwraca postawioną legendę albo None, gdy na wykresie nie ma słupków,
        legenda jest za wysoka albo wciąż przykrywałaby ich wierzchołki.
        Najpierw próbuję jednego wiersza: na niskim wykresie Ra i R9 legenda
        z wpisami jeden pod drugim zajmowała prawie połowę wysokości i nie było
        jak zrobić jej miejsca.
        """
        slupki = [p for p in ax.patches
                  if isinstance(p, Rectangle) and p.get_visible() and np.isfinite(p.get_height())]
        if not slupki:
            return None
        pismo, podpisy = wariant
        pole = ax.get_window_extent(rysownik)
        # Każdy wariant sprawdzam w całości — szerokość i to, ile miejsca zostaje
        # słupkom pod dolnym brzegiem legendy (razem z jej odstępem od górnej
        # krawędzi). Wybór wariantu po samej wysokości legendy zatrzymywał się
        # na takim, który potem odpadał, choć mniejsze pismo by się zmieściło.
        legenda = None
        dol_legendy = 0.0
        for rozmiar, kolumny in ((pismo, len(podpisy)), (min(pismo, 6.0), len(podpisy)), (pismo, 1)):
            legenda = ax.legend(uchwyty, podpisy, loc="upper right", ncols=kolumny, fontsize=_fs(rozmiar),
                                framealpha=0.9, edgecolor="#dddddd", labelspacing=0.25,
                                borderpad=0.3, handletextpad=0.5, columnspacing=1.0,
                                title=tytul, title_fontsize=_fs(rozmiar))
            brzeg = legenda.get_window_extent(rysownik)
            dol_legendy = (brzeg.y0 - pole.y0 - _ODSTEP_LEGENDY_PX) / max(pole.height, 1.0)
            if (brzeg.width <= pole.width * 0.95
                    and dol_legendy > 1.0 - _LEGENDA_NAD_SLUPKAMI_MAX - 0.1):
                break
            legenda.remove()
            legenda = None
        if legenda is None:
            return None
        dol, gora = ax.get_ylim()
        najwyzej = max(max(p.get_y(), p.get_y() + p.get_height()) for p in slupki)
        nowa_gora = dol + (najwyzej - dol) / dol_legendy
        if nowa_gora > gora:
            ax.set_ylim(dol, nowa_gora)
        # To samo sprawdzenie co przy przestawianiu legendy po ułożeniu rysunku.
        # Przy łagodniejszym tutaj legenda uchodziła za postawioną dobrze, tamto
        # uznawało ją dalej za zasłaniającą, a górna granica osi rosła z każdym
        # przerysowaniem.
        ramka = legenda.get_window_extent(rysownik)
        przeszkody = self._wierzcholki_slupkow(ax.figure, rysownik) + [
            b for b in _existing_label_boxes(ax, rysownik)
            if not np.allclose(b.extents, ramka.extents, atol=0.5)
        ]
        if any(_boxes_clash(ramka, p) for p in przeszkody):
            legenda.remove()
            ax.set_ylim(dol, gora)
            return None
        return legenda

    @staticmethod
    def _wierzcholki_slupkow(figura, rysownik) -> list:
        """Paski wokół wierzchołków wszystkich słupków rysunku — miejsca, których legenda nie może zasłonić."""
        paski = []
        for osie in figura.axes:
            for prostokat in osie.patches:
                if not isinstance(prostokat, Rectangle) or not prostokat.get_visible():
                    continue
                obrys = prostokat.get_window_extent(rysownik)
                if np.all(np.isfinite(obrys.extents)) and obrys.width > 0 and obrys.height > 0:
                    paski.append(Bbox.from_extents(obrys.x0, obrys.y1 - 3, obrys.x1, obrys.y1 + 3))
        return paski

    def _podpisy_slupkow_zmieszcza_sie(self, ax, ile: int) -> bool:
        """Czy przy tylu słupkach warto pisać wartości nad nimi.

        Piętnaście liczb nad słupkami w połowie panelu zderzało się ze sobą,
        z tytułem i z podpisami osi — powstawała plama, z której nic nie wynika.
        Same wartości są w tabeli metryk, więc przy ciasnocie je pomijam.
        """
        if ile <= 0:
            return False
        return self._axes_width_inches(ax) / ile >= _MIN_INCHES_PER_BAR_LABEL

    @staticmethod
    def _przytnij_rozroznialnie(nazwy: list[str], znakow: int) -> list[str]:
        """Przycina nazwy do `znakow` znaków tak, żeby różne nazwy zostały różne.

        Samo ucięcie końca dawało sześciu pomiarom z jednego dnia identyczne
        „m2024-…", bo nazwy różnią się dopiero godziną na końcu. Próbuję więc
        po kolei: zostawić początek, początek z końcówką, samą końcówkę — i biorę
        pierwszy sposób, przy którym podpisy dalej się od siebie różnią.
        """
        def poczatek(n: str) -> str:
            return n if len(n) <= znakow else n[:max(znakow - 1, 3)] + "…"

        def poczatek_i_koniec(n: str) -> str:
            if len(n) <= znakow:
                return n
            glowa = max(1, (znakow - 1) // 3)
            return n[:glowa] + "…" + n[-max(2, znakow - 1 - glowa):]

        def koniec(n: str) -> str:
            return n if len(n) <= znakow else "…" + n[-max(znakow - 1, 3):]

        rozne = len(set(nazwy))
        warianty = [[sposob(n) for n in nazwy] for sposob in (poczatek, poczatek_i_koniec, koniec)]
        for wariant in warianty:
            if len(set(wariant)) == rozne:
                return wariant
        return max(warianty, key=lambda wariant: len(set(wariant)))

    def _opisz_os_probek(self, ax, nazwy: list[str], ciasno: bool) -> None:
        """Podpisuje oś poziomą nazwami próbek, mieszcząc je w dostępnej szerokości.

        Szerokość podpisu mierzę, a nie zgaduję z liczby znaków: pochylony napis
        zajmuje w poziomie inaczej, niż wynikałoby z samej długości, a każde
        szacowanie kończyło się albo stykającymi się podpisami na małym wykresie,
        albo przyciętymi do „Oprawa…" na dużym.

        Narzędzia stosuję po kolei i tylko wtedy, gdy trzeba: obcięcie tego, co
        nazwy mają wspólne, przycięcie do początku, przerzedzenie co drugi lub
        co trzeci. Przy dużym wykresie i krótkich nazwach nie robię żadnego.
        """
        pozycje = np.arange(len(nazwy))
        pismo = _fs(6.5 if ciasno else 8)
        krotkie = self._short_sample_names(nazwy, ciasno)
        krok = 1
        obrot = 35
        rysownik = _renderer_for(ax)

        if len(nazwy) and rysownik is not None:
            def szerokosc_napisu(tekst: str, obrot_probny: int = 35) -> float:
                probny = ax.text(0, 0, tekst, fontsize=pismo, rotation=obrot_probny,
                                 ha="right")
                obrys = probny.get_window_extent(rysownik)
                probny.remove()
                return obrys.width

            # Ostateczne położenie osi znam dopiero po ułożeniu rysunku, a układ
            # zabierze jeszcze miejsce na opisy — stąd zapas
            dostepne = (ax.get_window_extent(rysownik).width
                        * _PRE_LAYOUT_SHRINK / len(nazwy))
            najdluzszy = max(krotkie, key=len)

            if szerokosc_napisu(najdluzszy) > dostepne and not ciasno:
                # Zanim zacznę ciąć, zdejmuję to, co nazwy mają wspólne. Robiłam
                # to dotąd tylko w trybie ciasnym, a brak miejsca w poziomie
                # zdarza się też na wykresie, który ciasny nie jest — dziesięć
                # słupków przy szerokości 16 cm. Cięcie pełnych „Oprawa-50-0480"
                # i „Oprawa-27-0480" do sześciu znaków dawało wszystkim
                # identyczne „Oprawa…", czyli oś bez żadnej informacji.
                krotkie = self._short_sample_names(nazwy, True)
                najdluzszy = max(krotkie, key=len)

            if szerokosc_napisu(najdluzszy) > dostepne and not ciasno:
                # Pionowy podpis zajmuje w poziomie tyle, co wysokość wiersza,
                # więc mieści się tam, gdzie pochylony już nie. Wolę obrócić
                # pełne nazwy, niż ciąć je do nierozróżnialnych skrótów:
                # „Oprawa-30-0480" i „Oprawa-30-0960" przycięte do siedmiu
                # znaków dają dwa razy to samo i oś przestaje cokolwiek mówić.
                # Na ciasnym wykresie w oknie zostaje przycinanie, bo tam brakuje
                # miejsca w pionie.
                if szerokosc_napisu(najdluzszy, 90) <= dostepne:
                    obrot = 90

            if obrot != 90 and szerokosc_napisu(najdluzszy) > dostepne:
                # Skracam do długości, która się mieści
                znakow = len(najdluzszy)
                while znakow > _MIN_TICK_CHARS:
                    if szerokosc_napisu(najdluzszy[:znakow - 1] + "…") <= dostepne:
                        break
                    znakow -= 1
                krotkie = self._przytnij_rozroznialnie(krotkie, znakow)
                # Gdy nawet najkrótszy sensowny podpis się nie mieści, pokazuję
                # co drugi albo co trzeci — reszta zostaje bez podpisu
                # Najszerszy mierzony, nie najdłuższy: podpis skrócony w środku
                # („K…0-24") bywa szerszy od dłuższego, bo cyfry są szersze od liter
                potrzebne = max(szerokosc_napisu(n) for n in set(krotkie) if n)
                if potrzebne > dostepne:
                    krok = min(len(nazwy), max(2, int(potrzebne / dostepne + 0.999)))

        # Pełna lista i krok zostają przy osi. Szerokość mierzę przed ostatecznym
        # ułożeniem rysunku, a po nim pole bywa węższe — `_dopracuj_po_ulozeniu`
        # sprawdza wtedy, czy podpisy się nie stykają, i przerzedza je dalej.
        ax._podpisy_probek = list(krotkie)
        ax._krok_podpisow = krok
        ax.set_xticks(pozycje)
        ax.set_xticklabels([n if i % krok == 0 else "" for i, n in enumerate(krotkie)],
                           rotation=obrot, ha="center" if obrot == 90 else "right",
                           fontsize=pismo)

    def _dopracuj_po_ulozeniu(self, figura, rysownik) -> bool:
        """Poprawki, które da się zrobić dopiero na ułożonym rysunku. Zwraca, czy coś zmieniła.

        Opisy osi, nazwy próbek i podpisy pików mierzę w trakcie budowania
        wykresu, ale układ wiązany przesuwa pole wykresu jeszcze przy
        ostatecznym rysowaniu i miejsca bywa potem mniej, niż zmierzyłam. Przy
        skalowaniu ekranu 150% opis osi Y wystawał poza rysunek o 29 px, a „634 nm"
        leżało na „632 nm". Tu położenia są już prawdziwe: opis osi, który się nie
        mieści, skracam do jednostki, stykające się nazwy próbek przerzedzam,
        a z nachodzących na siebie podpisów zostawiam ten postawiony wcześniej.
        """
        zmiany = False
        ramka = figura.bbox
        zajete: list = []
        for osie in figura.axes:
            if not osie.get_visible():
                continue
            pole = osie.get_window_extent(rysownik)

            # Tytuł wyrównany do lewej krawędzi pola: po angielsku „Colour
            # rendering Ra and R9" obok drugiego wykresu wystawał za rysunek.
            # Zmniejszam pismo, a gdy musiałoby być nieczytelne — łamię tytuł.
            for tytul in (osie.title, osie._left_title, osie._right_title):
                if not tytul.get_visible() or not tytul.get_text():
                    continue
                obrys = tytul.get_window_extent(rysownik)
                if obrys.x1 <= ramka.x1 + 1 and obrys.x0 >= ramka.x0 - 1:
                    continue
                miejsce = ramka.x1 - max(obrys.x0, ramka.x0) - 4
                pismo = tytul.get_fontsize() * miejsce / max(obrys.width, 1.0)
                if pismo >= 7.0:
                    tytul.set_fontsize(pismo)
                elif " " in tytul.get_text() and "\n" not in tytul.get_text():
                    slowa = tytul.get_text().split(" ")
                    polowa = len(slowa) // 2 or 1
                    tytul.set_text(" ".join(slowa[:polowa]) + "\n" + " ".join(slowa[polowa:]))
                    tytul.set_fontsize(max(7.0, min(tytul.get_fontsize(), pismo * 2)))
                elif tytul.get_fontsize() > 7.05:
                    tytul.set_fontsize(7.0)
                elif tytul.get_horizontalalignment() == "left" and obrys.x1 > ramka.x1 + 1:
                    # Najmniejsze pismo i dwa wiersze nie wystarczyły: tytuł węższego
                    # z dwóch wykresów obok siebie („Chromatyczność CIE 1931" na
                    # obrazku 7,7 cm) wystawał za prawy brzeg rysunku. Wyrównany do
                    # prawej krawędzi pola wchodzi w odstęp między wykresami.
                    tytul.set_horizontalalignment("right")
                    tytul.set_x(1.0)
                else:
                    # Nic więcej nie da się zrobić — bez tego każde rysowanie
                    # zgłaszało poprawkę i zamawiało kolejne, takie samo
                    continue
                zmiany = True

            opis = osie.yaxis.label
            if opis.get_visible() and opis.get_text():
                obrys = opis.get_window_extent(rysownik)
                if (obrys.height > pole.height + 1
                        or obrys.y0 < ramka.y0 - 1 or obrys.y1 > ramka.y1 + 1
                        or obrys.x0 < ramka.x0 - 1 or obrys.x1 > ramka.x1 + 1):
                    # Po kolei, od najmniej widocznej zmiany: nazwa wielkości nad
                    # jednostką w dwóch wierszach, sama jednostka, mniejsze pismo.
                    # Opis bez jednostki w nawiasie („Nasycenie Rg") nie ma się do
                    # czego skrócić — przy dwóch wykresach jeden pod drugim oba
                    # opisy wystawały poza swoje pola i zlewały się w „Wskaźnik
                    # oddawania barw Nasycenie Rg". Wtedy mniejsze pismo, dwa
                    # wiersze, a gdy i to za mało — opis znika, zamiast udawać
                    # część sąsiedniego.
                    dwa_wiersze = self._dwa_wiersze(opis.get_text())
                    krotki = self._short_label(opis.get_text(), True)
                    if dwa_wiersze != opis.get_text():
                        opis.set_text(dwa_wiersze)
                    elif krotki != opis.get_text():
                        opis.set_text(krotki)
                    elif opis.get_fontsize() > _NAJMNIEJSZE_PISMO_OPISU + 0.05:
                        opis.set_fontsize(max(_NAJMNIEJSZE_PISMO_OPISU,
                                              opis.get_fontsize() * pole.height / max(obrys.height, 1.0)))
                    elif " " in opis.get_text() and "\n" not in opis.get_text():
                        slowa = opis.get_text().split(" ")
                        polowa = (len(slowa) + 1) // 2
                        opis.set_text(" ".join(slowa[:polowa]) + "\n" + " ".join(slowa[polowa:]))
                    else:
                        opis.set_visible(False)
                    zmiany = True

            pelne = getattr(osie, "_podpisy_probek", None)
            if pelne and osie.xaxis.get_visible():
                krok = getattr(osie, "_krok_podpisow", 1)
                podpisy = [n for n in osie.get_xticklabels() if n.get_visible() and n.get_text()]
                obrysy = [n.get_window_extent(rysownik) for n in podpisy]
                potrzebny = krok
                for a, b in zip(obrysy, obrysy[1:]):
                    if _nachodza(a, b):
                        odstep = abs(b.x0 + b.x1 - a.x0 - a.x1) / 2
                        potrzebny = max(potrzebny, math.ceil(krok * (a.width + 2) / max(odstep, 0.5)))
                # Zmiana tylko wtedy, gdy krok naprawdę rośnie — przy kroku już
                # największym każde rysowanie zgłaszałoby poprawkę i zamawiało
                # kolejne, niepotrzebne przerysowanie
                if min(potrzebny, len(pelne)) > krok and podpisy:
                    wzor = podpisy[0]
                    osie._krok_podpisow = min(potrzebny, len(pelne))
                    osie.set_xticklabels(
                        [n if i % osie._krok_podpisow == 0 else "" for i, n in enumerate(pelne)],
                        rotation=wzor.get_rotation(), ha=wzor.get_ha(), fontsize=wzor.get_fontsize(),
                    )
                    zmiany = True

            for napis in osie.texts:
                if not napis.get_visible() or not napis.get_text().strip():
                    continue
                obrys = Text.get_window_extent(napis, rysownik)
                if any(_nachodza(obrys, inny) for inny in zajete):
                    napis.set_visible(False)
                    zmiany = True
                else:
                    zajete.append(obrys)

        for osie in figura.axes:
            if osie.get_visible() and self._przestaw_legende(osie, rysownik):
                zmiany = True
        for osie in figura.axes:
            if (osie.get_visible() and getattr(osie, "_diagram_cie", False)
                    and self._wysrodkuj_diagram(osie, rysownik)):
                zmiany = True
        return zmiany

    @staticmethod
    def _wysrodkuj_diagram(osie, rysownik) -> bool:
        """Diagram chromatyczności — z opisami osi i legendą — na środku swojej komórki.

        Diagram ma równe skale osi, więc jego szerokość wynika z wysokości
        panelu i w szerokim oknie zostaje wąski. Przy lewym brzegu zostawiał po
        prawej pustkę na pół okna. Rozciągnąć go nie można — przy różnych skalach
        osi podkowa i odległości między punktami byłyby zniekształcone — więc
        przesuwam go na środek. Liczę na ułożonym rysunku: szacunek sprzed
        ułożenia mylił się na slajdzie o 140 pikseli.

        W połowie panelu, przy dwóch wykresach obok siebie, sam diagram zostaje
        przy lewym brzegu — wyśrodkowany wypychał tytuł za prawą krawędź okna.
        Z legendą obok idzie na środek, bo grupa i tak zajmuje prawie całą połowę.
        Zwraca, czy przesunął.
        """
        komorka = osie.get_subplotspec()
        if komorka is None:
            return False
        _wiersze, kolumny = komorka.get_gridspec().get_geometry()
        figura = osie.figure
        pole = osie.get_window_extent(rysownik)
        obrysy = [osie.get_tightbbox(rysownik)]
        obok = False
        legenda = osie.get_legend()
        if legenda is not None and legenda.get_visible():
            ramka = legenda.get_window_extent(rysownik)
            obok = ramka.x0 >= pole.x1 - 1
            # Legenda jest wyjęta z układu, więc obrys osi jej nie obejmuje
            obrysy.append(ramka)
        if not obok and len(komorka.colspan) != kolumny:
            return False
        grupa = Bbox.union([obrys for obrys in obrysy if obrys is not None])
        lewa = figura.bbox.x0 + figura.bbox.width * komorka.colspan.start / kolumny
        prawa = figura.bbox.x0 + figura.bbox.width * komorka.colspan.stop / kolumny
        przesuniecie = (lewa + prawa) / 2.0 - (grupa.x0 + grupa.x1) / 2.0
        pierwotne = osie.get_position(original=True)
        biezace = osie.get_position()
        wolne = (pierwotne.width - biezace.width) * figura.bbox.width
        if abs(przesuniecie) <= 2.0 or wolne <= 1.0:
            return False
        dotad = (biezace.x0 - pierwotne.x0) * figura.bbox.width / wolne
        nowe = min(1.0, max(0.0, dotad + przesuniecie / wolne))
        if abs(nowe - dotad) * wolne <= 2.0:
            return False
        osie.set_anchor((nowe, 0.5))
        return True

    def _przestaw_legende(self, osie, rysownik) -> bool:
        """Legenda, która po ułożeniu rysunku weszła na słupki, znaczniki albo podpisy.

        Miejsce legendy wybieram przed ostatecznym ułożeniem rysunku, a ono
        potrafi zmniejszyć pole wykresu o połowę. Legenda ma stałą wielkość
        w pikselach, więc na niskim wykresie Ra i R9 schodziła na wierzchołki
        słupków, a na wykresie TM-30 na punkty próbek. Tu próbuję kolejnych
        miejsc, a na wykresie słupkowym także miejsca zrobionego nad słupkami.
        Legendy stojącej poza polem wykresu (obok diagramu CIE) nie ruszam.
        Zwraca, czy coś zmieniła.
        """
        legenda = osie.get_legend()
        if legenda is None or not legenda.get_visible():
            return False
        pole = osie.get_window_extent(rysownik)
        ramka = legenda.get_window_extent(rysownik)
        if (ramka.x0 < pole.x0 - 1 or ramka.x1 > pole.x1 + 1
                or ramka.y0 < pole.y0 - 1 or ramka.y1 > pole.y1 + 1):
            return False

        przeszkody = [b for b in _existing_label_boxes(osie, rysownik)
                      if not np.allclose(b.extents, ramka.extents, atol=0.5)]
        przeszkody += self._wierzcholki_slupkow(osie.figure, rysownik)

        def zaslania() -> bool:
            obrys_legendy = legenda.get_window_extent(rysownik)
            return any(_boxes_clash(obrys_legendy, p) for p in przeszkody)

        if not zaslania():
            return False
        pierwotne = legenda._loc
        for miejsce in _MIEJSCA_LEGENDY:
            legenda.set_loc(miejsce)
            if not zaslania():
                return True
        legenda._set_loc(pierwotne)

        podpisy = [napis.get_text() for napis in legenda.get_texts()]
        # Wielkość z legendy jest już pomnożona — `_legenda_nad_slupkami` mnoży sama
        pismo = legenda.get_texts()[0].get_fontsize() / _skala_pisma() if podpisy else 7.5
        tytul = legenda.get_title().get_text() or None
        nowa = self._legenda_nad_slupkami(osie, list(legenda.legend_handles),
                                          (pismo, podpisy), rysownik, tytul)
        if nowa is None:
            # Nie było lepszego miejsca. Legenda może zostać na podpisie albo
            # znaczniku, ale nie na wierzchołku słupka — patrz `_zmiesc_legende`.
            # Gdy żadne miejsce go nie omija, wykres zostaje bez legendy.
            osie.legend_ = legenda
            wierzcholki = self._wierzcholki_slupkow(osie.figure, rysownik)

            def na_wierzcholku() -> bool:
                obrys_legendy = legenda.get_window_extent(rysownik)
                return any(_boxes_clash(obrys_legendy, w) for w in wierzcholki)

            if not na_wierzcholku():
                return False
            for miejsce in _MIEJSCA_LEGENDY:
                legenda.set_loc(miejsce)
                if not na_wierzcholku():
                    return True
            legenda.remove()
            return True
        nowa.set_in_layout(False)
        return True

    @staticmethod
    def _dopasuj_kolumny(drzewo: ttk.Treeview) -> None:
        """Szerokości kolumn tabeli według nagłówka i treści, zmierzone czcionką okna.

        Szerokości były wpisane w pikselach, a pismo przy skalowaniu ekranu 150%
        rośnie razem z nim — „Całka [mW/m²]", „Temp. detektora [°C]" i kilkanaście
        innych nagłówków było uciętych. Kolumna nie zwęża się poniżej zmierzonej
        szerokości; gdy tabela się nie mieści, przewija się ją w poziomie.
        """
        styl = ttk.Style()

        def czcionka(opis: str, domyslna: str) -> tkfont.Font:
            try:
                return tkfont.nametofont(opis or domyslna)
            except tk.TclError:
                return tkfont.Font(root=drzewo, font=opis or domyslna)

        czcionka_wierszy = czcionka(styl.lookup("Treeview", "font"), "TkDefaultFont")
        czcionka_naglowka = czcionka(styl.lookup("Heading", "font"), "TkHeadingFont")
        wiersze = drzewo.get_children("")[:500]
        for indeks, kolumna in enumerate(drzewo["columns"]):
            szerokosc = czcionka_naglowka.measure(str(drzewo.heading(kolumna, "text"))) + 20
            for iid in wiersze:
                wartosci = drzewo.item(iid, "values")
                if indeks < len(wartosci):
                    szerokosc = max(szerokosc, czcionka_wierszy.measure(str(wartosci[indeks])) + 16)
            drzewo.column(kolumna, width=max(int(drzewo.column(kolumna, "width")), szerokosc),
                          minwidth=szerokosc)

    def _legenda_diagramu(self, ax, uchwyty: list) -> None:
        """Legenda diagramu chromatyczności, dopasowana do miejsca.

        Wpis niesie nazwę próbki, temperaturę barwową i długość dominującą, więc
        jest długi. Przy piętnastu widmach taka legenda zasłaniała cały diagram —
        widać było listę, a nie wykres. Liczę więc, ile wierszy się mieści, i gdy
        jest ich za dużo, skracam podpisy, a resztę zwijam w jeden wiersz.

        Najpierw próbuję postawić legendę obok diagramu, gdzie niczego nie
        zasłania i może zająć całą wysokość. Dopiero gdy tam się nie mieści,
        trafia na diagram — i wtedy dostaje najwyżej połowę wysokości.
        """
        from matplotlib.lines import Line2D

        wysokosc = self._axes_height_inches(ax)
        pismo = _fs(7.5 if wysokosc >= _COMFORTABLE_CHART_INCHES / 2 else 6.0)
        # Wiersz legendy zajmuje mniej więcej półtora wysokości pisma
        wiersz_cali = pismo * 1.5 / 72.0
        pelne = [u.get_label() for u in uchwyty]

        def _wpisy(miejsca: int) -> tuple[list, list[str]]:
            """Uchwyty i podpisy legendy przycięte do podanej liczby wierszy."""
            if len(uchwyty) <= miejsca:
                return list(uchwyty), list(pelne)
            # Najpierw skracam: wspólny początek nazw i długość dominująca
            skrocone = self._short_sample_names(
                [e.split("  ")[0] for e in pelne], True
            )
            etykiety = [
                f"{nazwa}{'  ' + reszta.split('  ')[0] if reszta else ''}"
                for nazwa, reszta in zip(
                    skrocone, [e.split("  ", 1)[1] if "  " in e else "" for e in pelne]
                )
            ]
            widoczne = miejsca - 1
            opis = t("legend_more_samples", n=len(uchwyty) - widoczne)
            return (
                list(uchwyty[:widoczne])
                + [Line2D([0], [0], marker="", linestyle="none", label=opis)],
                etykiety[:widoczne] + [opis],
            )

        # Na diagramie legenda ma zostawić go widocznym, więc dostaje najwyżej
        # połowę wysokości. Obok diagramu niczego nie zasłania — ile wierszy
        # zmieści się tam naprawdę, ustalam niżej pomiarem.
        polowa = max(2, int((wysokosc * _LEGEND_MAX_SHARE) / wiersz_cali))
        na_diagramie = _wpisy(polowa)

        def _postaw(wpisy, obok: bool, bez_dlugosci: bool):
            wybrane, podpisy = wpisy
            if bez_dlugosci:
                podpisy = [e.split("  λd")[0] for e in podpisy]
            polozenie = (dict(loc="upper left", bbox_to_anchor=(1.03, 1.0))
                         if obok else dict(loc="upper right"))
            legenda = ax.legend(handles=wybrane, labels=podpisy, **polozenie,
                                fontsize=pismo, framealpha=0.92, edgecolor="#dddddd",
                                title=t("legend_cie_title"), title_fontsize=pismo,
                                labelspacing=0.25, borderpad=0.35, handletextpad=0.5)
            # Przymierzana legenda nie może przestawiać układu, który mierzę
            legenda.set_in_layout(False)
            return legenda

        rysownik = _renderer_for(ax)
        if rysownik is None:
            _postaw(na_diagramie, False, False)
            return

        # Diagram ma równe skale osi, więc w szerokim panelu zajmuje tylko tyle
        # szerokości, ile wynika z wysokości. Wolne miejsce z prawej to najlepsze
        # miejsce na legendę — obok diagramu niczego nie zasłania.
        #
        # Położenia osi nie da się tu odczytać wprost: układ wiązany przelicza
        # je przy każdym rysowaniu, a rysuje już rozstawianie podpisów tła —
        # więc odczytane pole bywało zwężone do samego diagramu albo do kilku
        # procent panelu. Liczę je z podziału rysunku: cały albo jego połowa,
        # minus opisy osi, tytuł i odstępy układu.
        #
        # Nie z `SubplotSpec.get_position`: ta uwzględnia domyślne marginesy
        # rysunku, których układ wiązany nie stosuje, więc marginesy liczyły się
        # dwa razy — pole wychodziło na 90 pikseli, choć diagram miał 141,
        # i legenda obok niego dostawała pięć wierszy zamiast siedmiu.
        figura = ax.figure
        komorka_siatki = ax.get_subplotspec()
        if komorka_siatki is not None:
            wierszy_siatki, kolumn_siatki = komorka_siatki.get_gridspec().get_geometry()
            komorka_szer = figura.bbox.width * len(komorka_siatki.colspan) / kolumn_siatki
            komorka_wys = figura.bbox.height * len(komorka_siatki.rowspan) / wierszy_siatki
        else:
            polozenie = ax.get_position(original=True)
            komorka_szer = figura.bbox.width * polozenie.width
            komorka_wys = figura.bbox.height * polozenie.height
        odstep = 2 * (3 / 72) * figura.dpi
        opis_y = ax.yaxis.get_tightbbox(rysownik)
        opis_x = ax.xaxis.get_tightbbox(rysownik)
        tytuly = [napis for napis in (ax.title, getattr(ax, "_left_title", None),
                                      getattr(ax, "_right_title", None))
                  if napis is not None and napis.get_text()]
        wys_tytulu = max((napis.get_window_extent(rysownik).height for napis in tytuly),
                         default=0.0)
        pole_szer = komorka_szer - (opis_y.width if opis_y is not None else 0.0) - odstep
        pole_wys = (komorka_wys - (opis_x.height if opis_x is not None else 0.0)
                    - 1.5 * wys_tytulu - odstep)
        (x0, x1), (y0, y1) = ax.get_xlim(), ax.get_ylim()
        proporcja = abs(x1 - x0) / abs(y1 - y0)
        diagram_szer = min(pole_szer, pole_wys * proporcja)
        diagram_wys = min(pole_wys, pole_szer / proporcja)
        wolne_z_prawej = pole_szer - diagram_szer

        # Sprawdzam, ile miejsca legenda naprawdę zajmuje, zamiast zgadywać
        # z liczby wpisów. Kolejno: obok diagramu, obok bez długości dominującej,
        # na diagramie, na diagramie bez długości dominującej. Gdy nic nie
        # pasuje — zdejmuję legendę. Diagram bez podpisów mówi więcej niż lista
        # podpisów bez diagramu; nazwy i tak są w tabeli metryk.
        # Najdłuższa lista, która mieści się obok diagramu w pionie. Wcześniej
        # próbowałam tylko „wszystkie próbki" i „tyle, co na diagramie", więc
        # w oknie, w którym mieściło się dwanaście wierszy, legenda pokazywała
        # siedem. Wysokość rośnie z liczbą wierszy, więc wystarcza przeszukiwanie
        # połówkowe — kilka pomiarów nawet przy kilkudziesięciu widmach.
        limit_obok = diagram_wys * 0.9

        def _wysokosc_obok(wierszy: int) -> float:
            proba = _postaw(_wpisy(wierszy), True, False)
            wynik = proba.get_window_extent(rysownik).height
            proba.remove()
            return wynik

        dol, gora = min(polowa, len(uchwyty)), len(uchwyty)
        if _wysokosc_obok(dol) > limit_obok:
            obok_diagramu = []
        else:
            while dol < gora:
                srodek = (dol + gora + 1) // 2
                if _wysokosc_obok(srodek) <= limit_obok:
                    dol = srodek
                else:
                    gora = srodek - 1
            obok_diagramu = [_wpisy(dol)]

        proby = [(wpisy, True) for wpisy in obok_diagramu] + [(na_diagramie, False)]
        for wpisy, obok in proby:
            ma_dlugosci = any("  λd" in e for e in wpisy[1])
            for bez_dlugosci in ((False, True) if ma_dlugosci else (False,)):
                legenda = _postaw(wpisy, obok, bez_dlugosci)
                ramka = legenda.get_window_extent(rysownik)
                if obok:
                    # Zapas na układ wiązany: mierzę panel sprzed jego działania,
                    # a on w niskim oknie zabiera jeszcze trochę wysokości
                    miesci = (ramka.width + 0.03 * diagram_szer <= wolne_z_prawej
                              and ramka.height <= limit_obok)
                else:
                    miesci = (ramka.height <= diagram_wys * _LEGEND_MAX_SHARE
                              and ramka.width <= diagram_szer * _LEGEND_MAX_WIDTH_SHARE)
                # Miejsce obok diagramu wyliczam z podziału rysunku, jeszcze
                # przed ułożeniem go przez układ wiązany, więc jest to oszacowanie.
                # Przy długim wpisie legenda mieściła się w nim, a mimo to
                # wychodziła poza brzeg rysunku — stąd sprawdzenie wprost.
                if miesci and _miesci_sie_w_rysunku(ramka, figura):
                    return
                legenda.remove()

    def _legend_that_fits(self, ax, ciasno: bool) -> None:
        """Legenda dopasowana do wysokości wykresu.

        Dziesięć nazw jedna pod drugą zajmuje około półtora cala. W oknie na
        małym ekranie pole wykresu jest niższe, więc legenda wychodziła poniżej
        opisu osi. W kilku kolumnach te same nazwy mieszczą się w kilku wierszach.
        """
        uchwyty, etykiety = ax.get_legend_handles_labels()
        if not etykiety:
            return
        if not ciasno:
            ax.legend(loc="upper right", fontsize=_fs(7.5), framealpha=0.92,
                      edgecolor="#dddddd", labelspacing=0.35)
            return

        # Nazwy widm bywają długie i przy dwóch wykresach obok siebie legenda
        # zasłaniała ponad połowę pola. Zostawiam wtedy samą średnią z pasmem
        # odchylenia — one opisują cały zestaw, a nie pojedyncze widmo.
        wspolne = [t("legend_mean"), t("legend_std")]
        podstawowe = [(u, e) for u, e in zip(uchwyty, etykiety) if e in wspolne]

        # Nazwy próbek skracam tak samo jak na osi poziomej. Przy dwóch wykresach
        # obok siebie pole ma jakieś dwa i pół cala szerokości, a dwie kolumny
        # pełnych nazw to prawie trzy — legenda wychodziła wtedy poza wykres
        # w lewo i przycinała opis osi.
        nazwy_probek = [e for e in etykiety if not e.startswith("±")
                        and e not in (t("legend_mean"), t("legend_std"))]
        skrocone = dict(zip(nazwy_probek, self._short_sample_names(nazwy_probek, True)))
        etykiety = [skrocone.get(e, e) for e in etykiety]

        # Kolumny dobieram do szerokości pola, a nie do liczby wpisów. Jeden wpis
        # przy tym rozmiarze pisma zajmuje około cala z symbolem i odstępem.
        szerokosc = self._axes_width_inches(ax)
        kolumny = max(1, min(3, int(szerokosc // _LEGEND_ENTRY_INCHES)))
        # Przy niskim wykresie legenda leży już na danych, więc niech matplotlib
        # wybierze miejsce, gdzie zasłoni najmniej
        legenda = ax.legend(uchwyty, etykiety, loc="best", fontsize=_fs(6.0),
                            framealpha=0.85, edgecolor="#dddddd", labelspacing=0.2,
                            ncols=kolumny, columnspacing=0.8, handlelength=1.2,
                            handletextpad=0.4, borderpad=0.3)
        rysownik = _renderer_for(ax)
        if rysownik is None:
            return
        obrys = legenda.get_window_extent(rysownik)
        pole = ax.get_window_extent(rysownik)
        if (obrys.height <= pole.height * _LEGEND_MAX_SHARE
                and obrys.width <= pole.width * _LEGEND_MAX_WIDTH_SHARE):
            return
        legenda.remove()
        if podstawowe:
            self._zmiesc_legende(ax, [u for u, _ in podstawowe],
                                 [e for _, e in podstawowe], loc="best")

    def _rysuj_wykres_o_nazwie(self, ax, name: str, records, metrics, show_subtitle: bool = False) -> None:
        """Rysuje na `ax` wykres o nazwie `name` — jeden z kilkunastu typów.

        `name` to pozycja wybrana w zakładce Analiza, ta sama, która stoi
        w `chart1_var` i `chart2_var`; dopuszczalne wartości wylicza
        `_WYKRESY_ANALIZY`. Metoda jest długa, bo zbiera wszystkie osiem typów
        w jednym miejscu: nałożone widma, widma znormalizowane, średnią
        z odchyleniem, diagram chromatyczności oraz cztery wykresy parametrów
        (luminancja–CCT, TM-30, Ra i R9, całka i FWHM). Wspólne dla nich są kolory i rodzaje linii brane
        z zakładki Styl oraz wystylizowanie osi na końcu — dzięki temu te same
        widma wyglądają tu tak jak w podglądzie.

        `show_subtitle` dokłada tytuł nad wykresem. Gdy na wykres zostaje mało
        miejsca (mały ekran albo dwa wykresy naraz), zmniejsza pismo i liczbę
        podpisów, zamiast pozwolić im na siebie zajechać.
        """
        focus_index = self._focus_record_index(records)
        # Ciasno robi się w oknie na małym ekranie oraz wtedy, gdy użytkownik
        # wybrał dwa wykresy naraz i każdy dostaje połowę wysokości
        ciasno = self._axes_height_inches(ax) < _TIGHT_CHART_INCHES
        # Legendę diagramu chromatyczności stawiam dopiero po wspólnym
        # wystylizowaniu osi — patrz niżej
        legenda_diagramu: list = []
        if show_subtitle:
            ax.set_title(name, fontsize=_fs(9.5), fontweight="bold", color="#2c3e50", pad=6, loc="left")

        def _color(i):
            # Ten sam kolor co w podglądzie, łącznie z ustawionym w zakładce Styl.
            # Wcześniej wykresy tej zakładki brały własną paletę po kolejności
            # wybranych, więc ta sama próbka miała tu inny kolor niż w podglądzie.
            return self._get_style(str(records[i].file_path), i, len(records), False)[0]

        def _linia(i):
            return self._rodzaj_serii(str(records[i].file_path), i, len(records))[0]

        def _znacznik(i):
            return self._rodzaj_serii(str(records[i].file_path), i, len(records))[1]

        def _alpha(i):
            if not self.focus_mode.get() or focus_index is None:
                return 1.0
            return 1.0 if i == focus_index else 0.28

        if not records:
            ax.text(0.5, 0.5, t("no_files_analysis"), ha="center", va="center",
                    transform=ax.transAxes, color="#888888")
            ax.set_axis_off()
            return

        # Jedne nazwy na wszystkich wykresach — te z listy plików, a przy dwóch
        # plikach o tej samej nazwie z dopisanym folderem. Część wykresów brała
        # nazwę z nagłówka pomiaru, część nazwę pliku, więc ta sama próbka
        # nazywała się na sąsiednich wykresach „m2024-03-15T120921" i
        # „2024-03-15T12:09:21", a dwa pliki z tym samym nagłówkiem dostawały
        # identyczny podpis.
        nazwy_widm = spectrum_labels(records)

        if name == t("chart_overlay"):
            # Pas ±1 odchylenia standardowego wszystkich widm
            if len(records) >= 2:
                common_x = np.linspace(
                    max(float(r.wavelength_nm.min()) for r in records),
                    min(float(r.wavelength_nm.max()) for r in records),
                    500,
                )
                all_v = np.vstack([np.interp(common_x, r.wavelength_nm, r.value) for r in records])
                mean_v = all_v.mean(axis=0)
                std_v = all_v.std(axis=0)
                ax.fill_between(common_x, mean_v - std_v, mean_v + std_v,
                                color=_barwa("neutral"), alpha=0.18, zorder=1, label=t("legend_std"))
                ax.plot(common_x, mean_v, zorder=2, label=t("legend_mean"),
                        **_styl_sredniej("#555555", 1.4, alpha=0.65))
            peak_labels: list[tuple[float, float, str, str]] = []
            for i, rec in enumerate(records):
                is_f = focus_index == i
                col, lw = self._get_style(str(rec.file_path), i, len(records), is_f)
                zorder = 4 if is_f else 3
                self._seria_widma(ax, rec.wavelength_nm, rec.value, kolor=col, grubosc=lw,
                                  linia=_linia(i), znacznik=_znacznik(i),
                                  przezroczystosc=_alpha(i), etykieta=nazwy_widm[i],
                                  zorder=zorder)
                # Pik zaznaczony pionową kropkowaną linią
                peak_idx = int(np.argmax(rec.value))
                peak_wl = float(rec.wavelength_nm[peak_idx])
                peak_val = float(rec.value[peak_idx])
                ax.axvline(peak_wl, color=col, linewidth=0.7, linestyle=":",
                           alpha=max(_alpha(i) * 0.55, 0.18), zorder=2)
                if _alpha(i) > 0.5:
                    peak_labels.append((peak_wl, peak_val, f"{peak_wl:.0f} nm", col))

            ax.set_xlabel(t("axis_wavelength"))
            ax.set_ylabel(self._opis_osi_y(
                ax, _y_axis_label(record.unit for record in records), ciasno))
            ax.grid(True, alpha=0.18, linestyle="--", color="#bbbbbb")
            if focus_index is not None and self.focus_mode.get() and len(records) > 1:
                ax.text(0.015, 0.97, t("focus_annotation", name=nazwy_widm[focus_index]),
                        transform=ax.transAxes, va="top", fontsize=_fs(9),
                        color=_barwa("note"),
                        bbox=dict(boxstyle="round,pad=0.3", facecolor=_barwa("note_face"),
                                  edgecolor=_barwa("note_edge"), alpha=0.9))
            # Legenda przed podpisami pików, nie po nich: rozsuwanie podpisów
            # omija to, co już stoi na wykresie, więc legenda musi tam być,
            # zanim zacznę je układać. Przy szerokości 16 cm piki luminoforu
            # wypadają dokładnie pod legendą i chowały się za nią — z „634 nm"
            # zostawało „63" wystające zza ramki.
            if len(records) <= 12:
                self._legend_that_fits(ax, ciasno)

            # Diody tego samego typu mają pik luminoforu w niemal tym samym
            # miejscu — podpisy trzeba rozsunąć, inaczej lądują jeden na drugim.
            # W ciasnym oknie rozsuwanie nie ma gdzie się odbyć i podpisy wychodzą
            # nad wykres, więc je pomijam: kreskowana linia i tak pokazuje pik,
            # a dokładna długość fali stoi w tabeli metryk.
            if not ciasno:
                _annotate_without_overlap(ax, sorted(peak_labels, key=lambda p: -p[1]),
                                          fontsize=_fs(6.5), alpha=0.85)

        elif name == t("chart_normalized"):
            common_x = np.linspace(
                max(float(r.wavelength_nm.min()) for r in records),
                min(float(r.wavelength_nm.max()) for r in records),
                500,
            )
            # Wykres idzie za normalizacją wybraną w Przetwarzaniu: „pole pod
            # krzywą" dzieli przez całkę, każda inna (także „brak") przez
            # maksimum. Bez tego przełącznik nie zmieniał tu niczego, bo widok
            # zawsze dzielił przez szczyt.
            do_pola = self._current_processing_options().normalize == "area"
            normed = []
            for i, rec in enumerate(records):
                # Normalizacja liczona w WIDOCZNYM zakresie (części wspólnej),
                # żeby każda krzywa sięgała 1.0 albo miała pole 1 na wykresie.
                v_common = np.interp(common_x, rec.wavelength_nm, rec.value)
                if do_pola:
                    # Pole z modułu — tak samo jak w `processing._normalize_area`,
                    # żeby ujemny szum poza pasmem emisji nie zmieniał skali
                    dzielnik = max(_calka(np.abs(v_common), common_x), 1e-12)
                else:
                    dzielnik = max(float(v_common.max()), 1e-12)
                v = v_common / dzielnik
                normed.append(v)
                is_f = focus_index == i
                col, lw = self._get_style(str(rec.file_path), i, len(records), is_f)
                # Krzywe po normalizacji leżą jedna na drugiej i bez nazw nie da
                # się powiedzieć, która jest która — a to jest wykres do porównań
                self._seria_widma(ax, common_x, v, kolor=col, grubosc=lw, linia=_linia(i),
                                  znacznik=_znacznik(i), przezroczystosc=_alpha(i),
                                  etykieta=nazwy_widm[i])
            stacked = np.vstack(normed)
            mean_v = stacked.mean(axis=0)
            std_v = stacked.std(axis=0)
            if len(records) >= 2:
                ax.fill_between(common_x, mean_v - std_v, mean_v + std_v,
                                color=_barwa("mean"), alpha=0.13, zorder=1, label=t("legend_std"))
            ax.plot(common_x, mean_v, label=t("legend_mean"), zorder=4, **_styl_sredniej(_barwa("mean"), 2.2))
            ax.set_xlabel(t("axis_wavelength"))
            ax.set_ylabel(self._opis_osi_y(
                ax, t("axis_norm_area") if do_pola else t("axis_norm_value"), ciasno))
            ax.grid(True, alpha=0.2)
            # Przy kilkunastu widmach nazwy zajęłyby pół wykresu, więc wtedy
            # zostaje sama średnia i odchylenie — tak samo jak w nałożeniu widm
            if len(records) <= 12:
                self._legend_that_fits(ax, ciasno)
            else:
                uchwyty, etykiety = ax.get_legend_handles_labels()
                wybrane = [(u, e) for u, e in zip(uchwyty, etykiety)
                           if e in (t("legend_mean"), t("legend_std"))]
                if wybrane:
                    ax.legend([u for u, _ in wybrane], [e for _, e in wybrane],
                              loc="upper right", fontsize=_fs(8), framealpha=0.92,
                              edgecolor="#dddddd")

        elif name == t("chart_mean_std"):
            common_x = np.linspace(
                max(float(r.wavelength_nm.min()) for r in records),
                min(float(r.wavelength_nm.max()) for r in records),
                600,
            )
            all_v = np.vstack([np.interp(common_x, r.wavelength_nm, r.value) for r in records])
            mean_v = all_v.mean(axis=0)
            std_v = all_v.std(axis=0)
            min_v = all_v.min(axis=0)
            max_v = all_v.max(axis=0)
            ax.fill_between(common_x, min_v, max_v,
                            color=_barwa("band_wide"), alpha=0.12, label=t("legend_min_max"))
            ax.fill_between(common_x, mean_v - std_v, mean_v + std_v,
                            color=_barwa("band"), alpha=0.28, label=t("legend_std"))
            ax.plot(common_x, mean_v, color=_barwa("mean_dark"), linewidth=2.2, label=t("legend_mean"), zorder=4)
            # Pik widma średniego
            peak_idx = int(np.argmax(mean_v))
            peak_wl = float(common_x[peak_idx])
            peak_val = float(mean_v[peak_idx])
            ax.axvline(peak_wl, color=_barwa("secondary"), linewidth=1.2, linestyle="--", alpha=0.7, zorder=3)
            podpis_szczytu = ax.annotate(
                t("chart_mean_peak_label", wl=peak_wl),
                xy=(peak_wl, peak_val),
                xytext=(10, -18), textcoords="offset points",
                fontsize=_fs(8.5), color=_barwa("secondary"),
                arrowprops=dict(arrowstyle="-", color=_barwa("secondary"), lw=0.8))
            podpis_szczytu.set_gid(_GID_PODPISU)
            ax.set_xlabel(t("axis_wavelength"))
            ax.set_ylabel(self._opis_osi_y(
                ax, _y_axis_label(record.unit for record in records), ciasno))
            ax.grid(True, alpha=0.18, linestyle="--", color="#bbbbbb")
            ax.legend(loc="best" if ciasno else "upper right",
                      fontsize=_fs(6.5 if ciasno else 8.5),
                      framealpha=0.85 if ciasno else 0.92, edgecolor="#dddddd")

        elif name == t("chart_cie1931"):
            from matplotlib.lines import Line2D
            # Na małym wykresie opisy tła (długości fali, temperatury krzywej
            # Plancka) nachodzą na siebie i na punkty próbek. Sam kształt
            # podkowy czyta się bez nich.
            barwne_tlo = self.spectral_background.get()
            # Zakresy przed tłem: podpisy na obrysie rozstawiają się względem
            # pola, które naprawdę będzie widać
            ax.set_xlim(*_CIE1931_XLIM)
            ax.set_ylim(*_CIE1931_YLIM)
            _draw_cie1931_background(ax, with_labels=not ciasno, colours=barwne_tlo)
            legend_handles = []
            for i, m in enumerate(metrics):
                if m.chroma_valid and m.chroma_x is not None and m.chroma_y is not None:
                    col = _barwa("focus") if focus_index == i else _color(i)
                    ms = 110 if focus_index == i else 70
                    # Biała obwódka ginie na jasnym środku podkowy wypełnionej
                    # barwami, a znacznik w kolorze palety — na tle tej samej barwy
                    ax.scatter([m.chroma_x], [m.chroma_y], color=col, s=ms, marker=_znacznik(i),
                               alpha=max(_alpha(i), 0.55), zorder=5,
                               edgecolors="#222222" if barwne_tlo else _barwa("marker_edge"),
                               linewidths=1.0 if barwne_tlo else 1.2)
                    # CCT z modelu (przeliczone w analysis.py, z walidacją zakresu)
                    cct_K = m.cct_K
                    if cct_K is not None and m.cct_valid:
                        cct_str = f"  {int(round(cct_K, -2))} K"
                    elif cct_K is not None:
                        cct_str = f"  ~{int(round(cct_K, -2))} K*"  # * = CCT niepewna
                    else:
                        cct_str = ""
                    # dominant wavelength (ujemna = komplementarna wg konwencji CIE)
                    dom_str = ""
                    if m.dominant_wavelength_nm is not None:
                        if m.dominant_wavelength_nm < 0:
                            dom_str = f"  λdc={abs(m.dominant_wavelength_nm):.0f} nm"
                        else:
                            dom_str = f"  λd={m.dominant_wavelength_nm:.0f} nm"
                    legend_handles.append(Line2D(
                        [0], [0], marker=_znacznik(i), color="w", markerfacecolor=col,
                        markeredgecolor=_barwa("marker_edge"),
                        markersize=8, alpha=max(_alpha(i), 0.6),
                        label=f"{nazwy_widm[i]}{cct_str}{dom_str}",
                    ))
            ax.set_xlabel(t("chart_cie_x"))
            ax.set_ylabel(t("chart_cie_y"))
            ax.set_xlim(*_CIE1931_XLIM)
            ax.set_ylim(*_CIE1931_YLIM)
            # Równe skale osi uzyskane zwężeniem pola, a nie poszerzeniem zakresu.
            # Przy `adjustable="datalim"` szeroki i niski panel rozciągał oś x
            # od -1,2 do 2,0 — podkowa zajmowała ćwierć szerokości, a resztę
            # puste pole z siatką. Teraz pole kończy się razem z diagramem,
            # a miejsce obok bierze legenda.
            ax.set_aspect("equal", adjustable="box")
            # Diagram przy lewym brzegu panelu. Wyśrodkowany w połówce przy
            # dwóch wykresach zaczynał się w jej połowie, a tytuł wyrównany do
            # jego lewego brzegu wychodził za prawą krawędź okna. Z prawej
            # zostaje miejsce na legendę.
            ax.set_anchor("W")
            # Na środek przesuwa go dopiero `_wysrodkuj_diagram`, po ułożeniu rysunku
            ax._diagram_cie = True
            ax.grid(True, alpha=0.15, linestyle="--", color="#aaaaaa")
            legenda_diagramu = legend_handles

        elif name == t("chart_luminance_cct"):
            names = list(nazwy_widm)
            lux_vals = [m.illuminance_lux if m.illuminance_lux is not None else 0.0 for m in metrics]
            pos = np.arange(len(names))

            # Słupki natężenia oświetlenia (lewa oś)
            for i, v in enumerate(lux_vals):
                # W druku słupki są jednakowo szare — próbkę wskazuje podpis pod słupkiem
                styl = _styl_slupkow("focus") if focus_index == i else _styl_slupkow(color=_color(i))
                ax.bar(i, v, alpha=max(_alpha(i), 0.5), linewidth=0.6, **styl)
            ymax_lux, ymin_lux = _zakres_slupkow(lux_vals)
            ax.set_ylabel(t("axis_luminance"), color="#333333")
            self._opisz_os_probek(ax, names, ciasno)
            ax.set_ylim(ymin_lux * 1.18, ymax_lux * 1.18)
            ax.grid(True, axis="y", alpha=0.2)

            # CCT na prawej osi (tylko dla tych co mają ważne CCT)
            ax2 = ax.twinx()
            cct_x = [i for i, m in enumerate(metrics) if m.cct_K is not None]
            cct_y = [m.cct_K for m in metrics if m.cct_K is not None]
            cct_valid = [m.cct_valid for m in metrics if m.cct_K is not None]
            cct_labels: list[tuple[float, float, str]] = []
            if cct_x:
                # Kolejność próbek na osi X jest przypadkowa, więc łącząc punkty
                # linią rysowałabym trend, którego nie ma. Zostawiam same punkty
                # i czerwony kolor tam, gdzie CCT jest niepewne.
                for xi, yi, valid in zip(cct_x, cct_y, cct_valid):
                    marker_col = _barwa("accent") if valid else _barwa("accent_uncertain")
                    ax2.scatter([xi], [yi], color=marker_col, s=70, marker="D",
                                edgecolor=_barwa("marker_edge"), linewidth=0.6, zorder=6)
                    cct_labels.append((xi, yi, f"{int(round(yi))} K{'*' if not valid else ''}"))
                # Puste dane tylko po to, żeby CCT miało swój wpis w legendzie
                ax2.scatter([], [], color=_barwa("accent"), s=70, marker="D",
                            edgecolor=_barwa("marker_edge"), linewidth=0.6, label=t("axis_cct"))
                ax2.set_ylabel(t("axis_cct"), color=_barwa("accent"))
                ax2.tick_params(axis="y", colors=_barwa("accent"), labelsize=_fs(8))
                ax2.spines["right"].set_color(_barwa("accent"))
                if cct_y:
                    margin = (max(cct_y) - min(cct_y)) * 0.3 + 200
                    ax2.set_ylim(min(cct_y) - margin, max(cct_y) + margin)
            ax2.spines["top"].set_visible(False)

            # Podpisy dopiero teraz, gdy stoją już słupki, romby CCT i zakresy
            # obu osi. Wartości nad słupkami powstawały wcześniej przed rombami,
            # więc romb potrafił przekreślić liczbę, a podpisy rombów rozstawiały
            # się przed ustaleniem zakresu prawej osi i po nim lądowały gdzie indziej.
            if self._podpisy_slupkow_zmieszcza_sie(ax, len(lux_vals)):
                _annotate_without_overlap(
                    ax,
                    # Przy wartościach rzędu setek i tysięcy luksów część dziesiętna
                    # nic nie wnosi, a poszerza podpis o jedną piątą
                    [(i, v + ymax_lux * 0.01, f"{v:.0f}") for i, v in enumerate(lux_vals)],
                    offsets=_STACKED_OFFSETS, centred=True,
                    fontsize=_fs(7), color="#333333", fontweight="bold",
                )
            # Legenda po wartościach słupków, a przed podpisami rombów — omija
            # jedne i drugie. Stawiana na końcu przykrywała liczby nad najwyższymi
            # słupkami, a stawiana na początku wypychała je ponad wykres.
            if cct_x:
                uchwyty, etykiety = ax2.get_legend_handles_labels()
                if etykiety:
                    self._zmiesc_legende(ax2, uchwyty, etykiety, krotkie=["CCT"],
                                         loc="best" if ciasno else "upper right")
            # Przy większej liczbie próbek podpisy nie mają się gdzie zmieścić
            # obok wartości nad słupkami — zostaje sama skala po prawej stronie
            if cct_labels and len(cct_labels) <= _MAX_POINT_LABELS:
                _annotate_without_overlap(ax2, cct_labels, offsets=_PODPISY_ZNACZNIKOW,
                                          centred=True, skip_if_crowded=True,
                                          fontsize=_fs(7), color=_barwa("accent"),
                                          zorder=7, bbox=_MARKER_LABEL_BACKDROP)

        elif name == t("chart_tm30"):
            # Rf mówi, jak wiernie źródło odwzorowuje barwy, Rg — czy je nasyca
            # (Rg > 100) czy wypłukuje (Rg < 100). W TM-30-18 czyta się je razem,
            # bo wysokie Rf przy Rg poniżej stu to zupełnie inne światło niż
            # wysokie Rf przy Rg powyżej stu. Wzorzec leży w punkcie (100, 100).
            pary = [(i, m) for i, m in enumerate(metrics)
                    if m.tm30_rf is not None and m.tm30_rg is not None]
            if not pary:
                ax.text(0.5, 0.5, t("chart_no_rendering_data"), ha="center", va="center",
                        transform=ax.transAxes, color="#888888", fontsize=_fs(10))
            else:
                rf_vals = [float(m.tm30_rf) for _, m in pary]
                rg_vals = [float(m.tm30_rg) for _, m in pary]
                ax.axhline(100.0, color=_barwa("neutral"), linewidth=0.9, linestyle="--", alpha=0.8, zorder=1)
                ax.axvline(100.0, color=_barwa("neutral"), linewidth=0.9, linestyle="--", alpha=0.8, zorder=1)
                ax.scatter([100.0], [100.0], marker="*", s=190, color=_barwa("reference"),
                           zorder=4, label=t("chart_tm30_reference"))
                for (i, m), rf, rg in zip(pary, rf_vals, rg_vals):
                    col = _color(i) if focus_index != i else _barwa("focus")
                    ax.scatter([rf], [rg], color=col, s=95, alpha=max(_alpha(i), 0.35), marker=_znacznik(i),
                               edgecolor=_barwa("marker_edge"), linewidth=0.8, zorder=5,
                               label=nazwy_widm[i])
                # Punkty diod tego samego typu leżą blisko siebie, więc podpisy
                # przy nich by się posklejały. Nazwy idą do legendy, a kolory są
                # te same co na pozostałych wykresach, więc próbkę da się śledzić.
                # Wzorzec musi zostać w kadrze, nawet gdy wszystkie próbki leżą
                # daleko od niego — inaczej nie ma do czego porównywać
                xlo, xhi = min(rf_vals + [100.0]), max(rf_vals + [100.0])
                ylo, yhi = min(rg_vals + [100.0]), max(rg_vals + [100.0])
                mx = max((xhi - xlo) * 0.22, 4.0)
                my = max((yhi - ylo) * 0.22, 4.0)
                # Rf nie może przekroczyć stu, więc miejsce za wzorcem byłoby
                # puste z definicji — po prawej wystarczy wąski margines
                ax.set_xlim(xlo - mx, xhi + (1.0 if xhi >= 100.0 else mx))
                ax.set_ylim(ylo - my, yhi + my)
                uchwyty, etykiety = ax.get_legend_handles_labels()
                # Dziesięć nazw jedna pod drugą jest wyższe niż całe pole wykresu
                # w niskim oknie, więc gdy się nie mieszczą, zostawiam sam wzorzec
                # — to on mówi, gdzie leży odniesienie. Kolory próbek są te same
                # co na pozostałych wykresach, więc próbkę da się śledzić.
                if self._zmiesc_legende(ax, uchwyty, etykiety,
                                        loc="lower left") is None and uchwyty:
                    self._zmiesc_legende(ax, uchwyty[:1], etykiety[:1],
                                         loc="lower left")
            if ciasno:
                # Przy wąskim wykresie liczby na osi stykały się bokami
                ax.locator_params(axis="x", nbins=4)
                ax.locator_params(axis="y", nbins=4)
            ax.set_xlabel(t("axis_tm30_rf"))
            ax.set_ylabel(t("axis_tm30_rg"))
            ax.grid(True, alpha=0.2)

        elif name == t("chart_ra_r9"):
            # Ra to średnia z ośmiu pastelowych próbek i R9 w nią nie wchodzi.
            # Dioda może więc mieć przyzwoite Ra i bardzo słabą czerwień, co widać
            # dopiero wtedy, gdy oba wskaźniki stoją obok siebie.
            names = list(nazwy_widm)
            ra_vals = [m.cri_ra for m in metrics]
            r9_vals = [m.cri_r9 for m in metrics]
            if all(v is None for v in ra_vals + r9_vals):
                ax.text(0.5, 0.5, t("chart_no_rendering_data"), ha="center", va="center",
                        transform=ax.transAxes, color="#888888", fontsize=_fs(10))
                ax.set_axis_off()
                return
            pos = np.arange(len(names))
            szer = 0.38
            # Brak wskaźnika oznaczam pustym miejscem, nie zerem. Ra bez wartości
            # narysowane jako słupek zerowy czytałoby się jak najgorsze możliwe
            # oddawanie barw, a to zupełnie co innego niż „nie dało się policzyć".
            # matplotlib pomija słupki o wysokości NaN.
            def _wysokosci(wartosci):
                return [float(v) if v is not None else float("nan") for v in wartosci]

            ax.bar(pos - szer / 2, _wysokosci(ra_vals),
                   width=szer, label=t("legend_ra"), linewidth=0.5, alpha=0.9,
                   **_styl_slupkow("primary"))
            ax.bar(pos + szer / 2, _wysokosci(r9_vals),
                   width=szer, label=t("legend_r9"), linewidth=0.5, alpha=0.9,
                   **_styl_slupkow("secondary"))
            podpisy: list[tuple[float, float, str, str]] = []
            for i, (ra, r9) in enumerate(zip(ra_vals, r9_vals)):
                if ra is not None:
                    podpisy.append((pos[i] - szer / 2, ra, f"{ra:.0f}", _barwa("primary")))
                if r9 is not None:
                    podpisy.append((pos[i] + szer / 2, r9, f"{r9:.0f}", _barwa("secondary")))
            # Dwa słupki na próbkę, więc miejsca na wartości potrzeba dwa razy więcej
            if self._podpisy_slupkow_zmieszcza_sie(ax, 2 * len(names)):
                _annotate_without_overlap(ax, podpisy, offsets=_STACKED_OFFSETS,
                                          centred=True, fontsize=_fs(6.5), fontweight="bold")
            # R9 bywa ujemne, więc dolna granica nie może być przyklejona do zera
            obecne = [v for v in ra_vals + r9_vals if v is not None]
            gora = max(obecne + [100.0]) if obecne else 100.0
            dol = min(obecne + [0.0]) if obecne else 0.0
            ax.set_ylim(dol - 8 if dol < 0 else 0, gora * 1.18)
            if dol < 0:
                ax.axhline(0.0, color=_barwa("neutral"), linewidth=0.9, alpha=0.8)
            self._opisz_os_probek(ax, names, ciasno)
            ax.set_ylabel(t("axis_cri"))
            ax.grid(True, axis="y", alpha=0.2)
            uchwyty, etykiety = ax.get_legend_handles_labels()
            self._zmiesc_legende(ax, uchwyty, etykiety, krotkie=["Ra", "R9"],
                                 loc="best" if ciasno else "upper right")

        elif name == t("chart_integral_fwhm"):
            fwhm_v = [m.fwhm_nm if m.fwhm_nm is not None else float("nan") for m in metrics]
            areas = [m.integrated_value for m in metrics]
            # Wszystkie próbki, nie czternaście pierwszych. Obcięcie zostało z czasów,
            # gdy podpisy osi nie umiały się przerzedzać — przy piętnastu plikach
            # jedna próbka znikała z wykresu bez żadnej informacji. Oś próbek
            # sama przerzedza teraz podpisy, gdy się nie mieszczą.
            ordered = sorted(zip(nazwy_widm, fwhm_v, areas),
                             key=lambda r: r[2], reverse=True)
            labels = [r[0] for r in ordered]
            vals = [r[2] for r in ordered]
            widths = [r[1] for r in ordered]
            pos = np.arange(len(labels))

            # lewa oś: całka [mW/m²]
            b1 = ax.bar(pos, vals, width=0.5, label=t("legend_integral"), linewidth=0.5, alpha=0.85,
                        **_styl_slupkow("primary"))
            ymax_int, ymin_int = _zakres_slupkow(vals)
            jest_miejsce = self._podpisy_slupkow_zmieszcza_sie(ax, len(vals))
            ax.set_ylabel(t("axis_integral"), color=_barwa("primary"))
            ax.tick_params(axis="y", colors=_barwa("primary"))
            ax.set_ylim(ymin_int * 1.18, ymax_int * 1.18)

            # prawa oś: FWHM [nm]
            ax2 = ax.twinx()
            valid_fwhm = [(i, w) for i, w in enumerate(widths) if not (w != w)]  # odfiltruj NaN
            if valid_fwhm:
                fx = [i for i, _ in valid_fwhm]
                fy = [w for _, w in valid_fwhm]
                # Słupki stoją w kolejności malejącej całki, a nie w żadnym
                # ciągu pomiarowym — linia łącząca FWHM wyglądałaby jak przebieg
                # czegoś, co się zmienia. Rysuję punkty nad odpowiednimi słupkami.
                ax2.scatter(fx, fy, color=_barwa("secondary_marker"), s=48, marker="D",
                            edgecolor=_barwa("marker_edge"), linewidth=0.6, zorder=5,
                            label=t("legend_fwhm"))
                ymax_fwhm = max(fy) if fy else 1
                # Wpis legendy ma już jednostkę — dopisana drugi raz dawała „FWHM [nm] [nm]"
                ax2.set_ylabel(t("legend_fwhm"), color=_barwa("secondary"))
                ax2.tick_params(axis="y", colors=_barwa("secondary"), labelsize=_fs(8))
                ax2.spines["right"].set_color(_barwa("secondary"))
                ax2.set_ylim(0, ymax_fwhm * 1.35)
            ax2.spines["top"].set_visible(False)

            # Podpisy po narysowaniu obu serii i ustaleniu zakresów obu osi.
            # Wcześniej wartości całek powstawały przed rombami FWHM, więc romb
            # je przekreślał, a podpisy rombów rozstawiały się przed ustaleniem
            # zakresu prawej osi — po nim jeden z nich wchodził na tytuł wykresu.
            # Opis osi próbek przed podpisami, bo zmienia układ wykresu
            self._opisz_os_probek(ax, labels, ciasno)
            ax.grid(True, axis="y", alpha=0.18)

            if jest_miejsce:
                _annotate_without_overlap(
                    ax,
                    [
                        (bar.get_x() + bar.get_width() / 2, v + ymax_int * 0.01, f"{v:.0f}")
                        for bar, v in zip(b1, vals)
                    ],
                    offsets=_STACKED_OFFSETS, centred=True,
                    fontsize=_fs(6.5), color=_barwa("primary"), fontweight="bold",
                )

            # Legenda po wartościach całek, a przed podpisami rombów — omija
            # jedne i drugie, zamiast przykrywać liczbę albo wypychać ją nad wykres
            lines1, lbl1 = ax.get_legend_handles_labels()
            lines2, lbl2 = ax2.get_legend_handles_labels() if valid_fwhm else ([], [])
            self._zmiesc_legende(ax, lines1 + lines2, lbl1 + lbl2,
                                 krotkie=["∫", "FWHM"][:len(lbl1 + lbl2)],
                                 loc="best" if ciasno else "upper right")

            if jest_miejsce and valid_fwhm:
                # Te same pozycje na osi X co słupki całek, więc podpis zostaje
                # tuż nad swoim punktem albo tuż pod nim
                _annotate_without_overlap(
                    ax2,
                    [(xi, wi, f"{wi:.0f}") for xi, wi in valid_fwhm],
                    offsets=_PODPISY_ZNACZNIKOW, centred=True, skip_if_crowded=True,
                    fontsize=_fs(7), color=_barwa("secondary"),
                    zorder=7, bbox=_MARKER_LABEL_BACKDROP,
                )

        # Wspólny wygląd wszystkich wykresów zakładki. Kolor pola bierze się
        # z Ustawień, tak jak w podglądzie, miniaturach i Mieszaniu. Stała
        # jasna barwa siedziała tu wcześniej na sztywno: po wybraniu ciemnego
        # tła ciemniała sama rama, a pole wykresu zostawało prawie białe —
        # obietnica „kolor tła działa na każdym wykresie" spełniała się
        # w połowie, dokładnie na tej zakładce, która pokazuje najwięcej.
        ax.set_facecolor(self._chart_bg_color.get())
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
        ax.spines["left"].set_color("#cccccc")
        ax.spines["bottom"].set_color("#cccccc")
        # Przy niskim wykresie same opisy osi zajmują tyle, że matplotlib nie ma
        # już miejsca na pole rysowania i rezygnuje z wiązania układu
        # („axes sizes collapsed to zero"). Mniejsze pismo mu to miejsce zwraca.
        ax.tick_params(labelsize=_fs(7 if ciasno else 9), colors="#444444")
        ax.xaxis.label.set_size(_fs(8 if ciasno else 10))
        ax.yaxis.label.set_size(_fs(8 if ciasno else 10))
        ax.xaxis.label.set_color("#333333")
        ax.yaxis.label.set_color("#333333")
        # Nazwa wykresu siedzi w podpisie po lewej (`show_subtitle`), więc tytuł
        # środkowy tylko by ją dublował — i zabierał wysokość, której na niskim
        # wykresie nie ma
        ax.set_title("")

        # Legenda diagramu mierzy miejsce obok niego, a to zależy od opisów osi.
        # Stawiana przed wspólnym stylem liczyła je jeszcze domyślnym, większym
        # pismem, więc zakładała mniej miejsca, niż było — w oknie na ekranie
        # 1280×720 mieściło się siedem wierszy, a legenda pokazywała pięć.
        if legenda_diagramu:
            self._legenda_diagramu(ax, legenda_diagramu)

        # Legenda leżąca w obrębie osi domyślnie liczy się do układu wiązanego,
        # więc matplotlib rezerwuje dla niej miejsce obok danych. W niskim panelu
        # nie ma z czego rezerwować i pole wykresu schodziło do zera — na wykresie
        # TM-30 zostawało z niego trzy setne cala. Legenda ma leżeć na wykresie,
        # a nie odbierać mu wysokość.
        figura = getattr(ax, "figure", None)
        for osie in (figura.axes if figura is not None else [ax]):
            legenda = osie.get_legend()
            if legenda is not None:
                legenda.set_in_layout(False)

        # Ustawienia widoku z zakładki Ustawienia obowiązują tam, gdzie oś
        # pozioma jest długością fali — czyli na tych samych wykresach co
        # w podglądzie. Na wykresach parametrów oś X to numer próbki, więc
        # skala logarytmiczna ani zakres długości fali nie miałyby czego opisywać.
        if name in self._wavelength_axis_charts():
            self._zastosuj_skale_y(ax, records)
            self._zastosuj_zakres_osi(ax, zglos_bledy=False)
        # Siatka dotyczy każdego wykresu, także słupkowego
        self._zastosuj_siatke(ax)

        # Na końcu, gdy zakresy osi są już ustalone
        if self.spectral_background.get() and name in self._wavelength_axis_charts():
            _draw_spectral_background(ax)

    def select_all(self) -> None:
        existing = set(self._selected_list_keys)
        for key in self._files_list_keys:
            if key not in existing:
                self._selected_list_keys.append(key)
                self.selected_list.insert(tk.END, Path(key).name)
        self._update_status()
        self._after_selection_change()

    def clear_selection(self) -> None:
        self._selected_list_keys = []
        self.selected_list.delete(0, tk.END)
        self.focused_path = None
        self._update_status()
        self._after_selection_change()

    def _after_selection_change(self) -> None:
        """Doprowadza widoki do stanu zaznaczenia.

        Miniatury odświeżamy zawsze, a wykres tylko przy włączonym
        automatycznym odświeżaniu. Przycisk na kafelku pokazuje, czy dane widmo
        jest wybrane, więc jest częścią stanu interfejsu, a nie rysunkiem:
        po odznaczeniu wszystkiego kafelki zostawały z napisem „Usuń", choć nic
        już nie było zaznaczone. Ustawienie dotyczące przerysowywania wykresu
        nie może decydować o tym, czy interfejs mówi prawdę.

        To samo dotyczy otwartej karty Porównanie i Mieszanie. Odświeżały się
        tylko przez `odswiez_wykres`, więc przy wyłączonym automatycznym
        odświeżaniu zostawały przy poprzednim zestawie widm: selektor wzorca
        wymieniał widmo zdjęte z listy, tabela różnic pokazywała jego pary,
        a mieszanka liczyła się dalej ze składnika, którego już nie było.
        """
        # `odswiez_wykres` przebudowuje miniatury sam — wołane dodatkowo tutaj
        # budowały się dwa razy, a to dwanaście osobnych rysunków
        if self.auto_refresh_plot.get():
            self.odswiez_wykres()
        else:
            self.odswiez_miniatury()
            self._odswiez_widoczne_porownanie()
            self._odswiez_widoczne_mieszanie()

    def reset_axes(self) -> None:
        self.x_min.set("")
        self.x_max.set("")
        self.y_min.set("")
        self.y_max.set("")
        self.odswiez_wykres()

    def log(self, message: str) -> None:
        """Dopisuje wiersz do dziennika. Bezpieczne do wywołania z dowolnego wątku."""
        self._run_on_ui_thread(lambda: self._append_log(message))

    def _zglos_blad_okna(self, typ, wartosc, slad) -> None:
        """Przechwytuje błąd, który inaczej zniknąłby bez śladu.

        Program zbudowany jako okienkowy nie ma dokąd wypisać wyjątku — Windows
        wyrzuca standardowe wyjście donikąd. Błąd w obsłudze kliknięcia kończył
        się więc tym, że okno po prostu nie reagowało: użytkownik zmieniał wybór,
        a rysunek zostawał stary i nic nie mówiło, że coś poszło nie tak.
        """
        tekst = "".join(traceback.format_exception(typ, wartosc, slad))
        sciezka = None
        try:
            sciezka = _katalog_danych() / _PLIK_BLEDOW
            sciezka.parent.mkdir(parents=True, exist_ok=True)
            with open(sciezka, "a", encoding="utf-8") as plik:
                plik.write(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} =====\n{tekst}")
        except OSError:
            sciezka = None

        pierwsza_linia = tekst.strip().splitlines()[-1] if tekst.strip() else str(wartosc)
        self._append_log(t("log_internal_error", blad=pierwsza_linia))

        # Okno z błędem pokazuję raz na uruchomienie. Gdyby błąd powtarzał się
        # przy każdym odrysowaniu, kolejne okna zasłoniłyby cały program.
        if not getattr(self, "_blad_pokazany", False):
            self._blad_pokazany = True
            messagebox.showerror(
                t("dlg_internal_error_title"),
                t("dlg_internal_error_msg", blad=pierwsza_linia,
                  plik=str(sciezka) if sciezka else "—"),
            )

    def _run_on_ui_thread(self, action: Callable[[], None]) -> None:
        """Zleca wykonanie zadania wątkowi obsługującemu okno.

        Analiza pracuje w tle, a biblioteka tkinter dopuszcza odwołania do okna
        wyłącznie z wątku, który je utworzył. Zadania trafiają więc do kolejki,
        którą wątek okna opróżnia cyklicznie — nawet `after` wywołane spoza tego
        wątku bywa zawodne i kończy się błędem „main thread is not in main loop".
        """
        self._ui_queue.put(action)

    def _drain_ui_queue(self) -> None:
        """Wykonuje zadania zlecone przez wątki robocze. Działa w wątku okna."""
        try:
            if not self.root.winfo_exists():
                return
        except tk.TclError:
            return

        # Wywołanie spoza własnego cyklu (np. w teście) nie może utworzyć drugiego
        # łańcucha zaplanowanych wywołań — anulujemy poprzednie przed kolejnym
        self.stop_ui_queue()

        while True:
            try:
                action = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                action()
            except tk.TclError:
                # Okno zamknięto, zanim zadanie zdążyło się wykonać
                return

        try:
            self._ui_queue_after_id = self.root.after(
                _UI_QUEUE_INTERVAL_MS, self._drain_ui_queue
            )
        except tk.TclError:
            # Okno zniknęło między sprawdzeniem a zaplanowaniem kolejnego przebiegu
            self._ui_queue_after_id = None

    def stop_ui_queue(self) -> None:
        """Wstrzymuje cykliczne opróżnianie kolejki.

        Wywoływane przy zamykaniu okna: bez tego zaplanowane wywołanie odpala się
        po zniszczeniu widgetów i trafia do obsługi błędów Tk.
        """
        if self._ui_queue_after_id is None:
            return
        try:
            self.root.after_cancel(self._ui_queue_after_id)
        except tk.TclError:
            pass
        self._ui_queue_after_id = None

    def zamknij(self) -> None:
        """Zamyka program — w trakcie analizy dopiero po potwierdzeniu.

        Wątek analizy jest demonem i znika razem z oknem. Zamknięcie w trakcie
        przebiegu przerywało go bez słowa w połowie zapisu: w folderze wyników
        zostawały niekompletne pliki i nic nie mówiło, że to nie jest pełny wynik.
        """
        if self._analysis_running and not messagebox.askokcancel(
            t("btn_run_analysis"), t("dlg_close_during_analysis"), icon=messagebox.WARNING,
        ):
            return
        self.stop_ui_queue()
        self.root.destroy()

    def _append_log(self, message: str) -> None:
        self.log_text.insert(tk.END, message + "\n")
        self.log_text.see(tk.END)

    def add_files(self) -> None:
        files = filedialog.askopenfilenames(
            title=t("dlg_pick_files_title"),
            filetypes=[(t("dlg_filetype_txt"), "*.txt"), (t("dlg_filetype_all"), "*.*")],
        )

        added = 0
        for file in files:
            path = Path(file)
            if self._add_file_path(path):
                added += 1

        if added:
            self._odswiez_liste_plikow()
            self.log(t("log_added_files", n=added))
            # Nowe pliki biorę z listy wczytanych, bo widok może być filtrowany
            new_keys = [str(path) for path in self.selected_files[-added:]]
            existing = set(self._selected_list_keys)
            for key in new_keys:
                if key not in existing:
                    self._selected_list_keys.append(key)
                    self.selected_list.insert(tk.END, Path(key).name)
            self._update_status()
            # Zakładkę Styl przebudowało już `_odswiez_liste_plikow`
            self._after_selection_change()

    def add_folder(self) -> None:
        folder = filedialog.askdirectory(title=t("dlg_pick_folder_title"))
        if not folder:
            return

        root = Path(folder)
        txt_files = sorted(
            [path for path in root.rglob("*.txt") if path.is_file()],
            key=lambda path: str(path).lower(),
        )
        if not txt_files:
            messagebox.showinfo(t("dlg_no_files_title"), t("dlg_no_txt_found"))
            return

        added = self._load_paths(txt_files)
        self.log(t("log_loaded_folder", added=added, total=len(txt_files)))
        if added:
            # Nowe pliki biorę z listy wczytanych, bo widok może być filtrowany
            new_keys = [str(path) for path in self.selected_files[-added:]]
            existing = set(self._selected_list_keys)
            for key in new_keys:
                if key not in existing:
                    self._selected_list_keys.append(key)
                    self.selected_list.insert(tk.END, Path(key).name)
        self._update_status(t("status_folder", name=root.name))
        self._after_selection_change()

    def _zapytaj_o_rozmiar_obrazka(
        self,
        *,
        tytul: str,
        podpowiedz: str,
        pierwszy_klucz: str,
        wybrany_klucz: str,
        wlasny: ImageSize | None,
        przycisk: str,
        tytuly: list[str] | None = None,
        wyglad: dict | None = None,
    ) -> tuple[str, ImageSize | None] | None:
        """Okno wyboru rozmiaru obrazka. Zwraca (klucz pozycji, własny rozmiar) albo None.

        Jedno okno dla zapisu wykresu z zakładki Analiza i dla obrazków
        zapisywanych przez analizę. Różni się tylko pierwsza pozycja: przy
        zapisie wykresu „tak jak w oknie", przy analizie „tak jak dotąd".

        Pozycje stoją w grupach według przeznaczenia, bo tak szuka ich ktoś,
        kto nie wie, jakiego rozmiaru potrzebuje, a wymiar jest przy każdej
        w nawiasie. Własny rozmiar jest na końcu, a jego pola dają się
        wypełnić dopiero po wybraniu tej pozycji — to dodatek, nie główna droga.

        Rozmiar wpisany ręcznie wraca w polach przy następnym otwarciu, także
        wtedy, gdy w międzyczasie wybrano gotową pozycję.

        `tytuly` to domyślne tytuły wykresów na obrazku. Gdy są podane, okno ma
        pola, w których można je zmienić albo wyczyścić. Wpisane trafiają do
        `self._tytuly_z_okna` (pusty napis to wykres bez tytułu). Zwracana para
        zostaje ta sama, więc wywołania bez tytułów niczego nie zmieniają.

        `wyglad` to dotychczasowy wygląd obrazka (legenda, siatka, liczby,
        przezroczyste tło, czcionka). Gdy jest podany, okno ma te pola, a wybór
        trafia do `self._wyglad_z_okna`. Czcionka taka jak w ustawieniach trafia
        tam jako None — obrazek idzie wtedy dalej za ustawieniami.
        """
        self._tytuly_z_okna = None
        self._wyglad_z_okna = None
        if wybrany_klucz == _rozmiary.CUSTOM_KEY and wlasny is None:
            wybrany_klucz = pierwszy_klucz
        if wybrany_klucz not in (pierwszy_klucz, _rozmiary.CUSTOM_KEY, *_rozmiary.PRESETS):
            wybrany_klucz = pierwszy_klucz

        okno = tk.Toplevel(self.root)
        okno.title(tytul)
        okno.transient(self.root)
        okno.resizable(False, False)

        wybor = tk.StringVar(master=okno, value=wybrany_klucz)
        poczatkowy = wlasny or _rozmiary.PRESETS["export_size_word_full"]
        pola = {
            "szer": tk.StringVar(master=okno, value=_rozmiary.format_number(poczatkowy.width_cm)),
            "wys": tk.StringVar(master=okno, value=_rozmiary.format_number(poczatkowy.height_cm)),
            "dpi": tk.StringVar(master=okno, value=str(poczatkowy.dpi)),
        }
        blad_var = tk.StringVar(master=okno, value="")
        wynik: dict[str, tuple[str, ImageSize | None]] = {}

        ramka = ttk.Frame(okno, padding=16)
        ramka.pack(fill=tk.BOTH, expand=True)
        # Dwie kolumny: gotowe rozmiary po lewej, własny rozmiar i tytuły po
        # prawej. W jednej kolumnie okno miało przy skalowaniu ekranu 150%
        # prawie 1000 pikseli wysokości i na ekranie 1080 pikseli jego dół —
        # pola tytułów i przyciski — leżał poza ekranem.
        ttk.Label(ramka, text=podpowiedz, foreground="#555555",
                  wraplength=760, justify="left").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))
        lewa = ttk.Frame(ramka)
        lewa.grid(row=1, column=0, sticky="nw")
        prawa = ttk.Frame(ramka)
        prawa.grid(row=1, column=1, sticky="nw", padx=(28, 0))

        wiersz = 0
        ttk.Radiobutton(
            lewa, text=_rozmiary.describe(pierwszy_klucz, None, short=False),
            variable=wybor, value=pierwszy_klucz,
        ).grid(row=wiersz, column=0, sticky="w", pady=1)
        wiersz += 1

        for naglowek, klucze in _rozmiary.GROUPS:
            ttk.Label(lewa, text=t(naglowek), font=("Segoe UI", 9, "bold")).grid(
                row=wiersz, column=0, sticky="w", pady=(10, 2))
            wiersz += 1
            for klucz in klucze:
                ttk.Radiobutton(
                    lewa, text=_rozmiary.describe(klucz, None, short=False),
                    variable=wybor, value=klucz,
                ).grid(row=wiersz, column=0, sticky="w", padx=(14, 0), pady=1)
                wiersz += 1

        # Własny rozmiar na końcu listy rozmiarów. Stojący w drugiej kolumnie
        # wyglądał na osobne ustawienie, a nie na jeszcze jeden rozmiar.
        ttk.Radiobutton(
            lewa, text=t(_rozmiary.CUSTOM_KEY), variable=wybor, value=_rozmiary.CUSTOM_KEY,
        ).grid(row=wiersz, column=0, sticky="w", pady=(10, 1))
        wiersz += 1
        pola_wlasne = ttk.Frame(lewa)
        pola_wlasne.grid(row=wiersz, column=0, sticky="w", padx=(14, 0))
        wiersz += 1
        wpisy: list[ttk.Entry] = []
        for numer, (klucz, podpis) in enumerate((("szer", "lbl_custom_width"), ("wys", "lbl_custom_height"),
                                                 ("dpi", "lbl_custom_dpi"))):
            ttk.Label(pola_wlasne, text=t(podpis)).grid(
                row=numer, column=0, sticky="w", padx=(0, 10), pady=2)
            wpis = ttk.Entry(pola_wlasne, textvariable=pola[klucz], width=10)
            wpis.grid(row=numer, column=1, sticky="w", pady=2)
            wpisy.append(wpis)
        ttk.Label(lewa, textvariable=blad_var, foreground="#a0260a",
                  wraplength=380, justify="left").grid(
            row=wiersz, column=0, sticky="w", pady=(6, 0))

        wiersz = 0
        pola_tytulow: list[tk.StringVar] = []
        if tytuly:
            ttk.Label(prawa, text=t("lbl_export_titles"), font=("Segoe UI", 9, "bold")).grid(
                row=wiersz, column=0, columnspan=2, sticky="w", pady=(0, 2))
            wiersz += 1
            ttk.Label(prawa, text=t("hint_export_titles"), foreground="#555555",
                      wraplength=340, justify="left").grid(
                row=wiersz, column=0, columnspan=2, sticky="w", pady=(0, 4))
            wiersz += 1
            for numer, domyslny in enumerate(tytuly, start=1):
                ttk.Label(prawa, text=t("lbl_export_title_n", n=numer)).grid(
                    row=wiersz, column=0, sticky="w", padx=(14, 10), pady=2)
                pole_tytulu = tk.StringVar(master=okno, value=domyslny)
                ttk.Entry(prawa, textvariable=pole_tytulu, width=30).grid(
                    row=wiersz, column=1, sticky="w", pady=2)
                pola_tytulow.append(pole_tytulu)
                wiersz += 1

        legendy = (("na_wykresie", t("legend_pos_on")), ("pod_wykresem", t("legend_pos_below")),
                   ("bez", t("legend_pos_none")))
        zmienne_wygladu: dict[str, tk.Variable] = {}
        if wyglad is not None:
            if tytuly:
                ttk.Separator(prawa).grid(row=wiersz, column=0, columnspan=2, sticky="ew", pady=(14, 6))
                wiersz += 1
            ttk.Label(prawa, text=t("lbl_image_look"), font=("Segoe UI", 9, "bold")).grid(
                row=wiersz, column=0, columnspan=2, sticky="w", pady=(0, 4))
            wiersz += 1
            ttk.Label(prawa, text=t("lbl_legend_position")).grid(
                row=wiersz, column=0, sticky="w", padx=(14, 10), pady=2)
            zmienne_wygladu["legenda"] = tk.StringVar(
                master=okno, value=dict(legendy).get(wyglad.get("legenda"), legendy[0][1]))
            ttk.Combobox(prawa, textvariable=zmienne_wygladu["legenda"], state="readonly", width=18,
                         values=[podpis for _, podpis in legendy]).grid(
                row=wiersz, column=1, sticky="w", pady=2)
            wiersz += 1
            for klucz, podpis in (("siatka", t("chk_image_grid")), ("liczby", t("chk_image_values")),
                                  ("przezroczyste", t("chk_image_transparent"))):
                zmienne_wygladu[klucz] = tk.BooleanVar(master=okno, value=bool(wyglad.get(klucz)))
                ttk.Checkbutton(prawa, text=podpis, variable=zmienne_wygladu[klucz]).grid(
                    row=wiersz, column=0, columnspan=2, sticky="w", padx=(14, 0), pady=1)
                wiersz += 1
            # Czcionka tego obrazka: na start ta z ustawień albo wybrana przy
            # poprzednim zapisie
            kroje = _dostepne_kroje()
            nazwy_krojow = self._nazwy_krojow(kroje)
            kroj_obrazka, pismo_obrazka = self._czcionka_obrazka(wyglad)
            ttk.Label(prawa, text=t("lbl_font_family")).grid(
                row=wiersz, column=0, sticky="w", padx=(14, 10), pady=(6, 2))
            zmienne_wygladu["czcionka"] = tk.StringVar(
                master=okno, value=dict(zip(kroje, nazwy_krojow)).get(
                    kroj_obrazka or self.font_family.get(), nazwy_krojow[0]))
            ttk.Combobox(prawa, textvariable=zmienne_wygladu["czcionka"], state="readonly", width=20,
                         values=list(nazwy_krojow)).grid(row=wiersz, column=1, sticky="w", pady=(6, 2))
            wiersz += 1
            ttk.Label(prawa, text=t("lbl_font_size")).grid(
                row=wiersz, column=0, sticky="w", padx=(14, 10), pady=2)
            zmienne_wygladu["pismo"] = tk.StringVar(
                master=okno, value=f"{pismo_obrazka or self._pismo_z_ustawien()} pt")
            ttk.Combobox(prawa, textvariable=zmienne_wygladu["pismo"], state="readonly", width=8,
                         values=[f"{punkty} pt" for punkty in _WIELKOSCI_PISMA]).grid(
                row=wiersz, column=1, sticky="w", pady=2)
            wiersz += 1

        def przelacz_pola(*_args: object) -> None:
            stan = ["!disabled"] if wybor.get() == _rozmiary.CUSTOM_KEY else ["disabled"]
            for pole in wpisy:
                pole.state(stan)
            blad_var.set("")

        wybor.trace_add("write", przelacz_pola)
        przelacz_pola()

        def zamknij(_event: object = None) -> None:
            okno.destroy()

        def zapamietaj_tytuly() -> None:
            if tytuly:
                self._tytuly_z_okna = [pole.get().strip() for pole in pola_tytulow]
            if wyglad is not None:
                wybrana_legenda = zmienne_wygladu["legenda"].get()
                wybrany_kroj = next((kroj for kroj, nazwa in zip(kroje, nazwy_krojow)
                                     if nazwa == zmienne_wygladu["czcionka"].get()), self.font_family.get())
                try:
                    wybrane_pismo = int(zmienne_wygladu["pismo"].get().split()[0])
                except (IndexError, ValueError):
                    wybrane_pismo = self._pismo_z_ustawien()
                self._wyglad_z_okna = {
                    "legenda": next((klucz for klucz, podpis in legendy if podpis == wybrana_legenda),
                                    "na_wykresie"),
                    "siatka": bool(zmienne_wygladu["siatka"].get()),
                    "liczby": bool(zmienne_wygladu["liczby"].get()),
                    "przezroczyste": bool(zmienne_wygladu["przezroczyste"].get()),
                    # Czcionka taka jak w ustawieniach to brak osobnego wyboru —
                    # po zmianie ustawień obrazek pójdzie za nimi
                    "czcionka": wybrany_kroj if wybrany_kroj != self.font_family.get() else None,
                    "pismo": wybrane_pismo if wybrane_pismo != self._pismo_z_ustawien() else None,
                }

        def zatwierdz(_event: object = None) -> None:
            klucz = wybor.get()
            if klucz != _rozmiary.CUSTOM_KEY:
                zapamietaj_tytuly()
                wynik["wybor"] = (klucz, wlasny)
                okno.destroy()
                return

            liczby: dict[str, float] = {}
            for nazwa in ("szer", "wys", "dpi"):
                wartosc = self._safe_float(pola[nazwa].get())
                if wartosc is None:
                    blad_var.set(t("err_custom_size_number"))
                    return
                liczby[nazwa] = wartosc

            podany = ImageSize(liczby["szer"], liczby["wys"], int(round(liczby["dpi"])))
            problem = _rozmiary.custom_size_problem(
                podany.width_cm, podany.height_cm, podany.dpi
            )
            if problem is not None:
                blad_var.set(problem)
                return
            zapamietaj_tytuly()
            wynik["wybor"] = (klucz, podany)
            okno.destroy()

        przyciski = ttk.Frame(ramka)
        przyciski.grid(row=2, column=0, columnspan=2, sticky="e", pady=(14, 0))
        ttk.Button(przyciski, text=t("btn_cancel"), command=zamknij).pack(
            side=tk.RIGHT, padx=(6, 0))
        ttk.Button(przyciski, text=przycisk, command=zatwierdz).pack(side=tk.RIGHT)

        okno.protocol("WM_DELETE_WINDOW", zamknij)
        okno.bind("<Escape>", zamknij)
        okno.bind("<Return>", zatwierdz)

        okno.update_idletasks()
        # Okno w całości na ekranie, z zapasem na pasek zadań — przy oknie
        # programu przesuniętym w dół dolna część okna rozmiaru wychodziła
        # poza ekran razem z przyciskami
        # Na monitorze, na którym jest program — obszar roboczy nie obejmuje paska zadań
        lewo, gora, prawo, dol = _obszar_monitora(self.root, self.root.winfo_rootx(), self.root.winfo_rooty())
        x = min(self.root.winfo_rootx() + 90, prawo - okno.winfo_reqwidth() - 8)
        y = min(self.root.winfo_rooty() + 60, dol - okno.winfo_reqheight() - 8)
        okno.geometry(f"+{max(lewo, x)}+{max(gora, y)}")
        try:
            okno.grab_set()
        except tk.TclError:
            pass
        self.root.wait_window(okno)
        return wynik.get("wybor")

    def uruchom_analize(self) -> None:
        """„Uruchom analizę" z przycisku i skrótów: najpierw rozmiar wykresów, potem przebieg.

        Rozmiar ustawiało się osobnym przyciskiem przy plikach wyjściowych, łatwym
        do przeoczenia — o rozmiarze myśli się dopiero wtedy, gdy wykresy mają
        powstać. Okno pojawia się tylko wtedy, gdy analiza zapisuje wykresy, i ma
        zaznaczony ostatni wybór, więc Enter uruchamia przebieg bez zmian. Sama
        `run_analysis` o nic nie pyta.
        """
        # Te same warunki co w `run_analysis`, ale przed oknem rozmiaru — inaczej
        # pytałoby o rozmiar, a potem odmawiało uruchomienia
        if self._analysis_running:
            messagebox.showinfo(t("btn_run_analysis"), t("dlg_analysis_in_progress"))
            return
        if not self.selected_files:
            messagebox.showwarning(t("dlg_no_files_title"), t("dlg_no_files_msg"))
            return
        # Okno rozmiaru przejmuje klawiaturę, ale skróty są przypięte do całego
        # programu — F5 albo Ctrl+R wciśnięte w otwartym oknie otwierały drugie
        if getattr(self, "_pytam_o_rozmiar", False):
            return
        if self.generate_plots.get():
            self._pytam_o_rozmiar = True
            try:
                wybor = self._zapytaj_o_rozmiar_obrazka(
                    tytul=t("dlg_image_size_title_analysis"),
                    podpowiedz=t("dlg_image_size_hint_analysis"),
                    pierwszy_klucz=_rozmiary.STANDARD_KEY,
                    wybrany_klucz=self._rozmiar_analizy_klucz,
                    wlasny=self._rozmiar_analizy_wlasny,
                    przycisk=t("btn_start_run"),
                )
            finally:
                self._pytam_o_rozmiar = False
            if wybor is None:
                return
            self._rozmiar_analizy_klucz, self._rozmiar_analizy_wlasny = wybor
            self.log(t(
                "log_image_size_analysis",
                opis=_rozmiary.describe(wybor[0], wybor[1], short=True),
            ))
        self.run_analysis()

    def _zapisz_w_rozmiarze(
        self, output_path: Path, rozmiar: ImageSize,
        rysuj: Callable[[Figure], None] | None = None,
        tytuly: list[str] | None = None,
        wyglad: dict | None = None,
    ) -> None:
        """Rysuje wykres od nowa w zadanym rozmiarze i zapisuje do pliku.

        Rysunek powstaje osobno, obok tego z okna. Przeskalowanie gotowego
        obrazka dałoby co innego: o tym, czy podpisy pików się zmieszczą,
        ile kolumn ma legenda i czy dwa wykresy stoją obok siebie czy jeden
        pod drugim, decyduje rozmiar w chwili rysowania. Przy 7,7 cm szerokości
        wykres narysowany od nowa skraca nazwy próbek i zwęża legendę, a ten
        sam obrazek pomniejszony miałby pismo nie do odczytania.

        Płótno Agg jest tu konieczne: bez niego `renderer_for` zwraca None
        i całe mieszczenie legendy oraz rozsuwanie podpisów jest pomijane.

        `rysuj` podaje inny rysunek niż panel Analizy — tak zapisuje się wykres
        karty Mieszanie.
        """
        figura = Figure(figsize=rozmiar.inches, dpi=rozmiar.dpi, layout="constrained")
        FigureCanvasAgg(figura)
        # Czcionka wybrana w oknie zapisu — tylko na czas rysowania tego obrazka.
        # Wielkość to mnożnik wątku okna, więc wraca sama. Krój przestawiam na ten
        # czas w całym programie, żeby napisy od razu powstawały w nim, a mieszczenie
        # podpisów liczyło się na ich prawdziwych szerokościach. W trakcie analizy
        # tego nie wolno — rysuje ona w tle swoje pliki krojem z ustawień — więc
        # wtedy krój dostają gotowe napisy przed każdym narysowaniem.
        kroj, punkty = self._czcionka_obrazka(wyglad)
        skala = _skala_dla_pt(punkty) if punkty else _skala_pisma()
        kroj_w_programie = None if getattr(self, "_analysis_running", False) else kroj
        try:
            with _skala_pisma_na_czas(skala), _kroj_na_czas(kroj_w_programie):
                if rysuj is None:
                    records, metrics = self._dane_do_wykresow()
                    self._rysuj_panel_analizy(figura, records, metrics)
                else:
                    rysuj(figura)
                self._ustaw_tytuly_wykresow(figura, tytuly)
                self._zastosuj_wyglad_obrazka(figura, wyglad)
                # Tyle samo przebiegów co w oknie — zapisany obrazek przechodzi ten sam
                # łańcuch poprawek (mniejsze pismo, dwa wiersze, najmniejsze pismo,
                # przestawienie tytułu, legenda), co wykres na ekranie
                for _proba in range(_NAJWIECEJ_POPRAWEK):
                    if kroj is not None:
                        _kroj_na_rysunku(figura, kroj)
                    figura.canvas.draw()
                    if not self._dopracuj_po_ulozeniu(figura, figura.canvas.get_renderer()):
                        break
                if kroj is not None:
                    _kroj_na_rysunku(figura, kroj)
                if wyglad and wyglad.get("przezroczyste"):
                    figura.savefig(output_path, dpi=rozmiar.dpi, transparent=True)
                else:
                    figura.savefig(output_path, dpi=rozmiar.dpi, facecolor=figura.get_facecolor())
        finally:
            figura.clear()

    @staticmethod
    def _zastosuj_wyglad_obrazka(figura, wyglad: dict | None) -> None:
        """Wygląd zapisywanego obrazka wybrany w oknie zapisu: siatka, podpisy wartości, legenda.

        Legenda „pod wykresem" zbiera wpisy wszystkich legend rysunku w jedną,
        pod wykresami — przy dwóch wykresach na obrazku tak czyta się ją
        najłatwiej. Przezroczyste tło ustawia dopiero zapis pliku.
        """
        if not wyglad:
            return
        for osie in figura.axes:
            if not wyglad.get("siatka", True):
                osie.grid(False)
            if not wyglad.get("liczby", True):
                for napis in osie.texts:
                    if napis.get_gid() == _GID_PODPISU:
                        napis.set_visible(False)
        polozenie = wyglad.get("legenda", "na_wykresie")
        if polozenie == "na_wykresie":
            return
        uchwyty: list = []
        podpisy: list[str] = []
        pismo = None
        stare = [osie.get_legend() for osie in figura.axes if osie.get_legend() is not None]
        stare += list(figura.legends)
        for legenda in stare:
            for uchwyt, napis in zip(legenda.legend_handles, legenda.get_texts()):
                if napis.get_text() and napis.get_text() not in podpisy:
                    uchwyty.append(uchwyt)
                    podpisy.append(napis.get_text())
                    pismo = pismo or napis.get_fontsize()
            legenda.remove()
        if polozenie == "pod_wykresem" and uchwyty:
            figura.legend(uchwyty, podpisy, loc="outside lower center", ncols=min(4, len(podpisy)),
                          fontsize=pismo or _fs(7.5), frameon=False)

    @staticmethod
    def _ustaw_tytuly_wykresow(figura, tytuly: list[str] | None) -> None:
        """Tytuły wpisane w oknie zapisu — po kolei na wykresach rysunku.

        Pusty napis to wykres bez tytułu. Tytuł stoi w podpisie po lewej; osie
        bliźniacze (prawa oś CCT czy FWHM) własnego tytułu nie mają i są
        pomijane. Zmieniam sam tekst, żeby tytuł zachował pismo i kolor.
        """
        if tytuly is None:
            return
        wykresy = [osie for osie in figura.axes if osie.get_title(loc="left")]
        for osie, tytul in zip(wykresy, tytuly):
            osie._left_title.set_text(tytul)

    @staticmethod
    def _rozmiar_jak_w_oknie(figura) -> ImageSize:
        """Wymiary rysunku z okna jako rozmiar obrazka, w rozdzielczości zapisu „tak jak w oknie"."""
        szerokosc, wysokosc = (float(wartosc) for wartosc in figura.get_size_inches())
        return ImageSize(szerokosc * _rozmiary.CM_PER_INCH, wysokosc * _rozmiary.CM_PER_INCH,
                         _rozmiary.SCREEN_DPI)

    def eksportuj_panel(self) -> None:
        """Zapisuje wykresy z zakładki Analiza do pliku obrazu.

        Pyta najpierw o rozmiar, potem o miejsce zapisu — w tej kolejności się
        o tym myśli. Przed zapisem odświeża widok, żeby plik, ekran i liczba
        próbek w nazwie mówiły to samo także przy wyłączonym automatycznym
        odświeżaniu.
        """
        if self.analysis_figure is None:
            messagebox.showwarning(t("dlg_no_chart_title"), t("dlg_no_chart_msg"))
            return

        # Zapis w rozmiarze ekranowym bierze rysunek stojący w oknie, a każdy
        # inny rozmiar rysuje od nowa z bieżących widm. Przy wyłączonym
        # automatycznym odświeżaniu te dwie drogi rozchodziły się: ten sam
        # przycisk zapisywał raz widma sprzed zmiany wyboru, raz te aktualne,
        # a w nazwie pliku i tak stawała dzisiejsza liczba próbek. Odświeżam
        # więc widok przed zapisem — plik, ekran i nazwa mówią wtedy to samo.
        self._odswiez_widok_analizy()

        # Najpierw rozmiar, potem miejsce zapisu — w tej kolejności ktoś o tym
        # myśli: do czego ma być obrazek, a dopiero potem gdzie go położyć
        domyslne_tytuly = [self.chart1_var.get()]
        if self.chart2_var.get() != t("chart_none"):
            domyslne_tytuly.append(self.chart2_var.get())
        self._tytuly_z_okna = None
        self._wyglad_z_okna = None
        wybor = self._zapytaj_o_rozmiar_obrazka(
            tytul=t("dlg_image_size_title_export"),
            podpowiedz=t("dlg_image_size_hint_export"),
            pierwszy_klucz=_rozmiary.SCREEN_KEY,
            wybrany_klucz=self._rozmiar_eksportu_klucz,
            wlasny=self._rozmiar_eksportu_wlasny,
            przycisk=t("btn_next"),
            tytuly=domyslne_tytuly,
            wyglad=dict(self._wyglad_obrazka),
        )
        if wybor is None:
            return
        self._rozmiar_eksportu_klucz, self._rozmiar_eksportu_wlasny = wybor
        tytuly = getattr(self, "_tytuly_z_okna", None)
        wyglad = getattr(self, "_wyglad_z_okna", None)
        if wyglad is not None:
            self._wyglad_obrazka = dict(wyglad)

        c1 = self.chart1_var.get().replace(" ", "_").replace("±", "std").replace("/", "-")
        c2 = self.chart2_var.get()
        chart_part = (
            c1 if c2 == t("chart_none")
            else f"{c1}_i_{c2.replace(' ', '_').replace('±', 'std').replace('/', '-')}"
        )
        n_files = len(self._selected_list_keys)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        auto_name = f"wykres_{chart_part}_{n_files}prob_{timestamp}.png"

        # Folder nad bieżącym folderem wyników, a gdy pole jest puste — katalog domowy
        out_dir_raw = self.output_dir.get().strip()
        initial_dir = str(Path(out_dir_raw).parent) if out_dir_raw else str(Path.home())

        target = filedialog.asksaveasfilename(
            title=t("dlg_export_chart_title"),
            defaultextension=".png",
            filetypes=[("PNG", "*.png"), ("PDF", "*.pdf")],
            initialdir=initial_dir,
            initialfile=auto_name,
        )
        if not target:
            return

        output_path = Path(target)
        if output_path.suffix.lower() not in {".png", ".pdf"}:
            output_path = output_path.with_suffix(".png")

        rozmiar = _rozmiary.resolve(self._rozmiar_eksportu_klucz, self._rozmiar_eksportu_wlasny)
        # Inna czcionka niż w oknie to inny rysunek — powstaje osobno, w wymiarach
        # wykresu z okna
        if rozmiar is None and any(self._czcionka_obrazka(wyglad)):
            rozmiar = self._rozmiar_jak_w_oknie(self.analysis_figure)

        try:
            if rozmiar is None:
                # Bez `tight_layout`. Rysunek zakładki Analiza ma układ wiązany
                # (`layout="constrained"`), a to wywołanie podmieniało mu układ na
                # stałe: zapisany plik wychodził z innymi marginesami niż wykres na
                # ekranie, a od tego momentu okno traciło wiązanie i przy zwężaniu
                # znowu ucinało tytuł. `bbox_inches` przycina sam zapis i niczego
                # w rysunku nie zmienia.
                # Wpisane tytuły i wybrany wygląd tylko na czas zapisu — wykres
                # w oknie wraca potem do swoich
                self._ustaw_tytuly_wykresow(self.analysis_figure, tytuly)
                self._zastosuj_wyglad_obrazka(self.analysis_figure, wyglad)
                try:
                    self.analysis_figure.savefig(
                        output_path, dpi=_rozmiary.SCREEN_DPI, bbox_inches="tight",
                        transparent=bool(wyglad and wyglad.get("przezroczyste")),
                    )
                finally:
                    if tytuly is not None or wyglad is not None:
                        self._odswiez_widok_analizy()
                self.log(t("log_export_size_screen", dpi=_rozmiary.SCREEN_DPI))
            else:
                self._zapisz_w_rozmiarze(output_path, rozmiar, tytuly=tytuly, wyglad=wyglad)
                self.log(t(
                    "log_export_size",
                    opis=_rozmiary.describe(
                        self._rozmiar_eksportu_klucz, self._rozmiar_eksportu_wlasny, short=True
                    ),
                    szer=rozmiar.width_cm, wys=rozmiar.height_cm, dpi=rozmiar.dpi,
                ))
            self.log(t("log_export_chart", path=output_path))
        except Exception as exc:
            self.log(t("log_export_error", exc=exc))
            messagebox.showerror(t("dlg_error_title"), str(exc))
            return

        messagebox.showinfo(t("dlg_done_title"), t("dlg_dashboard_done_msg", path=output_path))

    def clear_files(self) -> None:
        self.selected_files = []
        self.records_by_path = {}
        self._metrics_cache.clear()
        self.focused_path = None
        self.preview_path = None
        self._files_list_keys = []
        self._selected_list_keys = []
        self.file_filter.set("")
        self.files_list.delete(0, tk.END)
        self.selected_list.delete(0, tk.END)
        self._update_status()
        self._odswiez_karte_stylu()
        self.odswiez_wykres()

    def _add_file_path(self, path: Path) -> bool:
        """Wczytuje plik do pamięci. Widok listy odświeża wywołujący.

        Przebudowa listy przy każdym pliku sprawiłaby, że wczytanie n plików
        kosztowałoby n przebudów rosnącej listy.
        """
        key = str(path)
        if key in self.records_by_path:
            return False

        try:
            record = parse_spectrosoft_txt(path)
        except Exception as exc:
            self.log(t("log_file_skipped", name=path.name, exc=exc))
            return False

        # Korekty wprowadzone przy odczycie muszą być widoczne od razu, a nie
        # dopiero w raporcie: to na tych danych użytkownik zaraz ogląda wykres
        notes = record.metadata.get(NOTES_KEY)
        if notes:
            self.log(t("log_file_notes", name=path.name, notes=notes))

        self.selected_files.append(path)
        self.records_by_path[key] = record
        return True

    def _odswiez_liste_plikow(self) -> None:
        """Odbudowuje listę wczytanych plików z uwzględnieniem filtra.

        Lista widoczna w oknie jest widokiem na `selected_files`, dlatego indeksy
        klikniętych pozycji tłumaczymy przez `_files_list_keys` — przy aktywnym
        filtrze nie odpowiadają one kolejności wczytania.
        """
        needle = self.file_filter.get().strip().lower()

        self.files_list.delete(0, tk.END)
        self._files_list_keys = []

        for path in self.selected_files:
            if needle and needle not in path.name.lower():
                continue
            self.files_list.insert(tk.END, path.name)
            self._files_list_keys.append(str(path))

        total, shown = len(self.selected_files), len(self._files_list_keys)
        self._filter_summary_var.set(
            t("files_filtered", shown=shown, total=total) if shown != total else ""
        )

        # Lista stylów opisuje ten sam zbiór plików, więc odświeżamy ją w jednym
        # miejscu. Wcześniej robiło to tylko dodawanie pojedynczych plików,
        # przez co po wczytaniu całego folderu pozostawała pusta.
        self._odswiez_karte_stylu()

        # Dostępność poleceń zależy od zawartości listy, więc odświeżamy ją tutaj
        self._update_action_states()

    def _sync_reference_choices(self, records: list[SpectrumRecord]) -> None:
        """Uzupełnia listę wzorców etykietami bieżących widm.

        Gdy poprzednio wybrany wzorzec zniknął z zestawu, wracam do braku wzorca —
        inaczej zakładka pokazywałaby porównanie z widmem, którego już nie ma.
        """
        none_label = t("reference_none")
        choices = [none_label] + spectrum_labels(records)
        self._wybory_wzorca = choices
        if self._reference_box is not None:
            self._reference_box.configure(values=choices)

        if self.reference_var.get() not in choices:
            self.reference_var.set(none_label)

    def _odswiez_dostepnosc_eksportu_wzorca(self) -> None:
        """Eksport wzorca czynny tylko wtedy, gdy wzorzec jest wybrany.

        Selektor wzorca stoi w tym samym rzędzie, więc po wyszarzonym przycisku
        od razu widać przyczynę — bez klikania i czytania okienka.
        """
        przycisk = getattr(self, "_btn_export_reference", None)
        if przycisk is None:
            return
        ma_co = self._reference_df is not None and not self._reference_df.empty
        try:
            przycisk.state(["!disabled"] if ma_co else ["disabled"])
        except tk.TclError:
            # Karta przepadła w międzyczasie — nie ma czego wyszarzać
            self._btn_export_reference = None

    def _pokaz_pasek_wzorca(self, widoczny: bool) -> None:
        """Pokazuje albo chowa rzędy z wyborem wzorca i eksportami tabel.

        Pakuję je z powrotem w pierwotnej kolejności: wzorzec, potem eksporty —
        oba lądują pod rzędem z podsumowaniem, który zostaje na miejscu zawsze.
        """
        rzedy = (getattr(self, "_comp_row_exports", None),)
        for rzad in rzedy:
            if rzad is None:
                continue
            if widoczny:
                # `winfo_manager` mówi, czy widget jest w ogóle zarządzany przez
                # pakowanie — w odróżnieniu od `winfo_ismapped`, które przy
                # nieotwartej zakładce zwraca fałsz także dla widocznych rzędów
                if not rzad.winfo_manager():
                    rzad.pack(fill=tk.X, pady=(6, 0))
            else:
                rzad.pack_forget()

    def _fill_conditions_tab(
        self,
        parent: ttk.Frame,
        conditions: list[MeasurementConditions],
        metrics: list[SpectrumMetrics],
        etykiety: list[str] | None = None,
    ) -> None:
        """Warunki pomiaru odczytane z nagłówków: opis, ostrzeżenia i tabela.

        Pozwala ocenić porównywalność zestawu bez uruchamiania analizy — a to
        pytanie zadaje się przed nią, nie po.
        """
        # Układ siatką z wagami zamiast pakowania. Przy pakowaniu opis dostawał
        # zawsze pełne dziewięć wierszy, a tabela resztę — w oknie 1280 × 720
        # karta ma około 155 pikseli wysokości, więc z tabeli zostawał sam
        # nagłówek. Teraz przy braku miejsca kurczy się głównie opis, który ma
        # własny pasek przewijania.
        parent.columnconfigure(0, weight=1)

        # Opis i ostrzeżenia w polu tekstowym: bywa ich kilka i każde ma po
        # dwa zdania, więc etykiety rozjeżdżałyby układ przy zwężonym oknie.
        # Podpowiedź stoi w pierwszym wierszu tego pola, a nie w osobnej etykiecie
        # nad nim — przy skalowaniu 150% karta ma około 155 pikseli wysokości
        # i etykieta zabierała tabeli wiersz.
        ramka_opisu = ttk.Frame(parent)
        ramka_opisu.grid(row=0, column=0, sticky="nsew", padx=8, pady=(6, 6))
        parent.rowconfigure(0, weight=1, minsize=36)
        summary = tk.Text(ramka_opisu, height=2, wrap=tk.WORD, relief="flat",
                          background="#f8fafc", foreground="#2a3a4a")
        pasek_opisu = ttk.Scrollbar(ramka_opisu, orient=tk.VERTICAL, command=summary.yview)
        summary.configure(yscrollcommand=pasek_opisu.set)
        pasek_opisu.pack(side=tk.RIGHT, fill=tk.Y)
        summary.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        summary.tag_configure("podpowiedz", foreground="#666666", font=("Segoe UI", 8))
        summary.insert(tk.END, t("hint_conditions") + "\n", "podpowiedz")
        for heading, lines in conditions_sections(conditions, metrics):
            summary.insert(tk.END, heading + "\n")
            for line in lines:
                summary.insert(tk.END, f"   • {line}\n")
            summary.insert(tk.END, "\n")
        # Tylko do czytania, ale nadal z możliwością zaznaczenia i skopiowania
        summary.configure(state=tk.DISABLED)

        columns = ("sample", "date", "temp", "integration", "signal", "calibration", "age")
        headings = (
            t("rep_col_sample"), t("col_cond_date"), t("col_cond_temp"),
            t("col_cond_integration"), t("col_cond_signal"),
            t("col_cond_calibration"), t("col_cond_age"),
        )
        widths = (170, 135, 130, 120, 85, 100, 100)

        holder = ttk.Frame(parent)
        holder.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 8))
        # Tabela z poziomym paskiem potrzebuje więcej wysokości niż opis, który
        # i tak da się przewinąć
        parent.rowconfigure(1, weight=5)
        tree = ttk.Treeview(holder, columns=columns, show="headings", height=6)
        for column, heading, width in zip(columns, headings, widths):
            tree.heading(column, text=heading)
            tree.column(column, width=width,
                        anchor="w" if column == "sample" else "center")

        scrollbar = ttk.Scrollbar(holder, orient=tk.VERTICAL, command=tree.yview)
        # Kolumny mają szerokość treści, więc w wąskim oknie tabelę przewija się w bok
        pasek_poziomy = ttk.Scrollbar(holder, orient=tk.HORIZONTAL, command=tree.xview)
        tree.configure(yscrollcommand=scrollbar.set, xscrollcommand=pasek_poziomy.set)
        pasek_poziomy.pack(side=tk.BOTTOM, fill=tk.X)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        unknown = t("cond_unknown")

        def _num(value: float | int | None, spec: str) -> str:
            return unknown if value is None else format(value, spec)

        # Nazwy jak w pozostałych tabelach Porównania. Nazwa z nagłówka pomiaru
        # bywa taka sama w dwóch plikach — skopiowany pomiar dawał dwa
        # nieodróżnialne wiersze.
        for indeks, condition in enumerate(conditions):
            tree.insert("", tk.END, values=(
                etykiety[indeks] if etykiety and indeks < len(etykiety) else condition.sample_name,
                condition.measured_at.strftime("%Y-%m-%d %H:%M")
                if condition.measured_at else unknown,
                _num(condition.detector_temperature_C, ".1f"),
                _num(condition.integration_time_s, ".2f"),
                _num(condition.signal_level_pct, ".1f"),
                condition.calibrated_at.strftime("%Y-%m-%d")
                if condition.calibrated_at else unknown,
                _num(condition.calibration_age_days, "d"),
            ))
        self._dopasuj_kolumny(tree)

    def _fill_reference_tab(self, parent: ttk.Frame, reference_df) -> None:
        """Karta wzorca: jego wybór, objaśnienie i tabela odchyleń.

        Wybór stoi tutaj, a nie w nagłówku zakładki, bo dotyczy wyłącznie tej
        karty. W nagłówku wyglądał, jakby zmieniał także macierz i pozostałe
        tabele — a te pokazują każdą parę niezależnie od wzorca.

        Karta budowana jest od nowa przy każdym odświeżeniu, więc pole wyboru
        powstaje tu za każdym razem; wybór przeżywa to w `reference_var`.
        """
        gora = ttk.Frame(parent)
        gora.pack(fill=tk.X, padx=8, pady=(8, 4))
        ttk.Label(gora, text=t("lbl_reference")).pack(side=tk.LEFT, padx=(0, 4))
        self._reference_box = ttk.Combobox(
            gora, textvariable=self.reference_var, state="readonly", width=24,
            values=getattr(self, "_wybory_wzorca", None) or [t("reference_none")],
        )
        self._reference_box.pack(side=tk.LEFT)
        self._reference_box.bind("<<ComboboxSelected>>",
                                 lambda _e: self.odswiez_karte_porownania())
        self._btn_export_reference = ttk.Button(
            gora, text=t("btn_export_reference_csv"),
            command=self._zapisz_csv_wzgledem_wzorca)
        self._btn_export_reference.pack(side=tk.LEFT, padx=(12, 0))
        self._odswiez_dostepnosc_eksportu_wzorca()

        ttk.Label(
            parent, text=t("hint_reference"), foreground="#666666",
            font=("Segoe UI", 8), wraplength=780,
        ).pack(anchor="w", padx=8, pady=(2, 2))

        if reference_df is None or reference_df.empty:
            # Bez wskazanego wzorca karta nie jest pusta: mówi, co tu się stanie
            # i że wybór obowiązuje także przy zapisie wyników.
            ttk.Label(
                parent, text=t("hint_reference_empty"), foreground="#444444",
                wraplength=780, justify="left",
            ).pack(anchor="w", padx=8, pady=(10, 8))
            return

        columns = ("sample", "sam_deg", "nrmse_pct", "corr", "peak_delta", "delta_uv", "delta_cct", "delta_lux")
        headings = (
            t("col_sample"), t("col_sam"), t("col_nrmse"), t("col_corr"),
            t("col_delta_peak"), t("col_delta_uv"), t("col_delta_cct"), t("col_delta_lux"),
        )
        widths = (220, 90, 90, 90, 100, 90, 100, 110)

        tree = ttk.Treeview(parent, columns=columns, show="headings", height=18)
        for column, heading, width in zip(columns, headings, widths):
            tree.heading(column, text=heading)
            tree.column(column, width=width, anchor="center" if column != "sample" else "w")

        scrollbar = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=tree.yview)
        pasek_poziomy = ttk.Scrollbar(parent, orient=tk.HORIZONTAL, command=tree.xview)
        tree.configure(yscrollcommand=scrollbar.set, xscrollcommand=pasek_poziomy.set)
        pasek_poziomy.pack(side=tk.BOTTOM, fill=tk.X, padx=8)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        tree.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 8))

        def _fmt(value: float, spec: str) -> str:
            return "-" if value != value else format(value, spec)

        for row in reference_df.itertuples():
            tree.insert("", tk.END, values=(
                row.sample,
                _fmt(row.sam_deg, ".2f"),
                _fmt(row.nrmse_pct, ".1f"),
                _fmt(row.corrcoef, ".4f"),
                _fmt(row.delta_peak_nm, ".1f"),
                _fmt(row.delta_uv, ".5f"),
                _fmt(row.delta_cct_K, ".0f"),
                _fmt(row.delta_illuminance_lux, ".1f"),
            ))
        self._dopasuj_kolumny(tree)

    def _fill_sets_tab(self, parent: ttk.Frame, metrics: list[SpectrumMetrics]) -> None:
        """Średnia ± odchylenie metryk w każdym zestawie (folderze) — patrz `analysis.set_statistics`."""
        ttk.Label(
            parent, text=t("hint_sets"), foreground="#666666",
            font=("Segoe UI", 8), wraplength=780, justify="left",
        ).pack(anchor="w", padx=8, pady=(6, 2))

        kolumny = ("set", "n") + tuple(kolumna for kolumna, _miejsca, _naglowek in _STATYSTYKA_ZESTAWOW)
        ramka = ttk.Frame(parent)
        ramka.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 8))
        tree = ttk.Treeview(ramka, columns=kolumny, show="headings", height=12)
        tree.heading("set", text=t("col_set"))
        tree.heading("n", text="n")
        for kolumna, _miejsca, naglowek in _STATYSTYKA_ZESTAWOW:
            tree.heading(kolumna, text=t(naglowek))
        for kolumna in kolumny:
            tree.column(kolumna, width=110, anchor="w" if kolumna == "set" else "center")
        pionowy = ttk.Scrollbar(ramka, orient=tk.VERTICAL, command=tree.yview)
        poziomy = ttk.Scrollbar(ramka, orient=tk.HORIZONTAL, command=tree.xview)
        tree.configure(yscrollcommand=pionowy.set, xscrollcommand=poziomy.set)
        pionowy.pack(side=tk.RIGHT, fill=tk.Y)
        poziomy.pack(side=tk.BOTTOM, fill=tk.X)
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        for _, wiersz in set_statistics(metrics).iterrows():
            tree.insert("", tk.END, values=(
                wiersz["set_name"],
                int(wiersz["n"]),
                *(_srednia_i_odchylenie(wiersz[f"{kolumna}_mean"], wiersz[f"{kolumna}_sd"], miejsca, "-")
                  for kolumna, miejsca, _naglowek in _STATYSTYKA_ZESTAWOW),
            ))
        self._dopasuj_kolumny(tree)

    def _zapisz_csv_wzgledem_wzorca(self) -> None:
        if self._reference_df is None or self._reference_df.empty:
            messagebox.showwarning(t("dlg_no_data_title"), t("hint_reference"))
            return

        path = filedialog.asksaveasfilename(
            title=t("btn_export_reference_csv"),
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv"), (t("dlg_filetype_all"), "*.*")],
            initialfile=t("reference_filename"),
        )
        if not path:
            return

        try:
            self._reference_df.to_csv(path, index=False)
            self.log(t("log_metrics_saved", path=path))
            messagebox.showinfo(t("dlg_done_title"), t("dlg_metrics_done_msg", path=path))
        except Exception as exc:
            messagebox.showerror(t("dlg_error_title"), str(exc))

    def _zapisz_csv_parametrow(self) -> None:
        records = self._comparison_records()
        if len(records) < 2:
            messagebox.showwarning(t("dlg_no_data_title"), t("dlg_no_data_msg"))
            return
        path = filedialog.asksaveasfilename(
            title=t("dlg_save_metrics_title"),
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv"), (t("dlg_filetype_all"), "*.*")],
            initialfile=t("metryki_filename"),
        )
        if not path:
            return
        try:
            metrics_to_dataframe(self._metrics_for(records)).to_csv(path, index=False)
            self.log(t("log_metrics_saved", path=path))
            messagebox.showinfo(t("dlg_done_title"), t("dlg_metrics_done_msg", path=path))
        except Exception as exc:
            messagebox.showerror(t("dlg_error_title"), str(exc))

    def _zapisz_csv_roznic_parami(self) -> None:
        records = self._comparison_records()
        if len(records) < 2:
            messagebox.showwarning(t("dlg_no_data_title"), t("dlg_no_data_msg"))
            return
        path = filedialog.asksaveasfilename(
            title=t("dlg_save_pairwise_title"),
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv"), (t("dlg_filetype_all"), "*.*")],
            initialfile=t("roznice_filename"),
        )
        if not path:
            return
        try:
            build_pairwise_deltas(records, self._metrics_for(records)).to_csv(path, index=False)
            self.log(t("log_pairwise_saved", path=path))
            messagebox.showinfo(t("dlg_done_title"), t("dlg_pairwise_done_msg", path=path))
        except Exception as exc:
            messagebox.showerror(t("dlg_error_title"), str(exc))

    def _zapisz_csv_zestawow(self) -> None:
        records = self._comparison_records()
        if len(records) < 2:
            messagebox.showwarning(t("dlg_no_data_title"), t("dlg_no_data_msg"))
            return
        path = filedialog.asksaveasfilename(
            title=t("dlg_save_sets_title"),
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv"), (t("dlg_filetype_all"), "*.*")],
            initialfile=t("sets_filename"),
        )
        if not path:
            return
        try:
            set_statistics(self._metrics_for(records)).to_csv(path, index=False)
            self.log(t("log_sets_saved", path=path))
            messagebox.showinfo(t("dlg_done_title"), t("dlg_sets_done_msg", path=path))
        except Exception as exc:
            messagebox.showerror(t("dlg_error_title"), str(exc))

    def _zapamietaj_karte_porownania(self) -> None:
        """Zapisuje, którą kartę Porównania ktoś ogląda, zanim zakładka się przebuduje."""
        karty = getattr(self, "_comparison_notebook", None)
        if karty is None:
            return
        try:
            self._karta_porownania = karty.tab(karty.select(), "text")
        except tk.TclError:
            pass

    def odswiez_karte_porownania(self) -> None:
        """Przelicza i odbudowuje całą zakładkę Porównanie.

        Porównanie wymaga co najmniej dwóch widm. Gdy jest ich mniej, metoda nie
        zostawia poprzedniego wyniku na ekranie: czyści wybór wzorca, zapomina
        tabelę różnic i usuwa zawartość zakładki — inaczej eksport zapisałby dane
        poprzedniego zestawu, pod nazwami plików, których program już nie ma.

        Przy dwóch i więcej buduje notatnik od nowa: macierz odległości SAM,
        tabele parametrów, różnic parami i zestawów, a gdy nagłówki plików coś
        mówią — także warunki pomiaru. Kartę otwartą przed przebudową zapamiętuje
        na wejściu `_zapamietaj_karte_porownania`, żeby po odświeżeniu wrócić tam,
        gdzie użytkownik patrzył.
        """
        self._zapamietaj_karte_porownania()
        records = self._comparison_records()
        if len(records) < 2:
            self._comparison_summary_var.set(t("comparison_min_files"))
            # Bez tego eksport wzorca zapisałby wynik poprzedniego zestawu
            self._reference_df = None
            self._odswiez_dostepnosc_eksportu_wzorca()
            # Lista wzorców odświeżała się dopiero niżej, więc po odznaczeniu
            # widm zostawały w niej nazwy plików, których program już nie miał
            self._sync_reference_choices([])
            self._pokaz_pasek_wzorca(False)
            if self._comparison_body is not None:
                self._comparison_body.destroy()
                self._comparison_body = None
                self._comparison_notebook = None
            # Pole wyboru i przycisk eksportu żyły w karcie, która właśnie
            # przepadła — bez wyzerowania zostałyby wskaźniki na widgety,
            # których w Tk już nie ma, a odwołanie do nich kończy się błędem.
            self._reference_box = None
            self._btn_export_reference = None
            return

        # Przez pamięć podręczną, nie wprost: zakładka odświeża się przy każdym
        # jej otwarciu i przy każdej zmianie wzorca, a wskaźniki oddawania barw
        # kosztują około 100 ms na widmo. Przy 55 pomiarach okno zamierało za
        # każdym razem na pięć sekund.
        metrics = self._metrics_for(records)
        pairwise = build_pairwise_deltas(records, metrics)
        matrix = build_distance_matrix(records, pairwise)

        # Lista wzorców musi nadążać za bieżącym zestawem widm
        self._sync_reference_choices(records)
        self._pokaz_pasek_wzorca(True)

        if pairwise.empty:
            summary_text = t("comparison_no_pairs", n=len(records))
        else:
            top = pairwise.iloc[0]
            summary_text = t(
                "comparison_summary",
                n=len(records),
                p=len(pairwise),
                sam=pairwise["sam_deg"].mean(),
                left=top["sample_left"],
                right=top["sample_right"],
            )
        self._comparison_summary_var.set(summary_text)

        if self._comparison_body is not None:
            self._comparison_body.destroy()
            # Razem z kartami znikają pole wyboru wzorca i przycisk jego
            # eksportu; wskaźniki na nie muszą zniknąć w tej samej chwili,
            # inaczej zostają wskazania na nieistniejące już widgety.
            self._reference_box = None
            self._btn_export_reference = None
        self._comparison_body = ttk.Frame(self._comparison_container)
        self._comparison_body.pack(fill=tk.BOTH, expand=True)

        # Jeden poziom zakładek zamiast dwóch. Wcześniej „Wykresy" krył w sobie
        # kolejny notatnik z „Nałożeniem widm" i „Macierzą SAM", przez co
        # użytkownik przechodził przez trzy poziomy zakładek, żeby zobaczyć wykres.
        main_nb = ttk.Notebook(self._comparison_body)
        main_nb.pack(fill=tk.BOTH, expand=True)
        self._comparison_notebook = main_nb

        heatmap_tab = ttk.Frame(main_nb)
        metrics_tab = ttk.Frame(main_nb)
        pairwise_tab = ttk.Frame(main_nb)
        sets_tab = ttk.Frame(main_nb)
        main_nb.add(heatmap_tab, text=t("tab_comp_matrix"))
        main_nb.add(metrics_tab, text=t("tab_metrics"))
        main_nb.add(pairwise_tab, text=t("tab_pairwise"))
        main_nb.add(sets_tab, text=t("tab_sets"))
        self._fill_sets_tab(sets_tab, metrics)

        # Warunki pomiaru — karta pojawia się tylko wtedy, gdy nagłówki plików
        # cokolwiek o nich mówią. Eksport bez bloku `;status` nie dostaje pustej
        # rubryki, tylko po prostu jednej karty mniej.
        conditions = conditions_from_metrics(metrics)
        if any(c.known for c in conditions):
            conditions_tab = ttk.Frame(main_nb)
            main_nb.add(conditions_tab, text=t("tab_conditions"))
            self._fill_conditions_tab(conditions_tab, conditions, metrics, spectrum_labels(records))

        # Zakładka wzorca pojawia się dopiero po jego wskazaniu
        # Karta jest zawsze, bo mieści wybór wzorca — gdyby pojawiała się
        # dopiero po jego wskazaniu, nie byłoby z czego wybierać.
        reference_label = self.reference_var.get()
        reference_df = None
        if reference_label and reference_label != t("reference_none"):
            labels = spectrum_labels(records)
            if reference_label in labels:
                reference_df = build_reference_deltas(records, metrics, reference_label)
        reference_tab = ttk.Frame(main_nb)
        main_nb.add(reference_tab, text=t("tab_reference"))
        self._fill_reference_tab(reference_tab, reference_df)
        self._reference_df = reference_df
        self._odswiez_dostepnosc_eksportu_wzorca()

        # Wykres: macierz SAM
        # Te same etykiety co w tabelach różnic — dwa pliki „pomiar" z różnych
        # folderów nazywały się w macierzy identycznie
        nazwy_macierzy = spectrum_labels(records)
        wartosci_macierzy = matrix.values
        fig_heat = Figure(figsize=(9, 5.5), dpi=100, layout="constrained")
        # Płótno przed rysowaniem — dopasowanie podpisów mierzy je na rysunku
        canvas_heat = FigureCanvasTkAgg(fig_heat, master=heatmap_tab)
        self._rysuj_macierz_sam(fig_heat, nazwy_macierzy, wartosci_macierzy)
        canvas_heat.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        tb_heat = _PasekWykresu(canvas_heat, heatmap_tab)
        tb_heat.update()
        tb_heat.pack(fill=tk.X)
        # Tak jak nałożenie widm: pismo i liczba podpisów zależą od wymiaru,
        # który znany jest dopiero po rozłożeniu karty
        ostatni_rozmiar_macierzy: list[tuple[float, ...]] = []

        def _po_zmianie_rozmiaru_macierzy(_zdarzenie: object) -> None:
            rozmiar = tuple(round(float(v), 2) for v in fig_heat.get_size_inches())
            if ostatni_rozmiar_macierzy == [rozmiar]:
                return
            ostatni_rozmiar_macierzy[:] = [rozmiar]
            self._rysuj_macierz_sam(fig_heat, nazwy_macierzy, wartosci_macierzy)

        canvas_heat.mpl_connect("resize_event", _po_zmianie_rozmiaru_macierzy)
        # Ten sam gest co w podglądzie i w Analizie. Przy kilkudziesięciu
        # widmach macierz ma kilkaset komórek i bez przybliżenia nie da się
        # odczytać pojedynczej pary
        canvas_heat.mpl_connect("scroll_event", self._zoom_kolkiem)
        canvas_heat.draw_idle()

        # Duv, klasa ANSI i wskaźniki oddawania barw stały dotąd tylko w raporcie
        # i w CSV, a dla białych diod to najważniejsze liczby tej tabeli
        metrics_columns = ("sample", "peak_nm", "peak_value", "integrated", "fwhm", "lux", "cct", "duv", "ansi",
                           "ra", "r9", "rf", "rg", "sp", "ler", "xy", "dom_wl", "purity")
        # Ramka musi powstać przed tabelą i być jej rodzicem. Kiedy tworzyłam
        # tabelę wprost w zakładce, pakowała się obok ramki, nie w niej: pusta
        # ramka zajmowała całą wysokość, paski przewijania zostawały u góry,
        # a tabela lądowała pod spodem, za pustym polem.
        # Wykresy pokazują widma znormalizowane, a tabela wielkości fotometryczne
        # w skali pomiaru — bez tej uwagi zestawienie jednego z drugim wyglądałoby
        # na niezgodność (ta sama nota trafia do raportu)
        if self._current_processing_options().normalize in _NORMALIZACJE[1:]:
            ttk.Label(metrics_tab, text=t("rep_note_normalized"), foreground="#5a6a7a",
                      font=("Segoe UI", 8), wraplength=900, justify="left"
                      ).pack(anchor="w", padx=8, pady=(4, 0))

        metrics_tree_frame = ttk.Frame(metrics_tab)
        metrics_tree_frame.pack(fill=tk.BOTH, expand=True, padx=4, pady=(2, 4))
        metrics_tree = ttk.Treeview(
            metrics_tree_frame, columns=metrics_columns, show="headings", height=16
        )
        metrics_tree.heading("sample", text=t("col_sample"))
        metrics_tree.heading("peak_nm", text=t("col_peak_nm"))
        metrics_tree.heading("peak_value", text=t("col_peak_value"))
        metrics_tree.heading("integrated", text=t("col_integrated"))
        metrics_tree.heading("fwhm", text=t("col_fwhm"))
        metrics_tree.heading("lux", text=t("col_luminance"))
        metrics_tree.heading("cct", text=t("col_cct"))
        metrics_tree.heading("duv", text=t("rep_col_duv"))
        metrics_tree.heading("ansi", text=t("rep_col_ansi"))
        metrics_tree.heading("ra", text=t("rep_col_ra"))
        metrics_tree.heading("r9", text=t("rep_col_r9"))
        metrics_tree.heading("rf", text=t("rep_col_rf"))
        metrics_tree.heading("rg", text=t("rep_col_rg"))
        metrics_tree.heading("sp", text=t("rep_col_sp"))
        metrics_tree.heading("ler", text=t("rep_col_ler"))
        metrics_tree.heading("xy", text=t("col_cie_xy"))
        metrics_tree.heading("dom_wl", text=t("col_dom_wl"))
        metrics_tree.heading("purity", text=t("col_purity"))
        metrics_tree.column("sample", width=155, minwidth=100)
        metrics_tree.column("peak_nm", width=85, anchor="center")
        metrics_tree.column("peak_value", width=110, anchor="center")
        metrics_tree.column("integrated", width=100, anchor="center")
        metrics_tree.column("fwhm", width=80, anchor="center")
        metrics_tree.column("lux", width=105, anchor="center")
        metrics_tree.column("cct", width=90, anchor="center")
        for kolumna in ("duv", "ansi", "ra", "r9", "rf", "rg", "sp", "ler"):
            metrics_tree.column(kolumna, width=80, anchor="center")
        metrics_tree.column("xy", width=110, anchor="center")
        metrics_tree.column("dom_wl", width=80, anchor="center")
        metrics_tree.column("purity", width=90, anchor="center")
        # Nazwy jak w tabeli różnic i na liście plików — sama nazwa pliku dawała
        # dwa identyczne wiersze „pomiar" dla plików z różnych folderów
        etykiety_metryk = dict(zip((str(r.file_path) for r in records), spectrum_labels(records)))
        metrics_scroll_y = ttk.Scrollbar(metrics_tree_frame, orient=tk.VERTICAL, command=metrics_tree.yview)
        metrics_scroll_x = ttk.Scrollbar(metrics_tree_frame, orient=tk.HORIZONTAL, command=metrics_tree.xview)
        metrics_tree.configure(yscrollcommand=metrics_scroll_y.set, xscrollcommand=metrics_scroll_x.set)
        metrics_scroll_y.pack(side=tk.RIGHT, fill=tk.Y)
        metrics_scroll_x.pack(side=tk.BOTTOM, fill=tk.X)
        metrics_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        for metric in metrics:
            xy_text = "-"
            if metric.chroma_valid and metric.chroma_x is not None and metric.chroma_y is not None:
                xy_text = f"{metric.chroma_x:.4f} / {metric.chroma_y:.4f}"
            cct_text = "-"
            if metric.cct_K is not None:
                cct_text = f"{int(round(metric.cct_K))} K" + ("" if metric.cct_valid else "*")
            lux_text = "-" if metric.illuminance_lux is None else f"{metric.illuminance_lux:.2f}"
            if metric.dominant_wavelength_nm is None:
                dom_text = "-"
            elif metric.dominant_wavelength_nm < 0:
                dom_text = f"c{abs(metric.dominant_wavelength_nm):.1f}"
            else:
                dom_text = f"{metric.dominant_wavelength_nm:.1f}"
            pur_text = "-" if metric.purity is None else f"{metric.purity * 100:.1f}"
            ansi_text = ("-" if metric.ansi_nominal_cct_K is None
                         else f"{metric.ansi_nominal_cct_K} K" + ("" if metric.ansi_compliant else " ✗"))
            metrics_tree.insert("", tk.END, values=(
                etykiety_metryk.get(str(metric.file_path), Path(metric.file_path).stem),
                f"{metric.peak_wavelength_nm:.2f}",
                f"{metric.peak_value:.4g}",
                f"{metric.integrated_value:.4g}",
                "-" if metric.fwhm_nm is None else f"{metric.fwhm_nm:.2f}",
                lux_text,
                cct_text,
                "-" if metric.duv is None else f"{metric.duv:.4f}",
                ansi_text,
                # Gwiazdka ta sama co przy CCT: wskaźniki oddawania barw
                # dobierają wzorzec po temperaturze barwowej, więc tracą sens
                # razem z nią — patrz `SpectrumMetrics.rendering_valid`
                *("-" if wartosc is None
                  else f"{wartosc:.1f}" + ("" if metric.rendering_valid else "*")
                  for wartosc in (metric.cri_ra, metric.cri_r9, metric.tm30_rf, metric.tm30_rg)),
                "-" if metric.scotopic_photopic_ratio is None else f"{metric.scotopic_photopic_ratio:.2f}",
                ("-" if metric.luminous_efficacy_lm_per_w is None
                 else f"{metric.luminous_efficacy_lm_per_w:.0f}"),
                xy_text,
                dom_text,
                pur_text,
            ))
        self._dopasuj_kolumny(metrics_tree)

        pair_columns = ("pair", "sam_deg", "nrmse_pct", "rmse", "corr", "peak_delta", "delta_xy", "delta_uv",
                        "delta_cct", "delta_lux")
        # Rodzicem tabeli jest ramka z paskami przewijania — patrz uwaga
        # przy tabeli metryk
        pair_tree_frame = ttk.Frame(pairwise_tab)
        pair_tree_frame.pack(fill=tk.BOTH, expand=True, padx=4, pady=(2, 4))
        pair_tree = ttk.Treeview(
            pair_tree_frame, columns=pair_columns, show="headings", height=16
        )
        pair_tree.heading("pair", text=t("col_pair"))
        pair_tree.heading("sam_deg", text=t("col_sam"))
        pair_tree.heading("nrmse_pct", text=t("col_nrmse"))
        pair_tree.heading("rmse", text=t("col_rmse"))
        pair_tree.heading("corr", text=t("col_corr"))
        pair_tree.heading("peak_delta", text=t("col_delta_peak"))
        pair_tree.heading("delta_xy", text=t("col_delta_xy"))
        pair_tree.heading("delta_uv", text=t("col_delta_uv"))
        pair_tree.heading("delta_cct", text=t("col_delta_cct"))
        pair_tree.heading("delta_lux", text=t("col_delta_lux"))
        pair_tree.column("pair", width=200, minwidth=120)
        pair_tree.column("sam_deg", width=80, anchor="center")
        pair_tree.column("nrmse_pct", width=90, anchor="center")
        pair_tree.column("rmse", width=90, anchor="center")
        pair_tree.column("corr", width=75, anchor="center")
        pair_tree.column("peak_delta", width=90, anchor="center")
        pair_tree.column("delta_xy", width=85, anchor="center")
        pair_tree.column("delta_uv", width=85, anchor="center")
        pair_tree.column("delta_cct", width=90, anchor="center")
        pair_tree.column("delta_lux", width=95, anchor="center")
        pair_scroll_y = ttk.Scrollbar(pair_tree_frame, orient=tk.VERTICAL, command=pair_tree.yview)
        pair_scroll_x = ttk.Scrollbar(pair_tree_frame, orient=tk.HORIZONTAL, command=pair_tree.xview)
        pair_tree.configure(yscrollcommand=pair_scroll_y.set, xscrollcommand=pair_scroll_x.set)
        pair_scroll_y.pack(side=tk.RIGHT, fill=tk.Y)
        pair_scroll_x.pack(side=tk.BOTTOM, fill=tk.X)
        pair_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        def _fmt(val, fmt=".4g"):
            return "-" if (val != val) else format(val, fmt)

        for row in pairwise.itertuples(index=False):
            pair_tree.insert("", tk.END, values=(
                f"{row.sample_left} vs {row.sample_right}",
                ("-" if (row.sam_deg != row.sam_deg) else f"{row.sam_deg:.2f}°"),
                ("-" if (row.nrmse_pct != row.nrmse_pct) else f"{row.nrmse_pct:.1f}%"),
                _fmt(row.rmse, ".4g"),
                _fmt(row.corrcoef, ".4f"),
                _fmt(row.delta_peak_nm, ".2f"),
                _fmt(row.delta_xy, ".5f"),
                _fmt(row.delta_uv, ".5f"),
                _fmt(row.delta_cct_K, ".0f"),
                _fmt(row.delta_illuminance_lux, ".2f"),
            ))
        self._dopasuj_kolumny(pair_tree)

        # Zakładka odświeża się teraz przy każdej zmianie wyboru widm, więc bez
        # tego ktoś oglądający tabelę metryk był po każdym kliknięciu przerzucany
        # na pierwszą kartę
        karta = getattr(self, "_karta_porownania", None)
        if karta:
            for identyfikator in main_nb.tabs():
                if main_nb.tab(identyfikator, "text") == karta:
                    main_nb.select(identyfikator)
                    break

        self._update_status(t("comparison_refreshed"))

    # ------------------------------------------------------------------
    # Mieszanie widm
    # ------------------------------------------------------------------

    def _zbuduj_karte_mieszania(self, rodzic: ttk.Frame) -> None:
        """Karta „Mieszanie": widmo wypadkowe kilku wybranych widm z wagami.

        Składniki wybiera się spośród widm z listy „Wybrane pliki". Pod paskiem
        stoją dwie karty — wykres oraz tabela parametrów. Wykres z tabelą pod
        spodem nie zmieściłby się w niskim oknie: każde dostałoby za mało
        wysokości, żeby cokolwiek z niego odczytać.
        """
        self._mix_nazwy: list[tk.StringVar] = []
        self._mix_wagi: list[tk.StringVar] = []
        self._mix_pola: list[ttk.Combobox] = []
        self._mix_rekordy: dict[str, SpectrumRecord] = {}
        self._mix_stan: dict | None = None
        self._mix_komunikat: str | None = None
        self._mix_zaplanowane: str | None = None
        self._mix_wstrzymaj = False

        pasek = ttk.Frame(rodzic, padding=(8, 5))
        pasek.pack(fill=tk.X)
        # Po dwa pola w rzędzie: trzy składniki obok siebie nie mieściłyby się
        # w panelu przy powiększonym skalowaniu ekranu
        self._mix_uklad = ttk.Frame(pasek)
        self._mix_uklad.pack(fill=tk.X)
        self._mix_komorki: list[ttk.Frame] = []
        for _numer in range(_MIX_START_COMPONENTS):
            self._dodaj_skladnik_mieszanki(przelicz=False)

        brak = t("mix_none")
        rzad_celu = ttk.Frame(pasek)
        rzad_celu.pack(fill=tk.X, pady=(0, 4))
        ttk.Label(rzad_celu, text=t("lbl_mix_target")).pack(side=tk.LEFT)
        self._mix_cel = tk.StringVar(master=self.root, value=brak)
        self._mix_pole_celu = ttk.Combobox(rzad_celu, textvariable=self._mix_cel, values=[brak],
                                           state="readonly", width=_MIX_NAME_WIDTH)
        self._mix_pole_celu.pack(side=tk.LEFT, padx=(4, 0))
        self._mix_cel.trace_add("write", lambda *_: self._zaplanuj_mieszanie())
        # Przycisk w rzędzie pomiaru, a nie we własnym — nie zabiera wysokości wykresowi
        self._mix_dodaj = ttk.Button(rzad_celu, text=t("btn_mix_add"),
                                     command=self._dodaj_skladnik_mieszanki)
        self._mix_dodaj.pack(side=tk.LEFT, padx=(14, 0))

        akcje = ttk.Frame(pasek)
        akcje.pack(fill=tk.X, pady=(2, 0))
        # Zapis pakowany pierwszy, z prawej — przy wąskim panelu ucięte zostałyby
        # wtedy pola po lewej, a nie jedyny sposób wyniesienia wyników z karty.
        # Trzy rodzaje zapisu pod jednym przyciskiem z menu, żeby rząd akcji nie
        # poszerzał minimalnej szerokości okna.
        zapis = ttk.Menubutton(akcje, text=t("btn_mix_save"))
        self._mix_menu_zapisu = tk.Menu(zapis, tearoff=0)
        self._mix_menu_zapisu.add_command(label=t("menu_mix_spectrum"), command=self._zapisz_mieszanke)
        self._mix_menu_zapisu.add_command(label=t("menu_mix_chart"), command=self._zapisz_wykres_mieszanki)
        self._mix_menu_zapisu.add_command(label=t("menu_mix_table"), command=self._zapisz_tabele_mieszanki)
        zapis.configure(menu=self._mix_menu_zapisu)
        zapis.pack(side=tk.RIGHT)
        ttk.Button(akcje, text=t("btn_mix_fit"), command=self._dopasuj_mieszanke).pack(side=tk.LEFT)
        ttk.Label(akcje, text=t("lbl_mix_cct")).pack(side=tk.LEFT, padx=(14, 4))
        self._mix_cct = tk.StringVar(master=self.root, value="4000")
        ttk.Entry(akcje, textvariable=self._mix_cct, width=7).pack(side=tk.LEFT)
        self._btn_mix_cct = ttk.Button(
            akcje, text=t("btn_mix_cct"), command=self._mieszanka_pod_cct)
        self._btn_mix_cct.pack(side=tk.LEFT, padx=(4, 0))
        # Wyjaśnienie obok przycisku, nie w okienku po kliknięciu. Dobór pod
        # temperaturę barwową ma rozwiązanie tylko dla dwóch składników: udziały
        # sumujące się do jedności wyznacza wtedy jedna liczba. Przy trzech
        # i więcej ta sama temperatura wychodzi na nieskończenie wiele sposobów,
        # więc nie ma czego „dobrać". Sam wyszarzony przycisk zostawiałby
        # pytanie, dlaczego nie działa.
        self._mix_cct_info = ttk.Label(akcje, foreground="#777777",
                                       font=("Segoe UI", 8))
        self._mix_cct_info.pack(side=tk.LEFT, padx=(6, 0))
        # Ostrzeżenie o różnych warunkach pomiaru — pokazywane tylko wtedy, gdy
        # jest o czym ostrzegać, żeby nie zabierać wysokości wykresowi
        self._mix_ostrzezenie = ttk.Label(pasek, foreground="#a93226", wraplength=600)
        pasek.bind("<Configure>", lambda zdarzenie: self._mix_ostrzezenie.configure(
            wraplength=max(zdarzenie.width - 24, 200)))

        karty = ttk.Notebook(rodzic)
        karty.pack(fill=tk.BOTH, expand=True)
        karta_wykresu = ttk.Frame(karty)
        karta_tabeli = ttk.Frame(karty)
        karty.add(karta_wykresu, text=t("tab_mix_chart"))
        karty.add(karta_tabeli, text=t("tab_mix_table"))

        self._mix_figura = Figure(figsize=(6.0, 3.0), dpi=100, layout="constrained")
        self._mix_canvas = FigureCanvasTkAgg(self._mix_figura, master=karta_wykresu)
        self._mix_canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        self._mix_zeruj_poprawki = self._polacz_poprawki_po_ulozeniu(self._mix_figura, self._mix_canvas)
        # Legenda i wycinek diagramu zależą od wymiaru rysunku, znanego dopiero
        # po rozłożeniu karty — przy zmianie rozmiaru rysuję od nowa
        ostatni_rozmiar: list[tuple[float, ...]] = []

        def _po_zmianie_rozmiaru(_zdarzenie: object) -> None:
            rozmiar = tuple(round(float(v), 2) for v in self._mix_figura.get_size_inches())
            if ostatni_rozmiar == [rozmiar]:
                return
            ostatni_rozmiar[:] = [rozmiar]
            self._rysuj_mieszanke()

        self._mix_canvas.mpl_connect("resize_event", _po_zmianie_rozmiaru)
        # Widmo mieszanki czyta się tak samo jak każde inne, więc i przybliża
        # tym samym gestem co w podglądzie i w Analizie
        self._mix_canvas.mpl_connect("scroll_event", self._zoom_kolkiem)

        ramka = ttk.Frame(karta_tabeli)
        ramka.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)
        kolumny = ("name", "weight", "lux", "cct", "duv", "ra", "r9", "rf", "rg", "xy", "sam")
        naglowki = (
            t("col_sample"), t("col_mix_weight"), t("col_luminance"), t("col_cct"),
            t("rep_col_duv"), t("rep_col_ra"), t("rep_col_r9"), t("rep_col_rf"),
            t("rep_col_rg"), t("col_cie_xy"), t("col_sam"),
        )
        self._mix_tabela = ttk.Treeview(ramka, columns=kolumny, show="headings", height=5)
        for kolumna, naglowek in zip(kolumny, naglowki):
            self._mix_tabela.heading(kolumna, text=naglowek)
            self._mix_tabela.column(kolumna, width=70, anchor="w" if kolumna == "name" else "center")
        pionowy = ttk.Scrollbar(ramka, orient=tk.VERTICAL, command=self._mix_tabela.yview)
        poziomy = ttk.Scrollbar(ramka, orient=tk.HORIZONTAL, command=self._mix_tabela.xview)
        self._mix_tabela.configure(yscrollcommand=pionowy.set, xscrollcommand=poziomy.set)
        poziomy.pack(side=tk.BOTTOM, fill=tk.X)
        pionowy.pack(side=tk.RIGHT, fill=tk.Y)
        self._mix_tabela.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self._rysuj_mieszanke()

    def _dodaj_skladnik_mieszanki(self, przelicz: bool = True) -> None:
        """Dokłada pole kolejnego składnika mieszanki, najwyżej do `_MIX_MAX_COMPONENTS`.

        Stałe trzy pola nie wystarczały na oprawy z czterema i więcej kanałami
        (RGBW, RGBA, wielokanałowe), a sześć stałych pól zabierałoby wysokość
        wykresowi także przy mieszaniu dwóch widm. Na starcie są dwa, kolejne
        dokłada przycisk, a dodane usuwa się znakiem ✕.
        """
        if len(self._mix_nazwy) >= _MIX_MAX_COMPONENTS:
            return
        brak = t("mix_none")
        komorka = ttk.Frame(self._mix_uklad)
        etykieta = ttk.Label(komorka)
        etykieta.pack(side=tk.LEFT)
        nazwa = tk.StringVar(master=self.root, value=brak)
        pole = ttk.Combobox(komorka, textvariable=nazwa, values=[brak] + list(self._mix_rekordy),
                            state="readonly", width=_MIX_NAME_WIDTH)
        pole.pack(side=tk.LEFT, padx=(4, 4))
        ttk.Label(komorka, text="×").pack(side=tk.LEFT)
        waga = tk.StringVar(master=self.root, value="0.5")
        # Siedem znaków: dopasowana waga „0.5938" przy sześciu chowała się
        # ostatnią cyfrą pod strzałkami pola. Górna granica z dużym zapasem —
        # dopasowanie do pomiaru jaśniejszego niż składniki (inny prąd, inna
        # odległość) daje wagi większe od jedności, a strzałki obcinałyby je
        # do granicy pola.
        ttk.Spinbox(komorka, textvariable=waga, from_=0.0, to=1000.0, increment=0.05,
                    width=7).pack(side=tk.LEFT, padx=(4, 0))
        # Usunąć da się tylko pola dołożone ponad startowe
        if len(self._mix_nazwy) >= _MIX_START_COMPONENTS:
            ttk.Button(komorka, text="✕", width=2, style="Compact.TButton",
                       command=lambda k=komorka: self._usun_skladnik_mieszanki(k),
                       ).pack(side=tk.LEFT, padx=(4, 0))
        nazwa.trace_add("write", lambda *_: self._zaplanuj_mieszanie())
        waga.trace_add("write", lambda *_: self._zaplanuj_mieszanie())
        komorka._etykieta = etykieta  # type: ignore[attr-defined]
        self._mix_nazwy.append(nazwa)
        self._mix_wagi.append(waga)
        self._mix_pola.append(pole)
        self._mix_komorki.append(komorka)
        self._uloz_skladniki_mieszanki()
        if przelicz:
            self._zaplanuj_mieszanie()

    def _usun_skladnik_mieszanki(self, komorka: ttk.Frame) -> None:
        """Usuwa dołożone pole składnika i przelicza mieszankę bez niego."""
        if komorka not in self._mix_komorki:
            return
        indeks = self._mix_komorki.index(komorka)
        for lista in (self._mix_komorki, self._mix_nazwy, self._mix_wagi, self._mix_pola):
            lista.pop(indeks)
        komorka.destroy()
        self._uloz_skladniki_mieszanki()
        self._przelicz_mieszanke()

    def _odswiez_dostepnosc_doboru_cct(self) -> None:
        """Dobór wag pod temperaturę barwową czynny tylko dla dwóch składników.

        Dla dwóch udziały sumujące się do jedności wyznacza jedna liczba, więc
        rozwiązanie jest jedno. Przy trzech i więcej tę samą temperaturę daje
        nieskończenie wiele kombinacji i nie ma czego wyznaczać. Obok przycisku
        stoi wtedy wyjaśnienie — bez niego wyszarzenie byłoby zagadką.
        """
        przycisk = getattr(self, "_btn_mix_cct", None)
        if przycisk is None:
            return
        dwa = len(getattr(self, "_mix_komorki", [])) == 2
        przycisk.state(["!disabled"] if dwa else ["disabled"])
        wyjasnienie = getattr(self, "_mix_cct_info", None)
        if wyjasnienie is not None:
            wyjasnienie.configure(text="" if dwa else t("hint_mix_cct_two_only"))

    def _uloz_skladniki_mieszanki(self) -> None:
        """Pola składników po dwa w rzędzie, z numerami po kolei — także po usunięciu środkowego."""
        for numer, komorka in enumerate(self._mix_komorki):
            wiersz, kolumna = divmod(numer, 2)
            komorka.grid(row=wiersz, column=kolumna, sticky="w", padx=(0, 14), pady=(0, 4))
            komorka._etykieta.configure(text=t("lbl_mix_component", n=numer + 1))  # type: ignore[attr-defined]
        przycisk = getattr(self, "_mix_dodaj", None)
        if przycisk is not None:
            przycisk.state(["disabled"] if len(self._mix_komorki) >= _MIX_MAX_COMPONENTS else ["!disabled"])
        self._odswiez_dostepnosc_doboru_cct()

    def _polacz_poprawki_po_ulozeniu(self, figura, canvas) -> Callable[[], None]:
        """Poprawki na ułożonym rysunku przy każdym jego narysowaniu — patrz `_dopracuj_po_ulozeniu`.

        Zwraca funkcję zerującą licznik poprawek. Trzeba ją wołać za każdym
        razem, gdy rysunek powstaje od nowa: bez tego po trzech poprawkach
        poprzedniego rysunku następny nie dostawał żadnej i tytuł diagramu
        chromatyczności zostawał ucięty.
        """
        licznik = [0]

        def po_narysowaniu(zdarzenie) -> None:
            if licznik[0] >= _NAJWIECEJ_POPRAWEK:
                licznik[0] = 0
                return
            if self._dopracuj_po_ulozeniu(figura, zdarzenie.renderer):
                licznik[0] += 1
                self._przerysuj_po_rysowaniu(canvas)
            else:
                licznik[0] = 0

        def zeruj() -> None:
            licznik[0] = 0

        canvas.mpl_connect("draw_event", po_narysowaniu)
        return zeruj

    @staticmethod
    def _przerysuj_po_rysowaniu(canvas) -> None:
        """Zamawia ponowne narysowanie płótna z wnętrza trwającego rysowania.

        `draw_idle` wołane w trakcie rysowania zamówionego wcześniej przez
        `draw_idle` nic nie robi: płótno Tk zeruje znacznik czekającego
        rysowania dopiero po jego zakończeniu, więc uznaje nowe zamówienie za
        zdublowane. Poprawki po ułożeniu zmieniały wtedy rysunek, ale na ekranie
        zostawał stary — z uciętym tytułem — aż do następnego odświeżenia.
        Zamówienie odkładam więc na chwilę po zakończeniu bieżącego rysowania.
        """
        canvas.get_tk_widget().after_idle(canvas.draw_idle)

    def _odswiez_widoczne_mieszanie(self) -> None:
        """Przelicza kartę Mieszanie, gdy jest otwarta — składniki nadążają za wyborem widm."""
        try:
            otwarta = self.plot_notebook.index(self.plot_notebook.select()) == 3
        except (AttributeError, tk.TclError):
            return
        if otwarta:
            self.odswiez_karte_mieszania()

    def odswiez_karte_mieszania(self) -> None:
        """Lista składników nadąża za listą „Wybrane pliki", a mieszanka przelicza się od nowa.

        Wybór, którego nie ma już na liście, wraca do „(brak)". Gdy żadne pole
        nie ma składnika, podsuwam dwa pierwsze widma, żeby karta od razu coś
        pokazywała — także po odznaczeniu i ponownym wybraniu widm. Podsuwane
        tylko przy pierwszym otwarciu, zostawały wtedy puste i karta pokazywała
        samą podpowiedź.
        """
        if not hasattr(self, "_mix_pola"):
            return
        rekordy = self._current_plot_records()
        etykiety = spectrum_labels(rekordy)
        self._mix_rekordy = dict(zip(etykiety, rekordy))
        brak = t("mix_none")
        wartosci = [brak] + etykiety
        self._mix_wstrzymaj = True
        try:
            for pole, nazwa in zip(self._mix_pola, self._mix_nazwy):
                pole.configure(values=wartosci)
                if nazwa.get() not in self._mix_rekordy:
                    nazwa.set(brak)
            self._mix_pole_celu.configure(values=wartosci)
            if self._mix_cel.get() not in self._mix_rekordy:
                self._mix_cel.set(brak)
            if len(etykiety) >= 2 and all(nazwa.get() == brak for nazwa in self._mix_nazwy):
                for nazwa, etykieta in zip(self._mix_nazwy, etykiety[:2]):
                    nazwa.set(etykieta)
        finally:
            self._mix_wstrzymaj = False
        self._przelicz_mieszanke()

    def _zaplanuj_mieszanie(self) -> None:
        """Przeliczenie po krótkiej przerwie.

        Strzałki pola wagi zmieniają ją raz za razem, a każde przeliczenie liczy
        od nowa wskaźniki oddawania barw mieszanki. Liczę więc dopiero wtedy,
        gdy wartość na chwilę się zatrzyma.
        """
        if self._mix_wstrzymaj or not hasattr(self, "_mix_figura"):
            return
        if self._mix_zaplanowane is not None:
            self.root.after_cancel(self._mix_zaplanowane)
        self._mix_zaplanowane = self.root.after(150, self._przelicz_mieszanke)

    def _wybrane_do_mieszania(self) -> tuple[list[SpectrumRecord], list[float], list[str]]:
        """Składniki wybrane w polach: widma, wagi i nazwy. Waga, która nie jest liczbą, to błąd."""
        rekordy: list[SpectrumRecord] = []
        wagi: list[float] = []
        nazwy: list[str] = []
        for nazwa, waga in zip(self._mix_nazwy, self._mix_wagi):
            rekord = self._mix_rekordy.get(nazwa.get())
            if rekord is None:
                continue
            try:
                wartosc = float(waga.get().strip().replace(",", "."))
            except ValueError:
                raise ValueError(t("err_mix_weights")) from None
            rekordy.append(rekord)
            wagi.append(wartosc)
            nazwy.append(nazwa.get())
        return rekordy, wagi, nazwy

    def _przelicz_mieszanke(self) -> None:
        """Mieszanka i jej parametry od nowa — po zmianie składnika, wagi albo pomiaru."""
        if self._mix_zaplanowane is not None:
            self.root.after_cancel(self._mix_zaplanowane)
            self._mix_zaplanowane = None
        stan = None
        komunikat = None
        cel = self._mix_rekordy.get(self._mix_cel.get())
        try:
            rekordy, wagi, nazwy = self._wybrane_do_mieszania()
            if rekordy:
                mieszanka = mix_spectra(rekordy, wagi, nazwy)
                stan = {
                    "rekordy": rekordy, "wagi": wagi, "nazwy": nazwy,
                    "mieszanka": mieszanka,
                    "metryki": self._metrics_for(rekordy),
                    "metryki_mieszanki": compute_metrics(mieszanka),
                    "cel": cel, "nazwa_celu": self._mix_cel.get(),
                    "metryki_celu": self._metrics_for([cel])[0] if cel is not None else None,
                }
        except ValueError as exc:
            komunikat = str(exc)
        self._mix_stan = stan
        self._mix_komunikat = komunikat
        self._rysuj_mieszanke()
        self._wypelnij_tabele_mieszanki()
        self._pokaz_ostrzezenie_mieszanki()

    def _pokaz_ostrzezenie_mieszanki(self) -> None:
        """Ostrzeżenie, gdy składniki i pomiar zmierzono po różnych kalibracjach albo różnymi przyrządami.

        Wagi mieszanki i jej porównanie z pomiarem opierają się na wartościach
        bezwzględnych, a te zależą od kalibracji. W zestawie 2 część pomiarów ma
        kalibrację z 2022-07-21, a część z 2023-07-09 (np. K-VHE30-0960 i K-VHE27-0960).
        Mieszanie takich widm porównuje przy okazji dwie kalibracje, czego z samych
        liczb nie widać. Karta Warunki pomiaru mówi o tym przy porównaniu — tu
        mówię to przy mieszaniu.
        """
        stan = self._mix_stan
        tekst = ""
        if stan is not None:
            metryki = list(stan["metryki"])
            if stan["metryki_celu"] is not None:
                metryki.append(stan["metryki_celu"])
            kalibracje = sorted({m.calibrated_at[:10] for m in metryki if m.calibrated_at})
            przyrzady = sorted({m.device_serial for m in metryki if m.device_serial})
            if len(przyrzady) > 1:
                tekst = t("mix_warn_device", serials=", ".join(przyrzady))
            elif len(kalibracje) > 1:
                tekst = t("mix_warn_calibration", dates=", ".join(kalibracje))
        self._mix_ostrzezenie.configure(text=tekst)
        if tekst and not self._mix_ostrzezenie.winfo_manager():
            self._mix_ostrzezenie.pack(fill=tk.X, pady=(4, 0))
        elif not tekst and self._mix_ostrzezenie.winfo_manager():
            self._mix_ostrzezenie.pack_forget()

    def _rysuj_mieszanke(self) -> None:
        """Rysunek karty Mieszanie od nowa — mieszanka albo podpowiedź, co wybrać."""
        figura = self._mix_figura
        figura.clear()
        self._mix_zeruj_poprawki()
        figura.patch.set_facecolor(self._chart_bg_color.get())
        if self._mix_stan is None:
            ax = figura.add_subplot(111)
            ax.set_axis_off()
            napis = ax.text(0.5, 0.5, self._mix_komunikat or t("mix_hint"), ha="center", va="center",
                            transform=ax.transAxes, color="#7a8a9a", fontsize=_fs(9), wrap=True)
            napis.set_in_layout(False)
        else:
            self._narysuj_mieszanke(figura, self._mix_stan)
        self._mix_canvas.draw_idle()

    def _narysuj_mieszanke(self, figura, stan: dict) -> None:
        """Widma składników (już z wagami), mieszanka i pomiar oraz ich punkty na diagramie CIE.

        Rysuje na podanym rysunku: tym z okna albo osobnym, w rozmiarze
        zapisywanego obrazka.
        """
        # Kolor tła z zakładki Ustawień, tak samo jak w podglądzie, miniaturach
        # i Analizie. Wcześniej rysunek Mieszania był zawsze biały, choć
        # dokumentacja obiecuje, że kolor tła działa na każdym wykresie.
        tlo = self._chart_bg_color.get()
        figura.patch.set_facecolor(tlo)
        ciasno = float(figura.get_size_inches()[1]) < _TIGHT_CHART_INCHES
        pismo = _fs(7 if ciasno else 8.5)
        siatka = figura.add_gridspec(1, 2, width_ratios=(1.7, 1.0))
        ax_widma = figura.add_subplot(siatka[0, 0])
        ax_cie = figura.add_subplot(siatka[0, 1])
        rekordy, wagi, nazwy = stan["rekordy"], stan["wagi"], stan["nazwy"]
        kolory = [self._get_style(str(r.file_path), i, len(rekordy), False)[0]
                  for i, r in enumerate(rekordy)]

        # Składniki rysuję już pomnożone przez wagi — widać wtedy, z czego
        # złożyła się mieszanka, a nie tylko, jak wyglądały pomiary
        for rekord, waga, nazwa, kolor in zip(rekordy, wagi, nazwy, kolory):
            ax_widma.plot(rekord.wavelength_nm, waga * rekord.value, color=kolor, linewidth=1.0,
                          linestyle="--", alpha=0.9, label=f"{waga:.3g}×{nazwa}")
        mieszanka = stan["mieszanka"]
        ax_widma.plot(mieszanka.wavelength_nm, mieszanka.value, color="#222222", linewidth=1.8,
                      label=t("legend_mix"))
        cel = stan["cel"]
        if cel is not None:
            ax_widma.plot(cel.wavelength_nm, cel.value, color="#8a8a8a", linewidth=1.4, linestyle=":",
                          label=t("legend_mix_target", name=stan["nazwa_celu"]))
        ax_widma.set_title(t("mix_title_spectra"), fontsize=_fs(9.5), fontweight="bold",
                           color="#2c3e50", pad=6, loc="left")
        ax_widma.set_xlabel(t("axis_wavelength"), fontsize=pismo)
        ax_widma.set_ylabel(self._opis_osi_y(ax_widma, _y_axis_label(r.unit for r in rekordy), ciasno),
                            fontsize=pismo)
        ax_widma.tick_params(labelsize=pismo - 1)
        ax_widma.set_facecolor(tlo)
        ax_widma.grid(True, alpha=0.2)
        # Przełącznik „Pokaż siatkę" obowiązuje też tutaj — rysunek Mieszania
        # miał ją wpisaną na stałe i jako jedyny nie reagował na ustawienie
        self._zastosuj_siatke(ax_widma)
        # Oś pozioma jest tu długością fali, więc skala i zakres osi znaczą
        # dokładnie to, co w podglądzie. Typu wykresu (punktowy) celowo nie
        # stosuję: na tym rysunku rodzaj linii niesie treść — składniki są
        # kreskowane, mieszanka gruba ciągła, wskazany pomiar kropkowany —
        # a punkty zatarłyby, co jest czym.
        self._zastosuj_skale_y(ax_widma, [stan["mieszanka"], *rekordy])
        self._zastosuj_zakres_osi(ax_widma, zglos_bledy=False)
        # Pas barw widmowych na końcu, gdy zakresy osi są już ustalone — inaczej
        # pokryłby inny obszar niż sam wykres. Przełącznik obowiązuje tu tak samo
        # jak w podglądzie, bo oś pozioma jest długością fali
        if self.spectral_background.get():
            _draw_spectral_background(ax_widma)
        # Skrót liczony z samych nazw widm, razem z nazwą pomiaru. Liczony z całych
        # podpisów („0.594×Oprawa-27-0480", „Mieszanka") nie znajdował wspólnego
        # początku, legenda nie mieściła się w żadnej postaci i znikała — a bez
        # niej nie widać, która linia jest mieszanką, a która pomiarem.
        uchwyty, etykiety = ax_widma.get_legend_handles_labels()
        krotkie_nazwy = self._short_sample_names(
            list(nazwy) + ([stan["nazwa_celu"]] if cel is not None else []), True)
        krotkie = [f"{waga:.3g}×{nazwa}" for waga, nazwa in zip(wagi, krotkie_nazwy)]
        krotkie.append(t("legend_mix"))
        if cel is not None:
            krotkie.append(t("legend_mix_target", name=krotkie_nazwy[-1]))
        self._legenda_nad_widmami(ax_widma, uchwyty, etykiety, krotkie)

        _draw_cie1931_background(ax_cie, with_labels=False,
                                 colours=self.spectral_background.get())
        punkty: list[tuple[float, float]] = []
        for metryki, kolor in zip(stan["metryki"], kolory):
            if metryki.chroma_valid:
                ax_cie.scatter([metryki.chroma_x], [metryki.chroma_y], color=kolor, s=36,
                               edgecolors="white", linewidths=0.8, zorder=5)
                punkty.append((metryki.chroma_x, metryki.chroma_y))
        # Mieszanka leży zawsze na odcinku między dwoma składnikami, a przy trzech
        # wewnątrz ich trójkąta. Obrys pokazuje, dokąd tymi źródłami da się dojść.
        if len(punkty) >= 2:
            obrys = punkty + ([punkty[0]] if len(punkty) > 2 else [])
            ax_cie.plot([p[0] for p in obrys], [p[1] for p in obrys], color="#888888",
                        linewidth=0.9, linestyle=":", zorder=4)
        wszystkie = list(punkty)
        m_mieszanki = stan["metryki_mieszanki"]
        if m_mieszanki.chroma_valid:
            ax_cie.scatter([m_mieszanki.chroma_x], [m_mieszanki.chroma_y], marker="*", s=130,
                           color="#222222", zorder=6)
            wszystkie.append((m_mieszanki.chroma_x, m_mieszanki.chroma_y))
        m_celu = stan["metryki_celu"]
        if m_celu is not None and m_celu.chroma_valid:
            ax_cie.scatter([m_celu.chroma_x], [m_celu.chroma_y], marker="D", s=40, facecolors="none",
                           edgecolors="#555555", linewidths=1.2, zorder=6)
            wszystkie.append((m_celu.chroma_x, m_celu.chroma_y))
        wycinek = None
        if wszystkie:
            # Białe diody leżą na diagramie tuż obok siebie i na całej podkowie
            # zlałyby się w jedną kropkę — pokazuję okolicę punktów
            xs = [p[0] for p in wszystkie]
            ys = [p[1] for p in wszystkie]
            polowa = max(max(xs) - min(xs), max(ys) - min(ys), _MIX_CIE_MIN_SPAN) * 0.8
            srodek_x, srodek_y = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
            ax_cie.set_xlim(srodek_x - polowa, srodek_x + polowa)
            ax_cie.set_ylim(srodek_y - polowa, srodek_y + polowa)
            # Opisy tła (punkty bieli D65 i E) mają stałe miejsca na diagramie.
            # Leżące poza pokazanym wycinkiem matplotlib i tak rysował — obok pola
            # wykresu, na liczbach osi — więc zostawiam tylko te z wycinka, i to
            # z marginesem: „E" tuż przy krawędzi wchodziło na liczbę 0.35.
            margines = polowa * 0.25
            x0, x1 = srodek_x - polowa + margines, srodek_x + polowa - margines
            y0, y1 = srodek_y - polowa + margines, srodek_y + polowa - margines
            for napis in list(ax_cie.texts):
                if hasattr(napis, "xy") and getattr(napis, "xycoords", "data") == "data":
                    px, py = napis.xy
                elif napis.get_transform() == ax_cie.transData:
                    px, py = napis.get_position()
                else:
                    continue
                if not (x0 <= px <= x1 and y0 <= py <= y1):
                    napis.remove()
            wycinek = ((srodek_x, srodek_y, polowa), (x0, x1, y0, y1))
        ax_cie.set_aspect("equal", adjustable="box")
        ax_cie.set_title(t("chart_cie1931"), fontsize=_fs(9.5), fontweight="bold", color="#2c3e50",
                         pad=6, loc="left")
        ax_cie.tick_params(labelsize=pismo - 1)
        ax_cie.locator_params(nbins=4)
        # Opisy wycinka dopiero po ustaleniu kształtu pola: przy równych skalach
        # pole kurczy się, a klucz o stałej wielkości w pikselach zajmuje go więcej,
        # więc zmierzony wcześniej wolny róg przestawał być wolny
        if wycinek is not None:
            self._opisz_wycinek_cie(ax_cie, *wycinek, pismo,
                                    m_celu is not None and m_celu.chroma_valid)

    @staticmethod
    def _opisz_wycinek_cie(ax, wycinek: tuple[float, float, float],
                           wnetrze: tuple[float, float, float, float],
                           pismo: float, z_pomiarem: bool) -> None:
        """Opisy przybliżonego diagramu CIE: gdzie leży wycinek, jakie to temperatury, co znaczą znaczniki.

        Przybliżenie jest konieczne — białe diody na całym diagramie zlewają się
        w jedną kropkę — ale samo w sobie nic nie mówiło: nie było widać, gdzie
        na diagramie leży wycinek, pomarańczowa krzywa z rombami nie miała
        temperatur, a kółko, gwiazdka i romb nie były objaśnione.
        """
        from matplotlib.lines import Line2D

        srodek_x, srodek_y, polowa = wycinek
        x0, x1, y0, y1 = wnetrze
        for temperatura in _PLANCKIAN_LABELLED:
            punkt = _planckian_xy(temperatura)
            if punkt is not None and x0 <= punkt[0] <= x1 and y0 <= punkt[1] <= y1:
                ax.annotate(f"{temperatura} K", punkt, xytext=(0, -6), textcoords="offset points",
                            ha="center", va="top", fontsize=pismo - 1.5, color=_barwa("cie_planck_label"), zorder=5)

        # Mały cały diagram w lewym górnym rogu — tam białe źródła nie leżą:
        # układają się wzdłuż krzywej Plancka, od lewego dołu do prawej góry
        podglad = ax.inset_axes((0.02, 0.68, 0.30, 0.30))
        _draw_cie1931_background(podglad, with_labels=False, label_scale=0.35)
        for napis in list(podglad.texts):
            napis.remove()
        podglad.set_xlim(*_CIE1931_XLIM)
        podglad.set_ylim(*_CIE1931_YLIM)
        podglad.set_aspect("equal", adjustable="box")
        podglad.set_xticks([])
        podglad.set_yticks([])
        podglad.set_facecolor("#ffffff")
        for bok in podglad.spines.values():
            bok.set_edgecolor("#b0b8c0")
            bok.set_linewidth(0.6)
        podglad.add_patch(Rectangle(
            (srodek_x - polowa, srodek_y - polowa), 2 * polowa, 2 * polowa,
            fill=False, edgecolor=_barwa("focus"), linewidth=0.9, zorder=10,
        ))

        klucz = [
            Line2D([], [], linestyle="none", marker="o", markersize=4.5, color=_barwa("neutral_dark"),
                   label=t("legend_mix_component")),
            Line2D([], [], linestyle="none", marker="*", markersize=7, color="#222222",
                   label=t("legend_mix")),
        ]
        if z_pomiarem:
            klucz.append(Line2D([], [], linestyle="none", marker="D", markersize=4.5,
                                markerfacecolor="none", markeredgecolor="#555555",
                                label=t("legend_mix_target_short")))
        # Klucz w rogu, w którym nie zasłoni punktów ani małego diagramu. Na
        # obrazku 7,7 cm postawiony w prawym dolnym rogu przykrywał gwiazdkę
        # mieszanki i romb pomiaru — gdy żaden róg nie jest wolny, klucza nie ma.
        rysownik = _renderer_for(ax)
        for miejsce in ("lower right", "upper right", "lower left"):
            legenda = ax.legend(handles=klucz, loc=miejsce, fontsize=max(pismo - 2, 5.5),
                                framealpha=0.9, edgecolor="#dddddd", borderpad=0.3,
                                labelspacing=0.2, handletextpad=0.3, handlelength=1.0)
            legenda.set_in_layout(False)
            if rysownik is None:
                return
            obrys = legenda.get_window_extent(rysownik).expanded(1.0, 1.0).padded(4)
            punkty = [
                punkt
                for zbior in ax.collections if len(zbior.get_offsets())
                for punkt in ax.transData.transform(zbior.get_offsets())
            ]
            zaslania = any(obrys.contains(x, y) for x, y in punkty)
            if not zaslania and not obrys.overlaps(podglad.get_window_extent(rysownik)):
                return
            legenda.remove()

    def _legenda_nad_widmami(self, ax, uchwyty: list, pelne: list[str], krotkie: list[str]) -> None:
        """Legenda w dwóch kolumnach nad widmami, z miejscem zrobionym nad najwyższym punktem.

        Białe diody mają szczyt i przy pompie niebieskiej, i przy luminoforze,
        więc legenda postawiona w którymkolwiek rogu stała na piku — po doborze
        wag pod 4000 K przykrywała szczyt przy 455 nm w całości. W dwóch kolumnach
        jest o połowę niższa, a zakres osi rośnie tak, żeby zmieściła się nad
        danymi. Gdy nie mieści się w szerokości pola albo zajęłaby prawie pół
        wykresu, idzie pod oba wykresy — patrz `_legenda_pod_wykresami`.
        """
        rysownik = _renderer_for(ax)
        legenda = None
        for podpisy, pismo in ((pelne, 7.5), (krotkie, 7.0), (krotkie, 6.0)):
            legenda = ax.legend(uchwyty, podpisy, loc="upper center", ncols=2, fontsize=_fs(pismo),
                                framealpha=0.9, edgecolor="#dddddd", borderpad=0.3,
                                labelspacing=0.2, columnspacing=1.0, handlelength=1.6,
                                handletextpad=0.4)
            legenda.set_in_layout(False)
            if rysownik is None:
                return
            if legenda.get_window_extent(rysownik).width <= ax.get_window_extent(rysownik).width * 0.98:
                break
            legenda.remove()
            legenda = None
        if legenda is not None:
            udzial = (legenda.get_window_extent(rysownik).height
                      / max(ax.get_window_extent(rysownik).height, 1.0))
            if udzial <= 0.45:
                dol, _gora = ax.get_ylim()
                najwyzej = max(float(np.nanmax(linia.get_ydata())) for linia in ax.get_lines())
                ax.set_ylim(dol, dol + (najwyzej - dol) / (1.0 - udzial - 0.06))
                return
            legenda.remove()
        self._legenda_pod_wykresami(ax.figure, uchwyty, krotkie)

    @staticmethod
    def _legenda_pod_wykresami(figura, uchwyty: list, podpisy: list[str]) -> None:
        """Legenda pod oboma wykresami, na całą szerokość rysunku.

        Na obrazku 7,7 × 6 cm pole widm ma około półtora cala szerokości i dwie
        kolumny wpisów nie mieściły się w nim w żadnym piśmie — legenda znikała,
        a bez niej nie wiadomo, która linia jest mieszanką, a która pomiarem.
        Pod wykresami jest cała szerokość rysunku. Próbuję od trzech kolumn;
        jedna zostaje nawet wtedy, gdy wystaje, bo brak legendy jest gorszy.
        """
        for kolumny in range(min(3, len(podpisy)), 0, -1):
            legenda = figura.legend(uchwyty, podpisy, loc="outside lower center", ncols=kolumny,
                                    fontsize=_fs(6.5), frameon=False, borderpad=0.2, labelspacing=0.2,
                                    columnspacing=1.0, handlelength=1.6, handletextpad=0.4)
            rysownik = _renderer_for(figura.axes[0])
            if (kolumny == 1 or rysownik is None
                    or legenda.get_window_extent(rysownik).width <= figura.bbox.width * 0.98):
                return
            legenda.remove()

    def _wypelnij_tabele_mieszanki(self) -> None:
        """Parametry składników, mieszanki i pomiaru, z kątem spektralnym do pomiaru."""
        drzewo = self._mix_tabela
        drzewo.delete(*drzewo.get_children())
        stan = self._mix_stan
        if stan is None:
            return
        cel = stan["cel"]

        def liczba(wartosc: float | None, wzor: str) -> str:
            return "–" if wartosc is None else format(wartosc, wzor)

        def oddawanie(wartosc: float | None, metryka) -> str:
            """Wskaźnik oddawania barw; gwiazdka, gdy wzorzec do porównania nie istnieje.

            Mieszanka może wyjść barwą daleko od bieli — wtedy Ra i Rf nie są
            zdefiniowane, tak samo jak temperatura barwowa obok nich.
            """
            tekst = liczba(wartosc, ".1f")
            if wartosc is None or metryka.rendering_valid:
                return tekst
            return tekst + " *"

        wiersze = [
            (nazwa, f"{waga:g}", rekord, metryki, False)
            for nazwa, waga, rekord, metryki in zip(stan["nazwy"], stan["wagi"],
                                                    stan["rekordy"], stan["metryki"])
        ]
        wiersze.append((t("legend_mix"), "", stan["mieszanka"], stan["metryki_mieszanki"], False))
        if cel is not None:
            wiersze.append((t("legend_mix_target", name=stan["nazwa_celu"]), "", cel,
                            stan["metryki_celu"], True))

        for nazwa, waga, rekord, m, to_pomiar in wiersze:
            cct = liczba(m.cct_K, ".0f")
            if m.cct_K is not None and not m.cct_valid:
                cct += " *"
            xy = f"{m.chroma_x:.4f} / {m.chroma_y:.4f}" if m.chroma_valid else "–"
            sam = "–"
            if cel is not None and not to_pomiar:
                try:
                    kat = spectral_angle_between(rekord, cel)
                    sam = f"{kat:.2f}" if np.isfinite(kat) else "–"
                except ValueError:
                    pass
            drzewo.insert("", tk.END, values=(
                nazwa, waga, liczba(m.illuminance_lux, ".1f"), cct, liczba(m.duv, ".4f"),
                oddawanie(m.cri_ra, m), oddawanie(m.cri_r9, m), oddawanie(m.tm30_rf, m),
                oddawanie(m.tm30_rg, m), xy, sam,
            ))
        self._dopasuj_kolumny(drzewo)

    def _ustaw_wagi_mieszanki(self, wagi: list[float]) -> None:
        """Wpisuje wagi w pola wybranych składników, po kolei, i przelicza mieszankę raz."""
        kolejne = iter(wagi)
        self._mix_wstrzymaj = True
        try:
            for nazwa, waga in zip(self._mix_nazwy, self._mix_wagi):
                if nazwa.get() in self._mix_rekordy:
                    waga.set(f"{next(kolejne, 0.0):.4g}")
        finally:
            self._mix_wstrzymaj = False
        self._przelicz_mieszanke()

    def _skladniki_mieszanki(self) -> tuple[list[SpectrumRecord], list[str]]:
        """Widma wybrane w polach składników, niezależnie od wpisanych wag."""
        wybrane = [(nazwa.get(), self._mix_rekordy[nazwa.get()])
                   for nazwa in self._mix_nazwy if nazwa.get() in self._mix_rekordy]
        return [rekord for _, rekord in wybrane], [nazwa for nazwa, _ in wybrane]

    def _dopasuj_mieszanke(self) -> None:
        """Wagi, przy których mieszanka najwierniej odtwarza wybrany pomiar."""
        cel = self._mix_rekordy.get(self._mix_cel.get())
        if cel is None:
            messagebox.showwarning(t("dlg_mix_title"), t("dlg_mix_need_target"))
            return
        rekordy, nazwy = self._skladniki_mieszanki()
        if not rekordy:
            messagebox.showwarning(t("dlg_mix_title"), t("mix_hint"))
            return
        try:
            wynik = fit_weights(rekordy, cel, nazwy)
        except ValueError as exc:
            messagebox.showwarning(t("dlg_mix_title"), str(exc))
            return
        self._ustaw_wagi_mieszanki(wynik.weights)
        self._update_status(t("status_mix_fit", recipe=wynik.mixture.sample_name,
                              sam=f"{wynik.sam_deg:.2f}"))

    def _mieszanka_pod_cct(self) -> None:
        """Udziały dwóch składników, przy których mieszanka ma wpisaną temperaturę barwową."""
        rekordy, nazwy = self._skladniki_mieszanki()
        if len(rekordy) != 2:
            messagebox.showwarning(t("dlg_mix_title"), t("dlg_mix_need_two"))
            return
        try:
            docelowa = float(self._mix_cct.get().strip().replace(",", "."))
        except ValueError:
            docelowa = -1.0
        if not docelowa > 0:
            messagebox.showwarning(t("dlg_mix_title"), t("dlg_mix_bad_cct"))
            return
        try:
            udzialy, mieszanka, cct = weights_for_cct(rekordy[0], rekordy[1], docelowa, nazwy)
        except ValueError as exc:
            messagebox.showwarning(t("dlg_mix_title"), str(exc))
            return
        self._ustaw_wagi_mieszanki(udzialy)
        # Temperatura barwowa opisuje barwę tylko blisko krzywej Plancka. Mieszanka
        # dwóch diod leży na odcinku między nimi, a nie na krzywej — przy 4000 K
        # z diod 2700 i 5000 K Duv wyszło −0,0058, tuż przy granicy. Poza nią
        # trafienie w zadaną liczbę kelwinów nie znaczy, że barwa jest „4000 K".
        metryki = self._mix_stan["metryki_mieszanki"] if self._mix_stan else None
        if metryki is not None and metryki.duv is not None and abs(metryki.duv) > _GRANICA_DUV:
            self._update_status(t("status_mix_cct_offlocus", recipe=mieszanka.sample_name,
                                  cct=f"{cct:.0f}", duv=f"{metryki.duv:+.4f}"))
        else:
            self._update_status(t("status_mix_cct", recipe=mieszanka.sample_name, cct=f"{cct:.0f}"))

    def _zapisz_mieszanke(self) -> None:
        """Zapisuje mieszankę do pliku, który program wczyta jak zwykły pomiar."""
        stan = self._mix_stan
        if stan is None:
            messagebox.showwarning(t("dlg_mix_title"), self._mix_komunikat or t("mix_hint"))
            return
        sciezka = filedialog.asksaveasfilename(
            title=t("btn_mix_export"),
            defaultextension=".txt",
            filetypes=[("TXT", "*.txt"), (t("dlg_filetype_all"), "*.*")],
            initialfile=f"{t('mix_filename')}.txt",
        )
        if not sciezka:
            return
        try:
            Path(sciezka).write_text(mixture_to_text(stan["mieszanka"]), encoding="utf-8")
        except OSError as exc:
            messagebox.showerror(t("dlg_mix_title"), str(exc))
            return
        self.log(t("log_mix_saved", path=sciezka))

    def _zapisz_wykres_mieszanki(self) -> None:
        """Zapisuje wykres karty Mieszanie do PNG albo PDF — tak jak w oknie albo w wybranym rozmiarze."""
        if self._mix_stan is None:
            messagebox.showwarning(t("dlg_mix_title"), self._mix_komunikat or t("mix_hint"))
            return
        # To samo okno rozmiaru i ten sam zapamiętany wybór co przy wykresie
        # z zakładki Analiza — rysunki do jednej pracy mają wychodzić jednakowe
        self._tytuly_z_okna = None
        self._wyglad_z_okna = None
        wybor = self._zapytaj_o_rozmiar_obrazka(
            tytul=t("dlg_image_size_title_export"),
            podpowiedz=t("dlg_image_size_hint_export"),
            pierwszy_klucz=_rozmiary.SCREEN_KEY,
            wybrany_klucz=self._rozmiar_eksportu_klucz,
            wlasny=self._rozmiar_eksportu_wlasny,
            przycisk=t("btn_next"),
            tytuly=[t("mix_title_spectra"), t("chart_cie1931")],
            wyglad=dict(self._wyglad_obrazka),
        )
        if wybor is None:
            return
        self._rozmiar_eksportu_klucz, self._rozmiar_eksportu_wlasny = wybor
        tytuly = getattr(self, "_tytuly_z_okna", None)
        wyglad = getattr(self, "_wyglad_z_okna", None)
        if wyglad is not None:
            self._wyglad_obrazka = dict(wyglad)
        sciezka = filedialog.asksaveasfilename(
            title=t("dlg_mix_chart_title"),
            defaultextension=".png",
            filetypes=[("PNG", "*.png"), ("PDF", "*.pdf")],
            initialfile=f"{t('mix_chart_filename')}.png",
        )
        stan = self._mix_stan
        if not sciezka or stan is None:
            return
        wyjscie = Path(sciezka)
        if wyjscie.suffix.lower() not in {".png", ".pdf"}:
            wyjscie = wyjscie.with_suffix(".png")
        rozmiar = _rozmiary.resolve(self._rozmiar_eksportu_klucz, self._rozmiar_eksportu_wlasny)
        if rozmiar is None and any(self._czcionka_obrazka(wyglad)):
            rozmiar = self._rozmiar_jak_w_oknie(self._mix_figura)
        try:
            if rozmiar is None:
                self._ustaw_tytuly_wykresow(self._mix_figura, tytuly)
                self._zastosuj_wyglad_obrazka(self._mix_figura, wyglad)
                try:
                    self._mix_figura.savefig(wyjscie, dpi=_rozmiary.SCREEN_DPI, bbox_inches="tight",
                                             transparent=bool(wyglad and wyglad.get("przezroczyste")))
                finally:
                    if tytuly is not None or wyglad is not None:
                        self._rysuj_mieszanke()
            else:
                # Rysowany od nowa, a nie przeskalowany — patrz `_zapisz_w_rozmiarze`
                self._zapisz_w_rozmiarze(wyjscie, rozmiar,
                                         lambda figura: self._narysuj_mieszanke(figura, stan),
                                         tytuly=tytuly, wyglad=wyglad)
        except Exception as exc:
            messagebox.showerror(t("dlg_mix_title"), str(exc))
            return
        self.log(t("log_mix_chart_saved", path=wyjscie))

    def _zapisz_tabele_mieszanki(self) -> None:
        """Zapisuje tabelę karty Parametry do CSV — ze wszystkimi parametrami, nie tylko pokazanymi."""
        stan = self._mix_stan
        if stan is None:
            messagebox.showwarning(t("dlg_mix_title"), self._mix_komunikat or t("mix_hint"))
            return
        sciezka = filedialog.asksaveasfilename(
            title=t("dlg_mix_table_title"),
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv"), (t("dlg_filetype_all"), "*.*")],
            initialfile=f"{t('mix_table_filename')}.csv",
        )
        if not sciezka:
            return
        tabela = mixture_table(
            stan["rekordy"], stan["wagi"], stan["nazwy"], stan["metryki"],
            stan["mieszanka"], stan["metryki_mieszanki"],
            stan["cel"], stan["nazwa_celu"], stan["metryki_celu"],
        )
        try:
            tabela.to_csv(sciezka, index=False)
        except OSError as exc:
            messagebox.showerror(t("dlg_mix_title"), str(exc))
            return
        self.log(t("log_mix_table_saved", path=sciezka))

    def _rysuj_macierz_sam(self, figura, nazwy: list[str], wartosci) -> None:
        """Macierz odległości SAM dopasowana do rozmiaru rysunku.

        Rysunek miał rozmiar liczony z liczby próbek, a w oknie ściskało go do
        wysokości karty (w oknie 1280 × 720 około półtora cala) — nazwy wierszy
        i liczby w komórkach wchodziły na siebie, a pochylone nazwy kolumn
        zabierały większość wysokości. Dlatego próbuję po kolei:
          1. nazw na obu osiach,
          2. numerów pod kolumnami i „numer. nazwa" przy wierszach,
          3. samych numerów,
        a w każdym wariancie podpisuję co drugi albo co trzeci wiersz, jeśli
        podpisy nie mieszczą się jeden pod drugim. Wszystko mierzę na rysunku,
        bo o tym, co się mieści, decyduje układ wiązany. Wartości wpisuję do
        komórek tylko wtedy, gdy się w nich mieszczą — dokładne liczby i tak są
        w tabeli różnic par.
        """
        wartosci = np.asarray(wartosci, dtype=float)
        ile = len(nazwy)
        if not hasattr(figura.canvas, "get_renderer"):
            FigureCanvasAgg(figura)
        ciasno = float(figura.get_size_inches()[1]) < _TIGHT_CHART_INCHES
        pismo = _fs(7.0 if ciasno else 8.5)

        def rysuj(opisy_x: list[str], opisy_y: list[str], obrot: int, krok: int):
            figura.clear()
            # Kolor tła jak na pozostałych wykresach; sama mapa ma własną
            # paletę, więc widać go na marginesach i wokół podpisów
            tlo = self._chart_bg_color.get()
            figura.patch.set_facecolor(tlo)
            os_mapy = figura.add_subplot(111)
            os_mapy.set_facecolor(tlo)
            mapa = os_mapy.imshow(wartosci, cmap=_mapa_wartosci(), aspect="auto")
            pozycje = list(range(0, ile, krok))
            os_mapy.set_xticks(pozycje)
            os_mapy.set_yticks(pozycje)
            os_mapy.set_xticklabels([opisy_x[i] for i in pozycje], rotation=obrot,
                                    ha="right" if obrot else "center", fontsize=pismo)
            os_mapy.set_yticklabels([opisy_y[i] for i in pozycje], fontsize=pismo)
            os_mapy.tick_params(colors="#333333", length=2 if ciasno else 3.5)
            pasek = figura.colorbar(mapa, ax=os_mapy, fraction=0.046, pad=0.04)
            pasek.set_label(t("chart_colorbar_sam"), fontsize=pismo)
            pasek.ax.tick_params(labelsize=pismo - 1)
            os_mapy.set_title(t("chart_title_sam_matrix"), fontsize=_fs(9.5 if ciasno else 11),
                              fontweight="bold", color="#2c3e50", pad=6 if ciasno else 10,
                              loc="left")
            return os_mapy

        def nachodza(a, b) -> bool:
            return (min(a.x1, b.x1) - max(a.x0, b.x0) > 1
                    and min(a.y1, b.y1) - max(a.y0, b.y0) > 1)

        def potrzebny_krok(os_mapy, rysownik, krok: int) -> int | None:
            """Krok, przy którym podpisy jednej osi się rozejdą; None, gdy wchodzą na drugą oś."""
            def obrysy(napisy):
                return [n.get_window_extent(rysownik) for n in napisy
                        if n.get_visible() and n.get_text().strip()]

            pod_kolumnami = obrysy(os_mapy.get_xticklabels())
            przy_wierszach = obrysy(os_mapy.get_yticklabels())
            if any(nachodza(a, b) for a in pod_kolumnami for b in przy_wierszach):
                return None
            krok_potrzebny = krok
            for obrysy_osi, poziomo in ((pod_kolumnami, True), (przy_wierszach, False)):
                for a, b in zip(obrysy_osi, obrysy_osi[1:]):
                    if not nachodza(a, b):
                        continue
                    if poziomo:
                        odstep, rozmiar = abs(b.x0 + b.x1 - a.x0 - a.x1) / 2, a.width
                    else:
                        odstep, rozmiar = abs(b.y0 + b.y1 - a.y0 - a.y1) / 2, a.height
                    krok_potrzebny = max(krok_potrzebny,
                                         math.ceil(krok * (rozmiar + 2) / max(odstep, 0.5)))
            return krok_potrzebny

        def miesci_sie(os_mapy, rysownik) -> bool:
            ramka = figura.bbox
            for osie in figura.axes:
                obrys = osie.get_tightbbox(rysownik)
                if obrys is not None and (obrys.x0 < ramka.x0 - 2 or obrys.x1 > ramka.x1 + 2
                                          or obrys.y0 < ramka.y0 - 2 or obrys.y1 > ramka.y1 + 2):
                    return False
            return os_mapy.get_position().height >= _MACIERZ_MIN_UDZIAL

        if not ile:
            figura.clear()
            return

        podpisy = self._short_sample_names(list(nazwy), True)
        numery = [str(i + 1) for i in range(ile)]
        warianty = (
            (podpisy, podpisy, 45),
            (numery, [f"{i + 1}. {p}" for i, p in enumerate(podpisy)], 0),
            (numery, numery, 0),
        )
        def dopasuj(opisy_x: list[str], opisy_y: list[str], obrot: int) -> int | None:
            """Najmniejszy krok podpisów, przy którym wariant się mieści; None, gdy wcale."""
            krok = 1
            # Po zmianie kroku układ wiązany przesuwa podpisy, więc sprawdzam jeszcze raz
            for _proba in range(4):
                os_mapy = rysuj(opisy_x, opisy_y, obrot, krok)
                figura.canvas.draw()
                rysownik = figura.canvas.get_renderer()
                nowy_krok = potrzebny_krok(os_mapy, rysownik, krok)
                if nowy_krok is None or (nowy_krok > krok and krok >= ile):
                    return None
                if nowy_krok <= krok:
                    return krok if miesci_sie(os_mapy, rysownik) else None
                krok = min(nowy_krok, ile)
            return None

        # Pochylone nazwy biorę tylko wtedy, gdy podpisują każdą kolumnę. Przy co
        # drugiej czytelniejsze są numery i pełna lista nazw przy wierszach. Same
        # numery zostają na koniec, gdy nazwy nie mieszczą się w żadnej postaci.
        wybrany: tuple[int, int] | None = None
        for numer, wariant in enumerate(warianty):
            if numer == len(warianty) - 1 and wybrany is not None:
                break
            krok = dopasuj(*wariant)
            if krok is not None and (wybrany is None or krok < wybrany[1]):
                wybrany = (numer, krok)
            if wybrany is not None and wybrany[1] == 1:
                break
        numer, krok = wybrany if wybrany is not None else (len(warianty) - 1, max(1, ile // 5))
        os_mapy = rysuj(*warianty[numer], krok)
        figura.canvas.draw()
        rysownik = figura.canvas.get_renderer()

        okno = os_mapy.get_window_extent(rysownik)
        skonczone = wartosci[np.isfinite(wartosci)]
        # Miejsce na liczbę mierzę na najdłuższej z nich. Szacunek z długości
        # „0.00" nie brał pod uwagę, że „10.03" ma pięć znaków — przy siedemnastu
        # próbkach liczby w sąsiednich komórkach wchodziły na siebie.
        najdluzsza = max((f"{v:.2f}" for v in skonczone.ravel()), key=len, default="0.00")
        probny = os_mapy.text(0, 0, najdluzsza, fontsize=10)
        wzor = probny.get_window_extent(rysownik)
        probny.remove()
        pismo_komorki = min(_fs(7.5),
                            10 * okno.width / ile * 0.88 / max(wzor.width, 1.0),
                            10 * okno.height / ile * 0.88 / max(wzor.height, 1.0))
        if pismo_komorki >= 4.5:
            najwieksza = float(skonczone.max()) if skonczone.size else 0.0
            for i in range(ile):
                for j in range(ile):
                    wartosc = float(wartosci[i, j])
                    os_mapy.text(j, i, "-" if wartosc != wartosc else f"{wartosc:.2f}",
                                 ha="center", va="center", fontsize=pismo_komorki,
                                 color="white" if wartosc > najwieksza * 0.55 else "#222222")

    def _zbuduj_zapis_widoku(self) -> dict[str, object]:
        """Zbiera stan okna w słownik, z którego powstaje sesja i wpis archiwum.

        Obok ustawień wkłada tam same widma (`spectra_data`), dzięki czemu zapis
        otwiera się także bez plików źródłowych. Odwrotną drogą idzie
        `_zastosuj_zapis_widoku`. Klucze tego słownika są formatem danych —
        zmiana nazwy klucza unieważnia starsze zapisy i wpisy archiwum.
        """
        selected_paths: list[str] = list(self._selected_list_keys) if hasattr(self, "_selected_list_keys") else []
        spectra_data = {key: record.to_dict() for key, record in self.records_by_path.items()}

        return {
            "output_dir": self.output_dir.get(),
            "generate_plots": self.generate_plots.get(),
            "generate_pdf": self.generate_pdf.get(),
            "generate_json": self.generate_json.get(),
            "generate_svg": self.generate_svg.get(),
            "auto_refresh_plot": self.auto_refresh_plot.get(),
            "show_grid": self.show_grid.get(),
            "spectral_background": self.spectral_background.get(),
            # Tryb wyróżniania i tło stoją w ustawieniach obok siatki
            # i odświeżania, które sesja zapisywała — te dwa wracały domyślne
            "focus_mode": self.focus_mode.get(),
            "font_family": self.font_family.get(),
            "font_size": self._pismo_z_ustawien(),
            "chart_palette": self.chart_palette.get(),
            "chart_background": self._chart_bg_color.get(),
            # Wybrany wzorzec zmienia to, co powstaje w folderze wynikowym:
            # z nim analiza dopisuje `comparison_vs_reference.csv`. Sesja bez
            # tej informacji odtwarzała pracę, ale nie zestaw plików, który
            # z niej wychodził. Brak wzorca zapisuję jako pusty napis, a nie
            # jako etykietę „— brak —", bo ta jest tłumaczona i sesja z jednego
            # języka wnosiłaby ją do okna w innym.
            "reference": ("" if self.reference_var.get() == t("reference_none")
                          else self.reference_var.get()),
            "analysis_charts": [self._klucz_wykresu(self.chart1_var.get()),
                                self._klucz_wykresu(self.chart2_var.get())],
            "plot_type": self.plot_type.get(),
            "y_scale": self.y_scale.get(),
            "x_min": self.x_min.get(),
            "x_max": self.x_max.get(),
            "y_min": self.y_min.get(),
            "y_max": self.y_max.get(),
            # Kroki osobno. Dawne pole z jedną operacją zostaje dla starszych wersji
            # programu — kilku kroków naraz i tak nie umiałyby odtworzyć.
            "processing_baseline": bool(self.processing_baseline.get()),
            "processing_smooth": bool(self.processing_smooth.get()),
            "processing_normalize": self._current_processing_options().normalize,
            "processing_operation": self._dawna_operacja(),
            # Przez opcje przetwarzania: pole z niedokończonym wpisem rzucało
            # wyjątkiem już przy odczycie i sesja się nie zapisywała
            "smooth_window_nm": self._current_processing_options().smooth_window_nm or 10.0,
            "unify_grid": self.unify_grid.get(),
            "grid_start": self.grid_start.get(),
            "grid_end": self.grid_end.get(),
            "grid_step": self.grid_step.get(),
            "files": [str(path) for path in self.selected_files],
            "selected_files": selected_paths,
            "spectra_data": spectra_data,
            # Kolory i grubości ustawione w zakładce Styl. Bez nich sesja
            # wracała z domyślną paletą, a cała ta zakładka traciła sens:
            # użytkownik dobierał kolory pod wykres do pracy i gubił je
            # przy pierwszym zapisie.
            "spectrum_styles": {
                klucz: dict(styl) for klucz, styl in self._spectrum_styles.items()
            },
            # Rozmiar obrazków z analizy stoi obok przełączników PNG i SVG,
            # więc wraca razem z nimi
            "image_size": {
                "key": self._rozmiar_analizy_klucz,
                "custom": (self._rozmiar_analizy_wlasny.to_dict()
                           if self._rozmiar_analizy_wlasny is not None else None),
            },
        }

    def _zastosuj_zapis_widoku(self, payload: dict[str, object]) -> tuple[int, int]:
        """Odtwarza stan okna z zapisu sesji albo z wpisu archiwum.

        Zwraca parę `(przywrócone, brakujące)`: liczbę widm, które udało się
        wczytać, i tych, których nie ma ani na dysku, ani w zapisie.

        Kolejność jest tu istotna. Widma zbiera najpierw obok, a stan okna
        podmienia dopiero wtedy, gdy wszystkie są w ręku. Gdy nie da się
        odtworzyć żadnego, rzuca `_NicDoOdtworzenia` i nie zmienia niczego —
        także ustawień — żeby nieudane wczytanie nie skasowało bieżącej pracy.
        """
        configured_files = payload.get("files", [])
        # Napis zamiast listy przechodziłby znak po znaku jako osobne ścieżki.
        # Błąd, zanim cokolwiek w oknie się zmieni — patrz niżej.
        if not isinstance(configured_files, list):
            raise ValueError("files")
        # Puste pole to co innego niż brak pola — patrz niżej, przy zaznaczaniu
        ma_pole_zaznaczenia = "selected_files" in payload
        zaznaczone = payload.get("selected_files", [])
        selected_paths = {str(p) for p in zaznaczone} if isinstance(zaznaczone, list) else set()
        embedded = payload.get("spectra_data", {})
        if not isinstance(embedded, dict):
            embedded = {}

        # Widma wczytuję najpierw obok, a stan okna podmieniam dopiero wtedy,
        # gdy wszystkie są już w ręku. Wcześniej `clear_files` szło pierwsze
        # i sesja, która wywróciła się w połowie odtwarzania, zostawiała puste
        # okno: praca skasowana i nie ma czego przywrócić.
        nowe_sciezki: list[Path] = []
        nowe_widma: dict[str, SpectrumRecord] = {}
        restored = 0
        missing = 0

        for raw_path in configured_files:
            try:
                path = Path(str(raw_path))
            except Exception:
                # Zapis z nazwą, której system plików nie przyjmuje. Liczę to
                # jako brak: wpis wypadał dotąd z obu liczników i podsumowanie
                # „przywrócono X, brakuje Y" nie zgadzało się z liczbą plików
                # w zapisie.
                missing += 1
                continue

            key = str(path)
            if key in nowe_widma:
                continue

            if path.exists():
                try:
                    record = parse_spectrosoft_txt(path)
                except Exception as exc:
                    # Plik jest, ale nie da się go odczytać. Nie liczę tego jako
                    # brakującego — brakujący to ten, którego nie ma ani na
                    # dysku, ani w samej sesji
                    self.log(t("log_file_skipped", name=path.name, exc=exc))
                    continue
                notes = record.metadata.get(NOTES_KEY)
                if notes:
                    self.log(t("log_file_notes", name=path.name, notes=notes))
            elif key in embedded:
                try:
                    record = SpectrumRecord.from_dict(embedded[key])  # type: ignore[arg-type]
                except Exception as exc:
                    self.log(t("log_embedded_read_error", name=path.name, exc=exc))
                    missing += 1
                    continue
            else:
                missing += 1
                continue

            nowe_sciezki.append(path)
            nowe_widma[key] = record
            restored += 1

        # Zapis wskazuje widma, ale żadnego nie da się odtworzyć — typowe dla
        # sesji z innego komputera bez danych widm w środku. Wcześniej program
        # czyścił wtedy listę i meldował „Przywrócono plików: 0": bieżąca praca
        # znikała, a w zamian nie było nic. Niczego więc nie zmieniam, także
        # ustawień — dlatego ten warunek stoi przed nimi.
        if configured_files and not nowe_sciezki:
            raise _NicDoOdtworzenia(len(configured_files))

        self.output_dir.set(str(payload.get("output_dir", self.output_dir.get())))
        self.generate_plots.set(bool(payload.get("generate_plots", self.generate_plots.get())))
        self.generate_pdf.set(bool(payload.get("generate_pdf", self.generate_pdf.get())))
        self.generate_json.set(bool(payload.get("generate_json", self.generate_json.get())))
        self.generate_svg.set(bool(payload.get("generate_svg", self.generate_svg.get())))
        self.auto_refresh_plot.set(bool(payload.get("auto_refresh_plot", self.auto_refresh_plot.get())))
        self.show_grid.set(bool(payload.get("show_grid", self.show_grid.get())))
        self.spectral_background.set(
            bool(payload.get("spectral_background", self.spectral_background.get()))
        )
        self.focus_mode.set(bool(payload.get("focus_mode", self.focus_mode.get())))
        # Wielkość czcionki w punktach; sesje sprzed wyboru czcionki miały trzy stopnie
        rozmiar_pisma = payload.get("font_size")
        if isinstance(rozmiar_pisma, str):
            rozmiar_pisma = _DAWNE_WIELKOSCI_PISMA.get(rozmiar_pisma, rozmiar_pisma)
        if not isinstance(rozmiar_pisma, bool) and str(rozmiar_pisma) in {str(p) for p in _WIELKOSCI_PISMA}:
            self.font_size.set(str(rozmiar_pisma))
        kroj = payload.get("font_family")
        if isinstance(kroj, str) and kroj:
            if kroj in _dostepne_kroje():
                self.font_family.set(kroj)
            else:
                # Sesja z komputera, który ma krój, jakiego tu nie ma
                self.log(t("log_font_missing", name=kroj, current=self.font_family.get()))
        # Wzorzec dopiero po liście plików: etykiety biorą się z wczytanych widm.
        # Gdy zapisanego wzorca nie ma w zestawie, `_sync_reference_choices`
        # sam wróci do braku wzorca przy odświeżeniu Porównania.
        wzorzec = payload.get("reference")
        if isinstance(wzorzec, str):
            # Pusty napis to też stan do przywrócenia — „bez wzorca". Pominięcie
            # go zostawiałoby wzorzec wybrany przed wczytaniem sesji, czyli
            # sesja bez wzorca nie odtwarzałaby się wiernie. Etykietę braku biorę
            # z bieżącego języka, nie z zapisu, bo zapis jej nie przechowuje.
            self.reference_var.set(wzorzec or t("reference_none"))

        paleta = payload.get("chart_palette")
        if paleta in _PALETY:
            self.chart_palette.set(paleta)
        tlo = payload.get("chart_background")
        if isinstance(tlo, str) and tlo:
            try:
                self.root.winfo_rgb(tlo)
            except tk.TclError:
                # Zapis koloru, którego Tk nie zna — zostaje obecne tło
                tlo = None
            if tlo:
                self._chart_bg_color.set(tlo)
                self._bg_swatch.configure(bg=tlo, activebackground=tlo)

        self.plot_type.set(str(payload.get("plot_type", self.plot_type.get())))
        self.y_scale.set(str(payload.get("y_scale", self.y_scale.get())))

        self.x_min.set(str(payload.get("x_min", "")))
        self.x_max.set(str(payload.get("x_max", "")))
        self.y_min.set(str(payload.get("y_min", "")))
        self.y_max.set(str(payload.get("y_max", "")))

        kroki = _kroki_z_zapisu(payload)
        if kroki is not None:
            self.processing_baseline.set(kroki[0])
            self.processing_smooth.set(kroki[1])
            self.processing_normalize.set(kroki[2])
        self.smooth_window_nm.set(_smooth_width_from_payload(payload))
        self.unify_grid.set(bool(payload.get("unify_grid", self.unify_grid.get())))
        self.grid_start.set(str(payload.get("grid_start", "")))
        self.grid_end.set(str(payload.get("grid_end", "")))
        self.grid_step.set(str(payload.get("grid_step", self.grid_step.get())))

        self.clear_files()
        self.selected_files = nowe_sciezki
        self.records_by_path = nowe_widma

        # Style przywracam po wczytaniu plików, bo zakładka Styl buduje wiersze
        # z listy widm — wcześniej nie miałaby czego opisać
        style = payload.get("spectrum_styles")
        if isinstance(style, dict):
            self._spectrum_styles = {
                str(klucz): dict(wartosc)
                for klucz, wartosc in style.items()
                if isinstance(wartosc, dict)
            }

        rozmiar = payload.get("image_size")
        if isinstance(rozmiar, dict):
            wlasny = ImageSize.from_dict(rozmiar.get("custom"))
            klucz = str(rozmiar.get("key", _rozmiary.STANDARD_KEY))
            if klucz == _rozmiary.CUSTOM_KEY:
                znany = wlasny is not None
            else:
                znany = klucz == _rozmiary.STANDARD_KEY or klucz in _rozmiary.PRESETS
            # Nierozpoznany zapis nie jest powodem, żeby sesja się nie wczytała
            self._rozmiar_analizy_klucz = klucz if znany else _rozmiary.STANDARD_KEY
            self._rozmiar_analizy_wlasny = wlasny

        self._odswiez_liste_plikow()
        self._set_selection_from_paths(selected_paths)
        # Zaznaczam wszystko tylko wtedy, gdy sesja o zaznaczeniu nic nie mówi —
        # tak wygląda starszy zapis i wpis archiwum bez tej kolumny, a wczytane
        # widma bez zaznaczenia leżałyby bezużytecznie. Pole obecne, lecz puste,
        # znaczy co innego: ktoś świadomie wszystko odznaczył i tak ma zostać.
        if (not ma_pole_zaznaczenia
                and self._files_list_keys and not self._selected_list_keys):
            for key in self._files_list_keys:
                self._selected_list_keys.append(key)
                self.selected_list.insert(tk.END, Path(key).name)

        wykresy = payload.get("analysis_charts")
        if isinstance(wykresy, list) and len(wykresy) == 2:
            # Wykres „Całki widmowe" usunięty — tę samą całkę pokazuje „Całka i FWHM"
            pierwszy, drugi = ("chart_integral_fwhm" if str(klucz) == "chart_integrals" else str(klucz)
                               for klucz in wykresy)
            if pierwszy in _WYKRESY_ANALIZY:
                self.chart1_var.set(t(pierwszy))
            if drugi in _WYKRESY_ANALIZY or drugi == "chart_none":
                self.chart2_var.set(t(drugi))

        self.odswiez_wykres()
        return restored, missing

    @staticmethod
    def _klucz_wykresu(nazwa: str) -> str:
        """Klucz tłumaczenia wykresu wybranego w zakładce Analiza."""
        for klucz in _WYKRESY_ANALIZY:
            if t(klucz) == nazwa:
                return klucz
        return "chart_none"

    def zapisz_sesje(self) -> None:
        target = filedialog.asksaveasfilename(
            title=t("dlg_save_config_title"),
            defaultextension=".json",
            filetypes=[("JSON", "*.json")],
        )
        if not target:
            return

        config = self._zbuduj_zapis_widoku()
        try:
            Path(target).write_text(json.dumps(config, indent=2), encoding="utf-8")
            self.log(t("log_config_saved", path=target))
            messagebox.showinfo(t("dlg_done_title"), t("dlg_config_done_msg", path=target))
        except Exception as exc:
            self.log(t("log_config_save_error", exc=exc))
            messagebox.showerror(t("dlg_error_title"), str(exc))

    def _set_selection_from_paths(self, selected_paths: set[str]) -> None:
        self._selected_list_keys = []
        self.selected_list.delete(0, tk.END)
        # Wszystkie wczytane, a nie tylko widoczne przez filtr: przy wpisanym
        # filtrze wybór miniatury i porównanie z archiwum zdejmowały zaznaczenie
        # z plików, których filtr akurat nie pokazywał
        for path in self.selected_files:
            key = str(path)
            if key in selected_paths:
                self._selected_list_keys.append(key)
                self.selected_list.insert(tk.END, path.name)

    def load_view_config(self) -> None:
        """Wczytuje sesję z pliku .json wskazanego przez użytkownika.

        Sam odczyt i podmianę stanu robi `_zastosuj_zapis_widoku`; tutaj zostaje
        okno wyboru pliku, sprawdzenie, czy to w ogóle zapis sesji, i meldunek
        o tym, ile widm wróciło.
        """
        source = filedialog.askopenfilename(
            title=t("dlg_load_config_title"),
            filetypes=[("JSON", "*.json"), (t("dlg_filetype_all"), "*.*")],
        )
        if not source:
            return

        try:
            payload = json.loads(Path(source).read_text(encoding="utf-8"))
        except Exception as exc:
            self.log(t("log_config_load_error", exc=exc))
            messagebox.showerror(t("dlg_error_title"), str(exc))
            return

        # Poprawny JSON nie znaczy jeszcze, że to plik sesji: lista, liczba albo
        # słownik o innych polach wywracał wczytywanie bez czytelnego wyjaśnienia
        if not isinstance(payload, dict):
            messagebox.showerror(t("dlg_error_title"), t("dlg_config_not_session"))
            return

        # Sam słownik też nie wystarczy. Każde pole odczytuję z wartością
        # zapasową, więc obcy plik JSON przechodził jako sesja pusta: kasował
        # wczytane widma i melduł „wczytano, przywrócono 0 plików". Wymagam
        # więc pola, które ma tylko nasza sesja.
        if not _POLA_SESJI & set(payload):
            messagebox.showerror(t("dlg_error_title"), t("dlg_config_not_session"))
            return

        try:
            restored, missing = self._zastosuj_zapis_widoku(payload)
        except _NicDoOdtworzenia as brak:
            komunikat = t("dlg_config_nothing_restored", total=brak.wszystkich)
            self.log(komunikat)
            messagebox.showerror(t("dlg_error_title"), komunikat)
            return
        except Exception as exc:
            self.log(t("log_config_load_error", exc=exc))
            messagebox.showerror(t("dlg_error_title"), t("dlg_config_not_session"))
            return

        self.log(t("log_config_loaded", path=source))
        self.log(t("log_config_restored", restored=restored, missing=missing))
        messagebox.showinfo(
            t("dlg_done_title"),
            t("dlg_config_loaded_msg", restored=restored, missing=missing),
        )

    def zapisz_w_archiwum(self) -> None:
        """Zapisuje bieżący zestaw w archiwum, pytając o nazwę i komentarz.

        Nazwę podpowiada z liczby plików i dzisiejszej daty. Razem z ustawieniami
        zapisuje same widma, więc wpis otworzy się także wtedy, gdy pliki
        źródłowe znikną.
        """
        if not self.selected_files:
            messagebox.showwarning(t("dlg_no_data_title"), t("dlg_no_files_msg"))
            return

        suggested = t(
            "dlg_archive_name_suggested",
            n=len(self.selected_files),
            date=datetime.now().strftime("%Y-%m-%d"),
        )
        name = simpledialog.askstring(
            t("dlg_archive_save_title"), t("dlg_archive_name_prompt"), initialvalue=suggested
        )
        if name is None:
            return
        if not name.strip():
            messagebox.showwarning(t("dlg_error_title"), t("dlg_archive_name_empty"))
            return

        comment = simpledialog.askstring(
            t("dlg_archive_save_title"), t("dlg_archive_comment_prompt"), initialvalue=""
        )
        if comment is None:
            comment = ""

        config = self._zbuduj_zapis_widoku()
        # Widma mają we wpisie własną kolumnę. Zostawione także w ustawieniach
        # zapisywały się dwa razy, a wczytywanie i tak bierze je z kolumny.
        spectra_data = config.pop("spectra_data")

        try:
            measurement_id = self.archive_store.save_measurement(
                name=name.strip(),
                comment=comment.strip(),
                output_dir=self.output_dir.get(),
                config=config,
                file_paths=[str(path) for path in self.selected_files],
                selected_paths=list(self._selected_list_keys),
                spectra_data=spectra_data,
            )
        except (sqlite3.Error, OSError) as exc:
            # Zablokowana albo uszkodzona baza, pełny dysk
            messagebox.showerror(t("dlg_error_title"), str(exc))
            return

        self.log(t("log_archive_saved", name=name.strip(), id=measurement_id))
        messagebox.showinfo(t("dlg_done_title"), t("dlg_archive_saved_msg", name=name.strip(), id=measurement_id))

        if self.archive_window is not None and self.archive_window.winfo_exists():
            self.odswiez_liste_archiwum()

    def open_archive_window(self) -> None:
        """Otwiera okno archiwum pomiarów.

        Powtórne wywołanie nie tworzy drugiego okna — podnosi istniejące
        i odświeża listę.
        """
        if self.archive_window is not None and self.archive_window.winfo_exists():
            self.archive_window.focus_force()
            self.odswiez_liste_archiwum()
            return

        self.archive_window = tk.Toplevel(self.root)
        self.archive_window.title(t("archive_window_title"))
        self.archive_window.geometry("980x560")
        self.archive_window.transient(self.root)

        def close_archive() -> None:
            window, self.archive_window = self.archive_window, None
            self.archive_tree = None
            if window is not None:
                window.destroy()

        self.archive_window.protocol("WM_DELETE_WINDOW", close_archive)
        self.archive_window.bind("<Escape>", lambda _event: close_archive())

        frame = ttk.Frame(self.archive_window, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)

        filters = ttk.Frame(frame)
        filters.pack(fill=tk.X)

        ttk.Label(filters, text=t("archive_search")).pack(side=tk.LEFT)
        ttk.Entry(filters, textvariable=self.archive_search, width=30).pack(side=tk.LEFT, padx=(6, 12))
        ttk.Label(filters, text=t("archive_date_from")).pack(side=tk.LEFT)
        ttk.Entry(filters, textvariable=self.archive_date_from, width=12).pack(side=tk.LEFT, padx=(6, 12))
        ttk.Label(filters, text=t("archive_date_to")).pack(side=tk.LEFT)
        ttk.Entry(filters, textvariable=self.archive_date_to, width=12).pack(side=tk.LEFT, padx=(6, 12))
        ttk.Button(filters, text=t("btn_archive_refresh"), command=self.odswiez_liste_archiwum).pack(side=tk.LEFT)

        # Rząd poleceń rezerwujemy przed tabelą. `pack` przy braku miejsca usuwa
        # z widoku element pakowany jako ostatni — przy zwężonym oknie znikały
        # przyciski, w wersji niemieckiej między innymi „Usuń".
        actions = ttk.Frame(frame)
        actions.pack(side=tk.BOTTOM, fill=tk.X)

        table_frame = ttk.Frame(frame)
        table_frame.pack(fill=tk.BOTH, expand=True, pady=(10, 10))

        columns = ("id", "created_at", "name", "comment", "files")
        self.archive_tree = ttk.Treeview(table_frame, columns=columns, show="headings")
        self.archive_tree.heading("id", text=t("col_archive_id"))
        self.archive_tree.heading("created_at", text=t("col_archive_date"))
        self.archive_tree.heading("name", text=t("col_archive_name"))
        self.archive_tree.heading("comment", text=t("col_archive_comment"))
        self.archive_tree.heading("files", text=t("col_archive_files"))

        self.archive_tree.column("id", width=70, anchor="center")
        self.archive_tree.column("created_at", width=160, anchor="center")
        self.archive_tree.column("name", width=200)
        self.archive_tree.column("comment", width=340)
        self.archive_tree.column("files", width=120, anchor="center")

        scroll = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=self.archive_tree.yview)
        # Kolumny rosną do długości nazw i komentarzy (patrz `odswiez_liste_archiwum`),
        # więc szeroką tabelę trzeba móc przewinąć także w poziomie
        poziomy = ttk.Scrollbar(table_frame, orient=tk.HORIZONTAL, command=self.archive_tree.xview)
        self.archive_tree.configure(yscrollcommand=scroll.set, xscrollcommand=poziomy.set)

        # Paski przed tabelą — inaczej przy zwężonym oknie znikały, a lista
        # wpisów przestawała być przewijalna
        poziomy.pack(side=tk.BOTTOM, fill=tk.X)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.archive_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        ttk.Button(actions, text=t("btn_archive_details"), command=self.show_archive_details).pack(side=tk.LEFT)
        ttk.Button(actions, text=t("btn_archive_load"), command=self.load_from_archive).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(actions, text=t("btn_archive_compare"), command=self.compare_with_archive).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(actions, text=t("btn_archive_rename"), command=self.rename_archive_entry).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(actions, text=t("btn_archive_edit_comment"), command=self.edit_archive_comment).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(actions, text=t("btn_archive_delete"), command=self.delete_archive_entry).pack(side=tk.LEFT, padx=(8, 0))
        # Eksport działa na zaznaczonym wpisie, więc jego miejsce jest tutaj,
        # przy pozostałych operacjach. Kiedy stał tylko w oknie głównym, trzeba
        # było zgadnąć kolejność: otwórz archiwum, zaznacz wpis, wróć i naciśnij
        # ten sam przycisk drugi raz. Nikt by na to nie wpadł.
        ttk.Button(
            actions, text=t("btn_archive_export"), command=self.eksportuj_archiwum_zip
        ).pack(side=tk.LEFT, padx=(8, 0))

        # Minimum liczone z rzeczywistego zapotrzebowania — długości napisów
        # zależą od języka, więc wpisana na sztywno wartość i tak by nie pasowała
        self.archive_window.update_idletasks()
        self.archive_window.minsize(
            min(self.archive_window.winfo_reqwidth() + _WINDOW_WIDTH_MARGIN,
                self.root.winfo_screenwidth()),
            min(self.archive_window.winfo_reqheight(),
                self.root.winfo_screenheight()),
        )

        self.odswiez_liste_archiwum()

    def _selected_archive_entry(self) -> ArchiveEntry | None:
        if self.archive_tree is None:
            return None
        selected = self.archive_tree.selection()
        if not selected:
            messagebox.showwarning(t("archive_window_title"), t("dlg_archive_select_entry"))
            return None

        item = self.archive_tree.item(selected[0])
        values = item.get("values", [])
        if not values:
            return None

        measurement_id = int(values[0])
        udane, entry = self._z_archiwum(
            lambda: self.archive_store.get_measurement(measurement_id))
        if not udane:
            return None
        if entry is None:
            messagebox.showerror(t("archive_window_title"), t("dlg_archive_not_found"))
        return entry

    def _z_archiwum(self, akcja) -> tuple[bool, object]:
        """Wykonuje działanie na bazie archiwum i tłumaczy jej awarię po ludzku.

        Zwraca parę `(udane, wynik)`. Baza leży w pliku, który może zostać
        uszkodzony tak samo jak każdy inny: przerwanym zapisem, brakiem miejsca,
        wyjętym nośnikiem. `sqlite3` zgłasza wtedy „database disk image is
        malformed" — komunikat prawdziwy, ale dla użytkownika nic nieznaczący,
        a przechwycony dopiero przez ogólną obsługę błędów okna wyglądał na
        awarię całego programu. Bez archiwum program pracuje dalej, więc zamiast
        tego mówię, co się stało i gdzie leży plik.
        """
        try:
            return True, akcja()
        except (sqlite3.Error, OSError) as blad:
            # Zajęta baza to nie uszkodzona baza. `sqlite3` zgłasza jedno i drugie
            # tym samym rodzajem wyjątku, a mówienie o uszkodzeniu pliku, który
            # jest zdrowy i tylko czeka na drugie okno programu, wysłałoby
            # użytkownika w złą stronę — na przykład do odtwarzania archiwum
            # z kopii, choć wystarczy spróbować ponownie.
            zajeta = (isinstance(blad, sqlite3.OperationalError)
                      and "locked" in str(blad).lower())
            if zajeta:
                self.log(t("log_archive_busy", exc=blad))
                tresc = t("dlg_archive_busy", path=self.archive_store.db_path)
            else:
                self.log(t("log_archive_db_error", exc=blad))
                tresc = t("dlg_archive_db_error",
                          path=self.archive_store.db_path, exc=blad)
            messagebox.showerror(t("archive_window_title"), tresc)
            return False, None

    def odswiez_liste_archiwum(self) -> None:
        """Wypełnia tabelę archiwum wpisami zgodnymi z filtrami.

        Filtruje po nazwie i po dacie. Datę w zapisie innym niż RRRR-MM-DD pomija
        i mówi o tym wprost: ciche odfiltrowanie wszystkiego wyglądało jak puste
        archiwum. Zaznaczenie sprzed odświeżenia przywraca po numerze wpisu.
        """
        if self.archive_tree is None:
            return

        # Data w innym zapisie niż RRRR-MM-DD odfiltrowywała wszystko po cichu:
        # lista pustoszała i nie było wiadomo, czy archiwum jest puste, czy to
        # literówka. Wpis nie do odczytania pomijam i mówię o tym wprost.
        date_from, from_ok = _valid_date(self.archive_date_from.get())
        date_to, to_ok = _valid_date(self.archive_date_to.get())

        udane, entries = self._z_archiwum(lambda: self.archive_store.list_measurements(
            search=self.archive_search.get(),
            date_from=date_from,
            date_to=date_to,
        ))
        if not udane:
            entries = []

        if not (from_ok and to_ok):
            self.log(t("log_archive_bad_date"))

        # Zaznaczenie zapamiętujemy po identyfikatorze wpisu. Bez tego po zmianie
        # nazwy lub komentarza tabela budowała się od nowa z pustym zaznaczeniem,
        # a kolejne polecenie na „tym samym" wpisie po cichu nic nie robiło.
        previously_selected: int | None = None
        current = self.archive_tree.selection()
        if current:
            values = self.archive_tree.item(current[0]).get("values", [])
            if values:
                try:
                    previously_selected = int(values[0])
                except (TypeError, ValueError):
                    previously_selected = None

        for item in self.archive_tree.get_children():
            self.archive_tree.delete(item)

        for entry in entries:
            try:
                file_count: object = len(json.loads(entry.file_paths_json))
            except Exception:
                # Wpis z uszkodzoną listą plików. Zero w tej kolumnie znaczy
                # „ten przebieg nie miał plików" — stwierdzenie, którego nikt
                # nie sprawdził. Pytajnik mówi tyle, ile wiadomo: nie da się
                # odczytać. Sam wpis zostaje na liście, bo widma trzyma osobno
                # i wciąż może się otworzyć.
                file_count = "?"

            item = self.archive_tree.insert(
                "",
                tk.END,
                values=(entry.id, entry.created_at, entry.name, entry.comment, file_count),
            )
            if entry.id == previously_selected:
                self.archive_tree.selection_set(item)
                self.archive_tree.focus(item)

        # Szerokości wpisane w pikselach ucinały nazwy przy skalowaniu ekranu 150%:
        # „Pomiar 10 plików — 2026-08-11" potrzebuje 270 px, a kolumna miała 239
        self._dopasuj_kolumny(self.archive_tree)

    def show_archive_details(self) -> None:
        entry = self._selected_archive_entry()
        if entry is None:
            return

        try:
            config = json.loads(entry.config_json)
            file_paths = json.loads(entry.file_paths_json)
        except Exception as exc:
            messagebox.showerror(t("dlg_error_title"), t("dlg_archive_read_error", exc=exc))
            return

        # Uszkodzony wpis może mieć w tych polach coś innego niż słownik i listę
        if not isinstance(config, dict):
            config = {}
        if not isinstance(file_paths, list):
            file_paths = []
        # Przetwarzanie i przełącznik opisane słowami — okno pokazywało surowe
        # „normalize_max" i „False"
        baseline, smooth, normalize = _kroki_z_zapisu(config) or (False, False, "none")
        operacja = _opis_przetwarzania(ProcessingOptions(
            baseline=baseline, smooth=smooth, normalize=normalize,
            smooth_window_nm=_smooth_width_from_payload(config),
        ))
        ujednolicona = t("value_yes") if config.get("unify_grid") else t("value_no")

        # Etykiety były wpisane po polsku na sztywno, więc w pozostałych językach
        # okno szczegółów mówiło po polsku
        details = "\n".join((
            f"{t('col_archive_id')}: {entry.id}",
            f"{t('col_archive_name')}: {entry.name}",
            f"{t('col_archive_date')}: {entry.created_at}",
            f"{t('col_archive_comment')}: {entry.comment}",
            f"{t('rep_output_dir')}: {entry.output_dir}",
            f"{t('col_archive_files')}: {len(file_paths)}",
            f"{t('section_processing')}: {operacja}",
            f"{t('chk_unify_grid')}: {ujednolicona}",
        ))
        messagebox.showinfo(t("dlg_archive_details_title"), details)

    def load_from_archive(self) -> None:
        """Odtwarza w oknie pracę z wybranego wpisu archiwum.

        Zastępuje bieżący zestaw tym z wpisu — w odróżnieniu od
        `compare_with_archive`, które tylko dokłada.
        """
        entry = self._selected_archive_entry()
        if entry is None:
            return

        try:
            payload = json.loads(entry.config_json)
            payload["spectra_data"] = json.loads(entry.spectra_data_json)
            # Ścieżki plików archiwum trzyma w dwóch miejscach: w osobnych
            # kolumnach i wewnątrz zapisanych ustawień. Lista wpisów pokazuje
            # liczbę z kolumny, a wczytywanie brało ją z ustawień — gdy się
            # rozjechały, okno obiecywało sześć plików i nie przywracało
            # żadnego. Kolumna rozstrzyga, gdy ustawienia nic nie mówią.
            if not payload.get("files"):
                payload["files"] = json.loads(entry.file_paths_json)
            if not payload.get("selected_files"):
                payload["selected_files"] = json.loads(entry.selected_paths_json)
        except Exception as exc:
            messagebox.showerror(t("dlg_error_title"), t("dlg_archive_config_error", exc=exc))
            return

        try:
            restored, missing = self._zastosuj_zapis_widoku(payload)
        except _NicDoOdtworzenia as brak:
            komunikat = t("dlg_config_nothing_restored", total=brak.wszystkich)
            self.log(komunikat)
            messagebox.showerror(t("dlg_error_title"), komunikat)
            return
        except Exception as exc:
            messagebox.showerror(t("dlg_error_title"), t("dlg_archive_settings_error", exc=exc))
            return
        self.log(t("log_archive_loaded", name=entry.name, id=entry.id))
        # Ten sam wiersz co przy wczytaniu sesji z pliku. Przywracanie
        # z archiwum pokazywało rachunek tylko w okienku, które się zamyka —
        # w dzienniku, czyli w jedynym trwałym zapisie przebiegu, nie było
        # śladu, ile widm wróciło, a ilu brakuje.
        self.log(t("log_config_restored", restored=restored, missing=missing))
        suffix = t("dlg_archive_loaded_missing", missing=missing) if missing else ""
        messagebox.showinfo(
            t("dlg_done_title"),
            t("dlg_archive_loaded_msg", name=entry.name, restored=restored) + suffix,
        )

    def compare_with_archive(self) -> None:
        """Dokłada widma z wybranego wpisu archiwum do bieżącego zestawu.

        Służy do porównania dzisiejszego pomiaru z dawnym, więc wpis nie zastępuje
        pracy w oknie, tylko ją uzupełnia: zaznaczenie po operacji obejmuje jedno
        i drugie. Widmo bierze z pliku na dysku, a gdy pliku nie ma — z danych
        zapisanych we wpisie, dzięki czemu wpis z innego komputera też się otworzy.
        """
        entry = self._selected_archive_entry()
        if entry is None:
            return

        try:
            lista = json.loads(entry.file_paths_json)
            osadzone = json.loads(entry.spectra_data_json or "{}")
        except Exception as exc:
            messagebox.showerror(t("dlg_error_title"), t("dlg_archive_files_error", exc=exc))
            return
        archive_files = [Path(str(p)) for p in lista] if isinstance(lista, list) else []
        if not isinstance(osadzone, dict):
            osadzone = {}

        current_selected = set(self._selected_list_keys)

        # Widmo z pliku na dysku, a gdy pliku nie ma — z danych zapisanych we
        # wpisie, tak jak przy wczytywaniu. Wpis z innego komputera kończył się
        # dotąd samymi brakami, choć komplet widm leżał w archiwum.
        added = 0
        missing = 0
        dostepne: set[str] = set()
        for path in archive_files:
            key = str(path)
            if key in self.records_by_path:
                dostepne.add(key)
            elif path.exists():
                if self._add_file_path(path):
                    added += 1
                    dostepne.add(key)
            elif key in osadzone:
                try:
                    record = SpectrumRecord.from_dict(osadzone[key])  # type: ignore[arg-type]
                except Exception as exc:
                    self.log(t("log_embedded_read_error", name=path.name, exc=exc))
                    missing += 1
                    continue
                self.selected_files.append(path)
                self.records_by_path[key] = record
                added += 1
                dostepne.add(key)
            else:
                missing += 1

        if added:
            self._odswiez_liste_plikow()

        self._set_selection_from_paths(current_selected | dostepne)
        self.odswiez_wykres()

        self.log(t("log_archive_compared", id=entry.id, added=added, missing=missing))
        messagebox.showinfo(
            t("dlg_done_title"),
            t("dlg_archive_compare_msg", added=added, missing=missing),
        )

    def rename_archive_entry(self) -> None:
        entry = self._selected_archive_entry()
        if entry is None:
            return

        new_name = simpledialog.askstring(
            t("dlg_archive_rename_title"), t("dlg_archive_rename_prompt"), initialvalue=entry.name
        )
        if new_name is None:
            return

        if not new_name.strip():
            messagebox.showwarning(t("dlg_error_title"), t("dlg_archive_name_empty"))
            return

        udane, _ = self._z_archiwum(
            lambda: self.archive_store.rename_measurement(entry.id, new_name.strip()))
        if not udane:
            return
        self.odswiez_liste_archiwum()
        self.log(t("log_archive_renamed", id=entry.id))

    def edit_archive_comment(self) -> None:
        entry = self._selected_archive_entry()
        if entry is None:
            return

        new_comment = simpledialog.askstring(
            t("dlg_archive_comment_edit_title"),
            t("dlg_archive_comment_edit_prompt"),
            initialvalue=entry.comment,
        )
        if new_comment is None:
            return

        udane, _ = self._z_archiwum(
            lambda: self.archive_store.update_comment(entry.id, new_comment))
        if not udane:
            return
        self.odswiez_liste_archiwum()
        self.log(t("log_archive_comment_edited", id=entry.id))

    def delete_archive_entry(self) -> None:
        entry = self._selected_archive_entry()
        if entry is None:
            return

        ok = messagebox.askyesno(t("btn_archive_delete"), t("dlg_archive_delete_msg", id=entry.id, name=entry.name))
        if not ok:
            return

        udane, _ = self._z_archiwum(
            lambda: self.archive_store.delete_measurement(entry.id))
        if not udane:
            return
        self.odswiez_liste_archiwum()
        self.log(t("log_archive_deleted", id=entry.id))

    def eksportuj_archiwum_zip(self) -> None:
        if self.archive_window is None or not self.archive_window.winfo_exists():
            messagebox.showinfo(t("btn_export_archive_zip"), t("dlg_archive_open_first"))
            self.open_archive_window()
            return
        entry = self._selected_archive_entry()
        if entry is None:
            return
        target = filedialog.asksaveasfilename(
            title=t("dlg_archive_export_title"),
            defaultextension=".zip",
            filetypes=[("ZIP", "*.zip")],
            initialfile=f"spektrometryka_{_nazwa_pliku(entry.name)}.zip",
        )
        if not target:
            return
        try:
            self.archive_store.export_to_zip(entry.id, Path(target))
            self.log(t("log_archive_exported", path=target))
            messagebox.showinfo(t("dlg_done_title"), t("dlg_archive_exported_msg", path=target))
        except Exception as exc:
            messagebox.showerror(t("dlg_error_title"), str(exc))

    def import_archive_zip(self) -> None:
        source = filedialog.askopenfilename(
            title=t("dlg_archive_import_title"),
            filetypes=[("ZIP", "*.zip"), (t("dlg_filetype_all"), "*.*")],
        )
        if not source:
            return
        try:
            measurement_id = self.archive_store.import_from_zip(Path(source))
            self.log(t("log_archive_imported", path=source, id=measurement_id))
            messagebox.showinfo(t("dlg_done_title"), t("dlg_archive_imported_msg", id=measurement_id))
        except Exception as exc:
            messagebox.showerror(t("dlg_error_title"), str(exc))
        if self.archive_window is not None and self.archive_window.winfo_exists():
            self.odswiez_liste_archiwum()

    def pick_output_dir(self) -> None:
        selected = filedialog.askdirectory(title=t("dlg_pick_output_title"))
        if selected:
            self.output_dir.set(selected)

    def _reference_for_run(self, files_for_run: list[Path]) -> str | None:
        """Wzorzec wskazany w zakładce Porównanie, o ile bierze udział w przebiegu.

        Bez tego wybór wzorca działał wyłącznie w podglądzie, a plik
        `comparison_vs_reference.csv` nigdy nie powstawał — mimo że README
        wymienia go wśród wyników analizy.

        Wzorzec spoza uruchamianego zestawu zostaje pominięty zamiast przerwać
        cały przebieg: `run_pipeline` zgłasza wtedy błąd, przez co analiza
        kończyłaby się niczym tylko dlatego, że zmieniono zaznaczenie plików.
        """
        label = self.reference_var.get().strip()
        if not label or label == t("reference_none"):
            return None

        # Te same reguły co w `compare.spectrum_labels`: nazwa pliku, a przy
        # powtórzeniach nazwa poprzedzona folderem
        available = {path.stem for path in files_for_run}
        available |= {f"{path.parent.name}/{path.stem}" for path in files_for_run}

        if label in available:
            return label

        self.log(t("log_reference_skipped", reference=label))
        return None

    def run_analysis(self) -> None:
        """Uruchamia pełny przebieg analizy w osobnym wątku.

        Z okna nie wchodzi się tutaj wprost: przycisk „Uruchom analizę" oraz
        skróty Ctrl+R i F5 wołają `uruchom_analize`, które najpierw pyta
        o rozmiar wykresów. Ta metoda o nic nie pyta i tym właśnie się różni —
        wprost wołają ją testy.

        Ustawienia czyta przed startem wątku: zmiennych tkinter wolno dotykać
        tylko z wątku, który utworzył okno.
        """
        # Sprawdzenie stoi także w `uruchom_analize`, przed oknem rozmiaru, ale
        # wejścia są dwa i każde musi być zamknięte osobno: dwa przebiegi naraz
        # pisałyby do jednego folderu wynikowego. Sam wyszarzony przycisk nigdy
        # nie wystarczał, bo skróty klawiszowe omijają jego stan.
        if self._analysis_running:
            messagebox.showinfo(t("btn_run_analysis"), t("dlg_analysis_in_progress"))
            return

        if not self.selected_files:
            messagebox.showwarning(t("dlg_no_files_title"), t("dlg_no_files_msg"))
            return

        chosen = list(self._selected_list_keys)
        files_for_run = [Path(p) for p in chosen] if chosen else list(self.selected_files)

        out_dir = self._prepare_output_dir()

        # Ustawienia odczytuję tutaj, przed startem wątku. Zmienne tkinter wolno
        # czytać tylko z wątku, który utworzył okno. Poza tym analiza ma liczyć
        # na ustawieniach z chwili uruchomienia — zmiana parametru w trakcie nie
        # może ruszyć trwającego przebiegu.
        options = self._current_processing_options()
        want_plots = self.generate_plots.get()
        want_pdf = self.generate_pdf.get()
        want_json = self.generate_json.get()
        want_svg = self.generate_svg.get()
        want_spectral_background = self.spectral_background.get()
        skala_pisma = self._skala_z_ustawien()
        paleta = self.chart_palette.get()
        siatka = self.show_grid.get()
        tlo_wykresu = self._chart_bg_color.get()
        # Rozmiar ma sens tylko wtedy, gdy analiza w ogóle zapisuje wykresy
        image_size = (
            _rozmiary.resolve(self._rozmiar_analizy_klucz, self._rozmiar_analizy_wlasny)
            if want_plots else None
        )
        reference = self._reference_for_run(files_for_run)
        # Migawka wczytanych widm. Wpis archiwum albo sesja z innego stanowiska
        # niosą dane w sobie, a ścieżki wskazują tamtą maszynę — bez tego
        # analiza kończyłaby się błędem mimo kompletu danych w oknie.
        loaded_records = dict(self.records_by_path)

        self._analysis_running = True
        self.run_button.configure(state=tk.DISABLED)
        # Wyszarza też krój czcionki — analiza rysuje nim swoje pliki
        self._update_action_states()
        self.log(t("log_analysis_start", n=len(files_for_run)))

        def worker() -> None:
            try:
                run_pipeline(
                    input_files=files_for_run,
                    output_dir=out_dir,
                    generate_plots=want_plots,
                    generate_pdf=want_pdf,
                    generate_json=want_json,
                    generate_svg=want_svg,
                    processing_options=options,
                    reference=reference,
                    spectral_background=want_spectral_background,
                    logger=self.log,
                    preloaded_records=loaded_records,
                    image_size=image_size,
                    font_scale=skala_pisma,
                    palette=paleta,
                )
                self.log(t("log_analysis_done"))
                self._run_on_ui_thread(
                    lambda: messagebox.showinfo(
                        t("dlg_done_title"), t("dlg_analysis_done_msg", out_dir=out_dir)
                    )
                )
            except Exception as exc:
                self.log(t("log_analysis_error", exc=exc))
                message = str(exc)
                self._run_on_ui_thread(
                    lambda: messagebox.showerror(t("dlg_error_title"), message)
                )
            finally:
                # Stan przycisku zależy też od tego, czy coś jest zaznaczone —
                # ustawienie go wprost na „aktywny" pomijało tamten warunek
                self._analysis_running = False
                self._run_on_ui_thread(self._update_action_states)

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()


# Wybór języka i rysowanie flag siedzą w `startup` — module, który nie ciągnie
# za sobą bibliotek liczbowych. Okno powitalne pokazuje się dzięki temu, zanim
# one się wczytają.


def open_main_window(splash: tk.Tk | None = None) -> int:
    """Buduje okno główne. Język musi być już wybrany.

    `splash` to okno powitalne, które zostaje na ekranie na czas wczytywania
    bibliotek i budowania interfejsu — znika dopiero wtedy, gdy jest już co
    pokazać w jego miejsce.
    """
    # Identyfikator aplikacji przed oknem, inaczej pasek zadań pokaże ikonę
    # Pythona; ikona okna to jeszcze co innego niż ikona pliku wykonywalnego.
    from .startup import ustaw_identyfikator_aplikacji, ustaw_ikone

    ustaw_identyfikator_aplikacji()
    root = tk.Tk()
    ustaw_ikone(root)
    app = SpektroMetrykaApp(root)

    if splash is not None:
        from .startup import close_splash

        close_splash(splash)
        # Okno powitalne powstaje pierwsze, więc to ono jest dla biblioteki
        # tkinter oknem domyślnym. Przy jego zamknięciu tkinter kasuje ten
        # wskaźnik i każda zmienna tworzona później — a bez wskazanego okna
        # tworzy je cała zakładka Styl, karta porównania i okno archiwum —
        # kończyła się błędem „Too early to create variable: no default root
        # window". Program otwierał się normalnie i psuł dopiero przy pierwszym
        # wczytaniu plików. Przekazuję więc tę rolę oknu głównemu.
        _ustaw_okno_domyslne(root)

    root.protocol("WM_DELETE_WINDOW", app.zamknij)
    root.mainloop()
    return 0


def main() -> int:
    """Pełne uruchomienie: wybór języka, potem okno główne.

    Wersja zbudowana jako program Windows nie przechodzi tędy — `run_gui.py`
    pyta o język, zanim zaimportuje ten moduł, żeby okno pojawiło się przed
    wczytaniem bibliotek liczbowych. Tutaj kolejność jest odwrotna, bo sam
    import już się wykonał.
    """
    from .startup import ask_language

    splash = ask_language()
    return open_main_window(splash)


if __name__ == "__main__":
    raise SystemExit(main())
