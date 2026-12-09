"""Odczyt tabel zbiorczych eksportowanych z oprogramowania spektrofotometru.

Pliki `CK*.txt` w folderach z pomiarami nie zawierają widm, lecz tabelę zbiorczą:
jeden wiersz na próbkę z gotowymi wartościami parametrów (CCT, FWHM, czystość
wzbudzenia itd.) wyliczonymi przez oprogramowanie producenta spektrofotometru.

Stanowią one niezależną referencję pozwalającą zweryfikować poprawność obliczeń
wykonywanych przez aplikację.
"""
from __future__ import annotations

from pathlib import Path

# Wiersz nagłówka tabeli rozpoczyna się tą kolumną
_HEADER_FIRST_COLUMN = "Pos"


def parse_reference_table(path: Path) -> dict[str, dict[str, float]]:
    """Zwraca {nazwa_próbki: {nazwa_kolumny: wartość}}.

    Wiersze nieliczbowe (jednostki, komentarze) są pomijane. Liczby zapisane
    z przecinkiem dziesiętnym są normalizowane do notacji z kropką.
    """
    header: list[str] | None = None
    result: dict[str, dict[str, float]] = {}

    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.startswith(";") or not line.strip():
            continue

        parts = line.split("\t")

        if header is None:
            if parts[0].strip() == _HEADER_FIRST_COLUMN:
                header = [p.strip() for p in parts]
            continue

        # Wiersz danych zaczyna się numerem pozycji; wiersz jednostek nie
        try:
            int(parts[0].strip())
        except ValueError:
            continue

        values: dict[str, float] = {}
        for column, raw in zip(header, parts):
            text = raw.strip().replace(",", ".")
            if not text:
                continue
            try:
                values[column] = float(text)
            except ValueError:
                continue

        sample_name = parts[header.index("Name")].strip()
        result[sample_name] = values

    return result


def collect_references(folder: Path) -> dict[str, dict[str, float]]:
    """Scala wszystkie tabele referencyjne znalezione w folderze."""
    merged: dict[str, dict[str, float]] = {}
    for path in sorted(folder.glob("CK*.txt")):
        merged.update(parse_reference_table(path))
    return merged
