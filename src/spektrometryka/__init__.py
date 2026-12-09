"""spektrometryka package."""

__all__ = ["APP_NAME", "__version__"]

# Jedyne miejsce z numerem wersji — `pyproject.toml` czyta go stąd, a raport
# i plik `run_info.json` zapisują przy każdym przebiegu
__version__ = "1.2.4"

# Nazwa programu w jednym miejscu, obok wersji. Raport podawał samą wersję
# („Wersja programu: 1.1.0"), więc po pliku PDF nie dało się poznać, z czego
# pochodzi — a po zmianie nazwy ze Spectrosoft na SpektroMetrykę stare i nowe
# wyniki różniły się wyłącznie numerem.
#
# Stąd biorą ją: strona tytułowa raportu, `run_info.json` i pasek okna. Nazwa
# nie jest tłumaczona, bo jest nazwą własną — tytuł okna składa się więc z niej
# i z tłumaczonego opisu („SpektroMetryka — Analiza danych spektralnych").
# Instalator ma ją osobno, w `installer/spektrometryka.iss`, bo buduje się go
# bez uruchamiania Pythona.
APP_NAME = "SpektroMetryka"
