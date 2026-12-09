"""Wszystko, co ma sens dopiero przy dwóch widmach i więcej.

Macierz odległości SAM (kąt między widmami traktowanymi jako wektory), różnice
parametrów w każdej parze oraz różnice względem wybranego wzorca. Osobno leżą
etykiety widm: dwa pliki o tej samej nazwie z różnych folderów muszą dać się
rozróżnić w tabeli i w legendzie.

Miara SAM jest tu dlatego, że nie zależy od natężenia — dwa pomiary tej samej
diody z różnych odległości są dla niej identyczne, a różnica barwy zostaje
widoczna.
"""
from __future__ import annotations

from dataclasses import replace
from itertools import combinations
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from .i18n import t
from .models import SpectrumMetrics, SpectrumRecord


def _common_grid(r1: SpectrumRecord, r2: SpectrumRecord) -> np.ndarray:
    """Siatka długości fali = rzeczywiste punkty obu widm w ich wspólnym zakresie.

    Używa unii oryginalnych punktów pomiarowych — bez sztucznej interpolacji linspace.
    """
    wl_min = max(float(r1.wavelength_nm.min()), float(r2.wavelength_nm.min()))
    wl_max = min(float(r1.wavelength_nm.max()), float(r2.wavelength_nm.max()))
    if wl_min >= wl_max:
        return np.array([])
    # unia oryginalnych punktów we wspólnym zakresie
    wl1 = r1.wavelength_nm[(r1.wavelength_nm >= wl_min) & (r1.wavelength_nm <= wl_max)]
    wl2 = r2.wavelength_nm[(r2.wavelength_nm >= wl_min) & (r2.wavelength_nm <= wl_max)]
    return np.union1d(wl1, wl2)


def _shared_grid(records: list[SpectrumRecord]) -> np.ndarray | None:
    """Wspólna siatka, jeśli wszystkie widma mają te same długości fali.

    Pomiary z jednego przyrządu niemal zawsze trafiają na identyczną siatkę.
    Wykrycie tego pozwala pominąć interpolację przy każdej parze, a liczba par
    rośnie z kwadratem liczby widm.
    """
    if not records:
        return None

    first = records[0].wavelength_nm
    for record in records[1:]:
        if record.wavelength_nm.shape != first.shape:
            return None
        if not np.array_equal(record.wavelength_nm, first):
            return None
    return first


def _spectral_angle_deg(v1: np.ndarray, v2: np.ndarray) -> float:
    """Spectral Angle Mapper (SAM) w stopniach.

    Mierzy kąt między widmami jako wektorami w przestrzeni spektralnej.
    Wartość 0° = identyczne kształty, niezależnie od bezwzględnej intensywności.
    Zakres: 0°–90°. Dla podobnych widm LED oczekiwane < 5°.

    Kąt liczy się dla dowolnych wektorów, ale podany zakres 0°–90° obowiązuje
    tylko dla wektorów nieujemnych — a irradiancja ujemna być nie może.
    Dlatego ujemne odczyty (szum detektora i prąd ciemny poza pasmem emisji)
    są zerowane. Bez tego
    wynik się przesuwa, i to o tyle, że przy progu „widma identyczne" równym 1°
    rozstrzyga o ocenie: na 1485 parach z pomiarów tej pracy średnio o 0,52°,
    najwyżej o 4,5°, a w obrębie jednego zestawu (360 par) — średnio o 0,30°
    i najwyżej o 3,3°.
    """
    a = np.clip(v1, 0.0, None)
    b = np.clip(v2, 0.0, None)

    squared_a = float(np.dot(a, a))
    squared_b = float(np.dot(b, b))
    if squared_a < 1e-24 or squared_b < 1e-24:
        return np.nan

    # Mianownik liczę jako pierwiastek z iloczynu, a nie iloczyn pierwiastków:
    # dla widm identycznych daje to dokładnie jedność pod arcus cosinusem. Przy
    # mnożeniu dwóch pierwiastków zaokrąglenie schodzi nieco poniżej jedności,
    # a pochodna arcus cosinusa jest w tym miejscu nieskończona, więc błąd rzędu
    # 1e-16 urasta do zauważalnego kąta.
    cos_angle = float(np.clip(np.dot(a, b) / np.sqrt(squared_a * squared_b), -1.0, 1.0))
    return float(np.degrees(np.arccos(cos_angle)))


def _nrmse_percent(v1: np.ndarray, v2: np.ndarray) -> float:
    """Znormalizowane RMSE [%] = RMSE / średnia_obu_widm × 100.

    Uniezależnia miarę od bezwzględnej intensywności — pozwala porównywać
    widma zmierzone przy różnych prądach zasilania.
    """
    mean_intensity = 0.5 * (float(np.mean(v1)) + float(np.mean(v2)))
    if mean_intensity < 1e-12:
        return np.nan
    rmse = float(np.sqrt(np.mean((v1 - v2) ** 2)))
    return rmse / mean_intensity * 100.0


def spectrum_labels(records: list[SpectrumRecord]) -> list[str]:
    """Czytelne etykiety widm, gwarantowane różne między sobą.

    Domyślnie używam nazwy pliku bez rozszerzenia. Gdy ta sama nazwa występuje
    w kilku folderach — typowe przy pomiarach organizowanych partiami — dopisujemy
    nazwę folderu. Bez tego widma o tej samej nazwie nakładałyby się na siebie
    i część z nich znikałaby z porównania.
    """
    stems = [record.file_path.stem for record in records]
    duplicated = {stem for stem in stems if stems.count(stem) > 1}

    labels: list[str] = []
    used: set[str] = set()

    for record, stem in zip(records, stems):
        label = f"{record.file_path.parent.name}/{stem}" if stem in duplicated else stem

        # Gdy i to nie wystarcza, dokładam numer porządkowy
        candidate, suffix = label, 2
        while candidate in used:
            candidate = f"{label} ({suffix})"
            suffix += 1

        used.add(candidate)
        labels.append(candidate)

    return labels


def metric_labels(metrics: list[SpectrumMetrics]) -> list[str]:
    """Te same etykiety co `spectrum_labels`, wyznaczone z metryk.

    Raport i wykresy zapisywane przez analizę dostają metryki, nie widma. Brały
    więc nazwę z nagłówka pomiaru, podczas gdy tabela par — nazwę pliku: ta sama
    próbka nazywała się w jednym raporcie „2024-03-15T11:49:50" i
    „m2024-03-15T114950", a dwa pliki o tym samym nagłówku dawały identyczne wiersze.
    """
    return spectrum_labels([SimpleNamespace(file_path=Path(m.file_path)) for m in metrics])


def relabel_metrics(metrics: list[SpectrumMetrics]) -> list[SpectrumMetrics]:
    """Kopie metryk z nazwą próbki zamienioną na etykietę z `metric_labels`.

    Wartości zostają nietknięte — zmienia się tylko podpis, którym raport
    i zapisywane wykresy opisują próbkę.
    """
    return [replace(m, sample_name=nazwa) for m, nazwa in zip(metrics, metric_labels(metrics))]


def build_distance_matrix(
    records: list[SpectrumRecord],
    pairwise: pd.DataFrame,
) -> pd.DataFrame:
    """Macierz odległości spektralnych jako SAM [°].

    SAM (Spectral Angle Mapper) jest standardową miarą w spektroskopii:
    - niezależna od bezwzględnej intensywności
    - mierzy podobieństwo kształtu widma
    - 0° = identyczne, > 5° = wyraźne różnice

    Macierz powstaje przez przekształcenie policzonych już różnic par. Liczenie
    ich po raz drugi podwajałoby najdroższy etap analizy, który rośnie z kwadratem
    liczby widm.
    """
    labels = spectrum_labels(records)
    matrix = pd.DataFrame(
        np.zeros((len(labels), len(labels))), index=labels, columns=labels
    )

    if pairwise.empty:
        return matrix

    for left, right, sam in zip(
        pairwise["sample_left"], pairwise["sample_right"], pairwise["sam_deg"]
    ):
        matrix.at[left, right] = sam
        matrix.at[right, left] = sam

    return matrix


def _aligned_values(
    r1: SpectrumRecord,
    r2: SpectrumRecord,
    shared_grid: np.ndarray | None,
) -> tuple[np.ndarray, np.ndarray]:
    """Wartości obu widm sprowadzone do wspólnych długości fali."""
    if shared_grid is not None:
        return r1.value, r2.value

    grid = _common_grid(r1, r2)
    if grid.size < 2:
        return np.array([]), np.array([])

    return (
        np.interp(grid, r1.wavelength_nm, r1.value),
        np.interp(grid, r2.wavelength_nm, r2.value),
    )


def _compare_pair(
    r1: SpectrumRecord,
    r2: SpectrumRecord,
    m1: SpectrumMetrics | None,
    m2: SpectrumMetrics | None,
    shared_grid: np.ndarray | None,
) -> dict[str, float]:
    """Komplet miar różnicy dla jednej pary widm."""
    v1, v2 = _aligned_values(r1, r2, shared_grid)

    if v1.size < 2:
        rmse = mae = nrmse = sam = corr = np.nan
    else:
        diff = v1 - v2
        rmse = float(np.sqrt(np.mean(diff ** 2)))
        mae = float(np.mean(np.abs(diff)))
        nrmse = _nrmse_percent(v1, v2)
        sam = _spectral_angle_deg(v1, v2)
        # Widmo stałe (np. same zera) nie ma wariancji: korelacja jest
        # nieokreślona i zostaje NaN, a numpy nie sypie ostrzeżeniami
        with np.errstate(divide="ignore", invalid="ignore"):
            corr = float(np.corrcoef(v1, v2)[0, 1])

    if m1 and m2:
        peak_delta_nm = abs(m1.peak_wavelength_nm - m2.peak_wavelength_nm)

        if None not in (m1.chroma_x, m1.chroma_y, m2.chroma_x, m2.chroma_y):
            delta_xy = float(np.hypot(m1.chroma_x - m2.chroma_x, m1.chroma_y - m2.chroma_y))
        else:
            delta_xy = np.nan

        # Różnica barwy w układzie CIE 1976 UCS. W xy ta sama odległość znaczy
        # różną zmianę barwy zależnie od miejsca na diagramie, dlatego
        # w technice oświetleniowej różnice i tolerancje podaje się w u′v′.
        if None not in (m1.cie1976_u, m1.cie1976_v, m2.cie1976_u, m2.cie1976_v):
            delta_uv = float(np.hypot(m1.cie1976_u - m2.cie1976_u, m1.cie1976_v - m2.cie1976_v))
        else:
            delta_uv = np.nan

        delta_cct = (
            float(abs(m1.cct_K - m2.cct_K))
            if m1.cct_K is not None and m2.cct_K is not None
            else np.nan
        )
        delta_illuminance = (
            float(abs(m1.illuminance_lux - m2.illuminance_lux))
            if m1.illuminance_lux is not None and m2.illuminance_lux is not None
            else np.nan
        )
    else:
        peak_delta_nm = delta_xy = delta_uv = delta_cct = delta_illuminance = np.nan

    return {
        "sam_deg": sam,
        "nrmse_pct": nrmse,
        "rmse": rmse,
        "mae": mae,
        "corrcoef": corr,
        "delta_peak_nm": peak_delta_nm,
        "delta_xy": delta_xy,
        "delta_uv": delta_uv,
        "delta_cct_K": delta_cct,
        "delta_illuminance_lux": delta_illuminance,
    }


def _metrics_in_record_order(
    records: list[SpectrumRecord],
    metrics: list[SpectrumMetrics],
) -> list[SpectrumMetrics | None]:
    """Dopasowuje metryki do widm po pełnej ścieżce — nazwa pliku bywa powtarzalna."""
    by_path = {str(m.file_path): m for m in metrics}
    return [by_path.get(str(record.file_path)) for record in records]


def build_pairwise_deltas(
    records: list[SpectrumRecord],
    metrics: list[SpectrumMetrics],
) -> pd.DataFrame:
    labels = spectrum_labels(records)
    metric_for = _metrics_in_record_order(records, metrics)
    shared_grid = _shared_grid(records)

    rows: list[dict[str, float | str]] = []

    for left_index, right_index in combinations(range(len(records)), 2):
        comparison = _compare_pair(
            records[left_index], records[right_index],
            metric_for[left_index], metric_for[right_index],
            shared_grid,
        )
        rows.append({
            "sample_left": labels[left_index],
            "sample_right": labels[right_index],
            **comparison,
        })

    df = pd.DataFrame(rows)
    if not df.empty:
        # sortuj po SAM — główna miara podobieństwa kształtu
        df = df.sort_values(by=["sam_deg", "nrmse_pct"], ascending=False).reset_index(drop=True)
    return df


def build_reference_deltas(
    records: list[SpectrumRecord],
    metrics: list[SpectrumMetrics],
    reference_label: str,
) -> pd.DataFrame:
    """Odchylenia wszystkich widm od wskazanego wzorca.

    Porównanie „każdy z każdym" odpowiada na pytanie o wewnętrzną spójność zbioru,
    ale liczba par rośnie kwadratowo — przy 55 widmach jest ich już 1485. W kontroli
    jakości pytanie brzmi zwykle inaczej: czy partia zgadza się z wzorcem. Wtedy
    interesujących wierszy jest tyle, ile próbek.

    Wynik jest posortowany malejąco wg SAM, więc na początku listy znajdują się
    widma najbardziej odbiegające od wzorca.
    """
    labels = spectrum_labels(records)
    if reference_label not in labels:
        raise ValueError(t("err_reference_missing", reference=reference_label))

    metric_for = _metrics_in_record_order(records, metrics)
    shared_grid = _shared_grid(records)
    reference_index = labels.index(reference_label)

    rows: list[dict[str, float | str]] = []
    for index, label in enumerate(labels):
        if index == reference_index:
            continue
        rows.append({
            "sample": label,
            "reference": reference_label,
            **_compare_pair(
                records[index], records[reference_index],
                metric_for[index], metric_for[reference_index],
                shared_grid,
            ),
        })

    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values(by=["sam_deg", "nrmse_pct"], ascending=False).reset_index(drop=True)
    return df
