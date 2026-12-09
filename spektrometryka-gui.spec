# -*- mode: python ; coding: utf-8 -*-

import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules
from PyInstaller.utils.win32 import versioninfo

project_root = Path(SPECPATH)
src_path = str(project_root / "src")

block_cipher = None


def _wersja_pakietu() -> str:
    """Numer wersji z pakietu — jedyne miejsce, w którym go trzymamy.

    Właściwości pliku w Eksploratorze Windows pokazywały pustą nazwę i pustą
    wersję, bo specyfikacja nie dawała PyInstallerowi żadnych metadanych.
    Numer czytam stąd, co `build_release.ps1` i `pyproject.toml`, żeby nie
    powstało drugie miejsce, które można zapomnieć zaktualizować.
    """
    tekst = (project_root / "src" / "spektrometryka" / "__init__.py").read_text(encoding="utf-8")
    dopasowanie = re.search(r'__version__\s*=\s*"([^"]+)"', tekst)
    if dopasowanie is None:
        raise SystemExit("Nie znalazlam __version__ w src/spektrometryka/__init__.py")
    return dopasowanie.group(1)


_WERSJA = _wersja_pakietu()
# Windows wymaga czterech liczb; „1.1.0" daje (1, 1, 0, 0)
_CZWORKA = (tuple(int(czesc) for czesc in _WERSJA.split(".")) + (0, 0, 0, 0))[:4]

# 0x0415 to kod języka polskiego, 1200 (0x04B0) to strona kodowa Unicode —
# obie liczby muszą się zgadzać z identyfikatorem tabeli napisów niżej
_INFORMACJE_O_WERSJI = versioninfo.VSVersionInfo(
    ffi=versioninfo.FixedFileInfo(
        filevers=_CZWORKA,
        prodvers=_CZWORKA,
        mask=0x3F,
        flags=0x0,
        OS=0x40004,
        fileType=0x1,
        subtype=0x0,
        date=(0, 0),
    ),
    kids=[
        versioninfo.StringFileInfo([
            versioninfo.StringTable("041504B0", [
                versioninfo.StringStruct("CompanyName", "Agnieszka Żłobińska"),
                versioninfo.StringStruct(
                    "FileDescription",
                    "SpektroMetryka — analiza danych spektrometrycznych",
                ),
                versioninfo.StringStruct("FileVersion", _WERSJA),
                versioninfo.StringStruct("InternalName", "SpektroMetryka"),
                versioninfo.StringStruct("OriginalFilename", "SpektroMetryka.exe"),
                versioninfo.StringStruct("ProductName", "SpektroMetryka"),
                versioninfo.StringStruct("ProductVersion", _WERSJA),
            ]),
        ]),
        versioninfo.VarFileInfo([versioninfo.VarStruct("Translation", [0x0415, 1200])]),
    ],
)

# Biblioteka `colour` wczytywana jest leniwie: wszystkie `import colour` stoją
# wewnątrz funkcji, żeby uruchomienie okna nie czekało na tablice
# kolorymetryczne. Analiza statyczna PyInstallera takich importów nie widzi
# i pomijała pakiet w całości — zbudowany program startował poprawnie, ale
# chromatyczność, CCT, Duv, Ra i TM-30 wracały puste, bo kod traktuje brak
# biblioteki tak samo jak brak danych. `collect_all` dobiera też podmoduły,
# które sama biblioteka ładuje dynamicznie.
_colour_datas, _colour_binaries, _colour_hiddenimports = collect_all("colour")

# Z plików biblioteki wyrzucamy to, co nie bierze udziału w liczeniu: raport
# pokrycia testami (`htmlcov` — sześćset plików HTML i ponad 70 MB), przykłady
# użycia oraz same testy. Do programu trafiały w całości, a każdy z tych plików
# przedłuża pierwsze uruchomienie u odbiorcy: świeżo rozpakowaną paczkę
# antywirus sprawdza plik po pliku.
_ZBEDNE_KATALOGI = ("htmlcov", "examples", "tests")


def _bez_zbednych(pliki):
    zostaje = []
    for zrodlo, cel in pliki:
        czesci = cel.replace("\\", "/").split("/")
        if not any(katalog in czesci for katalog in _ZBEDNE_KATALOGI):
            zostaje.append((zrodlo, cel))
    return zostaje


_colour_datas = _bez_zbednych(_colour_datas)

# Backendy matplotliba wybierane są dopiero w czasie działania, na podstawie
# rozszerzenia zapisywanego pliku: PNG idzie przez `backend_agg`, SVG przez
# `backend_svg`, a raport przez `backend_pdf`. Żadnego z nich nie widać
# w kodzie jako importu, więc PyInstaller pakował wyłącznie backend okienkowy.
# Program uruchamiał się i rysował wykresy na ekranie, ale „Uruchom analizę"
# kończyło się błędem przy zapisie pierwszego pliku.
_matplotlib_backends = collect_submodules("matplotlib.backends")

a = Analysis(
    # Nie `src/spektrometryka/gui.py` — patrz komentarz w `run_gui.py`. Moduł
    # wskazany wprost jest uruchamiany bez pakietu nadrzędnego, a jego importy
    # relatywne wywracają program przy starcie.
    [str(project_root / "run_gui.py")],
    pathex=[src_path],
    binaries=_colour_binaries,
    # Plik ikony dokładany jako dane: PyInstaller wkompilowuje go w zasoby EXE,
    # ale `iconbitmap` potrzebuje go w czasie działania jako zwykłego pliku.
    datas=_colour_datas + ([(str(project_root / "assets" / "app.ico"), "assets")]
                           if (project_root / "assets" / "app.ico").is_file() else []),
    hiddenimports=[
        "matplotlib.backends.backend_tkagg",
        "matplotlib.backends._tkagg",
        "tkinter",
        "colour",
    ] + _colour_hiddenimports + _matplotlib_backends,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
# Dane Tcl/Tk, których program nie używa: tablice stref czasowych (ponad
# sześćset plików, potrzebne dopiero przy operacjach na czasie w samym Tk)
# oraz tłumaczenia komunikatów Tk — interfejs ma własne, w `i18n`. Każdy plik
# w paczce wydłuża pierwsze uruchomienie u odbiorcy, bo świeżo rozpakowany
# zbiór antywirus sprawdza plik po pliku.
#
# Tcl i Tk mają osobne katalogi danych i trzeba wymienić oba. Warunek
# sprawdzał tylko `_tcl_data`, więc tłumaczenia z `_tk_data/msgs` jechały
# w paczce dalej — osiemnaście plików, o których miało nie być mowy.
_KATALOGI_DANYCH_TK = ("_tcl_data", "_tk_data")
_TCL_ZBEDNE = ("tzdata", "msgs")


def _zbedne_dane_tk(cel: str) -> bool:
    czesci = cel.replace("\\", "/").split("/")
    return (any(katalog in czesci for katalog in _KATALOGI_DANYCH_TK)
            and any(katalog in czesci for katalog in _TCL_ZBEDNE))


a.datas = [wpis for wpis in a.datas if not _zbedne_dane_tk(wpis[0])]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    # Biblioteki i dane zostają poza plikiem wykonywalnym — dokłada je niżej
    # `COLLECT`. Bez tego trafiały w oba miejsca naraz: exe zawierało kopię
    # całej paczki i rosło do sześćdziesięciu megabajtów, mimo że te same
    # pliki leżały obok, w `_internal`. Antywirus sprawdza plik wykonywalny
    # przy każdym uruchomieniu, w tempie kilku megabajtów na sekundę, więc
    # ta kopia kosztowała większość czasu startu.
    exclude_binaries=True,
    name="SpektroMetryka",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    # Kompresja wyłączona celowo. UPX zmniejsza pliki na dysku, ale każde
    # uruchomienie zaczyna się od ich rozpakowania — przy bibliotekach
    # liczbowych to sekundy czekania za każdym razem, w zamian za miejsce,
    # którego i tak nie brakuje.
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    # Ikona brana z `assets/app.ico`, o ile ktoś ją tam położy. Wcześniej
    # ustawiał ją skrypt budujący z wiersza poleceń, ale budowanie idzie teraz
    # przez tę specyfikację i ikona przestała być brana pod uwagę — README
    # obiecywał coś, czego build już nie robił. Bez pliku zostaje domyślna
    # ikona PyInstallera.
    icon=(str(project_root / "assets" / "app.ico")
          if (project_root / "assets" / "app.ico").is_file() else None),
    # Nazwa, opis i numer wersji widoczne we właściwościach pliku
    version=_INFORMACJE_O_WERSJI,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="SpektroMetryka",
)
