"""Odczyt tekstowego eksportu ze spektrometru.

Przyrząd zapisuje widmo jako tabelę dwóch kolumn, ale szczegóły zależą od
ustawień jego oprogramowania: rozdzielnikiem bywa tabulator, średnik, przecinek
albo spacje, część dziesiętna kropka lub przecinek, do tego separator tysięcy
i nagłówek `;status` nad tabelą. Moduł rozpoznaje to sam, zamiast wymagać od
użytkownika jednego formatu.

Wiersza, którego nie da się odczytać, nie zgaduje i nie zamienia na zero —
pomija go i dopisuje notatkę do widma (`NOTES_KEY`), żeby ubytek był widoczny
w oknie i w raporcie, a nie tylko w konsoli, której nikt nie czyta.
"""
from __future__ import annotations

import codecs
from pathlib import Path

import numpy as np

from .i18n import t
from .models import SpectrumRecord

# Kodowania próbowane kolejno przy odczycie pliku.
# `utf-8-sig` obsługuje też pliki bez znacznika BOM, `cp1250` to typowe
# kodowanie polskich plików z Windows, `latin-1` nigdy nie zgłasza błędu
# i pełni rolę ostatecznego zabezpieczenia.
_ENCODINGS = ("utf-8-sig", "cp1250", "latin-1")

# Rozpatrywane separatory kolumn; None oznacza podział po dowolnych białych znakach.
# Kolejność wyznacza pierwszeństwo przy równym dopasowaniu — tabulator jest
# formatem natywnym spektrometru, więc sprawdzany jest pierwszy.
_SEPARATORS: tuple[str | None, ...] = ("\t", ";", ",", None)

# Ile wierszy wystarczy przejrzeć, żeby rozpoznać format
_DETECTION_SAMPLE = 400

# Minimalna liczba punktów, przy której analiza widma ma sens
_MIN_POINTS = 3

# Wiarygodny zakres długości fali [nm] dla spektrometrów optycznych.
# Służy do rozpoznania kolumny z długością fali i wykrycia innej jednostki.
_PLAUSIBLE_MIN_NM = 100.0
_PLAUSIBLE_MAX_NM = 3000.0

# Poniżej tej wartości długości fali są prawie na pewno podane w mikrometrach —
# żadne widmo optyczne nie jest mierzone poniżej 10 nm.
_MICROMETRE_THRESHOLD = 10.0

# Klucz, pod którym zapisuję w metadanych informacje o korektach danych.
# Stąd trafiają do `SpectrumMetrics.parser_notes`, a więc do zestawienia metryk,
# raportu i logu okna — korekta, o której użytkownik się nie dowie, jest gorsza
# od jej braku.
NOTES_KEY = "spectrosoft_notes"


def append_note(metadata: dict[str, str], note: str) -> None:
    """Dopisuje notatkę o korekcie danych, zachowując wcześniejsze."""
    existing = metadata.get(NOTES_KEY)
    metadata[NOTES_KEY] = f"{existing}; {note}" if existing else note


def _read_text(path: Path) -> str:
    """Odczytuje plik, rozpoznając kodowanie.

    Wcześniejsza wersja czytała wyłącznie jako UTF-8 z pominięciem błędnych
    bajtów, przez co pliki zapisane w cp1250 traciły polskie znaki w nazwach
    próbek bez żadnego sygnału o problemie.
    """
    raw = path.read_bytes()

    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode("utf-16")

    for encoding in _ENCODINGS:
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue

    # Nieosiągalne — latin-1 dekoduje dowolne bajty; zabezpieczenie na wypadek
    # zmiany listy kodowań.
    return raw.decode("latin-1", errors="replace")


def _split_row(line: str, separator: str | None) -> list[str]:
    return line.split(separator) if separator is not None else line.split()


def _to_float(text: str, separator: str | None) -> float:
    """Zamienia tekst na liczbę, uwzględniając przecinek dziesiętny.

    Przecinek traktuję jako separator dziesiętny wszędzie poza plikami, w
    których pełni on rolę separatora kolumn — inaczej zapisu nie dałoby się
    jednoznacznie odczytać.
    """
    value = text.strip()
    if separator != ",":
        if "," in value and "." in value:
            # Oba znaki naraz: jeden oddziela tysiące, drugi część dziesiętną.
            # Dziesiętny stoi dalej — „1,234.56" albo „1.234,56". Zamiana
            # przecinka na kropkę dawała „1.234.56", wiersz odpadał po cichu
            # i widmo traciło akurat najwyższe wartości.
            if value.rfind(",") < value.rfind("."):
                value = value.replace(",", "")
            else:
                value = value.replace(".", "").replace(",", ".")
        else:
            value = value.replace(",", ".")
    return float(value)


def _detect_separator(lines: list[str]) -> str | None:
    """Wybiera separator, przy którym najwięcej wierszy daje parę liczb."""
    best_separator: str | None = "\t"
    best_score = 0

    for separator in _SEPARATORS:
        score = 0
        for line in lines:
            parts = _split_row(line, separator)
            if len(parts) < 2:
                continue
            try:
                _to_float(parts[0], separator)
                _to_float(parts[1], separator)
            except ValueError:
                continue
            score += 1

        if score > best_score:
            best_separator, best_score = separator, score

    return best_separator


def _looks_like_wavelengths(candidate: np.ndarray) -> bool:
    """Ocenia, czy kolumna może zawierać długości fali.

    Długość fali rośnie monotonicznie i mieści się w zakresie optycznym. Wartość
    natężenia takich własności nie ma — pozwala to rozpoznać plik z odwróconą
    kolejnością kolumn.
    """
    if candidate.size < _MIN_POINTS:
        return False

    finite = candidate[np.isfinite(candidate)]
    if finite.size < _MIN_POINTS:
        return False

    # Dopuszczamy zapis w mikrometrach — przeliczany później
    scaled = finite * 1000.0 if float(np.max(finite)) < _MICROMETRE_THRESHOLD else finite
    if not (_PLAUSIBLE_MIN_NM <= float(np.min(scaled))
            and float(np.max(scaled)) <= _PLAUSIBLE_MAX_NM):
        return False

    # Kolumna z długością fali jest uporządkowana (rosnąco lub malejąco)
    differences = np.diff(finite)
    return bool(np.all(differences > 0) or np.all(differences < 0))


def _looks_like_row_numbers(candidate: np.ndarray) -> bool:
    """Ocenia, czy kolumna to numery wierszy, a nie pomiar.

    Numeracja wiersza jest ciągiem kolejnych liczb całkowitych bez przerw,
    zaczynającym się od zera albo jedynki. Żaden pomiar widmowy tak nie
    wygląda: długość fali zaczyna się w setkach nanometrów, a wartość nie
    rośnie o dokładnie jeden na punkt.
    """
    if candidate.size < _MIN_POINTS:
        return False
    if not bool(np.all(np.isfinite(candidate))):
        return False
    if not bool(np.all(candidate == np.round(candidate))):
        return False
    if float(candidate[0]) not in (0.0, 1.0):
        return False
    expected = float(candidate[0]) + np.arange(candidate.size, dtype=float)
    return bool(np.array_equal(candidate, expected))


def _clean_measurements(
    wavelengths: list[float],
    values: list[float],
    notes: list[str],
) -> tuple[np.ndarray, np.ndarray]:
    """Porządkuje odczytane pary, zapisując wprowadzone korekty w `notes`."""
    wavelength_arr = np.array(wavelengths, dtype=float)
    value_arr = np.array(values, dtype=float)

    # Zamiana kolumn, gdy to druga z nich wygląda na długość fali
    if not _looks_like_wavelengths(wavelength_arr) and _looks_like_wavelengths(value_arr):
        wavelength_arr, value_arr = value_arr, wavelength_arr
        notes.append(t("note_columns_swapped"))

    # Odrzucenie wierszy z wartościami nieliczbowymi (NaN, nieskończoność).
    # Bez tego jedna taka wartość unieważnia wszystkie metryki widma.
    finite = np.isfinite(wavelength_arr) & np.isfinite(value_arr)
    dropped = int((~finite).sum())
    if dropped:
        wavelength_arr, value_arr = wavelength_arr[finite], value_arr[finite]
        notes.append(t("note_dropped_rows", n=dropped))

    # Porządkowanie po długości fali jest konieczne — interpolacja i całkowanie
    # zakładają rosnącą siatkę. Jest to jednak zmiana danych wejściowych, więc
    # odnotowuję ją tak samo jak pozostałe korekty: plik zapisany malejąco bywa
    # eksportem przyrządu, ale wiersze przestawione bez porządku to już sygnał,
    # że z plikiem coś się stało.
    if wavelength_arr.size > 1 and not bool(np.all(np.diff(wavelength_arr) > 0)):
        notes.append(t("note_reordered_rows"))
    order = np.argsort(wavelength_arr, kind="stable")
    wavelength_arr, value_arr = wavelength_arr[order], value_arr[order]

    # Powtórzone długości fali uśredniamy — interpolacja wymaga rosnącej siatki,
    # a przy duplikatach dawałaby wyniki zależne od kolejności wierszy.
    unique, inverse, counts = np.unique(wavelength_arr, return_inverse=True, return_counts=True)
    if unique.size != wavelength_arr.size:
        summed = np.zeros(unique.size, dtype=float)
        np.add.at(summed, inverse, value_arr)
        notes.append(t(
            "note_averaged_duplicates", n=wavelength_arr.size - unique.size,
        ))
        wavelength_arr, value_arr = unique, summed / counts

    # Zapis w mikrometrach — przeliczenie na nanometry
    if wavelength_arr.size and float(np.max(wavelength_arr)) < _MICROMETRE_THRESHOLD:
        wavelength_arr = wavelength_arr * 1000.0
        notes.append(t("note_micrometres"))

    return wavelength_arr, value_arr


def _parse_metadata_line(
    line: str,
    metadata: dict[str, str],
    status: dict[str, str],
) -> tuple[str | None, str | None, bool]:
    """Przetwarza wiersz metadanych. Zwraca (nazwa, jednostka, czy_naglowek_tabeli)."""
    parts = line[1:].split("\t")
    key = parts[0].strip()
    lowered = key.lower()

    if lowered == "status" and len(parts) >= 3:
        status[parts[1].strip()] = "\t".join(parts[2:]).strip()
    elif lowered == "name" and len(parts) >= 2:
        return parts[1].strip(), None, False
    elif lowered == "unit1" and len(parts) >= 2:
        return None, parts[1].strip(), False
    elif lowered.startswith("wavelength"):
        return None, None, True
    else:
        metadata[key] = "\t".join(parts[1:]).strip() if len(parts) > 1 else ""

    return None, None, False


def parse_spectrosoft_txt(path: Path) -> SpectrumRecord:
    """Wczytuje jeden plik widma i zwraca gotowy `SpectrumRecord`.

    Przebiega plik wiersz po wierszu: wiersze zaczynające się średnikiem to
    metadane (nazwa próbki, jednostka, blok `;status`), pozostałe to tabela.
    Za dane uznaje każdy wiersz zaczynający się dwiema liczbami, także bez
    nagłówka `;Wavelength` — plik z samymi kolumnami też się wczyta.
    Rozdzielnik rozpoznaje raz, na próbce wierszy spoza bloku metadanych.

    Nie zgaduje i nie wstawia zer. Wiersz z długością fali i nieczytelną
    wartością jest pomijany i zliczany do notatki w `metadata[NOTES_KEY]`;
    tam trafia też ostrzeżenie, gdy plik ma więcej niż dwie kolumny liczbowe,
    bo wyboru kolumny nie da się rozstrzygnąć bez znajomości konwencji
    przyrządu.

    Odmawia — przez `ValueError` — gdy tabeli nie ma wcale, gdy punktów jest
    mniej niż `_MIN_POINTS` albo gdy długości fali wypadają poza granice
    fizycznie sensowne. Taki plik nie jest widmem i lepiej o tym powiedzieć
    niż policzyć z niego parametry.
    """
    metadata: dict[str, str] = {}
    status: dict[str, str] = {}
    wavelengths: list[float] = []
    values: list[float] = []
    unit = ""
    sample_name = path.stem
    in_table = False

    widest_numeric_row = 0
    # Wiersze zaczynające się liczbą, w których wartości nie da się odczytać
    unreadable_rows = 0
    # Wiersze czysto tekstowe napotkane już w środku tabeli
    text_rows_in_table = 0
    # Trzecia kolumna liczbowa — potrzebna, gdy pierwsza okaże się numerem wiersza
    thirds: list[float] = []
    lines = _read_text(path).splitlines()

    # Format rozpoznajemy na podstawie wierszy spoza bloku metadanych
    candidates = [
        stripped for raw in lines
        if (stripped := raw.strip()) and not stripped.startswith(";")
    ]
    separator = _detect_separator(candidates[:_DETECTION_SAMPLE])

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue

        if line.startswith(";") and not in_table:
            name, parsed_unit, is_header = _parse_metadata_line(line, metadata, status)
            if name is not None:
                sample_name = name
            if parsed_unit is not None:
                unit = parsed_unit
            if is_header:
                in_table = True
            continue

        if line.startswith(";"):
            continue

        # Za dane uznaję każdy wiersz zaczynający się dwiema liczbami, także gdy
        # nagłówek `;Wavelength` nie wystąpił. Bloki metadanych zaczynają się od
        # średnika, więc nie ma ryzyka pomyłki, a plik zawierający wyłącznie
        # kolumny długości fali i wartości nadal zostanie wczytany.
        parts = _split_row(line, separator)
        if len(parts) < 2:
            # Wiersz obcięty w zapisie — sama długość fali i separator, bez
            # wartości („450.123⇥"). `strip()` zabiera końcowy tabulator, więc
            # taki wiersz wyglądał jak nagłówek kolumn i przepadał bez śladu,
            # choć „450.123⇥N/A" jest zgłaszany. Ten sam ubytek punktu widma
            # ma dawać ten sam komunikat, niezależnie od tego, czy po
            # separatorze stoi słowo, czy nie ma nic.
            try:
                _to_float(line, separator)
            except ValueError:
                # Jedno pole i nie jest liczbą. Przed tabelą to nagłówek
                # kolumn, w jej środku — wiersz tekstowy zamiast pomiaru.
                if wavelengths:
                    text_rows_in_table += 1
                continue
            # Jedno pole i jest liczbą: długość fali bez wartości
            unreadable_rows += 1
            continue

        try:
            wavelength = _to_float(parts[0], separator)
        except ValueError:
            # Przed pierwszym wierszem danych taki wiersz to nagłówek kolumn
            # albo opis i nie ma w nim czego liczyć. Po rozpoczęciu tabeli
            # znaczy już co innego: w środku danych stoi wiersz, którego nie
            # da się odczytać, a to ubytek punktu widma dokładnie taki sam jak
            # „450,1⇥N/A". Tamten był zgłaszany, ten przepadał bez śladu —
            # a cicha zmiana pomiaru jest gorsza od zgłoszonej.
            if wavelengths:
                text_rows_in_table += 1
            continue
        try:
            value = _to_float(parts[1], separator)
        except ValueError:
            # Długość fali jest, wartości nie ma („N/A", „---"). Taki wiersz
            # znikał bez śladu, a z nim punkt widma — liczę go do notatki.
            unreadable_rows += 1
            continue

        wavelengths.append(wavelength)
        values.append(value)

        # Liczba kolumn liczbowych — służy do ostrzeżenia użytkownika oraz do
        # rozpoznania pliku, w którym pierwsza kolumna to numer wiersza
        numeric_columns = 2
        third = float("nan")
        for position, extra in enumerate(parts[2:]):
            try:
                parsed = _to_float(extra, separator)
            except ValueError:
                break
            if position == 0:
                third = parsed
            numeric_columns += 1
        thirds.append(third)
        widest_numeric_row = max(widest_numeric_row, numeric_columns)

    if not wavelengths:
        raise ValueError(t("err_no_spectrum_table"))

    notes: list[str] = []
    if unreadable_rows:
        notes.append(t("note_unreadable_rows", n=unreadable_rows))
    if text_rows_in_table:
        notes.append(t("note_text_rows_in_table", n=text_rows_in_table))

    # Plik z numeracją wierszy w pierwszej kolumnie: „1⇥380,0⇥0,512". Branie
    # dwóch pierwszych kolumn dawało z tego widmo zupełnie zmyślone — numery
    # wierszy nie przechodziły kontroli sensowności długości fali, więc kolumny
    # zamieniały się miejscami i wychodziło „widmo" rosnące prostoliniowo od 1
    # do liczby punktów, z długościami fali wziętymi z drugiej kolumny. Program
    # liczył z tego parametry i nie mówił ani słowa. Rozpoznanie numeracji jest
    # bezpieczne: ciąg 1, 2, 3, … nie jest ani długością fali, ani wartością.
    index_column_dropped = False
    if widest_numeric_row > 2:
        thirds_arr = np.array(thirds, dtype=float)
        if (_looks_like_row_numbers(np.array(wavelengths, dtype=float))
                and _looks_like_wavelengths(np.array(values, dtype=float))
                and bool(np.all(np.isfinite(thirds_arr)))):
            wavelengths, values = values, list(thirds_arr)
            notes.append(t("note_row_number_column"))
            index_column_dropped = True

    # Której kolumny użyć jako wartości, nie da się rozstrzygnąć bez znajomości
    # konwencji danego urządzenia — zamiast zgadywać, sygnalizujemy wybór.
    # Przy rozpoznanej numeracji wierszy wyboru nie ma i notatka wyżej mówi
    # o nim wprost, więc to ostrzeżenie byłoby tylko zamieszaniem.
    if widest_numeric_row > 2 and not index_column_dropped:
        notes.append(t("note_extra_columns", n=widest_numeric_row))

    wavelength_arr, value_arr = _clean_measurements(wavelengths, values, notes)

    if wavelength_arr.size < _MIN_POINTS:
        raise ValueError(t(
            "err_too_few_points",
            n=wavelength_arr.size, minimum=_MIN_POINTS,
        ))

    span_min, span_max = float(wavelength_arr.min()), float(wavelength_arr.max())
    if span_min < _PLAUSIBLE_MIN_NM or span_max > _PLAUSIBLE_MAX_NM:
        raise ValueError(t(
            "err_wavelengths_implausible",
            min=f"{span_min:.1f}", max=f"{span_max:.1f}",
        ))

    if notes:
        metadata[NOTES_KEY] = "; ".join(notes)

    return SpectrumRecord(
        file_path=path,
        sample_name=sample_name,
        unit=unit,
        metadata=metadata,
        status=status,
        wavelength_nm=wavelength_arr,
        value=value_arr,
    )
