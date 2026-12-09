$ErrorActionPreference = "Stop"

Write-Host "[1/4] Tworze venv build..."
if (-not (Test-Path ".venv-build")) {
    py -m venv .venv-build
}

$python = ".\.venv-build\Scripts\python.exe"

Write-Host "[2/4] Instalacja zaleznosci..."
& $python -m pip install --upgrade pip
& $python -m pip install -r requirements.txt
& $python -m pip install -e .
& $python -m pip install -r requirements-build.txt

Write-Host "[3/4] Build EXE przez PyInstaller..."
& $python -m PyInstaller --clean --noconfirm spektrometryka-gui.spec

Write-Host "[4/4] Gotowe. EXE jest w folderze dist/SpektroMetryka"
