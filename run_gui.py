"""Punkt wejścia dla wersji zbudowanej jako program Windows.

Kolejność jest tu istotna i inna niż przy uruchomieniu z wiersza poleceń.
Najpierw pytamy o język — do tego wystarcza `tkinter`, więc okno pojawia się
niemal natychmiast. Dopiero potem importujemy moduł okna głównego, co pociąga
za sobą numpy, pandas i matplotlib; w wersji spakowanej trwa to od dwóch do
sześciu sekund, a na wolniejszym dysku dłużej. Wcześniej ten czas mijał przy
pustym ekranie: program wyglądał na zawieszony, bo pierwszą rzeczą, jaką robił,
było wczytanie bibliotek potrzebnych dopiero później.

PyInstaller uruchamia wskazany plik jako `__main__`, bez pakietu nadrzędnego,
dlatego importy są tu podane pełnymi nazwami.
"""
from spektrometryka.startup import ask_language

# Okno powitalne zostaje widoczne z napisem „Wczytywanie…" na czas importu
splash = ask_language()

from spektrometryka.gui import open_main_window  # noqa: E402

raise SystemExit(open_main_window(splash))
