"""Wykresy zapisywane do plików podczas przebiegu analizy.

Nałożone widma, średnie zestawów i diagram chromatyczności CIE 1931. Rysowane
prymitywami z `plotting`, tymi samymi, z których korzysta okno — rysunek
zapisany na dysk ma wyglądać jak ten na ekranie, bo trafia do pracy obok
zrzutów z programu.
"""
from __future__ import annotations

import math
import warnings
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from .compare import relabel_metrics, spectrum_labels
from .i18n import t
from .image_sizes import CM_PER_INCH, ImageSize
from .models import SpectrumMetrics, SpectrumRecord
from .plotting import (
    CALLOUT_OFFSETS,
    CIE1931_XLIM,
    CIE1931_YLIM,
    annotate_without_overlap,
    chart_background,
    chart_grid,
    cie_point_color,
    cie_point_marker,
    draw_cie1931_background,
    draw_spectral_background,
    fit_legend,
    font_scale,
    mean_line_style,
    renderer_for,
    role_color,
    series_color,
    series_linestyle,
    shorten_sample_names,
    spectrum_perceived_color,
    y_axis_label,
)

# Powyżej tylu serii legenda przestaje być czytelna i zostaje pominięta
_MAX_LEGEND_ENTRIES = 16

# Powyżej tylu widm rezygnujemy z opisywania pików, żeby nie zaśmiecić wykresu
_MAX_PEAK_ANNOTATIONS = 12

_GRID_STYLE = dict(alpha=0.18, linestyle="--", color="#bbbbbb")

# Rozmiar i rozdzielczość plików, gdy nikt nie zamówił innego. Pod te wymiary
# dobrane są wielkości pisma poniżej i układ stron raportu PDF.
_SPECTRA_FIGSIZE = (12, 7)
_CIE_FIGSIZE = (10, 9)
_STANDARD_DPI = 180

# Szerokość standardowego diagramu CIE w centymetrach. Od niej liczę, o ile
# zmniejszyć opisy tła i znaczniki na diagramie zamówionym w innym rozmiarze.
_CIE_STANDARD_WIDTH_CM = _CIE_FIGSIZE[0] * CM_PER_INCH

# Pismo rysunku zamówionego w innym rozmiarze liczę z jego szerokości:
# 0,55 pt na centymetr daje 8,8 pt przy 16 cm, typową wielkość opisu rysunku
# w pracy. Ucinam do przedziału, w którym druk da się jeszcze przeczytać,
# a górna granica to wielkość z rysunku standardowego.
_PT_PER_CM = 0.55
_MIN_LABEL_PT, _MAX_LABEL_PT = 6.5, 10.5

# Rysunek niższy niż tyle cali traktuję jak ciasny: bez podpisów pików, bez
# opisów tła diagramu i z opisem osi skróconym do jednostki. W oknie programu
# ten próg to 2,6 cala wysokości pola wykresu; tu pola nie znam przed ułożeniem
# rysunku, a zajmuje ono mniej więcej trzy czwarte jego wysokości.
_TIGHT_FIGURE_INCHES = 2.6 / 0.75


@dataclass(frozen=True)
class _Lettering:
    """Wielkości pisma i znaczników jednego pliku.

    Wartości domyślne to rysunek standardowy, dokładnie taki jak dotąd.
    """

    title: float = 13.0
    title_pad: float = 12.0
    label: float = 10.5
    tick: float | None = None
    legend: float = 8.5
    set_legend: float = 9.0
    cie_legend: float = 8.0
    peak: float = 7.5
    cluster: float = 8.5
    cie_labels: float = 1.6
    marker: float = 110.0
    tight: bool = False


_STANDARD = _Lettering()


def _w_skali(pismo: _Lettering) -> _Lettering:
    """Wielkości pisma pomnożone przez wybór użytkownika — patrz `plotting.font_scale`.

    Znaczniki punktów zostają bez zmian, bo to nie pismo; opisy tła diagramu
    skaluje samo tło. Podziałka dostaje wielkość wprost, bo domyślna nie rosłaby
    razem z resztą.
    """
    skala = font_scale()
    if skala == 1.0:
        return pismo
    return replace(
        pismo,
        title=pismo.title * skala, label=pismo.label * skala,
        tick=(pismo.tick if pismo.tick is not None else 10.0) * skala,
        legend=pismo.legend * skala, set_legend=pismo.set_legend * skala,
        cie_legend=pismo.cie_legend * skala, peak=pismo.peak * skala,
        cluster=pismo.cluster * skala,
    )


def _lettering(size: ImageSize | None) -> _Lettering:
    """Pismo dobrane do rozmiaru pliku.

    Rysunku zamówionego do dokumentu nie wolno po prostu pomniejszyć: pismo
    13 pt na obrazku szerokim na 7,7 cm zajęłoby pół wysokości, a legenda
    dziesięciu widm zasłoniłaby dane. Pismo maleje więc razem z szerokością,
    a na ciasnym rysunku znika to, co i tak by się nie zmieściło.
    """
    if size is None:
        return _w_skali(_STANDARD)
    label = min(max(size.width_cm * _PT_PER_CM, _MIN_LABEL_PT), _MAX_LABEL_PT)
    scale = min(max(size.width_cm / _CIE_STANDARD_WIDTH_CM, 0.35), 1.0)
    tight = size.inches[1] < _TIGHT_FIGURE_INCHES
    return _w_skali(_Lettering(
        title=min(label + 2.5, _STANDARD.title),
        title_pad=6.0 if tight else _STANDARD.title_pad,
        label=label,
        tick=max(label - 1.0, 6.0),
        legend=max(label - 2.0, 5.5),
        set_legend=max(label - 1.5, 5.5),
        cie_legend=max(label - 2.5, 5.5),
        peak=max(label - 3.0, 5.5),
        cluster=max(label - 2.0, 5.5),
        cie_labels=max(_STANDARD.cie_labels * scale, 0.9),
        marker=_STANDARD.marker * scale ** 2,
        tight=tight,
    ))


def _dpi(size: ImageSize | None) -> int:
    return size.dpi if size is not None else _STANDARD_DPI


def _unit_only(label: str) -> str:
    """Sama jednostka z nawiasu — opis osi dla ciasnego rysunku.

    „Irradiancja spektralna [mW/m²/nm]" obrócona o 90 stopni jest wyższa niż
    pole wykresu na obrazku kilkucentymetrowym.
    """
    if "[" not in label or not label.rstrip().endswith("]"):
        return label
    return label[label.index("["):].strip()


def _new_figure(figsize: tuple[float, float]):
    """Rysunek z płótnem Agg, bez `pyplot`.

    Wykresy powstają w wątku analizy, a `pyplot` w programie z oknem wybiera
    zaplecze okienkowe i przy każdym rysunku zakłada ukryte okno Tk — w tym
    wątku, nie w wątku okna. Obiekty Tk sprzątane potem przez odśmiecanie
    z niewłaściwego wątku wywracały cały program („Tcl_AsyncDelete: async
    handler deleted by the wrong thread"), najczęściej przy drugim uruchomieniu
    analizy. Rysunek z samym płótnem Agg nie dotyka Tk w ogóle.
    """
    fig = Figure(figsize=figsize)
    FigureCanvasAgg(fig)
    return fig, fig.add_subplot(111)


def _layout(fig: Figure) -> None:
    """`tight_layout` bez ostrzeżeń.

    Na małym rysunku matplotlib ostrzega, że nie zmieści wszystkich opisów,
    a mimo to układa, co się da. Ostrzeżenie niczego tu nie wnosi — to, czy
    opisy się zmieściły, sprawdzają testy rozmiarów.
    """
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fig.tight_layout()


def _wrap_title(text: str) -> str:
    """Tytuł złamany na dwa wiersze możliwie po połowie.

    Najchętniej przy myślniku — „Rozkład spektralny mocy —" i „wszystkie pliki"
    czyta się lepiej niż podział w środku wyrażenia.
    """
    if " — " in text:
        head, tail = text.split(" — ", 1)
        return f"{head} —\n{tail}"
    words = text.split()
    if len(words) < 2:
        return text
    split = min(
        range(1, len(words)),
        key=lambda i: abs(len(" ".join(words[:i])) - len(" ".join(words[i:]))),
    )
    return " ".join(words[:split]) + "\n" + " ".join(words[split:])


def _fit_title(ax, lettering: _Lettering) -> None:
    """Tytuł, który mieści się w obrazku.

    Na obrazku szerokim na 7,7 cm tytuł „Rozkład spektralny mocy — wszystkie
    pliki" był szerszy niż cały rysunek i wystawał poza prawą krawędź —
    `tight_layout` przesuwa osie, ale tytułu nie zmniejszy. Najpierw zmniejszam
    pismo, najwyżej do wielkości opisów osi, a gdy to nie wystarcza, łamię
    tytuł na dwa wiersze.
    """
    renderer = renderer_for(ax)
    if renderer is None:
        return
    title = ax.title
    frame = ax.figure.bbox
    # Zapas, bo po złamaniu tytułu układ jeszcze raz przesunie osie
    margin = 0.03 * frame.width

    def fits() -> bool:
        box = title.get_window_extent(renderer)
        return box.x0 >= frame.x0 + margin and box.x1 <= frame.x1 - margin

    if fits():
        return
    fontsize = lettering.title
    while fontsize > lettering.label:
        fontsize = max(fontsize - 0.5, lettering.label)
        title.set_fontsize(fontsize)
        if fits():
            return
    title.set_text(_wrap_title(title.get_text()))
    for fontsize in (lettering.title, lettering.label):
        title.set_fontsize(fontsize)
        if fits():
            return


def _style_axes(ax, title: str, xlabel: str, ylabel: str,
                lettering: _Lettering = _STANDARD) -> None:
    ax.set_title(title, fontsize=lettering.title, fontweight="bold", color="#1a2a3a",
                 pad=lettering.title_pad)
    ax.set_xlabel(xlabel, fontsize=lettering.label)
    ax.set_ylabel(ylabel, fontsize=lettering.label)
    if lettering.tick is not None:
        ax.tick_params(labelsize=lettering.tick)
    # Styl podaję tylko przy włączonej siatce: matplotlib traktuje każdy
    # argument stylu jako życzenie, żeby siatka była, i `grid(False, **styl)`
    # rysuje ją wbrew pierwszemu argumentowi.
    if chart_grid():
        ax.grid(True, **_GRID_STYLE)
    else:
        ax.grid(False)
    ax.set_facecolor(chart_background())
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)


def _y_label(records: list[SpectrumRecord]) -> str:
    return y_axis_label(record.unit for record in records)


def _save(fig: Figure, output_dir: Path, base_name: str,
          formats: tuple[str, ...], dpi: int = _STANDARD_DPI) -> list[Path]:
    _layout(fig)
    paths: list[Path] = []
    for extension in formats:
        path = output_dir / f"{base_name}.{extension}"
        fig.savefig(path, dpi=dpi, facecolor=chart_background())
        paths.append(path)
    return paths


def _spectra_legend(ax, lettering: _Lettering) -> None:
    """Legenda nakładki na rysunku zamówionym w innym rozmiarze.

    Najpierw pełna, potem drobniejszym pismem, na końcu sama średnia
    z odchyleniem — tak jak w oknie programu przy kilkunastu widmach. Gdy
    i to się nie mieści, rysunek zostaje bez legendy: wykres bez legendy wciąż
    coś pokazuje, legenda bez wykresu nie.
    """
    handles, labels = ax.get_legend_handles_labels()
    summary = [
        (handle, label) for handle, label in zip(handles, labels)
        if label in (t("legend_mean"), t("legend_std"))
    ]
    fit_legend(
        ax,
        [
            (handles, labels, lettering.legend),
            (handles, labels, max(lettering.legend - 1.5, 5.0)),
            ([handle for handle, _ in summary], [label for _, label in summary],
             lettering.legend),
        ],
        loc="upper right", framealpha=0.92, edgecolor="#dddddd", labelspacing=0.35,
    )


def plot_all_spectra(
    records: list[SpectrumRecord],
    output_dir: Path,
    formats: tuple[str, ...] = ("png",),
    spectral_background: bool = False,
    size: ImageSize | None = None,
) -> list[Path]:
    """Nakładka wszystkich widm z zaznaczonymi pikami i pasmem odchylenia.

    `size` to rozmiar zamówiony do dokumentu. Bez niego plik ma rozmiar
    standardowy, taki jak dotąd.
    """
    lettering = _lettering(size)
    fig, ax = _new_figure(size.inches if size is not None else _SPECTRA_FIGSIZE)

    # Pasmo ±1 odchylenia standardowego liczone na wspólnym zakresie. Widma
    # bez wspólnego zakresu go nie mają — siatka biegłaby wtedy wstecz.
    wspolny_od = max(float(r.wavelength_nm.min()) for r in records)
    wspolny_do = min(float(r.wavelength_nm.max()) for r in records)
    if len(records) >= 2 and wspolny_od < wspolny_do:
        grid = np.linspace(wspolny_od, wspolny_do, 500)
        stacked = np.vstack([np.interp(grid, r.wavelength_nm, r.value) for r in records])
        mean_values = stacked.mean(axis=0)
        std_values = stacked.std(axis=0)
        ax.fill_between(grid, mean_values - std_values, mean_values + std_values,
                        color=role_color("neutral"), alpha=0.18, zorder=1, label=t("legend_std"))
        ax.plot(grid, mean_values, zorder=2, label=t("legend_mean"),
                **mean_line_style("#444444", 1.5, alpha=0.7))

    mark_peaks = len(records) <= _MAX_PEAK_ANNOTATIONS
    # Na ciasnym rysunku kreskowana linia przy piku zostaje, a podpis znika —
    # tak samo jak w oknie programu. Dokładna długość fali stoi w tabeli metryk.
    label_peaks = mark_peaks and not lettering.tight

    peaks: list[tuple[float, float, str]] = []
    # Nazwy jak w oknie i w raporcie: dwa pliki „pomiar" z różnych folderów
    # dawały w legendzie dwa identyczne wpisy
    etykiety = spectrum_labels(records)

    for index, record in enumerate(records):
        color = series_color(index, len(records))
        ax.plot(record.wavelength_nm, record.value, color=color, linewidth=1.4,
                linestyle=series_linestyle(index, len(records)),
                alpha=0.9, zorder=3, label=etykiety[index])

        if mark_peaks:
            peak_index = int(np.argmax(record.value))
            peak_wl = float(record.wavelength_nm[peak_index])
            peak_value = float(record.value[peak_index])
            ax.axvline(peak_wl, color=color, linewidth=0.7, linestyle=":",
                       alpha=0.35, zorder=2)
            if label_peaks:
                peaks.append((peak_wl, peak_value, color))

    y_label = _y_label(records)
    if lettering.tight:
        y_label = _unit_only(y_label)
    _style_axes(ax, t("chart_title_all_spectra"), t("axis_wavelength"), y_label, lettering)
    if size is not None:
        _layout(fig)
        _fit_title(ax, lettering)

    if len(records) <= _MAX_LEGEND_ENTRIES:
        if size is None:
            ax.legend(loc="upper right", fontsize=lettering.legend, framealpha=0.92,
                      edgecolor="#dddddd", labelspacing=0.35)
        else:
            # Legendę mierzę względem pola wykresu, więc układ musi już stać
            _layout(fig)
            _spectra_legend(ax, lettering)

    if spectral_background:
        draw_spectral_background(ax)

    # Dopiero po wyrównaniu układu — patrz uwaga przy podpisach diagramu CIE
    _layout(fig)
    _annotate_peaks_without_overlap(ax, peaks, lettering.peak)

    return _save(fig, output_dir, "spectra_overlay", formats, _dpi(size))


def plot_set_averages(
    records: list[SpectrumRecord],
    output_dir: Path,
    formats: tuple[str, ...] = ("png",),
    spectral_background: bool = False,
    size: ImageSize | None = None,
) -> list[Path]:
    """Widmo średnie dla każdego zestawu (folderu) wraz z rozrzutem próbek."""
    lettering = _lettering(size)
    fig, ax = _new_figure(size.inches if size is not None else _SPECTRA_FIGSIZE)

    set_names = sorted({r.file_path.parent.name for r in records})

    for index, set_name in enumerate(set_names):
        set_records = [r for r in records if r.file_path.parent.name == set_name]

        # Przecięcie zakresów — unika ekstrapolacji poza zakres pomiaru
        wl_min = max(float(r.wavelength_nm.min()) for r in set_records)
        wl_max = min(float(r.wavelength_nm.max()) for r in set_records)
        wavelengths = sorted({
            float(w) for r in set_records
            for w in r.wavelength_nm.tolist()
            if wl_min <= float(w) <= wl_max
        })
        if not wavelengths:
            continue

        stacked = np.array([
            np.interp(wavelengths, r.wavelength_nm, r.value) for r in set_records
        ])
        mean_values = stacked.mean(axis=0)
        color = series_color(index, len(set_names))

        if len(set_records) > 1:
            std_values = stacked.std(axis=0)
            ax.fill_between(wavelengths, mean_values - std_values, mean_values + std_values,
                            color=color, alpha=0.15, zorder=1)

        ax.plot(wavelengths, mean_values, linewidth=2.0, color=color, zorder=3,
                linestyle=series_linestyle(index, len(set_names)),
                label=f"{set_name}  (n = {len(set_records)})")

    y_label = _y_label(records)
    if lettering.tight:
        y_label = _unit_only(y_label)
    _style_axes(ax, t("chart_title_set_means"), t("axis_wavelength"), y_label, lettering)
    if size is not None:
        _layout(fig)
        _fit_title(ax, lettering)

    if size is None:
        # Zestawy o rozłącznych zakresach nie dają żadnej krzywej — legenda
        # bez wpisów kończyła się tylko ostrzeżeniem matplotliba
        if ax.get_legend_handles_labels()[1]:
            ax.legend(fontsize=lettering.set_legend, framealpha=0.92, edgecolor="#dddddd")
    else:
        _layout(fig)
        handles, labels = ax.get_legend_handles_labels()
        fit_legend(
            ax,
            [
                (handles, labels, lettering.set_legend),
                (handles, labels, max(lettering.set_legend - 1.5, 5.0)),
            ],
            framealpha=0.92, edgecolor="#dddddd",
        )

    if spectral_background:
        draw_spectral_background(ax)

    return _save(fig, output_dir, "set_mean_spectra", formats, _dpi(size))


def _annotate_peaks_without_overlap(
    ax, peaks: list[tuple[float, float, str]], fontsize: float = 7.5
) -> None:
    """Podpisuje piki, rozsuwając w pionie te o zbliżonej długości fali.

    Białe diody mają pik luminoforu w niemal tym samym miejscu, więc wszystkie
    podpisy lądowały jeden na drugim i nie dało się ich odczytać.
    """
    if not peaks:
        return

    # Od najwyższego, żeby najbardziej widoczny pik dostał miejsce przy krzywej
    ordered = sorted(peaks, key=lambda item: item[1], reverse=True)

    annotate_without_overlap(
        ax,
        [(wl, value, f"{wl:.0f} nm", color) for wl, value, color in ordered],
        fontsize=fontsize,
    )


# Punkty bliższe niż to w jednostkach xy zlewają się przy przyjętym rozmiarze
# znacznika, więc traktuję je jako jedno skupisko
_CLUSTER_RADIUS_XY = 0.012


def _label_point_clusters(ax, points: list[tuple[float, float]],
                          fontsize: float = 8.5) -> None:
    """Podpisuje numerami punkty diagramu, łącząc te leżące na sobie.

    Numeracja zgadza się z legendą. Etykiety odsuwane są naprzemiennie w górę
    i w dół, żeby sąsiednie skupiska nie nachodziły na siebie nawzajem.
    """
    clusters: list[dict] = []
    for number, (x, y) in enumerate(points, start=1):
        for cluster in clusters:
            cx, cy = cluster["centre"]
            if math.hypot(x - cx, y - cy) <= _CLUSTER_RADIUS_XY:
                cluster["numbers"].append(number)
                cluster["points"].append((x, y))
                count = len(cluster["points"])
                cluster["centre"] = (
                    sum(p[0] for p in cluster["points"]) / count,
                    sum(p[1] for p in cluster["points"]) / count,
                )
                break
        else:
            clusters.append({"numbers": [number], "points": [(x, y)], "centre": (x, y)})

    # Tło ma własne podpisy — temperatury na krzywej Plancka i długości fali
    # na konturze widmowym. Wspólny mechanizm traktuje je jako miejsca zajęte,
    # więc numery próbek ich nie przykryją.
    annotate_without_overlap(
        ax,
        [
            (cluster["centre"][0], cluster["centre"][1],
             ", ".join(str(n) for n in cluster["numbers"]))
            for cluster in clusters
        ],
        offsets=CALLOUT_OFFSETS,
        fontsize=fontsize,
        color="#111111",
        fontweight="bold",
        zorder=8,
        bbox=dict(boxstyle="round,pad=0.25", facecolor="#ffffff",
                  edgecolor="#bbbbbb", alpha=0.9),
        arrowprops=dict(arrowstyle="-", color="#666666", linewidth=0.8,
                        shrinkA=0, shrinkB=3),
    )


# Odstęp legendy od krawędzi obrazka. Ramka legendy jest szara, a test brzegu
# traktuje każdy nie-biały piksel w pasie przy krawędzi jako coś uciętego.
_LEGEND_EDGE_PX = 4

# Legenda obok diagramu zabiera mu szerokość. Na prostokątnym obrazku diagram
# i tak jej nie wypełnia, więc zwykle nic nie traci — ale na kwadratowym
# kurczyłby się, więc takiej legendy nie przyjmuję, gdy diagram zmalałby
# bardziej niż o tę część wysokości.
_MIN_DIAGRAM_SHARE_WITH_LEGEND = 0.75


def _cie_legend_beside(fig, ax, handles, names: list[str],
                       lettering: _Lettering) -> bool:
    """Legenda diagramu obok niego, gdy na nim się nie mieści.

    Przy 7,7 cm legenda dziesięciu próbek nie mieściła się na diagramie i znikała,
    a razem z nią numery przy punktach — zostawały anonimowe kółka. Diagram ma
    równe skale osi, więc na prostokątnym obrazku z boku zostaje wolny pas.
    Legenda staje w nim, a układ rysunku ją uwzględnia. Próbuję pełnych nazw,
    potem skróconych o wspólny początek i koniec, każdą wersję dwiema
    wielkościami pisma. Zwraca, czy legenda została.
    """
    renderer = renderer_for(ax)
    if renderer is None:
        return False
    wysokosc_bez = ax.get_window_extent(renderer).height

    warianty = []
    for nazwy in (names, shorten_sample_names(names)):
        podpisy = [f"{numer} — {nazwa}" for numer, nazwa in enumerate(nazwy, start=1)]
        for pismo in (lettering.cie_legend, max(lettering.cie_legend - 1.5, 5.0)):
            warianty.append((podpisy, pismo))

    ax.set_anchor("W")
    for podpisy, pismo in warianty:
        legenda = ax.legend(handles, podpisy, fontsize=pismo, loc="upper left",
                            bbox_to_anchor=(1.03, 1.0), borderaxespad=0.0,
                            framealpha=0.93, edgecolor="#dddddd",
                            labelspacing=0.3, handletextpad=0.5)
        # Dwa razy: pierwsze ułożenie mierzy legendę przy starym położeniu osi,
        # więc zostawia ją wystającą poza obrazek. Dopiero drugie się ustala —
        # przy jednym ta sama legenda raz była odrzucana, a raz nie.
        _layout(fig)
        _layout(fig)
        renderer = renderer_for(ax)
        ramka = legenda.get_window_extent(renderer)
        pole = ax.get_window_extent(renderer)
        brzeg = fig.bbox
        if (ramka.x1 <= brzeg.x1 - _LEGEND_EDGE_PX
                and ramka.y0 >= brzeg.y0 + _LEGEND_EDGE_PX
                and ramka.y1 <= brzeg.y1 - _LEGEND_EDGE_PX
                and pole.height >= _MIN_DIAGRAM_SHARE_WITH_LEGEND * wysokosc_bez):
            return True
        legenda.remove()

    ax.set_anchor("C")
    _layout(fig)
    _layout(fig)
    return False


def plot_cie1931(
    metrics: list[SpectrumMetrics],
    output_dir: Path,
    formats: tuple[str, ...] = ("png",),
    size: ImageSize | None = None,
    spectral_background: bool = False,
) -> list[Path]:
    """Współrzędne chromatyczności na diagramie CIE 1931 z locusem i krzywą Plancka.

    `spectral_background` wypełnia podkowę barwami odpowiadającymi współrzędnym —
    to ta sama opcja, która na wykresach widm rysuje pas barw widmowych.
    """
    # Legenda z nazwami jak w raporcie i w oknie — nazwą pliku, nie nagłówka
    metrics = relabel_metrics(metrics)
    valid = [
        m for m in metrics
        if m.chroma_valid and m.chroma_x is not None and m.chroma_y is not None
    ]
    if not valid:
        return []

    lettering = _lettering(size)
    fig, ax = _new_figure(size.inches if size is not None else _CIE_FIGSIZE)
    # Zakresy przed tłem: podpisy na obrysie podkowy rozstawiają się względem
    # pola, które naprawdę będzie widać
    ax.set_xlim(*CIE1931_XLIM)
    ax.set_ylim(*CIE1931_YLIM)
    # Na ciasnym rysunku bez opisów długości fali i temperatur — nachodzą na
    # siebie i na punkty próbek, a sam kształt podkowy czyta się bez nich
    draw_cie1931_background(ax, label_scale=lettering.cie_labels,
                            with_labels=not lettering.tight,
                            colours=spectral_background)

    # Próbki oświetleniowe skupiają się przy krzywej Plancka, więc podpisy nazwami
    # nachodziłyby na siebie. Punkty numerujemy, a nazwy trafiają do legendy.
    for number, row in enumerate(valid, start=1):
        # Barwa widziana okiem, a w palecie do druku biel z obrysem i znacznik
        # zmieniający się co próbkę
        color = cie_point_color(spectrum_perceived_color(row.chroma_x, row.chroma_y) or "#333333")
        ax.scatter(row.chroma_x, row.chroma_y, s=lettering.marker, color=color,
                   marker=cie_point_marker(number - 1, len(valid)),
                   edgecolors="#222222", linewidths=0.9, zorder=6,
                   label=f"{number} — {row.sample_name}")

    _style_axes(ax, t("chart_cie1931"), t("chart_cie_x"), t("chart_cie_y"), lettering)
    ax.set_xlim(*CIE1931_XLIM)
    ax.set_ylim(*CIE1931_YLIM)
    ax.set_aspect("equal", adjustable="box")
    if size is not None:
        _layout(fig)
        _fit_title(ax, lettering)

    # Numery przy punktach mają sens tylko razem z legendą, która je rozwija
    number_points = True
    if len(valid) <= _MAX_LEGEND_ENTRIES:
        if size is None:
            ax.legend(loc="upper right", fontsize=lettering.cie_legend, framealpha=0.93,
                      edgecolor="#dddddd", labelspacing=0.4, handletextpad=0.6)
        else:
            _layout(fig)
            handles, labels = ax.get_legend_handles_labels()
            number_points = fit_legend(
                ax,
                [
                    (handles, labels, lettering.cie_legend),
                    (handles, labels, max(lettering.cie_legend - 1.5, 5.0)),
                ],
                loc="upper right", framealpha=0.93, edgecolor="#dddddd",
                labelspacing=0.4, handletextpad=0.6,
            ) is not None
            if not number_points:
                number_points = _cie_legend_beside(
                    fig, ax, handles, [row.sample_name for row in valid], lettering
                )
    else:
        # Legendy tylu próbek nie da się postawić na diagramie, ale numery przy
        # punktach zostawały — przy siedemnastu próbkach stało „1, 6, 11, 16, 17"
        # bez klucza, który by je rozwijał. Legenda staje więc obok diagramu,
        # a gdy i tam się nie mieści, punkty zostają bez numerów.
        _layout(fig)
        handles, _ = ax.get_legend_handles_labels()
        number_points = _cie_legend_beside(
            fig, ax, handles, [row.sample_name for row in valid], lettering
        )

    # Ten sam typ diody przy różnych prądach ma niemal identyczną chromatyczność,
    # więc numery wpisane w znaczniki zlewały się w nieczytelną plamę. Punkty
    # leżące na sobie podpisujemy raz, wspólną etykietą z odnośnikiem.
    # Układ wyrównujemy wcześniej: `tight_layout` zmienia rozmiar osi, a wraz
    # z nim odległości między punktami — podpisy rozstawione przed nim znów by
    # na siebie nachodziły.
    if size is not None:
        # Tytuł jeszcze raz, już po postawieniu legendy. Legenda obok diagramu
        # dosuwa go do lewego brzegu, a tytuł wyśrodkowany nad nim wystawał
        # wtedy poza obrazek — przy 14 pt na szerokości kolumny artykułu.
        _layout(fig)
        _fit_title(ax, lettering)
    _layout(fig)
    if number_points:
        _label_point_clusters(
            ax,
            [(float(row.chroma_x), float(row.chroma_y)) for row in valid],
            lettering.cluster,
        )

    return _save(fig, output_dir, "cie1931_xy", formats, _dpi(size))
