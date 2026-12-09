"""Odporność parsera na uboższe i nietypowe warianty pliku wejściowego.

Pliki z laboratorium nie zawsze zawierają pełen blok `;status` producenta —
eksport może być okrojony, pochodzić z innej wersji oprogramowania albo zostać
przygotowany ręcznie. Analiza nie powinna od tych metadanych zależeć.

Uruchomienie samodzielne:
    python tests/test_parser_robustness.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from spektrometryka.analysis import compute_metrics, status_to_dataframe  # noqa: E402
from spektrometryka.i18n import t  # noqa: E402
from spektrometryka.parser import NOTES_KEY, parse_spectrosoft_txt  # noqa: E402
from spektrometryka.pipeline import run_pipeline  # noqa: E402

DATA_ROOT = Path(__file__).resolve().parent.parent.parent

_TABLE = "\n".join(
    f"{380.0 + i * 2.0:.3f}\t{(i % 40) * 0.5:.5f}" for i in range(200)
)

# Warianty nagłówka — wszystkie muszą dać ten sam wynik liczbowy
VARIANTS: dict[str, str] = {
    "pelny": (
        ";Spektrofotometr\t3.1.145\n"
        ";Name\tprobka\n"
        ";unit1\tmW/m^2/nm\n"
        ";status\tdevice type\tGL SPECTIS 1.0 touch\n"
        ";status\tintegration time\t2316811\n"
        ";Wavelength [nm]\tValue\n"
    ),
    "bez_bloku_status": (
        ";Spektrofotometr\t3.1.145\n"
        ";Name\tprobka\n"
        ";unit1\tmW/m^2/nm\n"
        ";Wavelength [nm]\tValue\n"
    ),
    "sam_naglowek_tabeli": ";Wavelength [nm]\tValue\n",
    "bez_nazwy": (
        ";unit1\tmW/m^2/nm\n"
        ";Wavelength [nm]\tValue\n"
    ),
    "bez_jednostki": (
        ";Name\tprobka\n"
        ";Wavelength [nm]\tValue\n"
    ),
    "inne_klucze_status": (
        ";Name\tprobka\n"
        ";unit1\tmW/m^2/nm\n"
        ";status\tcompletely different key\t42\n"
        ";status\tanother one\tabc\n"
        ";Wavelength [nm]\tValue\n"
    ),
    "przecinek_dziesietny": (
        ";Name\tprobka\n"
        ";unit1\tmW/m^2/nm\n"
        ";Wavelength [nm]\tValue\n"
    ),
}


def _write_variant(folder: Path, name: str, header: str) -> Path:
    table = _TABLE.replace(".", ",") if name == "przecinek_dziesietny" else _TABLE
    path = folder / f"{name}.txt"
    path.write_text(header + table + "\n", encoding="utf-8")
    return path


def test_all_variants_parse_with_identical_values() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        reference_peak: float | None = None

        for name, header in VARIANTS.items():
            path = _write_variant(folder, name, header)

            record = parse_spectrosoft_txt(path)
            assert record.wavelength_nm.size == 200, (
                f"Wariant '{name}': wczytano {record.wavelength_nm.size} punktów zamiast 200"
            )

            metrics = compute_metrics(record)
            if reference_peak is None:
                reference_peak = metrics.peak_wavelength_nm
            else:
                assert abs(metrics.peak_wavelength_nm - reference_peak) < 1e-6, (
                    f"Wariant '{name}' dał inny pik niż wariant pełny"
                )


def test_missing_name_falls_back_to_file_name() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        path = _write_variant(folder, "bez_nazwy", VARIANTS["bez_nazwy"])
        assert parse_spectrosoft_txt(path).sample_name == "bez_nazwy"


def test_missing_unit_does_not_break_analysis() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        path = _write_variant(folder, "bez_jednostki", VARIANTS["bez_jednostki"])
        record = parse_spectrosoft_txt(path)

        assert record.unit == ""
        assert compute_metrics(record).peak_value > 0


def test_ragged_status_keys_produce_aligned_table() -> None:
    """Pliki o różnych kluczach `;status` muszą trafić do wspólnej tabeli."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        records = [
            parse_spectrosoft_txt(_write_variant(folder, name, VARIANTS[name]))
            for name in ("pelny", "bez_bloku_status", "inne_klucze_status")
        ]

        frame = status_to_dataframe(records)
        assert len(frame) == 3
        # Klucze z obu plików muszą pojawić się jako osobne kolumny
        assert "status_device type" in frame.columns
        assert "status_completely different key" in frame.columns


def test_file_without_any_header_is_accepted() -> None:
    """Same dwie kolumny liczb, bez nagłówka i metadanych."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "goly.txt"
        path.write_text(_TABLE + "\n", encoding="utf-8")

        record = parse_spectrosoft_txt(path)
        assert record.wavelength_nm.size == 200
        assert record.sample_name == "goly"


def test_space_separated_file_is_accepted() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "spacje.txt"
        path.write_text(_TABLE.replace("\t", "   ") + "\n", encoding="utf-8")

        assert parse_spectrosoft_txt(path).wavelength_nm.size == 200


def _numeric_rows(count: int = 60) -> list[tuple[float, float]]:
    return [(380.0 + i * 2.0, (i % 40) * 0.5) for i in range(count)]


# (nazwa, separator kolumn, przecinek dziesiętny)
SEPARATOR_CASES = [
    ("tabulator_kropka", "\t", False),
    ("tabulator_przecinek", "\t", True),
    ("srednik_kropka", ";", False),
    ("srednik_przecinek", ";", True),
    ("przecinek_kropka", ",", False),
    ("spacje_kropka", " ", False),
    ("spacje_przecinek", " ", True),
]


def test_column_separators_are_detected() -> None:
    """Każdy typowy zapis kolumn musi dać identyczne wartości liczbowe."""
    rows = _numeric_rows()

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)

        for name, separator, decimal_comma in SEPARATOR_CASES:
            def _fmt(number: float) -> str:
                text = f"{number:.3f}"
                return text.replace(".", ",") if decimal_comma else text

            body = "\n".join(
                f"{_fmt(wl)}{separator}{_fmt(value)}" for wl, value in rows
            )
            path = folder / f"{name}.txt"
            path.write_text(body + "\n", encoding="utf-8")

            record = parse_spectrosoft_txt(path)

            assert record.wavelength_nm.size == len(rows), (
                f"Wariant '{name}': wczytano {record.wavelength_nm.size} z {len(rows)} wierszy"
            )
            assert abs(float(record.wavelength_nm[0]) - rows[0][0]) < 1e-6, (
                f"Wariant '{name}': błędnie odczytana długość fali"
            )
            assert abs(float(record.value.max()) - max(v for _, v in rows)) < 1e-6, (
                f"Wariant '{name}': błędnie odczytana wartość"
            )


# (nazwa, kodowanie zapisu)
ENCODING_CASES = ["utf-8", "utf-8-sig", "cp1250", "utf-16"]


def test_encodings_are_detected_and_preserve_names() -> None:
    """Nazwa próbki z polskimi znakami musi przetrwać odczyt w każdym kodowaniu."""
    sample_name = "próbka-żółć-ĄĘŚĆ"
    body = "\n".join(f"{wl:.3f}\t{value:.3f}" for wl, value in _numeric_rows())

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)

        for encoding in ENCODING_CASES:
            path = folder / f"kodowanie_{encoding}.txt"
            path.write_bytes(
                (f";Name\t{sample_name}\n;Wavelength [nm]\tValue\n{body}\n").encode(encoding)
            )

            record = parse_spectrosoft_txt(path)

            assert record.sample_name == sample_name, (
                f"Kodowanie {encoding}: nazwa odczytana jako '{record.sample_name}'"
            )
            assert record.wavelength_nm.size == 60


def _write(folder: Path, name: str, body: str) -> Path:
    path = folder / f"{name}.txt"
    path.write_text(body, encoding="utf-8")
    return path


def test_non_finite_values_are_dropped() -> None:
    """Pojedyncze NaN nie może unieważnić wszystkich metryk widma."""
    rows = [f"{wl:.3f}\t{v:.3f}" for wl, v in _numeric_rows()]
    rows.insert(10, "500.000\tNaN")
    rows.insert(20, "520.000\tinf")

    with tempfile.TemporaryDirectory() as tmp:
        record = parse_spectrosoft_txt(_write(Path(tmp), "nan", "\n".join(rows) + "\n"))

        assert np.isfinite(record.value).all(), "W danych pozostały wartości nieliczbowe"
        assert record.wavelength_nm.size == 60
        assert "nieliczbow" in record.metadata.get("spectrosoft_notes", "")


def test_duplicate_wavelengths_are_averaged() -> None:
    """Powtórzone długości fali psułyby interpolację, więc są uśredniane."""
    body = "400.0\t2.0\n400.0\t4.0\n410.0\t1.0\n420.0\t3.0\n430.0\t5.0\n"

    with tempfile.TemporaryDirectory() as tmp:
        record = parse_spectrosoft_txt(_write(Path(tmp), "dupl", body))

        assert record.wavelength_nm.size == 4
        assert np.all(np.diff(record.wavelength_nm) > 0), "Siatka nie jest rosnąca"
        assert abs(float(record.value[0]) - 3.0) < 1e-9, "Duplikat nie został uśredniony"


def test_reversed_columns_are_detected() -> None:
    """Plik zapisany jako wartość → długość fali musi zostać rozpoznany."""
    rows = _numeric_rows()
    body = "\n".join(f"{value:.3f}\t{wl:.3f}" for wl, value in rows) + "\n"

    with tempfile.TemporaryDirectory() as tmp:
        record = parse_spectrosoft_txt(_write(Path(tmp), "odwrocone", body))

        assert abs(float(record.wavelength_nm[0]) - rows[0][0]) < 1e-6
        assert abs(float(record.wavelength_nm[-1]) - rows[-1][0]) < 1e-6
        assert "zamieniono kolumny" in record.metadata.get("spectrosoft_notes", "")


def test_micrometre_wavelengths_are_converted() -> None:
    body = "\n".join(f"{wl / 1000.0:.6f}\t{v:.3f}" for wl, v in _numeric_rows()) + "\n"

    with tempfile.TemporaryDirectory() as tmp:
        record = parse_spectrosoft_txt(_write(Path(tmp), "mikrometry", body))

        assert 380.0 <= float(record.wavelength_nm.min()) <= 381.0, (
            f"Nie przeliczono jednostek: {record.wavelength_nm.min()}"
        )
        assert "mikrometr" in record.metadata.get("spectrosoft_notes", "")


def test_implausible_wavelengths_raise_clear_error() -> None:
    """Dane spoza zakresu optycznego mają dać czytelny błąd, a nie wynik bez sensu."""
    body = "\n".join(f"{i}\t{i * 2}" for i in range(1, 40)) + "\n"

    with tempfile.TemporaryDirectory() as tmp:
        path = _write(Path(tmp), "bezsensowne", body)
        try:
            parse_spectrosoft_txt(path)
        except ValueError as exc:
            # Komunikat jest tłumaczony, więc porównujemy go z bieżącym
            # tekstem ze słownika zamiast z angielskim zdaniem na sztywno
            assert str(exc) == t(
                "err_wavelengths_implausible", min="1.0", max="39.0"
            ), f"Nieoczekiwana treść błędu: {exc}"
        else:
            raise AssertionError("Oczekiwano błędu dla danych spoza zakresu optycznego")


def test_too_few_points_raise_clear_error() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = _write(Path(tmp), "krotkie", "400.0\t1.0\n410.0\t2.0\n")
        try:
            parse_spectrosoft_txt(path)
        except ValueError as exc:
            assert str(exc) == t("err_too_few_points", n=2, minimum=3), (
                f"Nieoczekiwana treść błędu: {exc}"
            )
        else:
            raise AssertionError("Oczekiwano błędu dla widma o dwóch punktach")


def test_extra_numeric_columns_are_flagged() -> None:
    """Przy większej liczbie kolumn wybór ma być zasygnalizowany, nie zgadywany."""
    body = "\n".join(
        f"{wl:.3f}\t{v:.3f}\t{v * 2:.3f}\t{v * 3:.3f}" for wl, v in _numeric_rows()
    ) + "\n"

    with tempfile.TemporaryDirectory() as tmp:
        record = parse_spectrosoft_txt(_write(Path(tmp), "wielokolumnowy", body))

        # Nadal używamy dwóch pierwszych kolumn
        assert abs(float(record.value.max()) - 19.5) < 1e-6

        note = record.metadata.get("spectrosoft_notes", "")
        # „4 kolumny liczbowe", nie „4 kolumn liczbowych" — forma zgodna z liczbą
        assert "4 kolumny liczbowe" in note, f"Brak ostrzeżenia o kolumnach: '{note}'"


def test_two_column_files_are_not_flagged() -> None:
    body = "\n".join(f"{wl:.3f}\t{v:.3f}" for wl, v in _numeric_rows()) + "\n"

    with tempfile.TemporaryDirectory() as tmp:
        record = parse_spectrosoft_txt(_write(Path(tmp), "dwie_kolumny", body))
        assert "spectrosoft_notes" not in record.metadata


def test_row_number_column_is_recognised_not_taken_for_a_spectrum() -> None:
    """Plik z numeracją wierszy w pierwszej kolumnie ma dać to samo widmo co bez niej.

    Przy dwóch pierwszych kolumnach z „1⇥380,0⇥0,512" wychodziło widmo
    zmyślone: numery wierszy nie przechodziły kontroli sensowności długości
    fali, więc kolumny zamieniały się miejscami i program liczył parametry
    z przebiegu rosnącego prostoliniowo od 1 do liczby punktów. Nie mówił
    przy tym ani słowa.
    """
    rows = _numeric_rows()
    z_numeracja = "\n".join(
        f"{i + 1}\t{wl:.3f}\t{v:.3f}" for i, (wl, v) in enumerate(rows)
    ) + "\n"
    bez_numeracji = "\n".join(f"{wl:.3f}\t{v:.3f}" for wl, v in rows) + "\n"

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        z = parse_spectrosoft_txt(_write(folder, "z_numeracja", z_numeracja))
        bez = parse_spectrosoft_txt(_write(folder, "bez_numeracji", bez_numeracji))

        assert np.allclose(z.wavelength_nm, bez.wavelength_nm), (
            "numeracja wierszy przestawiła długości fali"
        )
        assert np.allclose(z.value, bez.value), (
            "numeracja wierszy przestawiła wartości widma"
        )

        note = z.metadata.get(NOTES_KEY, "")
        assert "numery wierszy" in note, f"Brak uwagi o numeracji: '{note}'"
        # Skoro kolumna została rozpoznana, ostrzeżenie „trzy kolumny liczbowe"
        # byłoby już tylko zamieszaniem — wyboru nie ma
        assert "kolumny liczbowe" not in note, (
            f"Zbędne ostrzeżenie o liczbie kolumn obok rozpoznanej numeracji: '{note}'"
        )

        metrics = compute_metrics(z)
        assert abs(metrics.peak_wavelength_nm - compute_metrics(bez).peak_wavelength_nm) < 1e-9


def test_text_row_inside_the_table_is_reported_but_a_header_is_not() -> None:
    """Wiersz tekstowy w środku tabeli to utracony punkt widma i ma to być powiedziane.

    Taki wiersz przepadał bez śladu, choć „450,1⇥N/A" był zgłaszany — ten sam
    ubytek, dwa różne zachowania. Wiersz tekstowy stojący przed tabelą to
    natomiast zwykły nagłówek kolumn i zgłaszać go nie ma po co.
    """
    rows = _numeric_rows()
    czyste = [f"{wl:.3f}\t{v:.3f}" for wl, v in rows]

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)

        # Wiersz bez separatora i wiersz z separatorem — oba są ubytkiem
        z_tekstem = list(czyste)
        z_tekstem.insert(40, "przerwa w pomiarze")
        z_tekstem.insert(20, "uwaga\toperatora")
        record = parse_spectrosoft_txt(
            _write(folder, "z_tekstem", "\n".join(z_tekstem) + "\n")
        )
        note = record.metadata.get(NOTES_KEY, "")
        assert "2 wiersze tekstowe" in note, f"Brak uwagi o wierszach tekstowych: '{note}'"

        # Jeden wiersz — forma liczebnika musi się zgadzać
        jeden = list(czyste)
        jeden.insert(30, "przerwa w pomiarze")
        record = parse_spectrosoft_txt(
            _write(folder, "jeden_tekst", "\n".join(jeden) + "\n")
        )
        note = record.metadata.get(NOTES_KEY, "")
        assert "1 wiersz tekstowy" in note, f"Zła forma liczebnika: '{note}'"

        # Nagłówek kolumn przed tabelą — bez uwagi
        record = parse_spectrosoft_txt(
            _write(folder, "z_naglowkiem", "Wavelength\tValue\n" + "\n".join(czyste) + "\n")
        )
        assert NOTES_KEY not in record.metadata, (
            f"Nagłówek kolumn zgłoszony jako ubytek: {record.metadata.get(NOTES_KEY)!r}"
        )


def test_reference_tables_are_still_rejected() -> None:
    """Tabele zbiorcze CK* nie są widmami i muszą pozostać odrzucane.

    Zabezpiecza przed sytuacją, w której złagodzenie wymagań wobec nagłówka
    sprawiłoby, że plik referencyjny zostanie potraktowany jak pomiar.
    """
    checked = 0
    for folder in sorted(DATA_ROOT.glob("zestaw *")):
        for path in folder.glob("CK*.txt"):
            checked += 1
            try:
                parse_spectrosoft_txt(path)
            except ValueError:
                continue
            raise AssertionError(f"Tabela referencyjna {path.name} została wczytana jak widmo")

    assert checked > 0, "Nie znaleziono plików referencyjnych do sprawdzenia"


def test_pipeline_runs_on_minimal_files() -> None:
    """Pełna analiza na plikach zawierających wyłącznie nagłówek tabeli i dane."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        source = folder / "wejscie"
        source.mkdir()

        for index in range(3):
            path = source / f"minimalny{index}.txt"
            path.write_text(
                ";Wavelength [nm]\tValue\n" + _TABLE + "\n", encoding="utf-8"
            )

        result = run_pipeline(
            sorted(source.glob("*.txt")),
            folder / "wynik",
            generate_plots=True,
            generate_pdf=True,
            generate_json=False,
            generate_svg=False,
            logger=lambda _: None,
        )

        assert result.parsed_files == 3
        assert result.parse_errors == 0
        assert (folder / "wynik" / "raport_spektrometr.pdf").exists()


def test_truncated_row_is_reported_like_an_unreadable_one() -> None:
    """Wiersz z samą długością fali i separatorem ma dać notatkę.

    „450,5⇥N/A" był zgłaszany, a „450,5⇥" — czyli ten sam ubytek punktu widma,
    tylko bez słowa po tabulatorze — przepadał bez śladu: `strip()` zabierał
    końcowy tabulator i wiersz wyglądał jak nagłówek kolumn. Ten sam ubytek
    danych musi dawać ten sam komunikat.

    Przy okazji pilnuję, żeby notatka nie pojawiała się tam, gdzie nie ma
    ubytku: wiersz pusty, wiersz bez separatora i nagłówek kolumn złożony
    z dwóch słów są pomijane w milczeniu, bo tak wygląda każdy opis kolumn.
    """
    siatka = np.linspace(400.0, 700.0, 61)
    wartosci = np.linspace(1.0, 10.0, 61)
    dane = [f"{a:.4f}\t{b:.4f}" for a, b in zip(siatka, wartosci)]

    def wczytaj(wstawka: str, gdzie: int = 30):
        with tempfile.TemporaryDirectory() as folder:
            sciezka = Path(folder) / "widmo.txt"
            sciezka.write_text(
                "\n".join([";Name\tproba", ";unit1\tmW/m^2/nm"]
                          + dane[:gdzie] + [wstawka] + dane[gdzie:]) + "\n",
                encoding="utf-8",
            )
            rekord = parse_spectrosoft_txt(sciezka)
            return rekord, rekord.metadata.get(NOTES_KEY, "")

    # 1. obcięty wiersz — notatka musi być
    rekord, notatka = wczytaj(f"{siatka[30] + 0.1:.4f}\t")
    assert notatka, "obcięty wiersz przepadł bez notatki"
    assert t("note_unreadable_rows", n=1) in notatka, f"inna notatka: {notatka!r}"
    assert rekord.wavelength_nm.size == siatka.size, (
        f"liczba punktów się zmieniła: {rekord.wavelength_nm.size}"
    )

    # 2. ten sam ubytek zapisany słowem — ta sama notatka
    _, notatka_slowem = wczytaj(f"{siatka[30] + 0.1:.4f}\tN/A")
    assert notatka_slowem == notatka, (
        "zapis słowem i pusta wartość dają różne komunikaty: "
        f"{notatka_slowem!r} vs {notatka!r}"
    )

    # 3. wiersz pusty niczego nie zabiera i ma pozostać bez notatki
    _, bez = wczytaj("")
    assert not bez, f"wiersz pusty niepotrzebnie dał notatkę: {bez!r}"

    # 4. wiersz czysto tekstowy w środku tabeli dostaje notatkę, ale neutralną.
    # Z samego tekstu nie da się odróżnić opisu („---- koniec ----") od miejsca,
    # w którym przyrząd wpisał słowo zamiast liczby i punkt widma przepadł.
    # Dawniej taki wiersz przechodził w ciszy, choć „450,1⇥N/A" był zgłaszany —
    # ten sam ubytek miał dwa różne zachowania. Program nie rozstrzyga teraz,
    # co to było: mówi, że wiersz pominął, i zostawia ocenę użytkownikowi.
    for opis, wstawka in (("nagłówek kolumn w środku tabeli", "Wavelength\tIntensity"),
                          ("wiersz bez separatora", "---- koniec ----")):
        _, notatka_tekst = wczytaj(wstawka)
        assert t("note_text_rows_in_table", n=1) in notatka_tekst, (
            f"{opis} przeszedł bez notatki: {notatka_tekst!r}"
        )
        assert "przepadł" not in notatka_tekst, (
            f"{opis} zgłoszony jako pewny ubytek, a tego nie wiadomo: {notatka_tekst!r}"
        )


if __name__ == "__main__":
    test_all_variants_parse_with_identical_values()
    test_missing_name_falls_back_to_file_name()
    test_missing_unit_does_not_break_analysis()
    test_ragged_status_keys_produce_aligned_table()
    test_file_without_any_header_is_accepted()
    test_space_separated_file_is_accepted()
    test_column_separators_are_detected()
    test_encodings_are_detected_and_preserve_names()
    test_non_finite_values_are_dropped()
    test_duplicate_wavelengths_are_averaged()
    test_reversed_columns_are_detected()
    test_micrometre_wavelengths_are_converted()
    test_implausible_wavelengths_raise_clear_error()
    test_too_few_points_raise_clear_error()
    test_extra_numeric_columns_are_flagged()
    test_two_column_files_are_not_flagged()
    test_truncated_row_is_reported_like_an_unreadable_one()
    test_row_number_column_is_recognised_not_taken_for_a_spectrum()
    test_text_row_inside_the_table_is_reported_but_a_header_is_not()
    test_reference_tables_are_still_rejected()
    test_pipeline_runs_on_minimal_files()
    print("OK - parser radzi sobie z ubozszymi wariantami pliku.")
