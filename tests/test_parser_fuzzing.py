"""Pliki uszkodzone i wrogie — parser ma je odrzucić, a nie wywrócić program.

`test_parser_robustness.py` sprawdza warianty poprawnego formatu: separatory,
kodowania, przecinek dziesiętny, zamienione kolumny. Ten test idzie z drugiej
strony: podsuwa pliki, których nikt nie planował — zrzut losowych bajtów,
obrazek przemianowany na TXT, bajty zerowe, długości fali nierosnące, wiersze
bez końca linii.

Obowiązuje jeden niezmiennik: dla **każdego** wejścia parser albo zwraca widmo
spełniające swoje własne wymagania (co najmniej trzy punkty, rosnące długości
fali, wartości skończone), albo zgłasza `ValueError` z komunikatem. Każdy inny
wyjątek to usterka — użytkownik zobaczyłby zrzut stosu zamiast wyjaśnienia.

Uruchomienie samodzielne:
    python tests/test_parser_fuzzing.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from spektrometryka.parser import parse_spectrosoft_txt  # noqa: E402

ZIARNO = 20261017


def _sprawdz_wynik(sciezka: Path, opis: str) -> str:
    """Zwraca 'wczytano' albo 'odrzucono'; inny wyjątek przerywa test."""
    try:
        rekord = parse_spectrosoft_txt(sciezka)
    except ValueError:
        return "odrzucono"
    except Exception as wyjatek:  # noqa: BLE001 — o to właśnie chodzi w teście
        raise AssertionError(
            f"{opis}: zamiast czytelnego błędu poleciał {type(wyjatek).__name__}: {wyjatek}"
        ) from wyjatek

    dlugosci, wartosci = rekord.wavelength_nm, rekord.value
    assert dlugosci.ndim == 1 and dlugosci.shape == wartosci.shape, f"{opis}: niespójne tablice"
    assert dlugosci.size >= 3, f"{opis}: wczytano {dlugosci.size} punktów"
    assert np.all(np.diff(dlugosci) > 0), f"{opis}: długości fali nie rosną"
    assert np.all(np.isfinite(dlugosci)) and np.all(np.isfinite(wartosci)), (
        f"{opis}: wartości nieskończone w wyniku"
    )
    return "wczytano"


def _pliki_wrogie(folder: Path) -> list[tuple[Path, str]]:
    los = np.random.default_rng(ZIARNO)
    przypadki: list[tuple[Path, str]] = []

    def dopisz(nazwa: str, tresc, opis: str, binarnie: bool = False) -> None:
        sciezka = folder / nazwa
        if binarnie:
            sciezka.write_bytes(tresc)
        else:
            sciezka.write_text(tresc, encoding="utf-8")
        przypadki.append((sciezka, opis))

    dopisz("pusty.txt", "", "plik pusty")
    dopisz("same_spacje.txt", "   \n\n\t\n", "same białe znaki")
    dopisz("sam_naglowek.txt", ";Spektrofotometr\t3.1\n;status\n", "sam nagłówek, bez danych")
    dopisz("jeden_punkt.txt", "500\t1.0\n", "jeden punkt")
    dopisz("dwa_punkty.txt", "500\t1.0\n501\t2.0\n", "dwa punkty")
    dopisz("malejace.txt", "\n".join(f"{700 - i}\t{i}" for i in range(50)),
           "długości fali malejące")
    dopisz("przestawione.txt",
           "500\t1\n505\t2\n502\t3\n510\t4\n" + "\n".join(f"{520 + i}\t{i}" for i in range(20)),
           "długości fali nieuporządkowane")
    dopisz("wykladnicza.txt", "\n".join(f"{400 + i}\t{1.5e-3 * (i + 1):.6e}" for i in range(40)),
           "notacja wykładnicza")
    dopisz("w_cudzyslowach.txt", "\n".join(f'"{400 + i}"\t"{i}.5"' for i in range(40)),
           "liczby w cudzysłowach")
    dopisz("mieszane_separatory.txt",
           "400;1.0\n401\t2.0\n402,3.0\n403 4.0\n" + "\n".join(f"{404 + i};{i}" for i in range(30)),
           "separatory wymieszane w jednym pliku")
    dopisz("bajty_zerowe.txt", b"400\t1.0\n\x00\x00\x00\n401\t2.0\n402\t3.0\n403\t4.0\n",
           "bajty zerowe w środku", binarnie=True)
    dopisz("binarny.txt", bytes(los.integers(0, 256, 4096, dtype=np.uint8)),
           "zrzut losowych bajtów", binarnie=True)
    dopisz("obrazek.txt", b"\x89PNG\r\n\x1a\n" + bytes(los.integers(0, 256, 2048, dtype=np.uint8)),
           "obrazek PNG przemianowany na TXT", binarnie=True)
    dopisz("utf16.txt", "\n".join(f"{400 + i}\t{i}" for i in range(40)).encode("utf-16"),
           "plik w kodowaniu UTF-16", binarnie=True)
    dopisz("bez_konca_linii.txt", "\t".join(f"{400 + i}\t{i}" for i in range(40)),
           "wszystko w jednym wierszu")
    dopisz("bardzo_dlugi_wiersz.txt", "x" * 200_000 + "\n400\t1\n401\t2\n402\t3\n",
           "wiersz na 200 tysięcy znaków")
    dopisz("teksty_w_kolumnach.txt",
           "\n".join(f"próbka-{i}\tbrak" for i in range(40)), "kolumny nieliczbowe")
    dopisz("ogromne_liczby.txt", "\n".join(f"{400 + i}\t{10.0 ** 300}" for i in range(40)),
           "wartości rzędu 10^300")
    dopisz("ujemne_dlugosci.txt", "\n".join(f"{-400 - i}\t{i}" for i in range(40)),
           "ujemne długości fali")
    dopisz("same_zera.txt", "\n".join(f"{400 + i}\t0" for i in range(40)), "same zera")

    # Losowo poszatkowany poprawny plik — typowe uszkodzenie przy kopiowaniu
    poprawny = "\n".join(f"{380 + i * 2}\t{np.sin(i / 7.0) + 1.5:.5f}" for i in range(200))
    for numer in range(6):
        tresc = list(poprawny)
        for _ in range(int(los.integers(1, 40))):
            miejsce = int(los.integers(0, len(tresc)))
            tresc[miejsce] = chr(int(los.integers(32, 127)))
        dopisz(f"poszatkowany-{numer}.txt", "".join(tresc), f"poprawny plik z uszkodzeniami {numer}")

    return przypadki


def test_hostile_files_are_rejected_or_parsed_but_never_crash() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        przypadki = _pliki_wrogie(folder)
        assert len(przypadki) >= 25, f"przygotowano tylko {len(przypadki)} plików"

        podsumowanie: dict[str, int] = {"wczytano": 0, "odrzucono": 0}
        for sciezka, opis in przypadki:
            podsumowanie[_sprawdz_wynik(sciezka, opis)] += 1

        # Kontrola samej próby: gdyby parser odrzucał wszystko, test nic by nie
        # sprawdzał poza komunikatami o błędach
        assert podsumowanie["wczytano"] > 0, "żaden z plików nie dał się wczytać"
        assert podsumowanie["odrzucono"] > 0, "żaden z plików nie został odrzucony"
        print(f"    wczytano {podsumowanie['wczytano']}, "
              f"odrzucono {podsumowanie['odrzucono']} z {len(przypadki)} plików")


def test_reordering_rows_is_reported_as_a_correction() -> None:
    """Uporządkowanie wierszy to zmiana danych — musi zostawić uwagę przy pliku.

    Program obiecuje, że każda automatyczna korekta zostaje odnotowana. Plik
    zapisany malejąco bywa zwykłym eksportem przyrządu, ale wiersze przestawione
    bez porządku to sygnał, że z plikiem coś się stało — i jedno, i drugie
    użytkownik ma zobaczyć w uwagach.
    """
    from spektrometryka.i18n import t
    from spektrometryka.parser import NOTES_KEY

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)

        rosnacy = folder / "rosnacy.txt"
        rosnacy.write_text(
            chr(10).join(f"{400 + i}\t{i}" for i in range(40)), encoding="utf-8")
        assert t("note_reordered_rows") not in (
            parse_spectrosoft_txt(rosnacy).metadata.get(NOTES_KEY, "")
        ), "uwaga pojawiła się przy pliku, który był już uporządkowany"

        malejacy = folder / "malejacy.txt"
        malejacy.write_text(
            chr(10).join(f"{700 - i}\t{i}" for i in range(50)), encoding="utf-8")
        rekord = parse_spectrosoft_txt(malejacy)
        assert t("note_reordered_rows") in rekord.metadata.get(NOTES_KEY, ""), (
            f"brak uwagi o uporządkowaniu: {rekord.metadata.get(NOTES_KEY)!r}"
        )
        # Wartości muszą zostać przy swoich długościach fali
        assert float(rekord.value[0]) == 49.0 and float(rekord.value[-1]) == 0.0, (
            "sortowanie rozjechało pary długość fali – wartość"
        )


def test_a_correct_file_still_parses_after_all_that() -> None:
    """Kontrola, że próba nie psuje stanu globalnego — poprawny plik po wrogich."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        _pliki_wrogie(folder)
        poprawny = folder / "poprawny.txt"
        poprawny.write_text(
            "\n".join(f"{380 + i * 2}\t{np.exp(-((380 + i * 2 - 550) ** 2) / 2000):.6f}"
                      for i in range(200)),
            encoding="utf-8",
        )
        rekord = parse_spectrosoft_txt(poprawny)
        assert rekord.wavelength_nm.size == 200
        assert abs(float(rekord.wavelength_nm[np.argmax(rekord.value)]) - 550.0) <= 2.0


if __name__ == "__main__":
    for nazwa, funkcja in sorted(globals().items()):
        if nazwa.startswith("test_") and callable(funkcja):
            funkcja()
    print("OK - uszkodzone pliki konczy sie komunikatem, nie zrzutem stosu.")
