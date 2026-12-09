"""Warunki pomiaru odczytane z nagłówka pliku.

Eksport spektrometru zaczyna się blokiem wierszy `;status`. Przyrząd zapisuje
tam okoliczności pomiaru: datę, temperaturę detektora, czas integracji, datę
ostatniej kalibracji, numer seryjny. Do policzenia parametrów widma nic z tego
nie jest potrzebne — te wychodzą z dwóch kolumn tabeli. Rozstrzyga natomiast
o czymś, czego z samego widma nie widać: czy pomiary wolno ze sobą porównywać.

Zestaw pól zależy od modelu przyrządu i wersji jego oprogramowania, więc każda
wielkość jest opcjonalna. Brak pola znaczy „nie wiadomo", nigdy zero. Wniosku,
którego nie da się wyciągnąć, nie wyciągam, a analiza widma leci bez zmian.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import numpy as np

from .i18n import t
from .models import SpectrumMetrics, SpectrumRecord

# Nazwy pól w nagłówku bywają różne w różnych wersjach oprogramowania, więc
# każdej wielkości szukam pod kilkoma kluczami. Kolejność wyznacza pierwszeństwo:
# najpierw pomiar najbliższy samemu detektorowi.
_TEMPERATURE_KEYS = (
    "device sensor temperature",
    "temperature from measurement",
    "temperature",
    "ADC temperature",
)
_SERIAL_KEYS = ("device serial number", "sensor number")
_SIGNAL_KEYS = ("signalLevel", "internalSignalLevel")

# Czas integracji przyrząd podaje w mikrosekundach. Poznaję to po rzędzie
# wielkości: moje odczyty mieszczą się między 4·10⁵ i 4·10⁶, co przy
# mikrosekundach daje 0,4–3,7 s. Ta sama liczba w milisekundach oznaczałaby
# pomiar sześciominutowy, a w nanosekundach dwumilisekundowy — jedno i drugie
# nieprawdopodobne dla spektrometru siatkowego.
_INTEGRATION_TIME_US_TO_S = 1e-6


def _first_present(status: dict[str, str], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = status.get(key)
        if value is not None and value.strip():
            return value.strip()
    return None


def _as_float(text: str | None) -> float | None:
    if text is None:
        return None
    try:
        # Przecinek dziesiętny pojawia się w eksportach z lokalizacją europejską
        number = float(text.replace(",", "."))
    except ValueError:
        return None
    return number if np.isfinite(number) else None


def _as_datetime(text: str | None) -> datetime | None:
    """Data w jednym z zapisów spotykanych w nagłówku, albo None.

    Przyrząd zapisuje moment pomiaru w ISO (`2023-09-26T08:42:46`), a datę
    kalibracji ze spacją i bez sekund (`2023-07-09 15:00`).
    """
    if text is None:
        return None
    for parse in (
        datetime.fromisoformat,
        lambda s: datetime.strptime(s, "%Y-%m-%d %H:%M"),
        lambda s: datetime.strptime(s, "%Y-%m-%d %H:%M:%S"),
        lambda s: datetime.strptime(s, "%Y-%m-%d"),
    ):
        try:
            return parse(text)  # type: ignore[arg-type]
        except (ValueError, TypeError):
            continue
    return None


@dataclass(slots=True)
class MeasurementConditions:
    """Okoliczności jednego pomiaru. Każde pole może być None."""
    sample_name: str
    measured_at: datetime | None = None
    device_type: str | None = None
    device_serial: str | None = None
    calibrated_at: datetime | None = None
    # Ile dni przed pomiarem przyrząd był kalibrowany. Charakterystyka czułości
    # detektora dryfuje, więc odstęp mówi, na ile odczyt jest jeszcze wiarygodny.
    calibration_age_days: int | None = None
    detector_temperature_C: float | None = None
    integration_time_s: float | None = None
    # Wypełnienie zakresu pomiarowego przetwornika [%]. Zbyt niskie oznacza
    # słaby stosunek sygnału do szumu, zbyt wysokie — ryzyko obcięcia szczytu.
    signal_level_pct: float | None = None
    repeat_count: int | None = None

    @property
    def known(self) -> bool:
        """Czy z nagłówka udało się odczytać cokolwiek.

        Sprawdzam brak wartości, a nie jej prawdziwość: 0 °C, 0% wypełnienia albo
        zero powtórzeń to odczyt, a nie jego brak.
        """
        return any(value is not None for value in (
            self.measured_at, self.device_type, self.device_serial,
            self.calibrated_at, self.detector_temperature_C,
            self.integration_time_s, self.signal_level_pct, self.repeat_count,
        ))


def conditions_from_metrics(metrics: list[SpectrumMetrics]) -> list[MeasurementConditions]:
    """Odtwarza warunki z policzonych metryk.

    `compute_metrics` przepisuje je do wyniku, więc raport i okno nie muszą
    wracać do rekordów ani czytać nagłówków drugi raz. Pokazują przy tym
    dokładnie te warunki, które trafiły do plików wynikowych.
    """
    return [
        MeasurementConditions(
            sample_name=m.sample_name,
            measured_at=_as_datetime(m.measured_at),
            device_type=m.device_type,
            device_serial=m.device_serial,
            calibrated_at=_as_datetime(m.calibrated_at),
            calibration_age_days=m.calibration_age_days,
            detector_temperature_C=m.detector_temperature_C,
            integration_time_s=m.integration_time_s,
            signal_level_pct=m.signal_level_pct,
            repeat_count=m.repeat_count,
        )
        for m in metrics
    ]


def read_conditions(record: SpectrumRecord) -> MeasurementConditions:
    """Wyciąga warunki pomiaru z nagłówka. Nie sięga do samego widma."""
    status = record.status
    measured_at = _as_datetime(status.get("date"))
    calibrated_at = _as_datetime(status.get("calibration date"))

    age_days: int | None = None
    if measured_at is not None and calibrated_at is not None:
        age_days = (measured_at - calibrated_at).days

    integration_us = _as_float(status.get("integration time"))
    repeat = _as_float(status.get("repeat count"))

    return MeasurementConditions(
        sample_name=record.sample_name,
        measured_at=measured_at,
        device_type=status.get("device type") or None,
        device_serial=_first_present(status, _SERIAL_KEYS),
        calibrated_at=calibrated_at,
        calibration_age_days=age_days,
        detector_temperature_C=_as_float(_first_present(status, _TEMPERATURE_KEYS)),
        integration_time_s=(
            integration_us * _INTEGRATION_TIME_US_TO_S if integration_us is not None else None
        ),
        signal_level_pct=_as_float(_first_present(status, _SIGNAL_KEYS)),
        repeat_count=int(repeat) if repeat is not None else None,
    )


# ---------------------------------------------------------------------------
# Jednorodność zestawu
# ---------------------------------------------------------------------------

# Rozstęp temperatury detektora, powyżej którego nie traktuję już pomiarów
# jako wykonanych w tych samych warunkach. Czułość detektora krzemowego zmienia
# się z temperaturą, a korekcja termiczna bywa wyłączona (pole `thermal
# characteristic file`), więc kilka stopni to różnica warta odnotowania.
_TEMPERATURE_SPREAD_LIMIT_C = 5.0

# Typowy okres ważności kalibracji laboratoryjnej
_CALIBRATION_VALID_DAYS = 365

# Rozpiętość dat pomiaru, powyżej której zestaw przestaje być jedną serią
_MEASUREMENT_SPAN_LIMIT_DAYS = 30

# Granice rozsądnego wypełnienia zakresu przetwornika [%]
_SIGNAL_LEVEL_MIN_PCT = 10.0
_SIGNAL_LEVEL_MAX_PCT = 95.0


def _spread(values: list[float]) -> float | None:
    return (max(values) - min(values)) if values else None


def describe_conditions(conditions: list[MeasurementConditions]) -> list[str]:
    """Zdania opisujące warunki, w jakich powstał zestaw.

    Pomijam wszystko, czego nagłówek nie podał, zamiast wypisywać kreski.
    """
    known = [c for c in conditions if c.known]
    if not known:
        return [t("cond_none")]

    lines: list[str] = []

    devices = sorted({c.device_serial for c in known if c.device_serial})
    types = sorted({c.device_type for c in known if c.device_type})
    if devices or types:
        lines.append(t(
            "cond_device",
            type=", ".join(types) if types else "–",
            serial=", ".join(devices) if devices else "–",
        ))

    dates = sorted(c.measured_at for c in known if c.measured_at)
    if dates:
        span_days = (dates[-1] - dates[0]).days
        lines.append(t(
            "cond_dates",
            first=dates[0].strftime("%Y-%m-%d"),
            last=dates[-1].strftime("%Y-%m-%d"),
            days=span_days,
        ))

    calibrations = sorted({c.calibrated_at for c in known if c.calibrated_at})
    ages = [c.calibration_age_days for c in known if c.calibration_age_days is not None]
    if calibrations:
        daty_kalibracji = ", ".join(d.strftime("%Y-%m-%d") for d in calibrations)
        # Bez daty pomiaru wieku kalibracji nie ma — zdanie „od 0 do 0 dni"
        # podawało liczbę, której nikt nie zmierzył
        lines.append(
            t("cond_calibration", dates=daty_kalibracji, min=min(ages), max=max(ages))
            if ages else t("cond_calibration_only", dates=daty_kalibracji)
        )

    temperatures = [c.detector_temperature_C for c in known if c.detector_temperature_C is not None]
    if temperatures:
        lines.append(t(
            "cond_temperature",
            min=min(temperatures), max=max(temperatures),
            spread=_spread(temperatures) or 0.0,
        ))

    times = [c.integration_time_s for c in known if c.integration_time_s is not None]
    if times:
        lines.append(t("cond_integration", min=min(times), max=max(times)))

    signals = [c.signal_level_pct for c in known if c.signal_level_pct is not None]
    if signals:
        lines.append(t("cond_signal", min=min(signals), max=max(signals)))

    # Liczba uśrednionych odczytów. Odczytywana z nagłówka od początku, ale
    # dotąd nigdzie nie pokazywana — a to ona mówi, dlaczego jedno widmo jest
    # gładsze od drugiego przy tym samym źródle.
    repeats = [c.repeat_count for c in known if c.repeat_count is not None]
    if repeats:
        # „1–1” czyta się gorzej niż „1”, a jedno powtórzenie to typowy przypadek
        lines.append(
            t("cond_repeats_same", n=repeats[0]) if min(repeats) == max(repeats)
            else t("cond_repeats", min=min(repeats), max=max(repeats))
        )

    return lines


def conditions_warnings(conditions: list[MeasurementConditions]) -> list[str]:
    """Ostrzeżenia o okolicznościach podważających porównywalność pomiarów."""
    known = [c for c in conditions if c.known]
    if not known:
        return []

    warnings: list[str] = []

    def _examples(names: list[str]) -> str:
        return ", ".join(names[:3])

    # Różne przyrządy to różne charakterystyki czułości — porównywanie widm
    # między nimi obarczone jest błędem, którego z danych nie da się usunąć
    serials = sorted({c.device_serial for c in known if c.device_serial})
    if len(serials) > 1:
        warnings.append(t("cond_warn_devices", n=len(serials), serials=", ".join(serials)))

    # Zmiana kalibracji w trakcie serii przesuwa całą skalę bezwzględną
    by_calibration: dict[datetime, list[str]] = {}
    for c in known:
        if c.calibrated_at is not None:
            by_calibration.setdefault(c.calibrated_at, []).append(c.sample_name)
    if len(by_calibration) > 1:
        smallest = min(by_calibration.items(), key=lambda kv: len(kv[1]))
        warnings.append(t(
            "cond_warn_calibrations",
            n=len(by_calibration),
            dates=", ".join(d.strftime("%Y-%m-%d") for d in sorted(by_calibration)),
            odd_n=len(smallest[1]),
            odd_date=smallest[0].strftime("%Y-%m-%d"),
            samples=_examples(sorted(smallest[1])),
        ))

    overdue = [
        c.sample_name for c in known
        if c.calibration_age_days is not None
        and c.calibration_age_days > _CALIBRATION_VALID_DAYS
    ]
    if overdue:
        ages = [
            c.calibration_age_days for c in known
            if c.calibration_age_days is not None
        ]
        warnings.append(t(
            "cond_warn_calibration_age",
            n=len(overdue), limit=_CALIBRATION_VALID_DAYS,
            worst=max(ages), samples=_examples(sorted(overdue)),
        ))

    temperatures = [c.detector_temperature_C for c in known if c.detector_temperature_C is not None]
    spread = _spread(temperatures)
    if spread is not None and spread > _TEMPERATURE_SPREAD_LIMIT_C:
        warnings.append(t(
            "cond_warn_temperature",
            spread=spread, limit=_TEMPERATURE_SPREAD_LIMIT_C,
            min=min(temperatures), max=max(temperatures),
        ))

    dates = sorted(c.measured_at for c in known if c.measured_at)
    if dates:
        span_days = (dates[-1] - dates[0]).days
        if span_days > _MEASUREMENT_SPAN_LIMIT_DAYS:
            warnings.append(t(
                "cond_warn_span", days=span_days, limit=_MEASUREMENT_SPAN_LIMIT_DAYS,
                first=dates[0].strftime("%Y-%m-%d"), last=dates[-1].strftime("%Y-%m-%d"),
            ))

    weak = [
        c.sample_name for c in known
        if c.signal_level_pct is not None and c.signal_level_pct < _SIGNAL_LEVEL_MIN_PCT
    ]
    if weak:
        warnings.append(t(
            "cond_warn_signal_low", n=len(weak),
            limit=_SIGNAL_LEVEL_MIN_PCT, samples=_examples(sorted(weak)),
        ))

    hot = [
        c.sample_name for c in known
        if c.signal_level_pct is not None and c.signal_level_pct > _SIGNAL_LEVEL_MAX_PCT
    ]
    if hot:
        warnings.append(t(
            "cond_warn_signal_high", n=len(hot),
            limit=_SIGNAL_LEVEL_MAX_PCT, samples=_examples(sorted(hot)),
        ))

    return warnings


# ---------------------------------------------------------------------------
# Czy warunki tłumaczą rozrzut wyników
# ---------------------------------------------------------------------------

# Najmniejsza liczba próbek, przy której współczynnik korelacji cokolwiek znaczy.
# Przy pięciu punktach |r| powyżej 0,8 zdarza się w danych losowych na tyle
# często, że zgłaszanie takiej zależności byłoby wprowadzaniem w błąd.
_MIN_PAIRS_FOR_CORRELATION = 8

# Próg, od którego zależność uznaję za wyraźną. Nie jest to test istotności:
# przy tej liczbie próbek |r| ≥ 0,7 odpowiada w przybliżeniu poziomowi 0,05,
# ale bez rozkładu t nie liczę wartości p i nie nazywam wyniku istotnym.
_STRONG_CORRELATION = 0.7

# Wielkości opisujące warunki pomiaru, zestawiane z wynikami
_CONDITION_FIELDS: tuple[tuple[str, str], ...] = (
    ("detector_temperature_C", "cond_field_temperature"),
    ("integration_time_s", "cond_field_integration"),
    ("calibration_age_days", "cond_field_calibration_age"),
    ("signal_level_pct", "cond_field_signal"),
)

# Wyniki, na które warunki mogłyby wpływać. Natężenie oświetlenia i całkę
# widmową pomijam: czas integracji operator dobiera właśnie do jasności
# źródła, więc ich zależność jest odwrotna do badanej i nic nie tłumaczy.
_RESULT_FIELDS: tuple[tuple[str, str], ...] = (
    ("cct_K", "cond_result_cct"),
    ("peak_wavelength_nm", "cond_result_peak"),
    ("duv", "cond_result_duv"),
    ("cri_ra", "cond_result_ra"),
)


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    """Współczynnik korelacji Pearsona albo None, gdy nie da się go policzyć."""
    if len(xs) < _MIN_PAIRS_FOR_CORRELATION:
        return None
    x = np.asarray(xs, dtype=float)
    y = np.asarray(ys, dtype=float)
    # Stała kolumna nie ma wariancji — współczynnik byłby dzieleniem przez zero
    if float(np.std(x)) < 1e-12 or float(np.std(y)) < 1e-12:
        return None
    r = float(np.corrcoef(x, y)[0, 1])
    return r if np.isfinite(r) else None


def correlation_findings(
    conditions: list[MeasurementConditions],
    metrics: list[SpectrumMetrics],
) -> list[str]:
    """Zależności między warunkami pomiaru a wynikami, o ile są wyraźne.

    Zgłasza wyłącznie zależności o |r| powyżej progu, policzone na dostatecznej
    liczbie próbek. Współczynnik korelacji nie rozstrzyga o przyczynie: w zbiorze
    diod różnych typów mierzonych w różnych dniach typ źródła i moment pomiaru
    idą ze sobą w parze, więc wynik jest wskazaniem, co sprawdzić, a nie wnioskiem.
    """
    by_name = {m.sample_name: m for m in metrics}
    paired = [(c, by_name[c.sample_name]) for c in conditions if c.sample_name in by_name]
    if len(paired) < _MIN_PAIRS_FOR_CORRELATION:
        return []

    findings: list[str] = []

    for condition_attr, condition_key in _CONDITION_FIELDS:
        for result_attr, result_key in _RESULT_FIELDS:
            xs: list[float] = []
            ys: list[float] = []
            for condition, metric in paired:
                x = getattr(condition, condition_attr, None)
                y = getattr(metric, result_attr, None)
                # Temperaturę barwową biorę tylko tam, gdzie w ogóle opisuje
                # barwę źródła — inaczej korelowalibyśmy wartości bez znaczenia
                if result_attr == "cct_K" and not metric.cct_valid:
                    continue
                if x is None or y is None:
                    continue
                xs.append(float(x))
                ys.append(float(y))

            r = _pearson(xs, ys)
            if r is None or abs(r) < _STRONG_CORRELATION:
                continue

            findings.append(t(
                "cond_correlation",
                condition=t(condition_key),
                result=t(result_key),
                r=r,
                n=len(xs),
                direction=t("cond_dir_up") if r > 0 else t("cond_dir_down"),
            ))

    if findings:
        findings.append(t("cond_correlation_caveat"))
    return findings


def conditions_sections(
    conditions: list[MeasurementConditions],
    metrics: list[SpectrumMetrics],
) -> list[tuple[str, list[str]]]:
    """Sekcje raportu opisujące warunki pomiaru — puste, gdy nagłówki milczą."""
    known = [c for c in conditions if c.known]
    if not known:
        return []

    sections: list[tuple[str, list[str]]] = [
        (t("cond_sec_overview"), describe_conditions(known)),
    ]

    warnings = conditions_warnings(known)
    if warnings:
        sections.append((t("cond_sec_comparability"), warnings))

    findings = correlation_findings(known, metrics)
    if findings:
        sections.append((t("cond_sec_correlation"), findings))

    return sections
