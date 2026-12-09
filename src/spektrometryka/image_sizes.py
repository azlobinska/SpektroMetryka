"""Rozmiary obrazków zapisywanych do plików.

Wspólne dla okna i dla przebiegu analizy, więc bez żadnej zależności od
biblioteki okien — przebieg uruchamia się też z wiersza poleceń.

Szerokości pochodzą z arkusza A4: przy marginesach 2,5 cm zostaje 16 cm na
tekst, więc tyle ma rysunek na całą szerokość kolumny, a 7,7 cm dwa obok siebie
z odstępem. Po obróceniu strony zostaje 24 cm. Rozdzielczość 300 dpi to próg,
powyżej którego druk nie pokazuje już pikseli; na slajd wystarcza mniej, bo
ogląda się go z ekranu.

Wymiar podaję w centymetrach, bo w takich Word wstawia obrazek: plik zapisany
jako 16 cm przy 300 dpi wchodzi w dokument dokładnie na szerokość kolumny, bez
ręcznego skalowania — a skalowanie w Wordzie psuje grubości linii i pismo.
"""
from __future__ import annotations

from dataclasses import dataclass

from .i18n import get_language, t

CM_PER_INCH = 2.54


@dataclass(frozen=True, slots=True)
class ImageSize:
    """Wymiar obrazka w centymetrach i jego rozdzielczość."""

    width_cm: float
    height_cm: float
    dpi: int

    @property
    def inches(self) -> tuple[float, float]:
        return self.width_cm / CM_PER_INCH, self.height_cm / CM_PER_INCH

    @property
    def pixels(self) -> tuple[int, int]:
        width_in, height_in = self.inches
        return round(width_in * self.dpi), round(height_in * self.dpi)

    def to_dict(self) -> dict[str, float | int]:
        return {"width_cm": self.width_cm, "height_cm": self.height_cm, "dpi": self.dpi}

    @classmethod
    def from_dict(cls, data: object) -> ImageSize | None:
        """Odczyt z sesji albo wpisu archiwum. Coś niepoprawnego daje None."""
        if not isinstance(data, dict):
            return None
        try:
            size = cls(float(data["width_cm"]), float(data["height_cm"]), int(data["dpi"]))
        except (KeyError, TypeError, ValueError):
            return None
        if custom_size_problem(size.width_cm, size.height_cm, size.dpi) is not None:
            return None
        return size


# Pierwsza pozycja listy nie ma wymiarów i znaczy „bez zmian". Przy zapisie
# wykresu z okna to wykres tak, jak wygląda na ekranie, przy analizie — obrazki
# w rozmiarze, w jakim zapisywała je dotąd.
SCREEN_KEY = "export_size_screen"
STANDARD_KEY = "export_size_standard"
CUSTOM_KEY = "export_size_custom"

# Rozdzielczość zapisu „tak jak w oknie"
SCREEN_DPI = 180

PRESETS: dict[str, ImageSize] = {
    # Pełna szerokość kolumny i jej odmiana wyższa — ta druga dla wykresów
    # z podpisami próbek na osi, którym niski rysunek zabiera miejsce
    "export_size_word_full": ImageSize(16.0, 10.0, 300),
    "export_size_word_tall": ImageSize(16.0, 13.0, 300),
    "export_size_word_medium": ImageSize(12.0, 8.0, 300),
    # Kwadrat dla diagramu chromatyczności: ma proporcje 1:1 wymuszone przez
    # `set_aspect`, więc na prostokątnym rysunku połowa szerokości zostaje pusta
    "export_size_word_square": ImageSize(12.0, 12.0, 300),
    "export_size_word_half": ImageSize(7.7, 6.0, 300),
    "export_size_word_landscape": ImageSize(24.0, 14.0, 300),
    # Kolumna w publikacji dwułamowej
    "export_size_article_column": ImageSize(8.5, 6.5, 300),
    "export_size_slide_wide": ImageSize(25.4, 14.3, 200),
    "export_size_slide_classic": ImageSize(25.4, 19.0, 200),
}

# Pozycje w oknie wyboru stoją grupami według przeznaczenia, bo tak szuka ich
# ktoś, kto nie wie, jakiego rozmiaru potrzebuje
GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("export_group_document", (
        "export_size_word_full",
        "export_size_word_tall",
        "export_size_word_medium",
        "export_size_word_square",
        "export_size_word_half",
        "export_size_word_landscape",
    )),
    ("export_group_publication", ("export_size_article_column",)),
    ("export_group_presentation", ("export_size_slide_wide", "export_size_slide_classic")),
)

# Krótkie podpisy — do logu
SHORT_LABELS: dict[str, str] = {
    "export_size_screen": "export_size_screen_short",
    "export_size_standard": "export_size_standard_short",
    "export_size_word_full": "export_size_word_full_short",
    "export_size_word_tall": "export_size_word_tall_short",
    "export_size_word_medium": "export_size_word_medium_short",
    "export_size_word_square": "export_size_word_square_short",
    "export_size_word_half": "export_size_word_half_short",
    "export_size_word_landscape": "export_size_word_landscape_short",
    "export_size_article_column": "export_size_article_column_short",
    "export_size_slide_wide": "export_size_slide_wide_short",
    "export_size_slide_classic": "export_size_slide_classic_short",
}

# Granice dla rozmiaru wpisywanego ręcznie. Poniżej 2 cm z wykresu zostają same
# opisy osi, powyżej 60 cm plik przestaje być obrazkiem do dokumentu.
CUSTOM_MIN_CM, CUSTOM_MAX_CM = 2.0, 60.0
CUSTOM_MIN_DPI, CUSTOM_MAX_DPI = 72, 600

# Górna granica wielkości obrazka w pikselach. 60 cm przy 600 dpi to 14 173 px
# na bok, a taki kwadrat miałby 200 megapikseli i 800 MB w pamięci. Trzydzieści
# megapikseli starcza na wszystko, co wchodzi do dokumentu (24 cm × 14 cm przy
# 300 dpi to 4,7 Mpx), a pozwala zatrzymać pomyłkę przed zapisem.
CUSTOM_MAX_PIXELS = 30_000_000


def custom_size_problem(width_cm: float, height_cm: float, dpi: int) -> str | None:
    """Co jest nie tak z rozmiarem wpisanym ręcznie — albo None, gdy nic."""
    if not (CUSTOM_MIN_CM <= width_cm <= CUSTOM_MAX_CM
            and CUSTOM_MIN_CM <= height_cm <= CUSTOM_MAX_CM):
        return t("err_custom_size_range", min=CUSTOM_MIN_CM, max=CUSTOM_MAX_CM)
    if not (CUSTOM_MIN_DPI <= dpi <= CUSTOM_MAX_DPI):
        return t("err_custom_size_dpi", min=CUSTOM_MIN_DPI, max=CUSTOM_MAX_DPI)
    pixels = (width_cm / CM_PER_INCH * dpi) * (height_cm / CM_PER_INCH * dpi)
    if pixels > CUSTOM_MAX_PIXELS:
        return t("err_custom_size_pixels", mpx=pixels / 1e6, limit=CUSTOM_MAX_PIXELS / 1e6)
    return None


def resolve(key: str, custom: ImageSize | None) -> ImageSize | None:
    """Rozmiar dla pozycji listy. None znaczy pierwszą pozycję — bez zmian."""
    if key == CUSTOM_KEY:
        return custom
    return PRESETS.get(key)


def format_number(value: float) -> str:
    """Liczba do podpisu, z przecinkiem dziesiętnym tam, gdzie tak się pisze.

    Gotowe rozmiary mają w podpisach „7,7 cm", więc wpisany ręcznie nie może
    obok nich stać jako „7.7 cm".
    """
    text = f"{value:g}"
    return text if get_language() == "en" else text.replace(".", ",")


def describe(key: str, custom: ImageSize | None, short: bool) -> str:
    """Podpis pozycji: krótki do logu i opisu, pełny do okna wyboru.

    Pełny zaczyna się od przeznaczenia, a wymiar stoi po nim w nawiasie.
    Pierwsza wersja robiła odwrotnie — „Word — 7,7 cm" — i rozumiał to tylko
    ten, kto już wiedział, że potrzebuje 7,7 cm.
    """
    if key == CUSTOM_KEY:
        if custom is None:
            return t(CUSTOM_KEY)
        return t(
            "export_size_custom_short",
            szer=format_number(custom.width_cm), wys=format_number(custom.height_cm),
        )
    if short:
        return t(SHORT_LABELS.get(key, key))
    size = PRESETS.get(key)
    if size is None:
        return t(key)
    return t(
        "export_size_with_dims", opis=t(key),
        szer=format_number(size.width_cm), wys=format_number(size.height_cm),
    )
