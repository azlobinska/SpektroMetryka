"""Mieszanie widm — widmo wypadkowe kilku źródeł świecących jednocześnie.

Dwie diody zasilane naraz dają na detektorze sumę swoich widm. Tak regulują
barwę oprawy „tunable white": ściemniając osobno kanał ciepły i zimny. Widmo
mieszanki to więc suma zmierzonych widm pomnożonych przez wagi,

    S(λ) = w₁·S₁(λ) + w₂·S₂(λ) + …,

gdzie waga 1 oznacza widmo tak, jak je zmierzono, a 0,5 — to samo źródło
przyciemnione o połowę.

Rachunek zakłada trzy rzeczy, których program sam nie sprawdzi:
  - widma są w wartościach bezwzględnych (irradiancja), a nie znormalizowane;
  - zmierzono je w tej samej geometrii, bo natężenie zależy od odległości;
  - przyciemnienie nie zmienia kształtu widma. Dla diod to przybliżenie: przy
    innym prądzie i innej temperaturze złącza widmo nieco się przesuwa.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd

from .analysis import _compute_chromaticity_xy, compute_cct
from .compare import _nrmse_percent, _spectral_angle_deg
from .i18n import t
from .models import SpectrumMetrics, SpectrumRecord
from .parser import NOTES_KEY

# Mieszanka nie leży na dysku, ale ścieżkę mieć musi — metryki i kolory widm
# przypisuje się w programie do ścieżek
_MIX_PATH = Path("mieszanka") / "mieszanka.txt"

# Dopasowanie przegląda wszystkie podzbiory składników, więc ich liczba rośnie
# wykładniczo. Osiem to 255 małych układów równań — wciąż ułamek sekundy.
MAX_FIT_COMPONENTS = 8

# Dobór wag pod temperaturę barwową: dokładność i największa liczba kroków
_CCT_TOLERANCE_K = 0.5
_CCT_MAX_STEPS = 60


@dataclass(slots=True)
class FitResult:
    """Wynik dopasowania mieszanki do zmierzonego widma."""
    weights: list[float]
    mixture: SpectrumRecord
    sam_deg: float      # kąt spektralny między mieszanką a pomiarem [°]
    nrmse_pct: float    # znormalizowany błąd średniokwadratowy [%]


def common_grid(records: list[SpectrumRecord]) -> np.ndarray:
    """Siatka długości fali, na której da się zsumować wszystkie widma.

    Widma z jednego przyrządu mają zwykle identyczną siatkę i wtedy biorę ją
    wprost, bez interpolacji. W przeciwnym razie łączę rzeczywiste punkty
    pomiarowe z części wspólnej zakresów — poza nią `np.interp` trzymałby
    wartość skrajną i dosztukowywał widmu półkę, której nikt nie zmierzył.
    """
    start = max(float(r.wavelength_nm.min()) for r in records)
    end = min(float(r.wavelength_nm.max()) for r in records)
    if start >= end:
        raise ValueError(t("err_mix_no_overlap"))

    first = records[0].wavelength_nm
    if all(np.array_equal(r.wavelength_nm, first) for r in records[1:]):
        return first.copy()

    grid = np.unique(np.concatenate([r.wavelength_nm for r in records]))
    return grid[(grid >= start) & (grid <= end)]


def _check_units(records: list[SpectrumRecord]) -> None:
    """Sumować można tylko widma w tych samych jednostkach.

    Widmo w mW/m²/nm dodane do znormalizowanego dałoby liczbę bez sensu,
    a przy tym zupełnie wiarygodnie wyglądającą.
    """
    if len({r.unit.strip().lower() for r in records}) > 1:
        units = sorted({r.unit.strip() or "?" for r in records})
        raise ValueError(t("err_mix_units", units=", ".join(units)))


def mixture_label(names: list[str], weights: list[float]) -> str:
    """Przepis mieszanki, np. „0.6×Oprawa-27 + 0.4×Oprawa-50" — bez składników o wadze zero."""
    return " + ".join(f"{float(w):.3g}×{n}" for n, w in zip(names, weights) if w > 0)


def mix_spectra(
    records: list[SpectrumRecord],
    weights: list[float],
    names: list[str] | None = None,
) -> SpectrumRecord:
    """Widmo wypadkowe: suma widm pomnożonych przez wagi.

    Wynik nazywa się przepisem mieszanki i niesie notatkę, że jest widmem
    syntetycznym. Liczone z niego metryki są tymi samymi wielkościami co dla
    pomiaru, ale nie mogą być z pomiarem pomylone.
    """
    wagi = np.asarray(weights, dtype=float)
    if (not records or len(records) != len(wagi) or not np.all(np.isfinite(wagi))
            or np.any(wagi < 0) or not np.any(wagi > 0)):
        raise ValueError(t("err_mix_weights"))
    _check_units(records)

    grid = common_grid(records)
    values = np.zeros_like(grid, dtype=float)
    for record, waga in zip(records, wagi):
        if waga > 0:
            values += waga * np.interp(grid, record.wavelength_nm, record.value)

    label = mixture_label(names or [r.sample_name for r in records], list(wagi))
    return SpectrumRecord(
        file_path=_MIX_PATH,
        sample_name=label,
        unit=records[0].unit,
        metadata={NOTES_KEY: t("note_mix_synthetic", recipe=label)},
        status={},
        wavelength_nm=grid,
        value=values,
    )


def _nonnegative_least_squares(matrix: np.ndarray, target: np.ndarray) -> np.ndarray:
    """Wagi w ≥ 0 minimalizujące ‖A·w − b‖ — dokładnie, bez SciPy.

    Najlepsze rozwiązanie z ograniczeniem ma pewien zbiór wag dodatnich, a na
    tym zbiorze jest zwykłym dopasowaniem najmniejszych kwadratów (pozostałe
    wagi są zerami). Przeglądam więc wszystkie podzbiory składników, odrzucam
    rozwiązania z wagą ujemną i biorę to o najmniejszej reszcie. Przy trzech
    składnikach to siedem układów równań — program nie ma SciPy, a gotowe
    metody iteracyjne dawałyby tu tylko przybliżenie.
    """
    count = matrix.shape[1]
    if count > MAX_FIT_COMPONENTS:
        raise ValueError(t("err_mix_too_many", n=MAX_FIT_COMPONENTS))

    best = np.zeros(count)
    best_residual = float(np.dot(target, target))
    for size in range(1, count + 1):
        for subset in combinations(range(count), size):
            columns = list(subset)
            solution, *_ = np.linalg.lstsq(matrix[:, columns], target, rcond=None)
            if np.any(solution < 0):
                continue
            candidate = np.zeros(count)
            candidate[columns] = solution
            difference = target - matrix @ candidate
            residual = float(np.dot(difference, difference))
            if residual < best_residual:
                best, best_residual = candidate, residual
    return best


def fit_weights(
    components: list[SpectrumRecord],
    target: SpectrumRecord,
    names: list[str] | None = None,
) -> FitResult:
    """Nieujemne wagi, przy których mieszanka najwierniej odtwarza zmierzone widmo.

    Dopasowuję wartości bezwzględne, nie sam kształt — wagi mówią więc od razu,
    na ile trzeba by przyciemnić każde źródło. Jak blisko pomiaru wypadła
    mieszanka, podaje kąt spektralny (SAM), ta sama miara co w zakładce
    Porównanie.
    """
    if not components:
        raise ValueError(t("err_mix_weights"))
    everything = list(components) + [target]
    _check_units(everything)

    grid = common_grid(everything)
    matrix = np.column_stack([np.interp(grid, r.wavelength_nm, r.value) for r in components])
    measured = np.interp(grid, target.wavelength_nm, target.value)

    weights = _nonnegative_least_squares(matrix, measured)
    if not np.any(weights > 0):
        raise ValueError(t("err_mix_fit_failed"))

    fitted = matrix @ weights
    return FitResult(
        weights=[float(w) for w in weights],
        mixture=mix_spectra(list(components), list(weights), names),
        sam_deg=float(_spectral_angle_deg(fitted, measured)),
        nrmse_pct=float(_nrmse_percent(fitted, measured)),
    )


def _mixture_cct(
    first: SpectrumRecord, second: SpectrumRecord, share: float, names: list[str] | None,
) -> tuple[float | None, SpectrumRecord]:
    mixture = mix_spectra([first, second], [1.0 - share, share], names)
    chroma_x, chroma_y, valid = _compute_chromaticity_xy(mixture)
    if not valid or chroma_x is None or chroma_y is None:
        return None, mixture
    cct_K, _ = compute_cct(chroma_x, chroma_y)
    return cct_K, mixture


def weights_for_cct(
    first: SpectrumRecord,
    second: SpectrumRecord,
    target_cct_K: float,
    names: list[str] | None = None,
) -> tuple[list[float], SpectrumRecord, float]:
    """Udziały dwóch widm, przy których mieszanka ma zadaną temperaturę barwową.

    Zwraca (udziały, mieszanka, jej temperatura barwowa). Udziały sumują się do
    jedności: 0,3 i 0,7 to pierwsze źródło przyciemnione do 30%, a drugie do
    70%. Temperatura barwowa zależy tylko od ich stosunku — przy 0,6 i 1,4
    wyszłaby ta sama, różniłoby się tylko natężenie.

    Punkt mieszanki przesuwa się na diagramie chromatyczności po odcinku między
    składnikami, więc szukam udziału metodą bisekcji między samym pierwszym
    a samym drugim widmem. Temperatury spoza tego przedziału mieszanką tych
    dwóch źródeł osiągnąć się nie da i wtedy mówię to wprost.
    """
    edge_first, _ = _mixture_cct(first, second, 0.0, names)
    edge_second, _ = _mixture_cct(first, second, 1.0, names)
    if edge_first is None or edge_second is None:
        raise ValueError(t("err_mix_cct_undefined"))

    low, high = sorted((edge_first, edge_second))
    if not low <= target_cct_K <= high:
        # Granice zaokrąglam do środka przedziału, nie zwykłym `.0f`. Przy dolnej
        # granicy 2705,96 komunikat mówił „od 2706 K", a wpisanie 2706 odrzucał —
        # podawał więc wartość, której sam nie przyjmuje.
        raise ValueError(t(
            "err_mix_cct_range",
            low=f"{math.ceil(low):.0f}",
            high=f"{math.floor(high):.0f}",
        ))

    lower, upper = 0.0, 1.0
    below_at_lower = edge_first < target_cct_K
    for _step in range(_CCT_MAX_STEPS):
        share = (lower + upper) / 2
        cct_K, mixture = _mixture_cct(first, second, share, names)
        if cct_K is None:
            raise ValueError(t("err_mix_cct_undefined"))
        if abs(cct_K - target_cct_K) <= _CCT_TOLERANCE_K:
            break
        if (cct_K < target_cct_K) == below_at_lower:
            lower = share
        else:
            upper = share
    else:
        # Pętla wyczerpała kroki, nie trafiając w tolerancję. Bisekcja zakłada,
        # że temperatura barwowa zmienia się monotonicznie wzdłuż odcinka
        # między składnikami — na 120 przebadanych parach widm tak właśnie było
        # i ma to uzasadnienie (niemonotoniczność wymagałaby, żeby odcinek
        # przeciął obwiednię rodziny izoterm, a ta leży daleko poza obszarem
        # barw bliskich bieli). Gdyby jednak trafił się przypadek, w którym tak
        # nie jest, lepiej powiedzieć to wprost niż zwrócić wagi dające inną
        # temperaturę, niż zamówiono.
        raise ValueError(t(
            "err_mix_cct_not_reached",
            target=f"{target_cct_K:.0f}", reached=f"{cct_K:.0f}",
        ))
    return [1.0 - share, share], mixture, float(cct_K)


def spectral_angle_between(first: SpectrumRecord, second: SpectrumRecord) -> float:
    """Kąt spektralny między dwoma widmami [°], liczony na ich wspólnej siatce."""
    grid = common_grid([first, second])
    return float(_spectral_angle_deg(
        np.interp(grid, first.wavelength_nm, first.value),
        np.interp(grid, second.wavelength_nm, second.value),
    ))


def mixture_table(
    components: list[SpectrumRecord],
    weights: list[float],
    names: list[str],
    component_metrics: list[SpectrumMetrics],
    mixture: SpectrumRecord,
    mixture_metrics: SpectrumMetrics,
    target: SpectrumRecord | None = None,
    target_name: str | None = None,
    target_metrics: SpectrumMetrics | None = None,
) -> pd.DataFrame:
    """Tabela karty Mieszanie do pliku CSV: składniki, mieszanka i pomiar.

    Okno pokazuje dziesięć zaokrąglonych wielkości. W pliku są wszystkie
    parametry z pełną dokładnością, w tych samych kolumnach co
    `summary_metrics.csv`, a przed nimi rola wiersza (`component`, `mixture`,
    `target`), waga składnika i kąt spektralny do pomiaru. Wynik mieszania
    trafia wtedy do arkusza bez przepisywania liczb z okna.
    """
    entries: list[tuple[str, str, float | None, SpectrumRecord, SpectrumMetrics]] = [
        ("component", name, float(weight), record, metrics)
        for name, weight, record, metrics in zip(names, weights, components, component_metrics)
    ]
    entries.append(("mixture", mixture.sample_name, None, mixture, mixture_metrics))
    if target is not None and target_metrics is not None:
        entries.append(("target", target_name or target.sample_name, None, target, target_metrics))

    rows = []
    for role, name, weight, record, metrics in entries:
        angle = None
        if target is not None and role != "target":
            try:
                value = spectral_angle_between(record, target)
            except ValueError:
                value = float("nan")
            angle = value if np.isfinite(value) else None
        row: dict[str, object] = {
            "sample_name": name, "mix_role": role, "mix_weight": weight, "sam_to_target_deg": angle,
        }
        row.update((key, value) for key, value in asdict(metrics).items() if key != "sample_name")
        rows.append(row)
    return pd.DataFrame(rows)


def mixture_to_text(record: SpectrumRecord) -> str:
    """Mieszanka w formacie, który program wczytuje jak zwykły pomiar.

    Nagłówek jest ten sam co w eksporcie przyrządu (`;Name`, `;Unit1`,
    `;Wavelength`), więc zapisaną mieszankę da się dodać do listy plików
    i przepuścić przez całą analizę. Wiersz komentarza mówi wprost, że to
    widmo syntetyczne, a nie pomiar.
    """
    lines = [
        f";Name\t{record.sample_name}",
        f";Unit1\t{record.unit}",
        f";Comment\t{t('note_mix_synthetic', recipe=record.sample_name)}",
        ";Wavelength\tValue",
    ]
    lines.extend(f"{wl:.10g}\t{value:.10g}" for wl, value in zip(record.wavelength_nm, record.value))
    return "\n".join(lines) + "\n"
