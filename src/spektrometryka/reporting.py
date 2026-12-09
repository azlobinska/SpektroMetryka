"""Raport PDF: strona tytułowa, tabele parametrów, wykresy, ostrzeżenia.

Składany backendem PDF matplotliba, bez dodatkowej biblioteki do dokumentów —
program i tak rysuje wykresy tą biblioteką, a mniej zależności znaczy mniejszą
paczkę i krótszy start.

Ostrzeżenia nie są dekoracją: mówią, których liczb nie wolno czytać wprost —
widma uciętego na brzegu zakresu, wskaźników oddawania barw przy dużym |Duv|,
temperatury barwowej poza zakresem wiarygodności. Próg |Duv| bierze się
z `analysis`, żeby tekst raportu nie mógł się rozejść z warunkiem w kodzie.
"""
from __future__ import annotations

import itertools
import math
import textwrap
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure
from matplotlib.image import imread
from matplotlib.lines import Line2D

import pandas as pd

from . import APP_NAME, __version__
from .analysis import (
    CCT_MAX_K as _CCT_MAX_K,
    CCT_MIN_K as _CCT_MIN_K,
    _DUV_LIMIT as _DUV_TOLERANCE,
    SET_STATISTICS,
    ansi_verdict_is_borderline,
    format_mean_sd,
    set_statistics,
)
from .compare import relabel_metrics
from .conditions import (
    MeasurementConditions,
    conditions_from_metrics,
    conditions_sections,
)
from .i18n import t
from .models import SpectrumMetrics

# Format strony — A4 poziomo (cale)
_PAGE = (11.69, 8.27)


def _page_figure() -> Figure:
    """Strona raportu jako rysunek z płótnem Agg, bez `pyplot`.

    Raport powstaje w wątku analizy. `pyplot` w programie z oknem zakładał przy
    każdej stronie ukryte okno Tk w tym wątku, a jego sprzątanie z wątku okna
    wywracało program — patrz `visualization._new_figure`.
    """
    fig = Figure(figsize=_PAGE)
    FigureCanvasAgg(fig)
    return fig

# Ile znaków mieści się w kolumnie tekstu strony narracyjnej. Kolumna zajmuje
# około 10 cali, a znak pisma o rozmiarze 10.5 pkt ma średnio 0.0875 cala.
_TEXT_COLUMN_CHARS = 112

# Rozmieszczenie tekstu na stronie narracyjnej, w ułamkach wysokości strony:
# od którego miejsca zaczyna się tekst, poniżej którego już się nie pisze
# i ile miejsca zajmuje nagłówek sekcji, wiersz tekstu oraz odstęp po sekcji.
#
# Odstęp 0,033 wysokości strony A4 w poziomie to 0,27 cala, czyli 19,6 punktu
# interlinii na pismo o rozmiarze 10,5 punktu — prawie dwukrotność wysokości
# pisma. Strona kończyła się przez to w połowie treści, a podsumowanie łamało
# się na dwie, zostawiając na drugiej jeden wiersz. Przy 0,029 interlinia ma
# 16,7 punktu, czyli nadal półtorej wysokości pisma, a na stronę wchodzą trzy
# wiersze więcej.
_TEXT_TOP = 0.855
_TEXT_BOTTOM = 0.045
_TEXT_HEIGHTS = {"naglowek": 0.038, "wiersz": 0.029, "odstep": 0.020}

# Progi słownej oceny SAM [°]. Sama miara pochodzi z Kruse et al. (1993),
# natomiast granice 1°, 3° i 5° to wartości robocze przyjęte na potrzeby tych
# pomiarów — nie zostały odczytane z tamtej pracy i nie należy ich jej
# przypisywać. Poniżej 1° widma z tych zestawów są praktycznie nieodróżnialne
# kształtem.
_SAM_IDENTICAL = 1.0
_SAM_VERY_SIMILAR = 3.0
_SAM_SIMILAR = 5.0

# Progi rozrzutu CCT [K] dla oceny jednorodności partii
_CCT_SPREAD_TIGHT = 100.0
_CCT_SPREAD_MODERATE = 300.0

# Progi rozrzutu długości fali piku [nm]
_PEAK_SPREAD_TIGHT = 2.0
_PEAK_SPREAD_MODERATE = 5.0

# Zakres widzialny, na którym wyznaczane są współrzędne chromatyczności.
# Widmo węższe jest uzupełniane zerami, co zniekształca wynik.
_VISIBLE_MIN_NM = 380.0
_VISIBLE_MAX_NM = 780.0

# Ile par widm pokazać w raporcie. Liczba par rośnie z kwadratem liczby próbek —
# przy 55 widmach jest ich 1485, a przy 400 blisko 80 tysięcy. Wypisanie wszystkich
# rozdęłoby raport do tysięcy stron, więc pokazuję tylko najbardziej odstające;
# komplet trafia do pliku CSV.
_MAX_PAIRWISE_ROWS = 40

# Najniższa wartość R9, przy której oddawanie nasyconej czerwieni uznaje się za
# akceptowalne. Wymagają jej m.in. programy certyfikacji oświetlenia (Energy Star,
# California Title 24) właśnie dlatego, że wskaźnik ogólny Ra tego nie wychwytuje.
_R9_ACCEPTABLE = 50.0

# Udział próbek o ujemnej irradiancji, powyżej którego zgłaszam przesunięcie zera.
# Pojedyncze punkty poniżej zera mieszczą się w szumie detektora i nie zmieniają
# wyników; kilka procent oznacza już systematyczny błąd bazy.
_NEGATIVE_SHARE_LIMIT = 0.02

# Progi słownej oceny Ra. Sam wskaźnik pochodzi z CIE 13.3, ale podział na
# „bardzo dobry / dobry / dostateczny" już nie — to klasyfikacja przyjęta
# z praktyki oświetleniowej i nie należy jej przypisywać normie.
_RA_EXCELLENT = 90.0
_RA_GOOD = 80.0
_RA_FAIR = 70.0


# ---------------------------------------------------------------------------
# Formatowanie
# ---------------------------------------------------------------------------

def _fmt(value: object, precision: int = 2, suffix: str = "") -> str:
    """Formatuje liczbę do tabeli. Braki danych jako '–'."""
    if value is None:
        return "–"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if number != number:  # NaN
        return "–"
    return f"{number:.{precision}f}{suffix}"


def _shorten(text: str, limit: int = 40) -> str:
    """Skraca długi tekst od lewej — końcówka ścieżki niesie więcej informacji."""
    return text if len(text) <= limit else "…" + text[-(limit - 1):]


def _spread(values: list[float]) -> float | None:
    """Rozstęp (max - min) albo None dla pustej listy."""
    clean = [v for v in values if v is not None and v == v]
    return (max(clean) - min(clean)) if clean else None


def _mean(values: list[float]) -> float | None:
    clean = [v for v in values if v is not None and v == v]
    return (sum(clean) / len(clean)) if clean else None


# ---------------------------------------------------------------------------
# Strony raportu
# ---------------------------------------------------------------------------

def _title_page(pdf: PdfPages, context: ReportContext) -> None:
    fig = _page_figure()
    fig.patch.set_facecolor("#ffffff")

    fig.text(0.5, 0.72, t("rep_title"),
             ha="center", fontsize=26, fontweight="bold", color="#1a2a3a")
    fig.text(0.5, 0.655, t("rep_subtitle"),
             ha="center", fontsize=13, color="#5a6a7a")

    # Linia oddzielająca
    fig.add_artist(Line2D([0.22, 0.78], [0.60, 0.60],
                          color="#1a2a3a", linewidth=1.6))

    rows = [
        (t("rep_generated_at"), context.generated_at),
        # Nazwa obok wersji: z samego „1.1.0" nie wynikało, jaki program
        # zrobił raport, a nazwa zmieniła się w trakcie pracy nad programem
        (t("rep_app"), f"{APP_NAME} {context.app_version}"),
        (t("rep_sample_count"), str(context.sample_count)),
        (t("rep_parse_errors"), str(context.parse_errors)),
        (t("rep_processing"), _shorten(context.processing_label)),
        (t("rep_output_dir"), _shorten(context.output_label)),
    ]

    y = 0.50
    for label, value in rows:
        fig.text(0.22, y, f"{label}:", fontsize=11.5, color="#5a6a7a", ha="left")
        fig.text(0.52, y, value, fontsize=11.5, color="#1a2a3a",
                 ha="left", fontweight="bold")
        y -= 0.048

    fig.text(0.5, 0.08,
             t("rep_footnote", min=_CCT_MIN_K, max=_CCT_MAX_K),
             ha="center", fontsize=8.5, color="#8a9aaa", style="italic")

    pdf.savefig(fig)


def _wrap_line(line: str) -> list[str]:
    """Dzieli akapit na wiersze mieszczące się w szerokości kolumny tekstu.

    Wcięcie punktu wyliczeniowego przenosimy na kolejne wiersze, żeby lista
    pozostała czytelna po zawinięciu.
    """
    stripped = line.lstrip()
    indent = " " * (len(line) - len(stripped))
    if stripped.startswith("• "):
        hanging = indent + "  "
    else:
        hanging = indent

    wrapped = textwrap.wrap(
        line,
        width=_TEXT_COLUMN_CHARS,
        subsequent_indent=hanging,
        break_long_words=False,
        break_on_hyphens=False,
    )
    return wrapped or [""]


def _text_elements(
    sections: list[tuple[str, list[str]]],
) -> list[tuple[str, str]]:
    """Sekcje jako płaska lista elementów do rozmieszczenia na stronach.

    Wiersze zawijam tutaj, a nie przy rysowaniu. Przy `wrap=True` matplotlib
    wyrównuje wielowierszowy tekst do linii bazowej ostatniego wiersza, więc
    długi akapit rósłby w górę i wchodził na nagłówek — a strona nie wiedziałaby,
    ile miejsca zajął.
    """
    elements: list[tuple[str, str]] = []
    for heading, lines in sections:
        if heading:
            elements.append(("naglowek", heading))
        for line in lines:
            elements.extend(("wiersz", fragment) for fragment in _wrap_line(line))
        elements.append(("odstep", ""))
    return elements


def _paginate_text(elements: list[tuple[str, str]]) -> list[list[tuple[str, str]]]:
    """Rozkłada elementy na strony tak, żeby żaden wiersz nie przepadł.

    Pętla rysująca przerywała dawniej przy `y < 0.05` i resztę wierszy po prostu
    gubiła. Na stronie podsumowania ginęły w ten sposób dwie z pięciu par
    wymagających uwagi — bez śladu, że czegoś brakuje. Teraz treść przechodzi na
    następną stronę, tak jak przy tabelach.
    """
    pages: list[list[tuple[str, str]]] = []
    current: list[tuple[str, str]] = []
    y = _TEXT_TOP
    heading = ""

    for index, (kind, text) in enumerate(elements):
        needed = _TEXT_HEIGHTS[kind]
        if kind == "naglowek":
            # Nagłówek bez choćby jednego wiersza pod sobą zostawałby sam na dole
            needed += _TEXT_HEIGHTS["wiersz"]
        if kind != "odstep" and y - needed < _TEXT_BOTTOM and current:
            pages.append(current)
            current, y = [], _TEXT_TOP
            # Przerwana sekcja dostaje swój nagłówek jeszcze raz, inaczej
            # następna strona zaczynałaby się wierszami bez wiadomo czego
            if kind == "wiersz" and heading:
                current.append(("naglowek", heading))
                y -= _TEXT_HEIGHTS["naglowek"]
        if kind == "naglowek":
            heading = text
        elif kind == "odstep":
            heading = ""
            if not current:
                continue        # odstęp na początku strony nic nie wnosi
        current.append((kind, text))
        y -= _TEXT_HEIGHTS[kind]

    if current:
        pages.append(current)
    return pages or [[]]


def _narrative_page(pdf: PdfPages, title: str, sections: list[tuple[str, list[str]]]) -> None:
    """Strona tekstowa: nagłówek + sekcje z punktami; przy nadmiarze treści kolejne."""
    pages = _paginate_text(_text_elements(sections))

    for number, page in enumerate(pages, start=1):
        fig = _page_figure()
        fig.patch.set_facecolor("#ffffff")

        # Licznik stron jak przy tabelach wielostronicowych
        heading = title if len(pages) == 1 else f"{title}  ({number}/{len(pages)})"
        fig.text(0.06, 0.93, heading, fontsize=19, fontweight="bold", color="#1a2a3a")
        fig.add_artist(Line2D([0.06, 0.94], [0.905, 0.905],
                              color="#1a2a3a", linewidth=1.2))

        y = _TEXT_TOP
        for kind, text in page:
            if kind == "naglowek":
                fig.text(0.06, y, text, fontsize=12.5, fontweight="bold", color="#2c4a6a")
            elif kind == "wiersz":
                fig.text(0.085, y, text, fontsize=10.5, color="#2a3a4a")
            y -= _TEXT_HEIGHTS[kind]

        pdf.savefig(fig)


def _auto_col_widths(df: pd.DataFrame) -> list[float]:
    """Szerokości kolumn proporcjonalne do najdłuższej zawartości.

    Bez tego matplotlib rozdziela szerokość równo i długie nazwy próbek
    zostają przycięte, a szerokie nagłówki nachodzą na sąsiednie kolumny.
    """
    weights: list[float] = []
    for column in df.columns:
        longest = max(
            [len(str(column))] + [len(str(v)) for v in df[column].tolist()]
        )
        # +2 na margines wewnętrzny komórki
        weights.append(longest + 2.0)

    total = sum(weights)
    return [w / total for w in weights]


def _table_pages(
    pdf: PdfPages,
    title: str,
    df: pd.DataFrame,
    rows_per_page: int = 22,
    col_widths: list[float] | None = None,
    note: str | None = None,
) -> None:
    """Renderuje tabelę z paginacją — żaden wiersz nie zostaje ucięty.

    `note` to jedno zdanie pod tabelą na jej pierwszej stronie. Stała wcześniej
    na osobnej stronie, która poza nim była pusta.
    """
    if df.empty:
        return

    if col_widths is None:
        col_widths = _auto_col_widths(df)

    total = len(df)
    page_count = max(1, (total + rows_per_page - 1) // rows_per_page)

    for page_index in range(page_count):
        chunk = df.iloc[page_index * rows_per_page:(page_index + 1) * rows_per_page]

        fig = _page_figure()
        ax = fig.add_subplot(111)
        ax.axis("off")

        heading = title if page_count == 1 else f"{title}  ({page_index + 1}/{page_count})"
        ax.set_title(heading, fontsize=15, fontweight="bold",
                     color="#1a2a3a", pad=18, loc="left")

        table = ax.table(
            cellText=chunk.values,
            colLabels=chunk.columns,
            loc="upper center",
            cellLoc="center",
            colWidths=col_widths,
        )
        table.auto_set_font_size(False)
        table.set_fontsize(7.5)
        table.scale(1, 1.45)

        # Stylizacja: nagłówek ciemny, wiersze naprzemiennie
        for (row, _col), cell in table.get_celld().items():
            cell.set_edgecolor("#d5dde5")
            cell.set_linewidth(0.6)
            if row == 0:
                cell.set_facecolor("#1a2a3a")
                cell.set_text_props(color="#ffffff", fontweight="bold")
                cell.set_height(cell.get_height() * 1.35)
            elif row % 2 == 0:
                cell.set_facecolor("#f4f7fa")

        _dopasuj_szerokosci_kolumn(fig, ax, table)
        if note and page_index == 0:
            obrys = table.get_window_extent(fig.canvas.get_renderer()).transformed(
                fig.transFigure.inverted())
            fig.text(obrys.x0, obrys.y0 - 0.02, "\n".join(_wrap_line(note)), fontsize=9,
                     color="#4a5a6a", ha="left", va="top")
        pdf.savefig(fig, bbox_inches="tight")


def _dopasuj_szerokosci_kolumn(fig: Figure, ax, table, najmniejsze_pismo: float = 6.0) -> None:
    """Szerokości kolumn zmierzone na stronie, a nie policzone ze znaków.

    Liczba znaków to tylko przybliżenie: pogrubiony nagłówek „FWHM [nm]", a po
    jego poprawieniu nazwy próbek z szerokimi literami wychodziły za swoją
    kolumnę o kilka pikseli. Mierzę więc teksty, dzielę szerokość tabeli według
    potrzeb, a gdy całość nie mieści się w szerokości strony, zmniejszam pismo.
    """
    renderer = fig.canvas.get_renderer()
    komorki = table.get_celld()
    kolumny = sorted({kolumna for _, kolumna in komorki})
    if not kolumny:
        return
    dostepne = ax.get_window_extent(renderer).width
    margines = 10.0

    def zmierz() -> dict[int, float]:
        potrzebne = {kolumna: 0.0 for kolumna in kolumny}
        for (_, kolumna), komorka in komorki.items():
            szerokosc = komorka.get_text().get_window_extent(renderer).width + margines
            potrzebne[kolumna] = max(potrzebne[kolumna], szerokosc)
        return potrzebne

    potrzebne = zmierz()
    for _proba in range(6):
        razem = sum(potrzebne.values())
        pismo = next(iter(komorki.values())).get_text().get_fontsize()
        if razem <= dostepne or pismo <= najmniejsze_pismo:
            break
        # Margines komórki nie maleje razem z pismem, więc liczę sam tekst
        teksty = razem - margines * len(kolumny)
        miejsce = dostepne - margines * len(kolumny)
        table.set_fontsize(max(najmniejsze_pismo, pismo * miejsce / max(teksty, 1.0) * 0.98))
        potrzebne = zmierz()

    # Szerokości ustawiam zawsze, także gdy pętla wyczerpała próby — wcześniej
    # zostawały wtedy te policzone ze znaków i nagłówek wystawał za kolumnę.
    # Wolne miejsce rozdzielam proporcjonalnie; gdy go brakuje nawet przy
    # najmniejszym piśmie, kolumny dostają tyle, ile potrzebują, a tabela wychodzi
    # szerzej — zapis z bbox_inches="tight" ją obejmie.
    skala = max(dostepne / sum(potrzebne.values()), 1.0)
    for (_, kolumna), komorka in komorki.items():
        komorka.set_width(potrzebne[kolumna] * skala / dostepne)


# ---------------------------------------------------------------------------
# Interpretacja wyników
# ---------------------------------------------------------------------------

# Przerwa, powyżej której uznaję maksima za osobne grupy. Odpowiada szerokości
# wąskiego piku diody — bliżej położone maksima opisuje już jedna średnia.
_PEAK_GROUP_GAP_NM = 25.0


def _split_by_gap(items: list, key, gap_nm: float) -> list[list]:
    """Dzieli zbiór na skupiska rozdzielone przerwą większą niż `gap_nm`."""
    usable = sorted((item for item in items if key(item) is not None), key=key)
    if not usable:
        return []

    groups: list[list] = [[usable[0]]]
    for item in usable[1:]:
        if key(item) - key(groups[-1][-1]) > gap_nm:
            groups.append([item])
        else:
            groups[-1].append(item)
    return groups


def _peak_groups(peaks: list[float], gap_nm: float = _PEAK_GROUP_GAP_NM) -> list[list[float]]:
    """Dzieli długości fali maksimów na rozdzielone skupiska.

    Diody białe mają maksimum przy pompie niebieskiej albo przy luminoforze,
    więc zbiór potrafi być dwudzielny. Uśrednianie takiego zbioru daje wartość
    spomiędzy grup, której nie odpowiada żaden pomiar.
    """
    return _split_by_gap(peaks, lambda value: value, gap_nm)


def _metric_peak_groups(
    metrics: list[SpectrumMetrics],
    gap_nm: float = _PEAK_GROUP_GAP_NM,
) -> list[list[SpectrumMetrics]]:
    """To samo skupianie, ale z zachowaniem przypisania próbek.

    Pozwala opisać osobno każdą grupę wielkościami, które zależą od tego, który
    pik jest najwyższy — przede wszystkim szerokością połówkową.
    """
    return _split_by_gap(metrics, lambda metric: metric.peak_wavelength_nm, gap_nm)


def _build_summary_sections(
    metrics: list[SpectrumMetrics],
    pairwise_df: pd.DataFrame,
) -> list[tuple[str, list[str]]]:
    """Buduje interpretację słowną — nie tylko liczby, ale wnioski."""
    sections: list[tuple[str, list[str]]] = []

    peaks = [m.peak_wavelength_nm for m in metrics]
    ccts = [m.cct_K for m in metrics if m.cct_K is not None and m.cct_valid]
    luxes = [m.illuminance_lux for m in metrics if m.illuminance_lux is not None]
    fwhms = [m.fwhm_nm for m in metrics if m.fwhm_nm is not None]

    # --- Charakterystyka zbioru ---
    overview: list[str] = [t("rep_analysed", n=len(metrics))]

    # Średnia z długości fali piku ma sens tylko wtedy, gdy maksima leżą blisko
    # siebie. Dla zbioru diod o pikach przy 454 i 633 nm wypadałaby przy 580 nm,
    # gdzie nie ma maksimum żadna próbka — opisywałaby pomiar, którego nie ma.
    peak_spread = _spread(peaks)
    groups = _metric_peak_groups(metrics)
    if len(groups) > 1:
        overview.append(t(
            "rep_peak_groups",
            n=len(groups),
            groups="; ".join(
                f"{_fmt(_mean([m.peak_wavelength_nm for m in group]), 1)} nm × {len(group)}"
                for group in groups
            ),
        ))
    else:
        peak_mean = _mean(peaks)
        if peak_mean is not None:
            overview.append(t("rep_mean_peak", mean=peak_mean, spread=_fmt(peak_spread, 1)))

    # Szerokość połówkową mierzy się wokół najwyższego maksimum, więc przy zbiorze
    # dwudzielnym opisuje ona raz wąski pik pompy, a raz szerokie pasmo luminoforu.
    # Średnia z obu naraz jest tak samo pusta jak średnia z samych maksimów: dla
    # pomiarów testowych wychodziło 97,9 nm przy próbkach mających 26 albo 85–158 nm.
    fwhm_groups = [
        (group, [m.fwhm_nm for m in group if m.fwhm_nm is not None])
        for group in groups
    ] if len(groups) > 1 else []
    described = [(group, widths) for group, widths in fwhm_groups if widths]

    if described:
        overview.append(t(
            "rep_fwhm_groups",
            groups="; ".join(
                f"{_fmt(_mean([m.peak_wavelength_nm for m in group]), 1)} nm → "
                f"{_fmt(_mean(widths), 1)} nm × {len(widths)}"
                for group, widths in described
            ),
        ))
    elif fwhms:
        overview.append(
            t("rep_mean_fwhm", mean=_mean(fwhms), spread=_fmt(_spread(fwhms), 1))
        )
    if ccts:
        overview.append(
            t("rep_mean_cct", mean=_mean(ccts), min=min(ccts), max=max(ccts))
        )
    else:
        overview.append(t("rep_no_cct"))
    if luxes:
        overview.append(
            t("rep_mean_lux", mean=_mean(luxes), min=min(luxes), max=max(luxes))
        )

    # Wskaźniki oddawania barw liczy się względem wzorca dobranego po temperaturze
    # barwowej, więc przy niepewnej CCT nie znaczą tego, co mają znaczyć. Statystyka
    # zestawów pomijała takie próbki od początku, a ta strona brała je do średniej —
    # ten sam zbiór miał przez to dwa różne średnie R9.
    ras = [m.cri_ra for m in metrics if m.cri_ra is not None and m.cct_valid]
    if ras:
        ra_mean = _mean(ras)
        if ra_mean >= _RA_EXCELLENT:
            ra_verdict = t("rep_ra_excellent")
        elif ra_mean >= _RA_GOOD:
            ra_verdict = t("rep_ra_good")
        elif ra_mean >= _RA_FAIR:
            ra_verdict = t("rep_ra_fair")
        else:
            ra_verdict = t("rep_ra_poor")
        overview.append(
            t("rep_mean_ra", mean=ra_mean, verdict=ra_verdict, min=min(ras), max=max(ras))
        )

    nines = [m.cri_r9 for m in metrics if m.cri_r9 is not None and m.cct_valid]
    if nines:
        overview.append(
            t("rep_mean_r9", mean=_mean(nines), min=min(nines), max=max(nines))
        )

    sections.append((t("rep_sec_overview"), overview))

    # --- Ocena jednorodności ---
    homogeneity: list[str] = []

    if peak_spread is not None and len(metrics) > 1:
        if peak_spread <= _PEAK_SPREAD_TIGHT:
            verdict = t("rep_peak_tight")
        elif peak_spread <= _PEAK_SPREAD_MODERATE:
            verdict = t("rep_peak_moderate")
        else:
            verdict = t("rep_peak_low")
        homogeneity.append(t("rep_peak_match", verdict=verdict, spread=peak_spread))

    if len(ccts) > 1:
        cct_spread = max(ccts) - min(ccts)
        if cct_spread <= _CCT_SPREAD_TIGHT:
            verdict = t("rep_cct_tight")
        elif cct_spread <= _CCT_SPREAD_MODERATE:
            verdict = t("rep_cct_moderate")
        else:
            verdict = t("rep_cct_low")
        homogeneity.append(t("rep_cct_match", verdict=verdict, spread=cct_spread))

    # Rozrzut CCT w kelwinach nie mówi, jak bardzo różnią się barwy: te same
    # 100 K to Δu′v′ = 0,0047 przy 2700 K i 0,0012 przy 6500 K, bo skala
    # kelwinów nie jest percepcyjnie równomierna — przy ciepłym końcu ten sam
    # werdykt „barwa stabilna" opisuje różnicę czterokrotnie większą. CIE
    # zaleca wyrażać tolerancję chromatyczności przez Δu′v′ (przypomina o tym
    # Durmus 2022), a program i tak liczy u′v′ dla każdej próbki, więc podaję
    # rozrzut barwy obok rozrzutu temperatury. Bez werdyktu: progu
    # dostrzegalności nie mam z czego zacytować.
    uv = [(m.cie1976_u, m.cie1976_v) for m in metrics
          if m.cie1976_u is not None and m.cie1976_v is not None]
    if len(uv) > 1:
        homogeneity.append(t("rep_uv_spread", spread=max(
            math.hypot(a[0] - b[0], a[1] - b[1])
            for a, b in itertools.combinations(uv, 2)
        )))

    if not pairwise_df.empty and "sam_deg" in pairwise_df.columns:
        sam_values = pairwise_df["sam_deg"].dropna()
        if not sam_values.empty:
            sam_max = float(sam_values.max())
            # Progi domknięte, tak samo jak przy rozrzucie piku i temperatury
            # barwowej wyżej. Przy ostrych nierównościach kąt dokładnie równy
            # progowi dawał sprzeczny raport: werdykt mówił „co najmniej jedna
            # para różni się istotnie", a lista par odstających — zbudowana
            # warunkiem `> _SAM_SIMILAR` — zostawała pusta, więc raport
            # oznajmiał w tym samym miejscu „brak par przekraczających próg 5°".
            if sam_max <= _SAM_IDENTICAL:
                verdict = t("rep_sam_identical")
            elif sam_max <= _SAM_VERY_SIMILAR:
                verdict = t("rep_sam_very_similar")
            elif sam_max <= _SAM_SIMILAR:
                verdict = t("rep_sam_similar")
            else:
                verdict = t("rep_sam_different")
            homogeneity.append(t(
                "rep_sam_match",
                verdict=verdict,
                mean=float(sam_values.mean()),
                max=sam_max,
            ))

    if not homogeneity:
        homogeneity.append(t("rep_need_two"))
    sections.append((t("rep_sec_homogeneity"), homogeneity))

    # --- Pary odstające ---
    if not pairwise_df.empty and "sam_deg" in pairwise_df.columns:
        outliers = pairwise_df[pairwise_df["sam_deg"] > _SAM_SIMILAR]
        if not outliers.empty:
            lines = [t("rep_outliers_found", n=len(outliers), threshold=_SAM_SIMILAR)]
            for _, row in outliers.head(5).iterrows():
                lines.append(
                    f"   • {row['sample_left']} ↔ {row['sample_right']}:  "
                    f"SAM = {row['sam_deg']:.2f}°,  NRMSE = {_fmt(row.get('nrmse_pct'), 1)}%"
                )
            sections.append((t("rep_sec_outliers"), lines))
        else:
            sections.append((
                t("rep_sec_outliers"),
                [t("rep_outliers_none", threshold=_SAM_SIMILAR)],
            ))

    return sections


def _build_warnings(metrics: list[SpectrumMetrics], normalized: bool = False) -> list[str]:
    """Wykrywa problemy jakościowe wymagające uwagi operatora."""
    warnings: list[str] = []

    def _examples(names: list[str]) -> str:
        return ", ".join(names[:3])

    # Na początku, bo dotyczy odczytu wszystkich pozostałych liczb w raporcie
    if normalized:
        warnings.append(t("rep_note_normalized"))

    no_chroma = [m.sample_name for m in metrics if not m.chroma_valid]
    if no_chroma:
        warnings.append(
            t("rep_warn_no_chroma", n=len(no_chroma), samples=_examples(no_chroma))
        )

    # `cct_valid` bywa fałszywe z dwóch powodów: temperatura poza zakresem albo
    # zbyt duże |Duv|. Ten komunikat mówi wyłącznie o zakresie, więc pytam wprost
    # o zakres — wcześniej próbka o CCT 4750 K i Duv 0,0065 trafiała i tutaj,
    # i do ostrzeżenia o Duv, a zdanie o „CCT poza 2000–12 500 K" było o niej
    # nieprawdą.
    cct_out = [
        m.sample_name for m in metrics
        if m.cct_K is not None and not (_CCT_MIN_K <= m.cct_K <= _CCT_MAX_K)
    ]
    if cct_out:
        warnings.append(t(
            "rep_warn_cct_range",
            n=len(cct_out),
            min=_CCT_MIN_K,
            max=_CCT_MAX_K,
            samples=_examples(cct_out),
        ))

    # Irradiancja ujemna oznacza przesunięcie zera detektora. Pojedyncze próbki
    # to szum, ale kilka procent zaniża całkowanie i przesuwa centroid.
    negative = [
        m.sample_name for m in metrics
        if m.negative_share is not None and m.negative_share > _NEGATIVE_SHARE_LIMIT
    ]
    if negative:
        worst = max(
            m.negative_share for m in metrics if m.negative_share is not None
        )
        # Skala skutku, nie tylko jego obecność. Ostrzeżenie zapala się dla
        # każdego pomiaru z tego spektrometru, więc bez tej liczby nie dawało się
        # odróżnić przesunięcia nieszkodliwego od takiego, które trzeba poprawić.
        effects = [
            m.negative_area_ratio for m in metrics if m.negative_area_ratio is not None
        ]
        worst_effect = max(effects) if effects else 0.0
        warnings.append(t(
            "rep_warn_negative_values",
            n=len(negative),
            percent=f"{worst * 100:.0f}",
            effect=f"{worst_effect * 100:.1f}",
            samples=_examples(negative),
        ))

    # Zgodność z ANSI C78.377 zamienia pomiar w rozstrzygnięcie: czy egzemplarz
    # nadaje się do zadeklarowanej klasy barwy, czy nie
    classified = [m for m in metrics if m.ansi_nominal_cct_K is not None]
    off_spec = [m.sample_name for m in classified if not m.ansi_compliant]
    if off_spec:
        warnings.append(t(
            "rep_warn_ansi",
            n=len(off_spec), total=len(classified), samples=_examples(off_spec),
            threshold=_DUV_TOLERANCE,
        ))

    # Przy samej granicy klasy nasz prostokąt i czworokąt normy rozchodzą się,
    # a pas Duv dodatkowo centrujemy na zerze bez potwierdzenia w tekście
    # normy. Werdykt „mieści się" albo „nie mieści się" podany tam bez
    # zastrzeżenia brzmiałby pewniej, niż na to pozwala kryterium.
    borderline = [
        m.sample_name for m in classified
        if ansi_verdict_is_borderline(m.cct_K, m.duv)
    ]
    if borderline:
        warnings.append(t(
            "rep_warn_ansi_borderline",
            n=len(borderline), samples=_examples(borderline),
        ))

    no_fwhm = [m.sample_name for m in metrics if m.fwhm_nm is None]
    if no_fwhm:
        warnings.append(
            t("rep_warn_no_fwhm", n=len(no_fwhm), samples=_examples(no_fwhm))
        )

    # Pik na krawędzi zakresu pomiarowego — sygnał może być obcięty
    clipped = [
        m.sample_name for m in metrics
        if abs(m.peak_wavelength_nm - m.min_wavelength_nm) < 1.0
        or abs(m.peak_wavelength_nm - m.max_wavelength_nm) < 1.0
    ]
    if clipped:
        warnings.append(
            t("rep_warn_clipped", n=len(clipped), samples=_examples(clipped))
        )

    incomplete = [
        m.sample_name for m in metrics
        if m.min_wavelength_nm > _VISIBLE_MIN_NM or m.max_wavelength_nm < _VISIBLE_MAX_NM
    ]
    if incomplete:
        warnings.append(
            t("rep_warn_range", n=len(incomplete), samples=_examples(incomplete))
        )

    off_locus = [
        m.sample_name for m in metrics
        if m.duv is not None and abs(m.duv) > _DUV_TOLERANCE
    ]
    if off_locus:
        warnings.append(t(
            "rep_warn_duv",
            n=len(off_locus),
            threshold=_DUV_TOLERANCE,
            samples=_examples(off_locus),
        ))

    # Ostrzeżenie o Duv objęło już wskaźniki oddawania barw dla źródeł
    # odsuniętych od krzywej Plancka. Zostają te, które leżą blisko niej,
    # a mimo to nie mają sensownej temperatury barwowej, bo wypada poza
    # zakresem — tak wychodzą źródła nasycone: czysta czerwień dostaje 587 K
    # przy |Duv| = 0,0007, więc tamto ostrzeżenie o niej milczy, a Ra = −40
    # stoi w tabeli. W oknie takie wartości są z gwiazdką.
    juz_opisane = set(off_locus)
    rendering_out = [
        m.sample_name for m in metrics
        if not m.rendering_valid and m.sample_name not in juz_opisane
        and any(w is not None for w in (m.cri_ra, m.cri_r9, m.tm30_rf, m.tm30_rg))
    ]
    if rendering_out:
        warnings.append(t(
            "rep_warn_rendering_range",
            n=len(rendering_out),
            samples=_examples(rendering_out),
        ))

    # Niskie R9 przy dobrym Ra to najczęstsza pułapka w ocenie białych diod:
    # wskaźnik ogólny wygląda przyzwoicie, a barwy ciepłe wypadają blado
    poor_red = [
        m.sample_name for m in metrics
        if m.cri_r9 is not None and m.cri_r9 < _R9_ACCEPTABLE
        and m.cri_ra is not None and m.cri_ra >= _RA_GOOD
    ]
    if poor_red:
        warnings.append(t(
            "rep_warn_r9",
            n=len(poor_red),
            threshold=_R9_ACCEPTABLE,
            samples=_examples(poor_red),
        ))

    weak = [m.sample_name for m in metrics if m.peak_value <= 0]
    if weak:
        warnings.append(t("rep_warn_weak", n=len(weak), samples=_examples(weak)))

    # Korekty wprowadzone przy odczycie pliku. Wynik policzono z danych już
    # poprawionych, więc bez tej informacji nie da się ocenić, na czym go oparto —
    # zamiana kolumn albo przeliczenie jednostek zmienia wszystkie wielkości naraz.
    corrected = [m for m in metrics if m.parser_notes]
    if corrected:
        distinct = sorted({note.strip() for m in corrected for note in m.parser_notes.split(";")})
        warnings.append(t(
            "rep_warn_parser_notes",
            n=len(corrected),
            notes="; ".join(distinct),
            samples=_examples([m.sample_name for m in corrected]),
        ))

    if not warnings:
        warnings.append(t("rep_warn_none"))

    return warnings


# ---------------------------------------------------------------------------
# Tabele
# ---------------------------------------------------------------------------

# Wskaźniki szczegółowe CIE 13.3. R15 (odcień skóry) nie należy do zestawu
# podstawowego normy, więc go tu nie ma.
_SPECIAL_INDICES: tuple[int, ...] = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14)


def _weakest_special_index(metrics: SpectrumMetrics) -> str:
    """Najniższy ze wskaźników R1–R14 wraz z jego numerem.

    Ra jest średnią z ośmiu pierwszych i wygładza pojedyncze załamania. Diody
    białe mają zwykle najsłabsze R9 (nasycona czerwień) albo R12 (nasycony
    błękit) — dopiero ta wartość mówi, czego w widmie brakuje.
    """
    available = [
        (index, getattr(metrics, f"cri_r{index}"))
        for index in _SPECIAL_INDICES
        if getattr(metrics, f"cri_r{index}", None) is not None
    ]
    if not available:
        return "–"
    index, value = min(available, key=lambda pair: pair[1])
    return f"R{index} = {value:.1f}"


def _colour_rendering_table(metrics: list[SpectrumMetrics]) -> pd.DataFrame:
    """Wskaźniki oddawania barw — osobno, bo razem z resztą tabela byłaby nieczytelna.

    Ra i R9 pochodzą z metody CIE 13.3, Rf i Rg z nowszej ANSI/IES TM-30-18.
    Zestawienie ich obok siebie pokazuje, czego nie widać po samym Ra.
    """
    rows = [
        {
            t("rep_col_sample"): m.sample_name,
            t("rep_col_ra"): _fmt(m.cri_ra, 1),
            t("rep_col_r9"): _fmt(m.cri_r9, 1),
            # Najsłabszy ze wskaźników szczegółowych mówi, której barwy brakuje —
            # sama średnia Ra to ukrywa
            t("rep_col_weakest"): _weakest_special_index(m),
            t("rep_col_rf"): _fmt(m.tm30_rf, 1),
            t("rep_col_rg"): _fmt(m.tm30_rg, 1),
            t("rep_col_sp"): _fmt(m.scotopic_photopic_ratio, 2),
            t("rep_col_ler"): _fmt(m.luminous_efficacy_lm_per_w, 0),
        }
        for m in metrics
    ]
    frame = pd.DataFrame(rows)

    # Bez żadnej wyznaczonej wartości tabela nie wnosi nic poza nazwami
    if frame.empty or (frame.drop(columns=[t("rep_col_sample")]) == "–").all().all():
        return pd.DataFrame()
    return frame


def _conditions_table(conditions: list[MeasurementConditions]) -> pd.DataFrame:
    """Warunki pomiaru próbka po próbce.

    Sekcja opisowa podaje zakresy dla całego zestawu, ta tabela pozwala wskazać
    konkretny pomiar — bez niej nie dałoby się powiedzieć, który egzemplarz
    zmierzono na starszej kalibracji.
    """
    known = [c for c in conditions if c.known]
    if not known:
        return pd.DataFrame()

    unknown = t("cond_unknown")

    rows = [
        {
            t("rep_col_sample"): c.sample_name,
            t("col_cond_date"): (
                c.measured_at.strftime("%Y-%m-%d %H:%M") if c.measured_at else unknown
            ),
            t("col_cond_temp"): _fmt(c.detector_temperature_C, 1),
            t("col_cond_integration"): _fmt(c.integration_time_s, 2),
            t("col_cond_signal"): _fmt(c.signal_level_pct, 1),
            t("col_cond_calibration"): (
                c.calibrated_at.strftime("%Y-%m-%d") if c.calibrated_at else unknown
            ),
            t("col_cond_age"): _fmt(c.calibration_age_days, 0),
        }
        for c in known
    ]
    return pd.DataFrame(rows)


def _photometric_table(metrics: list[SpectrumMetrics]) -> pd.DataFrame:
    """Tabela metryk fotometrycznych z czytelnymi nagłówkami i jednostkami."""
    rows = []
    for m in metrics:
        cct_text = _fmt(m.cct_K, 0)
        if m.cct_K is not None and not m.cct_valid:
            cct_text += " *"
        rows.append({
            t("rep_col_sample"): m.sample_name,
            t("rep_col_peak"): _fmt(m.peak_wavelength_nm, 1),
            t("rep_col_peak_value"): _fmt(m.peak_value, 3),
            t("rep_col_fwhm"): _fmt(m.fwhm_nm, 1),
            t("rep_col_integral"): _fmt(m.integrated_value, 2),
            t("rep_col_lux"): _fmt(m.illuminance_lux, 1),
            t("rep_col_cct"): cct_text,
            t("rep_col_duv"): _fmt(m.duv, 4),
            t("rep_col_cie_x"): _fmt(m.chroma_x, 4),
            t("rep_col_cie_y"): _fmt(m.chroma_y, 4),
            t("rep_col_dominant"): _fmt(m.dominant_wavelength_nm, 1),
            # Kolumna nazywa się „Czystość [%]", więc musi nieść procenty.
            # Raport drukował tu ułamek (0,074 zamiast 7,4), choć okno od
            # początku mnożyło przez sto — ta sama próbka miała w dwóch
            # miejscach wyniki różniące się stukrotnie.
            t("rep_col_purity"): ("–" if m.purity is None else f"{m.purity * 100:.1f}"),
            # Klasa ANSI z adnotacją, gdy próbka wypada poza jej tolerancję
            t("rep_col_ansi"): (
                "–" if m.ansi_nominal_cct_K is None
                else f"{m.ansi_nominal_cct_K} K" + ("" if m.ansi_compliant else " ✗")
            ),
        })
    return pd.DataFrame(rows)


# Kolumna źródłowa -> (klucz tłumaczenia nagłówka, liczba miejsc dziesiętnych)
_PAIR_COLUMNS: dict[str, tuple[str, int | None]] = {
    "sample_left": ("rep_col_sample_a", None),
    "sample_right": ("rep_col_sample_b", None),
    "sam_deg": ("rep_col_sam", 2),
    "nrmse_pct": ("rep_col_nrmse", 1),
    "rmse": ("rep_col_rmse", 3),
    "mae": ("rep_col_mae", 3),
    "corrcoef": ("rep_col_corr", 4),
    "delta_peak_nm": ("rep_col_d_peak", 1),
    "delta_uv": ("rep_col_d_uv", 4),
    "delta_cct_K": ("rep_col_d_cct", 0),
    "delta_illuminance_lux": ("rep_col_d_lux", 1),
}


def _pairwise_table(pairwise_df: pd.DataFrame) -> pd.DataFrame:
    # Różnica barwy w u′v′ zamiast xy — patrz `compare._compare_pair`. Obie są
    # w pliku CSV, a dwunasta kolumna na stronie raportu ściskałaby pozostałe.
    display = pairwise_df.drop(columns=["delta_xy"], errors="ignore")

    for column, (label_key, precision) in _PAIR_COLUMNS.items():
        if column not in display.columns:
            continue
        if precision is not None:
            display[column] = display[column].map(lambda v, p=precision: _fmt(v, p))
        display = display.rename(columns={column: t(label_key)})

    return display


# Statystyka zestawów na dwóch stronach — fotometria i oddawanie barw. Dziesięć
# kolumn „średnia ± odchylenie" na jednej stronie byłoby nieczytelne.
_SET_PAGE_RENDERING = ("cri_ra", "cri_r9", "tm30_rf", "tm30_rg")


def _set_statistics_tables(metrics: list[SpectrumMetrics]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Średnia ± odchylenie w zestawach: fotometria i oddawanie barw osobno.

    Obie tabele są puste, gdy żaden zestaw nie ma dwóch pomiarów — statystyka
    z pojedynczych pomiarów powtarzałaby tylko tabelę metryk.
    """
    statystyka = set_statistics(metrics)
    if statystyka.empty or int(statystyka["n"].max()) < 2:
        return pd.DataFrame(), pd.DataFrame()

    def tabela(kolumny) -> pd.DataFrame:
        wiersze = []
        for _, wiersz in statystyka.iterrows():
            opis = {t("rep_col_set"): wiersz["set_name"], "n": int(wiersz["n"])}
            for kolumna, miejsca, naglowek in kolumny:
                opis[t(naglowek)] = format_mean_sd(wiersz[f"{kolumna}_mean"], wiersz[f"{kolumna}_sd"], miejsca)
            wiersze.append(opis)
        ramka = pd.DataFrame(wiersze)
        if (ramka.drop(columns=[t("rep_col_set"), "n"]) == "–").all().all():
            return pd.DataFrame()
        return ramka

    return (tabela([k for k in SET_STATISTICS if k[0] not in _SET_PAGE_RENDERING]),
            tabela([k for k in SET_STATISTICS if k[0] in _SET_PAGE_RENDERING]))


# ---------------------------------------------------------------------------
# Punkt wejścia
# ---------------------------------------------------------------------------

@dataclass(slots=True)
class ReportContext:
    """Kontekst analizy wypisywany na stronie tytułowej."""
    generated_at: str = ""
    sample_count: int = 0
    parse_errors: int = 0
    # Pusty znaczy „bez przetwarzania" — tekst dobiera `create_pdf_report`
    # w języku raportu; wpisany tu na stałe był zawsze po polsku
    processing_label: str = ""
    # Normalizacja skaluje widmo, więc natężenie oświetlenia, całka i wartość
    # piku przestają być wielkościami fotometrycznymi — raport musi to
    # powiedzieć, bo nagłówki kolumn nadal podają jednostki pomiaru
    normalized: bool = False
    output_label: str = "–"
    # Bez numeru wersji nie da się powiedzieć, który wariant programu wytworzył
    # dany wynik — a wyniki mają być odtwarzalne
    app_version: str = __version__


def create_pdf_report(
    output_path: Path,
    pairwise_df: pd.DataFrame,
    plot_paths: list[Path],
    metrics: list[SpectrumMetrics],
    context: ReportContext | None = None,
) -> Path:
    """Składa cały raport PDF i zwraca ścieżkę zapisanego pliku.

    Strony idą w ustalonej kolejności: tytułowa, podsumowanie, jakość danych
    wraz z ostrzeżeniami, tabele fotometryczne, tabele oddawania barw,
    statystyki zestawów, warunki pomiaru, a na końcu wykresy z `plot_paths`.

    Dwie części są warunkowe: statystyki zestawów mają sens tylko wtedy, gdy
    któryś zestaw liczy więcej niż jeden pomiar, a warunki pomiaru powstają
    tylko wtedy, gdy nagłówki plików cokolwiek o nich mówią — zamiast rubryk
    wypełnionych kreskami nie ma wtedy tych stron wcale.

    Próbki podpisuje przez `relabel_metrics`, czyli tak samo jak okno i tabela
    par, a nie nazwą z nagłówka pomiaru: dwa pliki o tym samym nagłówku dawały
    inaczej nieodróżnialne wiersze.
    """
    ctx = context or ReportContext()
    # Próbki podpisane jak w tabeli par i w oknie programu — nazwą pliku, a przy
    # powtórzonej nazwie z folderem. Tabele metryk, warunków i ostrzeżenia brały
    # nazwę z nagłówka pomiaru, więc ta sama próbka nazywała się w jednym
    # raporcie „2024-03-15T11:49:50" i „m2024-03-15T114950", a dwa pliki o tym
    # samym nagłówku dawały identyczne, nieodróżnialne wiersze.
    metrics = relabel_metrics(metrics)
    if not ctx.generated_at:
        ctx.generated_at = datetime.now().strftime("%d.%m.%Y, %H:%M")
    if not ctx.sample_count:
        ctx.sample_count = len(metrics)
    if not ctx.processing_label:
        ctx.processing_label = t("rep_op_none")

    with PdfPages(output_path) as pdf:
        _title_page(pdf, ctx)

        _narrative_page(
            pdf,
            t("rep_page_summary"),
            _build_summary_sections(metrics, pairwise_df),
        )

        _narrative_page(
            pdf,
            t("rep_page_quality"),
            [(t("rep_sec_issues"), _build_warnings(metrics, ctx.normalized))],
        )

        _table_pages(
            pdf,
            t("rep_page_metrics"),
            _photometric_table(metrics),
            rows_per_page=22,
        )

        _table_pages(
            pdf,
            t("rep_page_rendering"),
            _colour_rendering_table(metrics),
            rows_per_page=28,
        )

        # Średnia ± odchylenie w zestawach — tylko gdy któryś zestaw ma więcej
        # niż jeden pomiar
        fotometria_zestawow, oddawanie_zestawow = _set_statistics_tables(metrics)
        _table_pages(pdf, t("rep_page_sets"), fotometria_zestawow, rows_per_page=24,
                     note=t("rep_sets_note"))
        _table_pages(pdf, t("rep_page_sets_rendering"), oddawanie_zestawow, rows_per_page=24)

        # Warunki pomiaru — tylko gdy nagłówki plików cokolwiek o nich mówią.
        # Dla eksportów bez bloku `;status` obie strony po prostu nie powstają,
        # zamiast pokazywać rubryki wypełnione kreskami.
        conditions = conditions_from_metrics(metrics)
        condition_sections = conditions_sections(conditions, metrics)
        if condition_sections:
            _narrative_page(pdf, t("rep_page_conditions"), condition_sections)
            _table_pages(
                pdf,
                t("rep_page_conditions"),
                _conditions_table(conditions),
                rows_per_page=26,
            )

        if not pairwise_df.empty:
            # Pary są posortowane malejąco wg SAM, więc początek listy zawiera
            # przypadki najbardziej odstające — te, które wymagają uwagi
            shown = pairwise_df.head(_MAX_PAIRWISE_ROWS)
            _table_pages(
                pdf,
                t("rep_page_pairwise"),
                _pairwise_table(shown),
                rows_per_page=22,
                note=(t("rep_pairwise_limited", shown=len(shown), total=len(pairwise_df))
                      if len(pairwise_df) > len(shown) else None),
            )

        # Nagłówki stron z wykresami. Brane z nazw plików dawały w polskim
        # raporcie „spectra overlay" i „cie1931 xy".
        naglowki_wykresow = {
            "spectra_overlay": t("chart_overlay"),
            "set_mean_spectra": t("chart_title_set_means"),
            "cie1931_xy": t("chart_cie1931"),
        }
        for image_path in plot_paths:
            fig = _page_figure()
            ax = fig.add_subplot(111)
            ax.axis("off")
            ax.set_title(naglowki_wykresow.get(image_path.stem, image_path.stem.replace("_", " ")),
                         fontsize=14, fontweight="bold", color="#1a2a3a", pad=14, loc="left")
            ax.imshow(imread(image_path))
            pdf.savefig(fig, bbox_inches="tight")

        meta = pdf.infodict()
        meta["Title"] = t("rep_title")
        meta["Subject"] = t("rep_analysed", n=ctx.sample_count)
        meta["Creator"] = "SpektroMetryka"
        meta["CreationDate"] = datetime.now()

    return output_path
