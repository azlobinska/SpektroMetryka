# Buduje komplet do rozdania: folder z programem, instalator i archiwum ZIP.
#
# Wszystko idzie przez spektrometryka-gui.spec i to jest tu najwazniejsze. Skrypt
# skladal kiedys exe z wiersza polecen, z pominieciem specyfikacji, i wychodzil
# z tego program bez biblioteki colour oraz bez zaplecza matplotlib do zapisu
# wykresow. Uruchamial sie i wysypywal dopiero przy zapisie wynikow, wiec przez
# chwile wygladal na dobry.
param(
    [string]$Version
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Krok([string]$tekst) { Write-Host "[release] $tekst" }

# Programy zewnetrzne (py, pip, PyInstaller, ISCC) nie przerywaja skryptu mimo
# $ErrorActionPreference = "Stop" - PowerShell pilnuje w ten sposob tylko
# wlasnych polecen. Nieudana instalacja pakietow przeszlaby dalej i program
# zbudowalby sie ze starego srodowiska, a blad ISCC konczyl sie komunikatem
# o gotowym instalatorze. Kod wyjscia sprawdzam wiec po kazdym z nich.
function Sprawdz([string]$co) {
    if ($LASTEXITCODE -ne 0) { throw "$co - zakonczone bledem (kod $LASTEXITCODE)" }
}

# Numer wersji bierze sie z kodu, nie z daty budowania. Wczesniej instalator
# dostawal date, a program zapisywal do run_info.json swoje __version__ - te
# same wyniki opisywaly wiec dwie rozne wersje i po pliku wynikowym nie dalo
# sie powiedziec, z ktorego buildu pochodzi.
if (-not $Version) {
    $plikWersji = Join-Path $PSScriptRoot "src\spektrometryka\__init__.py"
    $tekstWersji = Get-Content $plikWersji -Raw
    if ($tekstWersji -match '__version__\s*=\s*"([^"]+)"') {
        $Version = $Matches[1]
    } else {
        throw "Brak __version__ w $plikWersji"
    }
}

Krok "Wersja: $Version (zrodlo: src\spektrometryka\__init__.py)"

Krok "Sprzatam po poprzednim buildzie..."
foreach ($folder in @("build", "dist", "dist_installer")) {
    if (Test-Path $folder) { Remove-Item -Recurse -Force $folder }
}

Krok "Przygotowuje srodowisko budowania..."
if (-not (Test-Path ".venv-build")) { py -m venv .venv-build; Sprawdz "Tworzenie .venv-build" }
$python = ".\.venv-build\Scripts\python.exe"
& $python -m pip install --upgrade pip; Sprawdz "Aktualizacja pip"
& $python -m pip install -r requirements.txt; Sprawdz "Instalacja requirements.txt"
& $python -m pip install -e .; Sprawdz "Instalacja pakietu spektrometryka"
& $python -m pip install -r requirements-build.txt; Sprawdz "Instalacja requirements-build.txt"

Krok "Buduje EXE (PyInstaller, spektrometryka-gui.spec)..."
& $python -m PyInstaller --clean --noconfirm spektrometryka-gui.spec; Sprawdz "PyInstaller"
$exe = "dist\SpektroMetryka\SpektroMetryka.exe"
if (-not (Test-Path $exe)) { throw "Nie powstal $exe" }
$mb = [math]::Round((Get-Item $exe).Length / 1MB, 1)
Krok "EXE gotowy: $mb MB"
# Przy zgubionym exclude_binaries=True w specyfikacji exe niesie druga kopie
# calej paczki i rosnie do jakichs 60 MB, a program startuje kilkanascie sekund
if ($mb -gt 25) { throw "EXE ma $mb MB - to znak, ze do srodka trafila druga kopia paczki" }

# Instrukcja jedzie razem z programem. Kopiuje ja do katalogu dist, bo stamtad
# bierze pliki i instalator ([Files] Source: ..\dist\SpektroMetryka\*), i
# Compress-Archive nizej - jedna kopia obsluguje wiec obie postacie. Dopisywanie
# jej do gotowego archiwum raz uszkodzilo exe, dlatego wchodzi tutaj, przed
# pakowaniem. Zrodlem jest jedyna kopia instrukcji: ta z folderu wysylkowego,
# ktora sprawdza tests\test_docs_match_code.py.
#
# Folder wysylkowy ma w nazwie polska litere, a ten plik jest zapisany bez BOM -
# PowerShell 5.1 czyta go wtedy jako ANSI i wpisana na sztywno sciezka nie
# istnieje, a skrypt konczy sie cicho bez instrukcji w paczce. Szukam wiec pliku
# po jego nazwie, ktora jest w calosci w ASCII.
$instrukcja = Get-ChildItem (Join-Path $PSScriptRoot "..\..\..") `
    -Filter "SpektroMetryka-Instrukcja.html" -File -Recurse -Depth 1 `
    -ErrorAction SilentlyContinue | Select-Object -First 1
if ($instrukcja) {
    Copy-Item $instrukcja.FullName (Join-Path "dist\SpektroMetryka" $instrukcja.Name) -Force
    Krok "Instrukcja dolozona do katalogu programu: $($instrukcja.FullName)"
} else {
    throw "Nie ma SpektroMetryka-Instrukcja.html obok katalogu projektu - paczka bylaby bez instrukcji"
}

Krok "Buduje instalator (Inno Setup)..."
$iscc = Get-Command iscc -ErrorAction SilentlyContinue
if ($null -eq $iscc) {
    $kandydaci = @(
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
    )
    $sciezka = $kandydaci | Where-Object { Test-Path $_ } | Select-Object -First 1
} else {
    $sciezka = $iscc.Source
}
if ($sciezka) {
    & $sciezka "/DMyAppVersion=$Version" "installer\spektrometryka.iss"; Sprawdz "Inno Setup (ISCC)"
    Krok "Instalator: dist_installer\SpektroMetryka-Setup.exe"
} else {
    Krok "Nie ma ISCC.exe - instalator pominiety, sam program i tak jest gotowy."
}

Krok "Pakuje archiwum ZIP..."
if (Test-Path "SpektroMetryka-program.zip") { Remove-Item "SpektroMetryka-program.zip" -Force }
Compress-Archive -Path "dist\SpektroMetryka" -DestinationPath "SpektroMetryka-program.zip" -CompressionLevel Optimal

Krok "Gotowe:"
Get-ChildItem "dist\SpektroMetryka\SpektroMetryka.exe", "dist_installer\SpektroMetryka-Setup.exe", "SpektroMetryka-program.zip" -ErrorAction SilentlyContinue |
    ForEach-Object { Write-Host ("  {0,7:N1} MB  {1}" -f ($_.Length / 1MB), $_.Name) }
