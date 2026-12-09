"""Uruchomienie pakietu: `python -m spektrometryka` wywołuje wiersz poleceń.

Okno otwiera `run_gui.py` w katalogu projektu. Rozdział jest celowy:
uruchomione jako moduł narzędzie ma policzyć i wyjść, a nie otwierać okna.
"""
from .cli import main


if __name__ == "__main__":
    raise SystemExit(main())
