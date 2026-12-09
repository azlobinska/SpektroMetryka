"""Okno wyboru języka i ekran wczytywania.

Moduł celowo nie sięga po nic poza `tkinter` i `i18n`. Wybór języka jest
pierwszą rzeczą, którą widzi użytkownik, a do jego pokazania nie są potrzebne
ani obliczenia, ani wykresy. Trzymanie go osobno pozwala wyświetlić okno, zanim
wczytają się biblioteki liczbowe: w wersji zbudowanej jako program Windows ich
import zajmuje od dwóch do sześciu sekund, a na wolniejszym dysku wielokrotnie
dłużej. Wcześniej cały ten czas mijał przy pustym ekranie i wyglądał na
zawieszenie.
"""
from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path

from .i18n import set_language


def _sciezka_ikony() -> Path | None:
    """Plik ikony okna — szukany tam, gdzie leży przy danym sposobie uruchomienia.

    W wersji zbudowanej PyInstaller rozpakowuje dane do katalogu wskazanego
    przez `sys._MEIPASS`; przy pracy ze źródeł plik leży w `assets` obok
    katalogu `src`. Gdy go nie ma, okno zostaje z ikoną domyślną biblioteki Tk
    i nie jest to powód do przerywania pracy.
    """
    kandydaci = []
    rozpakowane = getattr(sys, "_MEIPASS", None)
    if rozpakowane:
        kandydaci.append(Path(rozpakowane) / "assets" / "app.ico")
        kandydaci.append(Path(sys.executable).parent / "assets" / "app.ico")
    kandydaci.append(Path(__file__).resolve().parents[2] / "assets" / "app.ico")
    for sciezka in kandydaci:
        if sciezka.is_file():
            return sciezka
    return None


def ustaw_identyfikator_aplikacji() -> None:
    """Mówi Windowsowi, że to osobny program, a nie okno Pythona.

    Pasek zadań grupuje okna po identyfikatorze aplikacji (AppUserModelID).
    Gdy program go nie poda, system bierze identyfikator procesu, który okno
    utworzył — przy programach pisanych w Pythonie jest nim interpreter, więc
    na pasku zadań pokazuje się ikona Pythona, choć plik wykonywalny i okno
    mają własną. Wywołanie musi pójść przed powstaniem pierwszego okna.

    Poza Windowsem funkcja nic nie robi.
    """
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "SpektroMetryka.Analiza.Widm")
    except Exception:
        pass


def ustaw_ikone(okno: tk.Misc) -> None:
    """Nadaje oknu ikonę programu. Bez niej Tk pokazuje własne piórko.

    `default=` sprawia, że ikonę dostają też okna otwierane później — archiwum,
    okno zapisu wykresu, okno skrótów — więc wystarczy wywołać to raz.
    """
    sciezka = _sciezka_ikony()
    if sciezka is None:
        return
    try:
        okno.iconbitmap(default=str(sciezka))
    except tk.TclError:
        pass

# Kolory ekranu powitalnego — te same, co na banerze okna głównego
_TLO = "#1a2a3a"
_NAPIS = "#e8f0fe"
_NAPIS_SZARY = "#aabbcc"
_PRZYCISK = "#2c3e50"
_PRZYCISK_AKTYWNY = "#3d5a70"


def _draw_flag(master: tk.Misc, code: str, w: int = 48, h: int = 32) -> tk.PhotoImage:
    """Rysuje flagę państwową jako obraz, bez sięgania po pliki zewnętrzne."""
    img = tk.PhotoImage(master=master, width=w, height=h)

    def fill(color: str, x1: int, y1: int, x2: int, y2: int) -> None:
        img.put(color, to=(x1, y1, x2, y2))

    if code == "pl":
        fill("#FFFFFF", 0, 0, w, h // 2)
        fill("#DC143C", 0, h // 2, w, h)

    elif code == "de":
        # `band`, nie `t` — ta druga nazwa należy w tym projekcie do funkcji
        # tłumaczącej i przesłonięta tutaj byłaby miną dla późniejszych zmian
        band = h // 3
        fill("#000000", 0, 0,        w, band)
        fill("#DD0000", 0, band,     w, 2 * band)
        fill("#FFCE00", 0, 2 * band, w, h)

    elif code == "en":
        cx, cy = w // 2, h // 2
        fill("#012169", 0, 0, w, h)
        # Białe skosy (St Andrew / St Patrick) — uproszczone
        for i in range(w):
            y_a = int(i * h / w)
            y_b = h - 1 - y_a
            for dy in range(-2, 3):
                if 0 <= y_a + dy < h:
                    fill("#FFFFFF", i, y_a + dy, i + 1, y_a + dy + 1)
                if 0 <= y_b + dy < h:
                    fill("#FFFFFF", i, y_b + dy, i + 1, y_b + dy + 1)
        # Krzyż św. Jerzego: biały szerszy, czerwony węższy
        fill("#FFFFFF", 0, cy - 3, w, cy + 3)
        fill("#FFFFFF", cx - 3, 0, cx + 3, h)
        fill("#C8102E", 0, cy - 2, w, cy + 2)
        fill("#C8102E", cx - 2, 0, cx + 2, h)

    return img


def ask_language() -> tk.Tk:
    """Pyta o język i zwraca okno zamienione w ekran wczytywania.

    Okno nie jest niszczone po wyborze: zostaje na ekranie z napisem
    „Wczytywanie…", żeby użytkownik miał potwierdzenie, że program pracuje,
    kiedy ładują się biblioteki. Zamyka je `close_splash` po zbudowaniu okna
    głównego.
    """
    ustaw_identyfikator_aplikacji()
    dialog = tk.Tk()
    dialog.title("SpektroMetryka — Language / Język / Sprache")
    dialog.configure(bg=_TLO)
    ustaw_ikone(dialog)

    screen_w = dialog.winfo_screenwidth()
    screen_h = dialog.winfo_screenheight()
    w = min(1240, int(screen_w * 0.9))
    h = min(820, int(screen_h * 0.9))
    dialog.geometry(f"{w}x{h}+{(screen_w - w) // 2}+{(screen_h - h) // 2}")
    dialog.minsize(860, 640)

    outer = tk.Frame(dialog, bg=_TLO)
    outer.place(relx=0.5, rely=0.5, anchor="center")

    tk.Label(outer, text="SpektroMetryka", bg=_TLO, fg=_NAPIS,
             font=("Segoe UI", 28, "bold")).pack(pady=(0, 8))
    tk.Label(outer, text="Wybierz język  /  Select language  /  Sprache wählen",
             bg=_TLO, fg=_NAPIS_SZARY, font=("Segoe UI", 11)).pack(pady=(0, 36))

    btn_frame = tk.Frame(outer, bg=_TLO)
    btn_frame.pack()

    # Obrazy muszą przeżyć wyjście z funkcji, inaczej zbierze je odśmiecacz
    dialog._flagi = []  # type: ignore[attr-defined]

    # Napis pojawia się dopiero po wyborze — do tego czasu zajmuje miejsce,
    # żeby układ nie skakał
    ladowanie = tk.Label(outer, text="", bg=_TLO, fg=_NAPIS_SZARY,
                         font=("Segoe UI", 11))

    def wybierz(kod: str) -> None:
        set_language(kod)
        for dziecko in btn_frame.winfo_children():
            dziecko.configure(state=tk.DISABLED)
        ladowanie.configure(text={
            "pl": "Wczytywanie…",
            "en": "Loading…",
            "de": "Wird geladen…",
        }[kod])
        # Podpis pod przyciskami też w wybranym języku — po wyborze angielskiego
        # czy niemieckiego „Wczytywanie" się zmieniało, a podpis zostawał polski
        podpis.configure(text="SpektroMetryka  ·  " + {
            "pl": "Analiza danych spektrofotometrycznych",
            "en": "Spectrophotometric data analysis",
            "de": "Analyse spektrophotometrischer Daten",
        }[kod])
        dialog.update_idletasks()
        dialog.quit()          # przerywa pętlę, okno zostaje widoczne

    for kod, etykieta in (("pl", "Polski"), ("en", "English"), ("de", "Deutsch")):
        flaga = _draw_flag(dialog, kod, w=48, h=32)
        dialog._flagi.append(flaga)  # type: ignore[attr-defined]
        tk.Button(
            btn_frame, text=f"  {etykieta}", image=flaga, compound="left",
            font=("Segoe UI", 13), padx=18, pady=12,
            bg=_PRZYCISK, fg=_NAPIS,
            activebackground=_PRZYCISK_AKTYWNY, activeforeground="#ffffff",
            relief="flat", cursor="hand2",
            command=lambda c=kod: wybierz(c),
        ).pack(side=tk.LEFT, padx=12)

    tk.Label(outer, text="", bg=_TLO).pack(pady=20)
    ladowanie.pack()
    podpis = tk.Label(outer, text="SpektroMetryka  ·  Analiza danych spektrofotometrycznych",
                      bg=_TLO, fg="#4a6a8a", font=("Segoe UI", 9))
    podpis.pack(pady=(12, 0))

    # Zamknięcie krzyżykiem kończy program, zamiast zostawiać go bez okna
    def zamknij() -> None:
        dialog.destroy()
        raise SystemExit(0)

    dialog.protocol("WM_DELETE_WINDOW", zamknij)
    dialog.mainloop()
    return dialog


def close_splash(dialog: tk.Tk) -> None:
    """Zamyka ekran powitalny po zbudowaniu okna głównego."""
    try:
        dialog.destroy()
    except tk.TclError:
        pass
