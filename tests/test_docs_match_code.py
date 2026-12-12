"""Czy liczby podane w dokumentacji zgadzają się z kodem.

Dokumentacja rozjeżdża się po cichu: nikt nie zauważa, że po dopisaniu pliku
testów README mówi o 56, a nie o 57, ani że próg wpisany w opisie przestał
odpowiadać stałej w kodzie. Tak powstała nieprawdziwa teza o wskaźnikach Rf
i Rg, powtarzana w trzech miejscach przez kilka tygodni.

Test pilnuje tych liczb, które da się sprawdzić maszynowo.

Uruchomienie samodzielne:
    python tests/test_docs_match_code.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

KORZEN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KORZEN / "src"))

from spektrometryka.analysis import CCT_MAX_K, CCT_MIN_K, _DUV_LIMIT  # noqa: E402

# Szczegolowa dokumentacja po polsku: README.md w korzeniu jest krotkim
# opisem po angielsku, a wszystkie liczby, ktore tu sprawdzamy, opisane sa
# w dokumentacji technicznej.
README = KORZEN / "docs" / "README.pl.md"
# Instrukcja wysyłana promotorowi leży obok folderu z programem. Gdy ktoś
# skopiuje sam program, testy mają działać dalej — brak pliku to nie usterka.
INSTRUKCJA = KORZEN.parent.parent.parent / "03 wysyłka promotor" / "SpektroMetryka-Instrukcja.html"


def _tresc_readme() -> str:
    return README.read_text(encoding="utf-8")


def _tekst_instrukcji() -> str | None:
    """Instrukcja bez znaczników i bez wzorów wklejonych jako obrazki."""
    if not INSTRUKCJA.exists():
        return None
    tresc = INSTRUKCJA.read_text(encoding="utf-8")
    tresc = re.sub(r"<img[^>]*>", " ", tresc)
    tresc = re.sub(r"<[^>]+>", " ", tresc)
    return re.sub(r"\s+", " ", tresc)


def test_readme_states_the_real_number_of_test_files() -> None:
    """Liczba plików testowych podana w README musi być prawdziwa."""
    ile_naprawde = len(list((KORZEN / "tests").glob("test_*.py")))
    dopasowanie = re.search(r"Zestaw liczy (\d+) plik", _tresc_readme())
    assert dopasowanie is not None, "README nie podaje już liczby plików testowych"
    podane = int(dopasowanie.group(1))
    assert podane == ile_naprawde, (
        f"README mówi o {podane} plikach testów, a jest ich {ile_naprawde}"
    )


def test_readme_duv_limit_matches_the_code() -> None:
    """Próg |Duv|, powyżej którego CCT jest niepewna, podany w README i w kodzie."""
    tresc = _tresc_readme()
    z_kodu = f"{_DUV_LIMIT:.3f}".replace(".", ",")
    assert f"|Duv| ≤ {z_kodu}" in tresc or f"|Duv| = {z_kodu}" in tresc, (
        f"README nie podaje progu Duv w postaci zgodnej z kodem ({z_kodu})"
    )
    inne = {liczba for liczba in re.findall(r"\|Duv\|\s*[≤=]\s*(0,\d+)", tresc)}
    assert inne == {z_kodu}, (
        f"README podaje próg Duv jako {sorted(inne)}, a w kodzie jest {z_kodu}"
    )


def test_cct_range_is_consistent_between_code_and_report() -> None:
    """Zakres, w którym podajemy CCT, w kodzie i w tekstach raportu.

    Raport wstawia granice w komunikaty przez `format`, więc zgodność sprawdzam
    po stałych, a nie po tekście: liczby muszą pochodzić z jednego miejsca.
    """
    from spektrometryka import reporting

    assert reporting._CCT_MIN_K is CCT_MIN_K, "raport ma własną dolną granicę CCT"
    assert reporting._CCT_MAX_K is CCT_MAX_K, "raport ma własną górną granicę CCT"
    assert CCT_MIN_K < CCT_MAX_K
    # Zakres musi obejmować iluminant D65 (6504 K), inaczej typowe diody
    # „daylight" byłyby oznaczane jako niepewne
    assert CCT_MIN_K <= 6504.0 <= CCT_MAX_K


def test_readme_module_count_matches_the_package() -> None:
    """Liczba modułów pakietu, jeśli README ją podaje."""
    dopasowanie = re.search(r"(\d+)\s+modu[łl]", _tresc_readme())
    if dopasowanie is None:
        return
    ile_naprawde = len(list((KORZEN / "src" / "spektrometryka").glob("*.py")))
    podane = int(dopasowanie.group(1))
    assert podane == ile_naprawde, (
        f"README mówi o {podane} modułach, a pakiet ma {ile_naprawde} plików"
    )


def test_readme_lists_the_font_sizes_that_can_actually_be_chosen() -> None:
    """Wielkości pisma wymienione z nazwy, a nie jako zakres.

    README mówił „od 8 do 14 pt", co czyta się jako zakres ciągły, a 13 pt na
    liście nie ma. Na tym potknęła się już sonda sprawdzająca ustawienia widoku:
    próbowała ustawić 13 pt i zgłosiła usterkę, której nie było. Lista jest
    krótka, więc niech stoi w dokumentacji wprost.
    """
    from spektrometryka.plotting import FONT_SIZES_PT

    oczekiwane = ", ".join(str(p) for p in FONT_SIZES_PT[:-1]) + f" lub {FONT_SIZES_PT[-1]} pt"
    assert oczekiwane in _tresc_readme(), (
        f"README nie wymienia wielkości pisma dokładnie tak, jak podaje je kod: {oczekiwane}"
    )


def test_manual_for_the_supervisor_states_the_same_numbers_as_the_code() -> None:
    """Instrukcja wysyłana promotorowi musi podawać liczby z kodu, a nie sprzed zmian.

    README jest pilnowane od dawna, a instrukcja — nie, choć to ona trafia do
    oceny. Rozjeżdżała się dokładnie tak samo: zdanie o przybliżaniu kółkiem
    wymieniało dwa wykresy jeszcze długo po tym, jak gest zaczął działać na
    czterech.
    """
    from spektrometryka.plotting import FONT_SIZES_PT

    tekst = _tekst_instrukcji()
    if tekst is None:
        print("    POMINIETO - instrukcji nie ma obok programu")
        return

    sys.path.insert(0, str(KORZEN / "tests"))
    from test_reference_validation import EXPECTED_COMPARISONS

    assert f"{EXPECTED_COMPARISONS} porównań" in tekst, (
        f"instrukcja nie podaje liczby porównań z testu ({EXPECTED_COMPARISONS})"
    )
    prog_duv = f"{_DUV_LIMIT:.3f}".replace(".", ",")
    assert prog_duv in tekst, f"instrukcja nie podaje progu Duv zgodnego z kodem ({prog_duv})"
    inne_progi = set(re.findall(r"\|?Duv\|?\s*(?:powyżej|≤|=|>)\s*(0,\d+)", tekst))
    assert inne_progi <= {prog_duv}, (
        f"instrukcja podaje próg Duv jako {sorted(inne_progi)}, a w kodzie jest {prog_duv}"
    )
    # Granice zakresu CCT. Czterocyfrowe liczby pisze się po polsku bez odstępu
    # („2000 K"), pięciocyfrowe z odstępem („12 500 K”) — i to zwykłym, i
    # nierozdzielającym; każdy z tych zapisów jest poprawny
    for granica in (CCT_MIN_K, CCT_MAX_K):
        bez_odstepu = str(int(granica))
        z_odstepem = f"{int(granica):,}".replace(",", " ")
        dopuszczalne = {bez_odstepu, z_odstepem, z_odstepem.replace(" ", " ")}
        assert any(zapis in tekst for zapis in dopuszczalne), (
            f"instrukcja nie podaje granicy zakresu CCT {bez_odstepu} K"
        )
    wielkosci = ", ".join(str(p) for p in FONT_SIZES_PT[:-1]) + f" i {FONT_SIZES_PT[-1]} pt"
    assert wielkosci in tekst, (
        f"instrukcja nie wymienia wielkości pisma tak, jak podaje je kod: {wielkosci}"
    )


def test_no_test_writes_into_the_real_archive() -> None:
    """Żaden test nie może zapisywać do archiwum osoby, która go uruchamia.

    Program trzyma bazę archiwum obok siebie, jeśli może tam pisać. Test
    uruchamiany z katalogu projektu trafia więc w to samo miejsce co praca
    użytkownika: po każdym przebiegu w archiwum przybywał jeden wpis o nazwie
    „wpis" — tak nazywa go zaślepka okna dialogowego. Zebrało się ich
    osiemnaście, zanim ktokolwiek to zauważył, bo żaden test nie upadał.

    Reguła jest prosta: kto woła `zapisz_w_archiwum`, musi wcześniej podstawić
    `archive_store` wskazujący na katalog tymczasowy.
    """
    winni = []
    for plik in sorted((KORZEN / "tests").glob("test_*.py")):
        tresc = plik.read_text(encoding="utf-8")
        # Samo wywołanie, nie wzmianka w opisie — inaczej ten plik zgłasza
        # sam siebie, bo nazwa metody pada w powyższym komentarzu
        if not re.search(r"\.zapisz_w_archiwum\s*\(", tresc):
            continue
        podstawia = re.search(r"\.archive_store\s*=\s*ArchiveStore\(", tresc)
        if not podstawia:
            winni.append(plik.name)
    assert not winni, (
        "te testy zapisują do prawdziwego archiwum zamiast do katalogu "
        f"tymczasowego: {', '.join(winni)}"
    )


def test_readme_lists_every_command_line_switch() -> None:
    """Tabela przełączników w README obejmuje wszystkie, które przyjmuje program.

    `--language` dojechał do wiersza poleceń po tym, jak okno umiało już robić
    raport po niemiecku, a konsola wciąż po polsku. README o nim nie wiedział
    i nic tego nie zgłosiło: żaden test nie porównywał tabeli z kodem. Teraz
    porównuje — w obie strony, bo przełącznik wycofany z programu też nie może
    zostać w dokumentacji jako działający.
    """
    from spektrometryka.cli import build_parser

    z_kodu = {
        nazwa
        for akcja in build_parser()._actions
        for nazwa in akcja.option_strings
        if nazwa.startswith("--") and nazwa != "--help"
    }
    tresc = _tresc_readme()
    # Szukam w całym tekście, nie tylko w tabeli: `--output` i `--files` stoją
    # w przykładach wywołania i są tam opisane równie dobrze. Zawężenie do
    # odwrotnych apostrofów dawało fałszywy alarm na obu.
    brak_w_readme = sorted(
        nazwa for nazwa in z_kodu
        if not re.search(re.escape(nazwa) + r"\b", tresc)
    )
    assert not brak_w_readme, (
        "program przyjmuje przełączniki, o których README nie mówi: "
        + ", ".join(brak_w_readme)
    )

    # W drugą stronę tylko tabela: tam przełącznik stoi w odwrotnych
    # apostrofach i jest obietnicą, że program go przyjmuje
    z_tabeli = set(re.findall(r"`(--[a-z][a-z-]*)", tresc))
    zmyslone = sorted(z_tabeli - z_kodu)
    assert not zmyslone, (
        "README opisuje przełączniki, których program nie przyjmuje: "
        + ", ".join(zmyslone)
    )


def test_installer_fallback_version_matches_the_package() -> None:
    r"""Zapasowy numer wersji w pliku instalatora zgadza się z numerem pakietu.

    `build_release.ps1` wstrzykuje wersję z `src/spektrometryka/__init__.py`, ale
    README opisuje też uruchomienie `iscc installer\spektrometryka.iss` wprost —
    wtedy obowiązuje numer wpisany w samym pliku `.iss`. Rozejście się tych dwóch
    liczb dałoby instalator podpisany inną wersją niż program, który instaluje,
    a to dokładnie ten rodzaj niezgodności, dla którego wersję trzyma się
    w jednym miejscu.
    """
    from spektrometryka import __version__

    iss = KORZEN / "installer" / "spektrometryka.iss"
    if not iss.exists():
        return
    tresc = iss.read_text(encoding="utf-8")
    dopasowanie = re.search(r'#define\s+MyAppVersion\s+"([^"]+)"', tresc)
    assert dopasowanie, "nie znalazłam MyAppVersion w pliku instalatora"
    assert dopasowanie.group(1) == __version__, (
        f"instalator ma zapasowo wersję {dopasowanie.group(1)}, "
        f"a pakiet {__version__}"
    )


def test_readme_quotes_the_real_ansi_bin_edges() -> None:
    """Ciąg granic klas ANSI w README zgadza się z tablicą w kodzie.

    README podaje go wprost (2580–2870–…–7042 K) jako dowód, że przedziały
    przylegają bez luk. Liczby te nie wynikają z niczego w samym README — są
    sumą i różnicą wartości środkowych i tolerancji z `_ANSI_BINS`. Gdyby ktoś
    poprawił tablicę, akapit zostałby po staremu i mówiłby nieprawdę o kodzie,
    który właśnie zmieniono.
    """
    from spektrometryka.analysis import _ANSI_BINS

    granice = [_ANSI_BINS[0][1] - _ANSI_BINS[0][2]]
    granice += [centre + tolerance for _n, centre, tolerance in _ANSI_BINS]
    z_kodu = "–".join(f"{g:.0f}" for g in granice)

    tresc = _tresc_readme()
    assert z_kodu in tresc, (
        f"README nie zawiera ciągu granic wynikającego z kodu: {z_kodu}"
    )


def test_manual_names_the_archive_file_that_the_program_really_creates() -> None:
    """Nazwa pliku bazy w instrukcji musi być tą, którą program zakłada.

    Po zmianie nazwy programu instrukcja została przy dawnej
    `spectrosoft_archive.db`, a program tworzy `spektrometryka_archive.db`.
    Czytelnik szukał pliku, którego nie ma, i nic tego nie zgłaszało. Nazwę
    biorę z kodu okna, więc kolejna zmiana nazwy od razu tu zapali.
    """
    tekst = _tekst_instrukcji()
    if tekst is None:
        print("POMINIETO - instrukcji nie ma obok programu")
        return

    zrodlo = (KORZEN / "src" / "spektrometryka" / "gui.py").read_text(encoding="utf-8")
    dopasowanie = re.search(r'"([A-Za-z0-9_]+\.db)"', zrodlo)
    assert dopasowanie, "nie znalazłem w gui.py nazwy pliku bazy archiwum"
    nazwa = dopasowanie.group(1)

    assert nazwa in tekst, f"instrukcja nie podaje nazwy pliku bazy z kodu ({nazwa})"
    inne = {x for x in re.findall(r"[A-Za-z0-9_]+\.db", tekst)} - {nazwa}
    assert not inne, f"instrukcja podaje nieistniejące pliki bazy: {sorted(inne)}"


def test_manual_only_names_switches_that_the_program_accepts() -> None:
    """Przełączniki wiersza poleceń wymienione w instrukcji muszą istnieć.

    Instrukcja wylicza je w punkcie o uruchomieniu bez okna. Wymieniony tam
    przełącznik jest obietnicą, że program go przyjmie — wycofany z kodu
    zostawiłby w dokumentacji instrukcję, która kończy się komunikatem błędu.
    Odwrotnej strony nie sprawdzam: instrukcja jest opisem, nie spisem, i nie
    musi wymieniać każdego przełącznika (tego pilnuje test od README).
    """
    from spektrometryka.cli import build_parser

    tekst = _tekst_instrukcji()
    if tekst is None:
        print("POMINIETO - instrukcji nie ma obok programu")
        return

    z_kodu = {
        nazwa
        for akcja in build_parser()._actions
        for nazwa in akcja.option_strings
        if nazwa.startswith("--")
    }
    z_instrukcji = set(re.findall(r"(--[a-z][a-z-]+)", tekst))
    zmyslone = sorted(z_instrukcji - z_kodu)
    assert not zmyslone, (
        "instrukcja opisuje przełączniki, których program nie przyjmuje: "
        + ", ".join(zmyslone)
    )


if __name__ == "__main__":
    for nazwa, funkcja in sorted(globals().items()):
        if nazwa.startswith("test_") and callable(funkcja):
            funkcja()
    print("OK - liczby w dokumentacji zgadzaja sie z kodem.")
