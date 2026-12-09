"""Przygotowanie widm przed analizą: tło, wygładzanie, normalizacja, siatka.

Kroki wybiera się niezależnie, a wykonują się zawsze w kolejności
`PROCESSING_STEPS` — najpierw odjęcie tła, potem wygładzanie, na końcu
normalizacja. Stała kolejność jest po to, żeby ten sam zestaw przełączników
dawał ten sam wynik niezależnie od tego, w jakiej kolejności je klikano.

Normalizacja służy wyłącznie oglądaniu: zapisuje użyty dzielnik
(`normalization_divisor`), a `analysis` przywraca nim pierwotną skalę, zanim
policzy cokolwiek fotometrycznego. Bez tego natężenie oświetlenia zmieniałoby
się po przestawieniu przełącznika normalizacji.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .i18n import t
from .models import SpectrumRecord
from .parser import append_note
from .plotting import quantity_name


# Powyżej tego ułamka szczytu uznaję, że emisja już się zaczęła
_EMISSION_ONSET_FRACTION = 0.02

# Tyle punktów musi mieć obszar bez emisji, żeby mediana miała sens
_BASELINE_MIN_POINTS = 5

# Gdy emisja zaczyna się od razu, błąd zera biorę z tej części zakresu
_BASELINE_EDGE_FRACTION = 0.05

# Poniżej tego ułamka szczytu poziom jest nierozróżnialny od zera: odjęcie go
# nie zmienia żadnej wyliczanej wielkości. Ogon gaussa bywa dodatni i rzędu
# 1e-39 szczytu — bez tego progu program ostrzegałby o pominięciu kroku przy
# widmie, któremu i tak nie było czego odjąć.
_BASELINE_NEGLIGIBLE_FRACTION = 1e-6

# Najwięcej punktów wspólnej siatki. Pomiar ma ich kilkaset; krok 0,0000001 nm
# kazał zbudować dwieście milionów punktów na widmo i okno zamierało.
_MAX_GRID_POINTS = 100_000


def _integrate(y: np.ndarray, x: np.ndarray) -> float:
    trapezoid = getattr(np, "trapezoid", None)
    if trapezoid is not None:
        return float(trapezoid(y, x))
    return float(np.trapz(y, x))


# Kroki przetwarzania w kolejności, w jakiej się je wykonuje: najpierw błąd
# zera, potem szum, na końcu skala. Normalizacja przed odjęciem tła
# dzieliłaby przez szczyt razem z błędem zera, a wygładzanie po
# normalizacji do maksimum ścinałoby szczyt poniżej jedności.
PROCESSING_STEPS = ("baseline_subtract", "smooth", "normalize_max", "normalize_area")
NORMALIZATIONS = ("none", "max", "area")


@dataclass(slots=True)
class ProcessingOptions:
    """Ustawienia przetwarzania widm przed analizą.

    `baseline`, `smooth` i `normalize` wybierają kroki, które można łączyć —
    wykonują się zawsze w kolejności `PROCESSING_STEPS`. `operation` to dawna
    pojedyncza operacja: zostaje dla sesji, archiwum i wiersza poleceń sprzed
    łączenia kroków i dokłada swój krok do wybranych polami.
    """

    operation: str = "none"
    smooth_window_nm: float = 10.0
    unify_grid: bool = False
    grid_start: float | None = None
    grid_end: float | None = None
    grid_step: float = 1.0
    baseline: bool = False
    smooth: bool = False
    normalize: str = "none"

    def steps(self) -> tuple[str, ...]:
        """Kroki do wykonania, w stałej kolejności."""
        wybrane: set[str] = set()
        if self.operation in PROCESSING_STEPS:
            wybrane.add(self.operation)
        if self.baseline:
            wybrane.add("baseline_subtract")
        if self.smooth:
            wybrane.add("smooth")
        if self.normalize in ("max", "area"):
            # Dwie normalizacje naraz nie mają sensu — wybrana polem wygrywa
            wybrane -= {"normalize_max", "normalize_area"}
            wybrane.add("normalize_max" if self.normalize == "max" else "normalize_area")
        return tuple(krok for krok in PROCESSING_STEPS if krok in wybrane)


def _copy_record(
    record: SpectrumRecord,
    wavelength_nm: np.ndarray,
    value: np.ndarray,
    unit_override: str | None = None,
    note: str | None = None,
    normalization_divisor: float | None = None,
) -> SpectrumRecord:
    metadata = dict(record.metadata)
    if note:
        append_note(metadata, note)
    return SpectrumRecord(
        file_path=record.file_path,
        sample_name=record.sample_name,
        unit=unit_override if unit_override is not None else record.unit,
        metadata=metadata,
        status=dict(record.status),
        wavelength_nm=wavelength_nm,
        value=value,
        normalization_divisor=(normalization_divisor if normalization_divisor is not None
                               else record.normalization_divisor),
    )


def _moving_average(
    wavelength_nm: np.ndarray,
    values: np.ndarray,
    width_nm: float,
) -> np.ndarray:
    """Średnia ruchoma z oknem o stałej szerokości w nanometrach.

    Spektrometr próbkuje nierównomiernie — krok od 1,42 do 2,38 nm. Okno
    liczone w punktach wygładzałoby raz mocniej, raz słabiej: przy 350 nm
    objęłoby 9,5 nm, a przy 770 nm niecałe 6 nm. Liczę je w nanometrach, żeby
    wygładzenie było wszędzie takie samo.
    """
    # Szerokość NaN zamieniała całe widmo w NaN — traktuję ją jak brak wygładzania
    if not math.isfinite(width_nm) or width_nm <= 0 or values.size < 2:
        return values.copy()

    half = width_nm / 2.0
    # Granice okna dla każdego punktu — siatka jest posortowana rosnąco
    starts = np.searchsorted(wavelength_nm, wavelength_nm - half, side="left")
    ends = np.searchsorted(wavelength_nm, wavelength_nm + half, side="right")

    # Sumy prefiksowe dają średnią w oknie w czasie stałym
    cumulative = np.concatenate(([0.0], np.cumsum(values)))
    counts = ends - starts
    return (cumulative[ends] - cumulative[starts]) / counts


def _normalize_max(values: np.ndarray) -> tuple[np.ndarray, float]:
    """Skaluje widmo tak, żeby szczyt wypadł na 1.

    Dzielę przez maksimum, nie przez największy moduł. Poza pasmem emisji szum
    ujemny bywa spory i to on mógłby wyjść największy — wtedy prawdziwy szczyt
    nie sięgnąłby jedności.
    """
    peak = float(np.max(values))
    if peak > 0:
        return values / peak, peak

    # Widmo bez części dodatniej — skaluję modułem, żeby zachować kształt
    magnitude = float(np.max(np.abs(values)))
    if magnitude <= 0:
        return values.copy(), 1.0
    return values / magnitude, magnitude


def _normalize_area(wavelength_nm: np.ndarray, values: np.ndarray) -> tuple[np.ndarray, float]:
    """Skaluje widmo tak, żeby pole pod modułem krzywej wyszło 1.

    Dzielę przez ∫|S(λ)|dλ, nie przez całkę ze znakiem. Poza pasmem emisji
    detektor daje odczyty ujemne — w moich pomiarach do 20% wysokości szczytu.
    Zaniżają one całkę ze znakiem o 2–10%, a dzielnik z modułu tego nie
    odczuwa. Widma znormalizowane tak samo dają się więc porównywać.

    Skutek: całka ze znakiem z wyniku jest trochę mniejsza od jedności,
    dokładnie o udział części ujemnej.
    """
    area = _integrate(np.abs(values), wavelength_nm)
    if area <= 0:
        return values.copy(), 1.0
    return values / area, area


def _baseline_subtract(wavelength_nm: np.ndarray,
                       values: np.ndarray) -> tuple[np.ndarray, str | None]:
    """Odejmuje błąd zera widma; zwraca widmo i notatkę, jeśli jest o czym mówić.

    Poziom szacuję medianą z krótkofalowego krańca zakresu, przed początkiem
    emisji — pojedynczy odstający odczyt jej nie ruszy.

    Gdy obszaru bez emisji nie ma, poziom bierze się ze skraju zakresu, czyli
    częściowo z sygnału — i o tym mówi notatka.

    Krok wykonuje się tylko wtedy, gdy oszacowany poziom wyszedł ujemny, bo
    dopiero ujemny poziom świadczy o błędzie zera; powód stoi przy samym
    warunku niżej. Przy poziomie dodatnim dane zostają nietknięte i notatka
    mówi dlaczego, tak jak przy skali logarytmicznej.

    Wcześniej odejmowane było globalne minimum widma i to był błąd. Najniższy
    odczyt leży przy 778,6 nm, gdzie czułość detektora spada i szum po
    podzieleniu przez nią rośnie. Ten jeden punkt bywa dziesięciokrotnie niższy
    od poziomu z obszaru bez emisji, więc korekcja zawyżała całkę widmową
    typowo o jedną trzecią, a natężenie oświetlenia o jedną piątą. Liczby:
    względem widma surowego mediana 37% i 21% (najwyżej 116% i 52%), względem
    odjęcia mediany 30% (najwyżej 89%).

    Czego ten krok NIE usuwa: resztki prądu ciemnego. Prąd ciemny odejmuje sam
    przyrząd — w nagłówku `stat raw mean` minus `stat dc mean` daje dokładnie
    `stat dc subracted mean`, i to w 55 plikach na 55, z błędem równym zeru.
    To, co zostaje, zachowuje się inaczej niż prąd ciemny: poziom wyrażony
    w procentach szczytu nie zależy od jasności (r = +0,07), natomiast
    w jednostkach bezwzględnych rośnie proporcjonalnie do sygnału.

    Proporcjonalność widać dopiero wewnątrz jednego odniesienia ciemnego, bo
    97% zmienności poziomu to różnice między dziewięcioma odniesieniami, jakie
    mają te pliki. W jednym z nich szczyt rośnie ×5,98, poziom ×5,62, a jego
    udział w szczycie zostaje między −2,93% i −2,50%. Porównania między
    odniesieniami dają za to rozrzut od ×0,15 do ×747 i nie mówią nic — na tym
    właśnie wyłożyła się wcześniejsza wersja tego opisu.

    Ujemny poziom nie pojawia się dopiero powyżej jakiegoś wypełnienia
    przetwornika: powyżej 70% jest ujemny w 32 pomiarach z 32, ale poniżej
    również w 17 z 23 — tam jest tylko o rząd wielkości mniejszy (mediana
    −0,08% szczytu wobec −2,22%). Zależność od temperatury detektora jest
    pozorna: pole `dark temperature` przyjmuje w tych plikach tylko dziewięć
    wartości i jest etykietą sesji pomiarowej, a nie zmienną fizyczną.

    Nieodjęty prąd ciemny byłby od sygnału niezależny, więc źródłem jest raczej
    linearyzacja albo korekcja światła rozproszonego wewnątrz przyrządu; bez
    danych o tym przetwarzaniu nie da się tego rozstrzygnąć. Dawna nazwa
    „poziom ciemny detektora” była więc myląca.

    Dlatego krok jest domyślnie wyłączony (`ProcessingOptions.baseline`).
    Oszacowanie z obszaru sprzed emisji opisuje błąd zera na krótkofalowym
    krańcu zakresu, a nie w paśmie emisji, gdzie powstaje fotometria: przy
    338–420 nm mediana wynosi −2,4% szczytu, a przy 760–780 nm −8,8%.
    Włączenie kroku podnosi natężenie oświetlenia o 3,0% (najwyżej 6,6%)
    i temperaturę barwową o 29 K (najwyżej 91 K), czyli wyprowadza wyniki poza
    zgodność z eksportem przyrządu.
    """
    if values.size < _BASELINE_MIN_POINTS:
        return values.copy(), None

    peak = float(np.max(values))
    if peak <= 0:
        return values.copy(), None

    # Początek emisji: pierwszy punkt powyżej progu liczonego od szczytu
    above = np.flatnonzero(values > peak * _EMISSION_ONSET_FRACTION)
    onset = int(above[0]) if above.size else values.size

    dark = values[:onset]
    z_krawedzi = False
    if dark.size < _BASELINE_MIN_POINTS:
        # Emisja zaczyna się od razu — biorę krótkofalowy skraj zakresu
        z_krawedzi = True
        span = float(wavelength_nm[-1] - wavelength_nm[0])
        edge = wavelength_nm <= wavelength_nm[0] + span * _BASELINE_EDGE_FRACTION
        dark = values[edge]

    if dark.size == 0:
        return values.copy(), None

    poziom = float(np.median(dark))

    # Odejmuję wyłącznie poziom ujemny i to nie jest próg dobrany do danych,
    # ale wniosek z fizyki. Irradiancja nie może być ujemna, więc ujemna mediana
    # obszaru bez emisji świadczy o błędzie zera przyrządu i mówi o ile.
    # Pojedynczy ujemny odczyt tłumaczyłby się jeszcze szumem, mediana całego
    # obszaru już nie. Oszacowanie dodatnie nie mówi nic: dokładnie tak samo
    # wygląda słabe, ale
    # prawdziwe promieniowanie na krótkofalowym krańcu zakresu — i odjęcie go
    # kasuje sygnał. Dla promiennika ciągłego 3400 K zabierało 11% natężenia
    # oświetlenia, 12% całki widmowej, 160 K temperatury barwowej i 1,0
    # jednostki Ra, choć poprawiać nie było czego. Poprzedni próg (20% szczytu)
    # łapał tylko przypadki skrajne i przepuszczał właśnie te typowe: żarówkę,
    # halogen i światło dzienne.
    #
    # Koszt jest niesymetryczny i to on rozstrzyga. Odjęcie prawdziwego sygnału
    # psuje pomiar po cichu, a pozostawienie dodatniego piedestału zostawia
    # dane takimi, jakie wyszły z przyrządu, i mówi o tym w notatce.
    #
    # Na pomiarach z tej pracy 49 z 55 plików ma poziom ujemny i jest
    # korygowanych jak dotąd. Pozostałe 6 ma poziom dodatni (do +0,32% szczytu)
    # i nie jest już korygowanych — traciły na tym od 0,07% do 0,46% natężenia
    # oświetlenia i od 2 do 6 K temperatury barwowej.
    # Poziom nierozróżnialny od zera przechodzi niżej: odjęcie go nic nie
    # zmienia, a notatka o pominięciu kroku byłaby tylko szumem w dzienniku.
    if poziom > peak * _BASELINE_NEGLIGIBLE_FRACTION:
        return values.copy(), t("note_baseline_skipped",
                                percent=f"{poziom / peak * 100:.2f}")
    return values - poziom, (t("note_baseline_from_edge") if z_krawedzi else None)


def _measured_span(records: list[SpectrumRecord]) -> tuple[float, float]:
    """Część wspólna zakresów pomiarowych — poza nią nie ma czego odczytać."""
    return (
        max(float(r.wavelength_nm.min()) for r in records),
        min(float(r.wavelength_nm.max()) for r in records),
    )


def _resolve_common_grid(records: list[SpectrumRecord], options: ProcessingOptions) -> np.ndarray:
    """Wspólna siatka, zawsze w granicach rzeczywistych pomiarów.

    Żądany zakres przycinam do części wspólnej zakresów widm. `np.interp` poza
    danymi nie ekstrapoluje, tylko trzyma wartość skrajną. Siatka 350–780 nm
    rozciągnięta na widmo zmierzone od 400 do 700 nm dawała z tego poziomą
    półkę na obu krańcach i całkę zawyżoną o kilkadziesiąt procent — bez
    żadnego znaku, że te odczyty są zmyślone. O to samo dba
    `analysis.spectra_to_matrix`.
    """
    # NaN przechodził przez „<= 0" i kończył się dopiero komunikatem numpy
    # „cannot convert float NaN to integer", z którego nic nie wynika
    if not math.isfinite(options.grid_step) or options.grid_step <= 0:
        raise ValueError(t("err_grid_step", step=f"{options.grid_step:g}"))
    if any(granica is not None and math.isnan(granica)
           for granica in (options.grid_start, options.grid_end)):
        raise ValueError(t("err_grid_bound"))

    # Odwrócone granice odrzucam przed przycięciem, żeby komunikat pokazał to,
    # co wpisał użytkownik, a nie wynik mojej korekty
    if (options.grid_start is not None and options.grid_end is not None
            and options.grid_start >= options.grid_end):
        raise ValueError(t(
            "err_grid_empty",
            start=f"{options.grid_start:g}", end=f"{options.grid_end:g}",
        ))

    measured_start, measured_end = _measured_span(records)
    start = measured_start if options.grid_start is None else max(options.grid_start, measured_start)
    end = measured_end if options.grid_end is None else min(options.grid_end, measured_end)

    if start >= end:
        raise ValueError(t("err_grid_empty", start=f"{start:g}", end=f"{end:g}"))

    count = int(np.floor((end - start) / options.grid_step)) + 1
    if count > _MAX_GRID_POINTS:
        raise ValueError(t(
            "err_grid_too_fine",
            n=count, step=f"{options.grid_step:g}", limit=_MAX_GRID_POINTS,
        ))
    if count < 2:
        raise ValueError(t(
            "err_grid_too_coarse",
            n=count, step=f"{options.grid_step:g}",
            start=f"{start:g}", end=f"{end:g}",
        ))

    return np.linspace(start, start + options.grid_step * (count - 1), count)


def _apply_steps(record: SpectrumRecord, options: ProcessingOptions) -> SpectrumRecord:
    values = record.value.copy()
    unit = record.unit
    # Dzielnik normalizacji wędruje z widmem, żeby metryki fotometryczne dało
    # się policzyć z wartości sprzed niej — patrz `SpectrumRecord`
    dzielnik: float | None = None
    uwagi: list[str] = []

    for step in options.steps():
        if step == "baseline_subtract":
            values, uwaga = _baseline_subtract(record.wavelength_nm, values)
            if uwaga:
                uwagi.append(uwaga)
            # jednostka bez zmian — to stałe przesunięcie
        elif step == "smooth":
            values = _moving_average(record.wavelength_nm, values, options.smooth_window_nm)
            # jednostka bez zmian
        elif step == "normalize_max":
            values, dzielnik = _normalize_max(values)
            # Z nazwą wielkości — sama normalizacja nie mówi, co znormalizowano
            unit = t("unit_normalized_peak", quantity=quantity_name(record.unit))
        elif step == "normalize_area":
            values, dzielnik = _normalize_area(record.wavelength_nm, values)
            unit = t("unit_normalized_area", quantity=quantity_name(record.unit))

    return _copy_record(record, record.wavelength_nm.copy(), values, unit_override=unit,
                        note="; ".join(uwagi) if uwagi else None,
                        normalization_divisor=dzielnik)


def apply_processing(records: list[SpectrumRecord], options: ProcessingOptions) -> list[SpectrumRecord]:
    if not records:
        return []

    processed = [_apply_steps(record, options) for record in records]

    if not options.unify_grid:
        return processed

    common_grid = _resolve_common_grid(processed, options)
    unified: list[SpectrumRecord] = []

    # Zawężenie żądanego zakresu to korekta danych, więc mówię o niej tak samo
    # jak parser o swoich — inaczej użytkownik dostałby inną siatkę niż wpisał
    # i nie wiedziałby dlaczego. Podaję zmierzony zakres, nie krańce siatki:
    # jej ostatni punkt zależy jeszcze od kroku i zwykle wypada przed końcem
    # pomiaru, więc jako granica danych mylił by tylko bardziej.
    measured_start, measured_end = _measured_span(processed)
    clamped = (
        (options.grid_start is not None and options.grid_start < measured_start)
        or (options.grid_end is not None and options.grid_end > measured_end)
    )
    note = t(
        "note_grid_clamped",
        start=f"{measured_start:g}", end=f"{measured_end:g}",
    ) if clamped else None

    for record in processed:
        values = np.interp(common_grid, record.wavelength_nm, record.value)
        unified.append(
            _copy_record(record, common_grid.copy(), values, note=note)
        )

    return unified
