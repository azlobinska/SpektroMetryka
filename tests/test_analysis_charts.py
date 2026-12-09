"""Czytelność wszystkich typów wykresów zakładki Analiza.

Lista rozwijana oferuje osiem wykresów, a przez długi czas oglądany był tylko
pierwszy z nich. Na czterech pozostałych podpisy nachodziły na siebie: wartości
nad wąskimi słupkami stykały się bokami, nazwy próbek na wykresie punktowym
zlewały się w plamę, a podpisy z osi temperatury barwowej lądowały wprost na
wartościach z osi natężenia oświetlenia.

Uruchomienie samodzielne:
    python tests/test_analysis_charts.py
"""
from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from matplotlib.text import Text  # noqa: E402

from spektrometryka.gui import SpektroMetrykaApp  # noqa: E402
from spektrometryka.i18n import set_language  # noqa: E402

GRID = np.arange(380.0, 781.0, 2.0)

# Zachodzenie poniżej tego progu jest przy tym rozmiarze pisma niewidoczne
_OVERLAP_TOLERANCE_PX = 1.0

# Tyle widm wystarczy, żeby wywołać ciasnotę, przez którą podpisy się zderzały
_SAMPLE_COUNT = 10


def _build(folder: Path):
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    set_language("pl")
    app = SpektroMetrykaApp(root)

    paths = []
    for index in range(_SAMPLE_COUNT):
        # Dwa skupiska długości fali piku — tak wyglądają białe diody i właśnie
        # dlatego podpisy lądowały jeden na drugim
        centre = 454.0 if index % 3 == 0 else 634.0
        height = 5.0 + index * 2.3
        values = height * np.exp(-((GRID - centre) ** 2) / (2 * 28.0 ** 2))
        values += 0.35 * height * np.exp(-((GRID - 560.0) ** 2) / (2 * 90.0 ** 2))
        path = folder / f"PROBKA-{index:02d}-0480-24.txt"
        path.write_text(
            "\n".join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(GRID, values)),
            encoding="utf-8",
        )
        paths.append(path)

    app._load_paths(paths)
    app.select_all()
    for _ in range(4):
        root.update()
    return root, app


def _chart_combobox(root: tk.Misc, app: SpektroMetrykaApp):
    found = []

    def walk(widget: tk.Misc) -> None:
        if (widget.winfo_class() == "TCombobox"
                and str(widget.cget("textvariable")) == str(app.chart1_var)):
            found.append(widget)
        for child in widget.winfo_children():
            walk(child)

    walk(root)
    return found[0] if found else None


def _label_boxes(figure) -> list[tuple[str, object]]:
    """Prostokąty napisów ze wszystkich osi rysunku.

    Wykresy z drugą skalą mają dwie nakładające się osie, więc podpisy trzeba
    zebrać z obu — inaczej ich wzajemne kolizje pozostają niewidoczne.
    """
    figure.canvas.draw()
    renderer = figure.canvas.get_renderer()
    boxes = []
    for axis in figure.axes:
        for label in axis.texts:
            if not label.get_text().strip():
                continue
            if hasattr(label, "update_positions"):
                label.update_positions(renderer)
            boxes.append((label.get_text(), Text.get_window_extent(label, renderer)))
    return boxes


def _overlaps(boxes) -> list[str]:
    clashes = []
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            (text_a, a), (text_b, b) = boxes[i], boxes[j]
            horizontal = min(a.x1, b.x1) - max(a.x0, b.x0)
            vertical = min(a.y1, b.y1) - max(a.y0, b.y0)
            if (horizontal > _OVERLAP_TOLERANCE_PX
                    and vertical > _OVERLAP_TOLERANCE_PX):
                clashes.append(f"{text_a[:26]!r} × {text_b[:26]!r}")
    return clashes


def test_every_chart_type_renders_readably() -> None:
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp))
        if built is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app = built
        try:
            combo = _chart_combobox(root, app)
            assert combo is not None, "Nie znaleziono listy wyboru wykresu"

            names = list(combo.cget("values"))
            assert len(names) >= 8, f"Oczekiwano co najmniej 8 wykresów, jest {len(names)}"

            complaints: list[str] = []
            for name in names:
                app.chart1_var.set(name)
                try:
                    app._odswiez_widok_analizy()
                    for _ in range(3):
                        root.update()
                except Exception as exc:
                    complaints.append(f"[{name}] wyjątek: {type(exc).__name__}: {exc}")
                    continue

                for clash in _overlaps(_label_boxes(app.analysis_figure)):
                    complaints.append(f"[{name}] {clash}")

            assert not complaints, (
                "Podpisy nachodzą na siebie:\n  " + "\n  ".join(complaints)
            )
        finally:
            app.stop_ui_queue()
            try:
                root.update()
            except tk.TclError:
                pass
            root.destroy()
            set_language("pl")


def test_charts_stay_inside_the_figure_when_the_window_is_low() -> None:
    """Niski wykres nie może wypychać podpisów poza rysunek.

    W oknie na małym ekranie — i zawsze wtedy, gdy wybrane są dwa wykresy naraz —
    na jeden wykres zostaje niecałe trzy cale wysokości. Nazwy próbek pochylone
    pod kątem, pionowy opis osi i legenda w jednej kolumnie przestają się wtedy
    mieścić i wychodzą poza rysunek, ucięte. Wykresy mają się do tej wysokości
    dopasowywać, a nie wylewać.
    """
    import tempfile

    from spektrometryka.i18n import t

    # Tyle pikseli narysowanej zawartości wolno wystawać poza rysunek — na tyle
    # mało, że nie widać ucięcia, a na tyle dużo, żeby nie łapać zaokrągleń układu
    tolerance_px = 2.0

    # Najmniejsza część wysokości rysunku, jaka ma zostać na samo pole wykresu.
    # Bez skracania nazw próbek, opisów osi i legendy układ wiązany oddaje
    # miejsce podpisom i pole wykresu spada do około 51%; ze skracaniem trzyma
    # się 69% i wyżej. Próg leży między tymi wartościami.
    min_plot_share = 0.60

    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp))
        if built is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app = built
        try:
            records = app._current_plot_records()
            metrics = app._metrics_for(records)
            figure = app.analysis_figure
            original_size = figure.get_size_inches().copy()

            complaints: list[str] = []
            # Wysokość, przy której układ robi się ciasny, ale wykres ma jeszcze sens
            figure.set_size_inches(7.0, 2.2)

            for key in ("chart_overlay", "chart_normalized", "chart_mean_std",
                        "chart_cie1931", "chart_luminance_cct",
                        "chart_tm30", "chart_ra_r9", "chart_integral_fwhm"):
                name = t(key)
                figure.clear()
                axis = figure.add_subplot(111)
                try:
                    app._rysuj_wykres_o_nazwie(axis, name, records, metrics)
                    figure.canvas.draw()
                except Exception as exc:
                    complaints.append(f"[{name}] wyjątek: {type(exc).__name__}: {exc}")
                    continue

                renderer = figure.canvas.get_renderer()
                frame = figure.bbox

                # Mierzę obrys tego, co naprawdę zostało narysowane. Same obiekty
                # podziałek nie wystarczą: matplotlib trzyma je również dla wartości
                # spoza zakresu osi, których nie rysuje, a leżą one daleko poza polem.
                for sub_axis in figure.axes:
                    box = sub_axis.get_tightbbox(renderer)
                    if box is None:
                        continue
                    overflow = max(frame.x0 - box.x0, box.x1 - frame.x1,
                                   frame.y0 - box.y0, box.y1 - frame.y1)
                    if overflow > tolerance_px:
                        complaints.append(
                            f"[{name}] zawartość wychodzi poza rysunek o {overflow:.0f} px"
                        )

                # Podpisy mieszczą się zawsze — układ wiązany po prostu zabiera
                # miejsce polu wykresu. Pilnuję więc, ile go zostało.
                share = max(a.get_position().height for a in figure.axes)
                if share < min_plot_share:
                    complaints.append(
                        f"[{name}] na pole wykresu zostało {share * 100:.0f}%"
                        f" wysokości, próg to {min_plot_share * 100:.0f}%"
                    )

            assert not complaints, (
                "Na niskim wykresie podpisy nie mieszczą się w rysunku:\n  "
                + "\n  ".join(complaints[:8])
            )

            # Między progami dwa wykresy idą obok siebie zamiast jeden pod drugim
            figure.set_size_inches(7.0, 1.9)
            app.chart2_var.set(t("chart_ra_r9"))
            app._odswiez_widok_analizy()
            assert len(figure.axes) == 2, (
                f"przy 1,9 cala spodziewam się dwóch wykresów obok siebie, jest {len(figure.axes)}"
            )
            lewy, prawy = sorted(figure.axes, key=lambda a: a.get_position().x0)
            assert lewy.get_position().x1 <= prawy.get_position().x0 + 0.01, (
                "wykresy miały stanąć obok siebie, a stoją jeden pod drugim"
            )

            # Poniżej dolnego progu nawet to nie ma sensu — program ma o tym
            # powiedzieć, a nie rysować dwa paski podpisów jeden na drugim
            figure.set_size_inches(7.0, 1.2)
            app.chart2_var.set(t("chart_normalized"))
            app._odswiez_widok_analizy()
            texts = [item.get_text() for axis in figure.axes for item in axis.texts]
            expected = t("chart_two_need_space").replace(". ", ".\n", 1)
            assert expected in texts, (
                f"brak komunikatu o zbyt niskim oknie, napisy: {texts}"
            )

            figure.set_size_inches(*original_size)
            app.chart2_var.set(t("chart_none"))
        finally:
            app.stop_ui_queue()
            try:
                root.update()
            except tk.TclError:
                pass
            root.destroy()
            set_language("pl")


def test_missing_colour_indices_leave_a_gap_instead_of_a_zero_bar() -> None:
    """Brak Ra albo R9 nie może wyglądać jak wartość zero.

    Wskaźniki oddawania barw wychodzą puste, gdy chromatyczność wypada poza
    diagramem — tak bywa przy źródłach nasyconych. Rysowałam wtedy słupek o
    wysokości zera, a to czyta się jak najgorsze możliwe oddawanie barw zamiast
    „nie dało się policzyć".
    """
    import dataclasses
    import tempfile

    from spektrometryka.i18n import t

    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp))
        if built is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app = built
        try:
            records = app._current_plot_records()
            metrics = list(app._metrics_for(records))
            assert len(metrics) >= 3, "za mało widm do sprawdzenia"

            # Jedno widmo bez żadnego wskaźnika, drugie tylko bez R9
            metrics[1] = dataclasses.replace(metrics[1], cri_ra=None, cri_r9=None)
            metrics[2] = dataclasses.replace(metrics[2], cri_r9=None)

            figure = app.analysis_figure
            figure.clear()
            axis = figure.add_subplot(111)
            app._rysuj_wykres_o_nazwie(axis, t("chart_ra_r9"), records, metrics)

            heights = [bar.get_height() for bar in axis.patches]
            assert len(heights) == 2 * len(metrics), (
                f"oczekiwano {2 * len(metrics)} słupków, jest {len(heights)}"
            )
            zeros = [h for h in heights if h == 0.0]
            assert not zeros, f"brakujące wskaźniki narysowane jako zero: {zeros}"
            drawn = [h for h in heights if h == h]  # bez NaN
            assert len(drawn) == 2 * len(metrics) - 3, (
                f"narysowano {len(drawn)} słupków, oczekiwano {2 * len(metrics) - 3}"
            )

            # Gdy nie ma czego rysować, wykres mówi o tym wprost
            pusty = [dataclasses.replace(m, cri_ra=None, cri_r9=None) for m in metrics]
            figure.clear()
            axis = figure.add_subplot(111)
            app._rysuj_wykres_o_nazwie(axis, t("chart_ra_r9"), records, pusty)
            texts = [item.get_text() for item in axis.texts]
            assert t("chart_no_rendering_data") in texts, (
                f"brak komunikatu o braku danych, napisy: {texts}"
            )
        finally:
            app.stop_ui_queue()
            try:
                root.update()
            except tk.TclError:
                pass
            root.destroy()
            set_language("pl")


if __name__ == "__main__":
    test_every_chart_type_renders_readably()
    print("OK - wszystkie wykresy zakladki Analiza sa czytelne.")
    test_missing_colour_indices_leave_a_gap_instead_of_a_zero_bar()
    print("OK - brakujace wskazniki nie udaja zera.")
    test_charts_stay_inside_the_figure_when_the_window_is_low()
    print("OK - na niskim wykresie nic nie wychodzi poza rysunek.")
