"""Archiwum przebiegów w pliku SQLite, w katalogu danych użytkownika.

Jeden wpis to jedna analiza: nazwa, komentarz, ustawienia okna, lista plików
i same widma w środku. Widma siedzą we wpisie celowo — wpis ma się otworzyć
także wtedy, gdy pliki źródłowe dawno skasowano albo przeniesiono je na inny
komputer.

Schemat bazy rozszerzany jest przez `ALTER TABLE` przy otwarciu, więc baza
założona starszą wersją programu otwiera się dalej, bez eksportu i importu.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import sqlite3
import zipfile

from .i18n import t


# Znacznik wersji zapisu w eksportowanym pliku ZIP
_ARCHIVE_FORMAT = "spectrosoft-archive-v1"

# Nazwa dokumentu z danymi wewnątrz archiwum ZIP
_BUNDLE_NAME = "measurement.json"

# Znak zabezpieczający w klauzuli LIKE
_LIKE_ESCAPE = "\\"


def _escape_like(text: str) -> str:
    """Zabezpiecza znaki, które w składni LIKE mają znaczenie wzorca.

    Bez tego wpisanie „_" w wyszukiwarce dopasowałoby dowolny znak i zwróciło
    wszystkie pomiary, a „%" — całą zawartość archiwum.
    """
    for character in (_LIKE_ESCAPE, "%", "_"):
        text = text.replace(character, _LIKE_ESCAPE + character)
    return text


@dataclass(slots=True)
class ArchiveEntry:
    """Jeden wiersz archiwum, tak jak leży w bazie.

    Pola `*_json` to napisy — baza przechowuje ustawienia, listy ścieżek
    i same widma jako JSON, żeby schemat nie musiał znać ich budowy.
    Rozpakowuje je ten, kto wpis wczytuje.
    """
    id: int
    name: str
    comment: str
    created_at: str
    output_dir: str
    config_json: str
    file_paths_json: str
    selected_paths_json: str
    spectra_data_json: str = "{}"


class ArchiveStore:
    """Archiwum pomiarów w pliku SQLite: zapis, lista, zmiana nazwy, usuwanie.

    Każde wywołanie otwiera i zamyka własne połączenie (`_connect`), bo
    w systemie Windows pozostawione uchwyty blokują plik bazy. Wyszukiwanie
    po nazwie nie zważa na wielkość liter także dla polskich znaków — służy
    do tego własna funkcja SQL, bo wbudowane `LOWER()` zna tylko ASCII.
    """
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Otwiera połączenie, zatwierdza zmiany i zamyka je po zakończeniu.

        Sam `with sqlite3.connect(...)` obejmuje wyłącznie transakcję — połączenie
        pozostaje otwarte. Prowadziło to do narastającej liczby otwartych uchwytów,
        a w systemie Windows do blokady pliku bazy.
        """
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        # Wbudowane LOWER() zmienia wyłącznie znaki ASCII, więc wyszukiwanie
        # „łuk" nie znajdowało pomiaru nazwanego „Łuk", a nazwy pomiarów są
        # tu z natury polskie. Własna funkcja składa litery tak jak Python.
        conn.create_function(
            "spektrometryka_lower", 1,
            lambda text: text.lower() if isinstance(text, str) else text,
        )
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS measurements (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    comment TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    output_dir TEXT NOT NULL,
                    config_json TEXT NOT NULL,
                    file_paths_json TEXT NOT NULL,
                    selected_paths_json TEXT NOT NULL,
                    spectra_data_json TEXT NOT NULL DEFAULT '{}'
                )
                """
            )
            # Baza założona przed dodaniem tej kolumny — dopisuję ją
            try:
                conn.execute("ALTER TABLE measurements ADD COLUMN spectra_data_json TEXT NOT NULL DEFAULT '{}'")
            except sqlite3.OperationalError:
                pass

    def save_measurement(
        self,
        *,
        name: str,
        comment: str,
        output_dir: str,
        config: dict[str, object],
        file_paths: list[str],
        selected_paths: list[str],
        spectra_data: dict[str, object] | None = None,
    ) -> int:
        created_at = datetime.now().isoformat(timespec="seconds")
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO measurements (
                    name, comment, created_at, output_dir,
                    config_json, file_paths_json, selected_paths_json, spectra_data_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    name,
                    comment,
                    created_at,
                    output_dir,
                    json.dumps(config, ensure_ascii=False),
                    json.dumps(file_paths, ensure_ascii=False),
                    json.dumps(selected_paths, ensure_ascii=False),
                    json.dumps(spectra_data or {}, ensure_ascii=False),
                ),
            )
            return int(cursor.lastrowid)

    def list_measurements(
        self,
        *,
        search: str = "",
        date_from: str = "",
        date_to: str = "",
    ) -> list[ArchiveEntry]:
        where_parts: list[str] = []
        params: list[str] = []

        if search.strip():
            where_parts.append(
                f"(spektrometryka_lower(name) LIKE ? ESCAPE '{_LIKE_ESCAPE}' "
                f"OR spektrometryka_lower(comment) LIKE ? ESCAPE '{_LIKE_ESCAPE}')"
            )
            needle = f"%{_escape_like(search.strip().lower())}%"
            params.extend([needle, needle])
        if date_from.strip():
            where_parts.append("substr(created_at, 1, 10) >= ?")
            params.append(date_from.strip())
        if date_to.strip():
            where_parts.append("substr(created_at, 1, 10) <= ?")
            params.append(date_to.strip())

        where_clause = ("WHERE " + " AND ".join(where_parts)) if where_parts else ""
        # Numer wpisu rozstrzyga remis. Data zapisu ma dokładność jednej sekundy,
        # więc dwa pomiary zapisane szybko po sobie mają ją identyczną i sama data
        # ustawiała je w kolejności przypadkowej — w praktyce od najstarszego,
        # czyli odwrotnie niż mówi ta lista.
        sql = (
            "SELECT id, name, comment, created_at, output_dir, config_json, "
            "file_paths_json, selected_paths_json, spectra_data_json "
            f"FROM measurements {where_clause} ORDER BY created_at DESC, id DESC"
        )

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()

        return [_row_to_entry(row) for row in rows]

    def get_measurement(self, measurement_id: int) -> ArchiveEntry | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, name, comment, created_at, output_dir, config_json, "
                "file_paths_json, selected_paths_json, spectra_data_json "
                "FROM measurements WHERE id = ?",
                (measurement_id,),
            ).fetchone()
        return _row_to_entry(row) if row is not None else None

    def rename_measurement(self, measurement_id: int, new_name: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE measurements SET name = ? WHERE id = ?", (new_name, measurement_id))

    def update_comment(self, measurement_id: int, new_comment: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE measurements SET comment = ? WHERE id = ?", (new_comment, measurement_id))

    def delete_measurement(self, measurement_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM measurements WHERE id = ?", (measurement_id,))

    def export_to_zip(self, measurement_id: int, zip_path: Path) -> None:
        entry = self.get_measurement(measurement_id)
        if entry is None:
            raise ValueError(t("err_archive_no_entry", id=measurement_id))
        bundle = {
            "format": _ARCHIVE_FORMAT,
            "metadata": {
                "name": entry.name,
                "comment": entry.comment,
                "created_at": entry.created_at,
                "output_dir": entry.output_dir,
            },
            "config": json.loads(entry.config_json),
            "file_paths": json.loads(entry.file_paths_json),
            "selected_paths": json.loads(entry.selected_paths_json),
            "spectra_data": json.loads(entry.spectra_data_json),
        }
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(_BUNDLE_NAME, json.dumps(bundle, indent=2, ensure_ascii=False))

    def import_from_zip(self, zip_path: Path) -> int:
        """Wczytuje pomiar z pliku ZIP.

        Każdy nieprawidłowy plik zgłaszany jest jako ValueError z opisem przyczyny —
        interfejs pokazuje go użytkownikowi, więc komunikat musi wskazywać, co jest
        nie tak z wybranym plikiem.
        """
        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                raw = zf.read(_BUNDLE_NAME)
        except zipfile.BadZipFile as exc:
            raise ValueError(t("err_zip_invalid", path=zip_path)) from exc
        except KeyError as exc:
            raise ValueError(t("err_zip_no_bundle", name=_BUNDLE_NAME, path=zip_path)) from exc

        try:
            bundle = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(t("err_zip_malformed", exc=exc)) from exc

        # Poprawny JSON nie musi być słownikiem — lista albo liczba wywracały
        # dalszy odczyt błędem wewnętrznym zamiast komunikatu o złym pliku
        if not isinstance(bundle, dict):
            raise ValueError(t("err_zip_not_object"))

        actual_format = bundle.get("format")
        if actual_format != _ARCHIVE_FORMAT:
            raise ValueError(t("err_zip_format", expected=_ARCHIVE_FORMAT, actual=actual_format))

        meta = bundle.get("metadata")
        if not isinstance(meta, dict) or "name" not in meta:
            raise ValueError(t("err_zip_no_metadata"))

        return self.save_measurement(
            name=str(meta["name"]),
            comment=str(meta.get("comment", "")),
            output_dir=str(meta.get("output_dir", "")),
            config=bundle.get("config", {}),
            file_paths=bundle.get("file_paths", []),
            selected_paths=bundle.get("selected_paths", []),
            spectra_data=bundle.get("spectra_data", {}),
        )


def _row_to_entry(row: sqlite3.Row) -> ArchiveEntry:
    return ArchiveEntry(
        id=int(row["id"]),
        name=str(row["name"]),
        comment=str(row["comment"]),
        created_at=str(row["created_at"]),
        output_dir=str(row["output_dir"]),
        config_json=str(row["config_json"]),
        file_paths_json=str(row["file_paths_json"]),
        selected_paths_json=str(row["selected_paths_json"]),
        spectra_data_json=str(row["spectra_data_json"]) if row["spectra_data_json"] else "{}",
    )
