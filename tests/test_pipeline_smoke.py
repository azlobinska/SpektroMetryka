"""Test dymny pełnego przebiegu analizy — od plików TXT po raport PDF.

Uruchomienie samodzielne:
    python tests/test_pipeline_smoke.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from spektrometryka.pipeline import run_pipeline  # noqa: E402

DATA_ROOT = Path(__file__).resolve().parent.parent.parent

# Pliki, które pipeline musi wygenerować przy pełnym zestawie opcji
EXPECTED_OUTPUTS = [
    "summary_metrics.csv",
    "spectra_matrix.csv",
    "status_metadata.csv",
    "comparison_distance_matrix_sam.csv",
    "comparison_pairwise_deltas.csv",
    "spectra_overlay.png",
    "cie1931_xy.png",
    "raport_spektrometr.pdf",
]


def test_pipeline_produces_all_outputs() -> None:
    source = DATA_ROOT / "zestaw 1"
    files = sorted(source.glob("*.txt"))
    assert files, f"Brak plików wejściowych w {source}"

    with tempfile.TemporaryDirectory() as tmp:
        output_dir = Path(tmp)
        result = run_pipeline(
            files,
            output_dir,
            generate_plots=True,
            generate_pdf=True,
            generate_json=True,
            generate_svg=False,
            logger=lambda _: None,
        )

        assert result.parsed_files > 0, "Nie sparsowano żadnego pliku"

        missing = [name for name in EXPECTED_OUTPUTS if not (output_dir / name).exists()]
        assert not missing, f"Brakujące pliki wynikowe: {', '.join(missing)}"

        report = output_dir / "raport_spektrometr.pdf"
        assert report.stat().st_size > 10_000, "Raport PDF jest podejrzanie mały"


def test_leftover_file_from_a_previous_run_is_reported() -> None:
    """Plik z poprzedniego przebiegu, którego ten nie nadpisał, musi być zgłoszony.

    Nazwy plików wynikowych są stałe, więc kolejny przebieg do tego samego
    folderu zwykle zastępuje wszystko. Nie zastępuje jednak tych, których tym
    razem nie wytworzył: przebieg bez wzorca zostawiał
    `comparison_vs_reference.csv` z dawnymi liczbami wśród świeżych wyników,
    gdzie wyglądał na część zestawu. Program ma o nim powiedzieć — usuwać go
    nie będzie, bo to nie jego plik.
    """
    from spektrometryka.i18n import set_language, t

    set_language("pl")
    pliki = sorted(
        p for folder in sorted(DATA_ROOT.glob("zestaw *"))
        for p in sorted(folder.glob("*.txt")) if not p.name.startswith("CK")
    )[:3]
    if len(pliki) < 2:
        print("POMINIETO - brak danych pomiarowych")
        return

    with tempfile.TemporaryDirectory() as folder:
        wyjscie = Path(folder) / "ten-sam-folder"
        wspolne = dict(generate_plots=False, generate_pdf=False,
                       generate_json=False, generate_svg=False)

        pierwszy: list[str] = []
        run_pipeline(input_files=pliki, output_dir=wyjscie,
                     reference=pliki[0].stem, logger=pierwszy.append, **wspolne)
        assert (wyjscie / "comparison_vs_reference.csv").exists(), (
            "przebieg ze wzorcem nie zapisał tabeli odchyleń"
        )
        wzorzec_mowi = t("log_pipe_stale", files="x").split(":")[0]
        assert not [k for k in pierwszy if wzorzec_mowi in k], (
            "pierwszy przebieg do pustego folderu nie ma o czym ostrzegać"
        )

        drugi: list[str] = []
        run_pipeline(input_files=pliki, output_dir=wyjscie,
                     logger=drugi.append, **wspolne)
        ostrzezenia = [k for k in drugi if wzorzec_mowi in k]
        assert len(ostrzezenia) == 1, (
            f"oczekiwano jednego ostrzeżenia o pozostałym pliku, jest {len(ostrzezenia)}"
        )
        assert "comparison_vs_reference.csv" in ostrzezenia[0], (
            f"ostrzeżenie nie nazywa pliku: {ostrzezenia[0]}"
        )

        trzeci: list[str] = []
        run_pipeline(input_files=pliki, output_dir=Path(folder) / "swiezy",
                     logger=trzeci.append, **wspolne)
        assert not [k for k in trzeci if wzorzec_mowi in k], (
            "przebieg do świeżego folderu nie ma o czym ostrzegać"
        )


def test_view_settings_reach_the_saved_charts() -> None:
    """Siatka i kolor tła ustawione w oknie muszą być widoczne w plikach.

    Paleta i wielkość pisma docierały do zapisywanych wykresów, siatka i tło
    zatrzymywały się na granicy okna: moduł rysujący pliki miał siatkę wpisaną
    na stałe i zapisywał na białym tle, choć dokumentacja obiecuje oba
    ustawienia na każdym wykresie.

    Siatkę liczę po pikselach jej koloru — jasnoszarych, o równych składowych.
    Wyłączenie przełącznika ma je w większości zabrać. Przy okazji sprawdzam,
    że kolor spoza palety (taki może przyjść ze zepsutego pliku sesji) nie
    przewraca zapisu, tylko wraca do bieli.
    """
    from matplotlib.image import imread

    source = DATA_ROOT / "zestaw 1"
    files = [f for f in sorted(source.glob("*.txt")) if not f.name.startswith("CK")][:2]
    if len(files) < 2:
        print("POMINIETO - brak danych pomiarowych")
        return

    def narysuj(folder: Path, **ustawienia) -> tuple[int, tuple[int, int, int]]:
        run_pipeline(input_files=files, output_dir=folder, generate_plots=True,
                     generate_pdf=False, generate_json=False, generate_svg=False,
                     logger=lambda _komunikat: None, **ustawienia)
        obraz = (imread(folder / "spectra_overlay.png")[:, :, :3] * 255).round().astype(int)
        rowne = (obraz[:, :, 0] == obraz[:, :, 1]) & (obraz[:, :, 1] == obraz[:, :, 2])
        jasnoszare = rowne & (obraz[:, :, 0] >= 235) & (obraz[:, :, 0] <= 252)
        naroznik = tuple(int(x) for x in obraz[3, 3])
        return int(jasnoszare.sum()), naroznik

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        z_siatka, biale = narysuj(folder / "a")
        bez_siatki, brzoskwinia = narysuj(folder / "b", show_grid=False,
                                          chart_background="#ffeedd")
        _, po_bledzie = narysuj(folder / "c", chart_background="nie-jest-kolorem")

    assert bez_siatki * 2 < z_siatka, (
        "wyłączenie siatki nie zmieniło zapisanego wykresu "
        f"({z_siatka} -> {bez_siatki} pikseli w kolorze siatki)"
    )
    assert biale == (255, 255, 255), f"domyślne tło przestało być białe: {biale}"
    assert brzoskwinia == (255, 238, 221), (
        f"kolor tła z okna nie trafił do pliku: {brzoskwinia}"
    )
    assert po_bledzie == (255, 255, 255), (
        f"kolor spoza palety nie wrócił do bieli: {po_bledzie}"
    )


if __name__ == "__main__":
    test_pipeline_produces_all_outputs()
    test_leftover_file_from_a_previous_run_is_reported()
    test_view_settings_reach_the_saved_charts()
    print("OK - pipeline wygenerowal komplet plikow wynikowych.")
