"""Dwie struktury danych, którymi porozumiewają się wszystkie moduły.

`SpectrumRecord` to jedno widmo: dwie kolumny liczb, jednostka, nagłówek pliku
i notatki z wczytywania. `SpectrumMetrics` to wszystko, co z niego policzono.

Stoją osobno od modułu, który je tworzy, bo widmo trafia do programu trzema
drogami — z pliku, z zapisanej sesji i z archiwum — a dalsza część programu nie
ma prawa ich rozróżniać. Każde pole wyliczane jest opcjonalne (`| None`): brak
znaczy „nie dało się policzyć", nigdy zero.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .i18n import t


@dataclass(slots=True)
class SpectrumRecord:
    """Jedno widmo tak, jak je wczytano: dwie kolumny liczb i to, co o nich wiadomo.

    `wavelength_nm` i `value` mają zawsze tę samą długość, a długość fali
    rośnie i nie ma powtórzeń — parser sortuje wiersze i uśrednia duplikaty,
    bo na tym opiera się interpolacja i całkowanie. `metadata` to nagłówek pliku wraz z notatkami z wczytywania,
    `status` — blok `;status` przyrządu. Ten sam `SpectrumRecord` powstaje
    z pliku, z zapisanej sesji i z wpisu archiwum.
    """
    file_path: Path
    sample_name: str
    unit: str
    metadata: dict[str, str]
    status: dict[str, str]
    wavelength_nm: np.ndarray
    value: np.ndarray
    # Stała, przez którą podzielono widmo przy normalizacji. Normalizacja jest
    # wyborem prezentacji, a nie korektą pomiaru, więc wielkości fotometryczne
    # (natężenie oświetlenia, całka, wartość piku) liczone są z widma sprzed
    # niej — `compute_metrics` mnoży wartości z powrotem przez ten dzielnik.
    # Pole jest robocze: nie trafia do zapisu sesji ani archiwum, bo tam
    # zapisywane są widma surowe, a przetwarzanie nakłada się po wczytaniu.
    normalization_divisor: float | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "file_path": str(self.file_path),
            "sample_name": self.sample_name,
            "unit": self.unit,
            "metadata": self.metadata,
            "status": self.status,
            "wavelength_nm": self.wavelength_nm.tolist(),
            "value": self.value.tolist(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> SpectrumRecord:
        """Widmo z danych zapisanych w sesji albo w archiwum.

        Te dane przychodzą z zewnątrz — z pliku od kogoś innego, z ZIP-a,
        z bazy, którą ktoś poprawiał ręcznie. Sprawdzam je tak, jak parser
        sprawdza plik pomiarowy: puste albo niespójne dane przechodziły dotąd
        i wywracały program dopiero przy liczeniu metryk, komunikatem numpy.
        """
        wavelength_nm = np.array(data["wavelength_nm"], dtype=float)
        value = np.array(data["value"], dtype=float)
        if (wavelength_nm.ndim != 1 or wavelength_nm.shape != value.shape
                or wavelength_nm.size < 3
                or not np.all(np.isfinite(wavelength_nm)) or not np.all(np.isfinite(value))
                or np.any(np.diff(wavelength_nm) <= 0)):
            raise ValueError(t("err_embedded_spectrum_invalid"))
        return cls(
            file_path=Path(str(data["file_path"])),
            sample_name=str(data.get("sample_name", "")),
            unit=str(data.get("unit", "")),
            metadata=dict(data.get("metadata", {})),  # type: ignore[arg-type]
            status=dict(data.get("status", {})),  # type: ignore[arg-type]
            wavelength_nm=wavelength_nm,
            value=value,
        )


@dataclass(slots=True)
class SpectrumMetrics:
    """Wszystko, co policzono z jednego widma — jeden wiersz tabeli wyników.

    Pola opcjonalne (`| None`) znaczą „nie dało się policzyć", nigdy zero.
    `cct_valid` i `rendering_valid` mówią osobno, czy wartość wolno czytać
    wprost: liczba bywa policzona, a mimo to niewiarygodna.
    """
    file_path: str
    sample_name: str
    set_name: str
    min_wavelength_nm: float
    max_wavelength_nm: float
    peak_wavelength_nm: float
    peak_value: float
    integrated_value: float          # [mW/m²] — irradiance całkowita
    fwhm_nm: float | None            # [nm] — szerokość w połowie wysokości (z interpolacją)
    chroma_x: float | None           # CIE 1931 x
    chroma_y: float | None           # CIE 1931 y
    chroma_valid: bool
    cct_K: float | None              # Correlated Color Temperature [K] (Ohno 2013)
    # False, gdy temperatura barwowa nie opisuje barwy źródła: poza zakresem,
    # w którym ją podajemy, albo przy zbyt dużym odchyleniu Duv od krzywej
    # Plancka (tak odpadają źródła nasycone)
    cct_valid: bool
    illuminance_lux: float | None    # Natężenie oświetlenia [lx = lm/m²] = ∫ SPD·V(λ) dλ × 683
    dominant_wavelength_nm: float | None  # Dominująca długość fali [nm]
    purity: float | None             # Czystość wzbudzenia [0–1]
    duv: float | None = None         # Odległość od krzywej Plancka (Ohno 2013); + nad, − pod
    cri_ra: float | None = None      # Ogólny wskaźnik oddawania barw Ra (CIE 13.3)
    # Oddawanie nasyconej czerwieni. Ra uśrednia osiem barw pastelowych i słabo
    # reaguje na niedobór czerwieni, typowy dla białych diod — R9 pokazuje go wprost.
    cri_r9: float | None = None
    tm30_rf: float | None = None     # Wierność oddawania barw Rf (ANSI/IES TM-30-18)
    tm30_rg: float | None = None     # Nasycenie barw Rg (TM-30-18); 100 = jak wzorzec
    centroid_wavelength_nm: float | None = None  # Środek ciężkości widma [nm]
    cie1976_u: float | None = None   # CIE 1976 UCS u'
    cie1976_v: float | None = None   # CIE 1976 UCS v'
    # Irradiancja ujemna jest fizycznie niemożliwa — świadczy o przesunięciu zera
    # detektora. Zaniża całkowanie, więc wpływa na natężenie oświetlenia i centroid.
    min_value: float | None = None       # Najmniejsza wartość widma
    negative_share: float | None = None  # Udział próbek poniżej zera [0–1]
    # Ile całka widmowa traci przez część ujemną: ∫max(−S,0)dλ / ∫S dλ. Sam udział
    # próbek poniżej zera nie mówi, czy przesunięcie w ogóle szkodzi — odczyty
    # ujemne leżą poza pasmem emisji, gdzie są bliskie zeru. W danych pomiarowych
    # 25% ujemnych punktów odpowiadało zaniżeniu o 1,9%, a 34% — o 6,4%; najwyżej
    # zeszło 36,6% punktów i 10,26% całki. Obie wielkości trzeba czytać razem.
    negative_area_ratio: float | None = None
    # Wskaźniki szczegółowe CIE 13.3. Ra jest średnią z R1–R8 i przez to ukrywa
    # wąskie braki widma: dioda może mieć Ra powyżej 95 przy R12 poniżej 85.
    # R15 (odcień skóry) nie należy do podstawowego zestawu normy.
    cri_r1: float | None = None
    cri_r2: float | None = None
    cri_r3: float | None = None
    cri_r4: float | None = None
    cri_r5: float | None = None
    cri_r6: float | None = None
    cri_r7: float | None = None
    cri_r8: float | None = None
    cri_r10: float | None = None
    cri_r11: float | None = None
    cri_r12: float | None = None
    cri_r13: float | None = None
    cri_r14: float | None = None
    # Klasyfikacja wg ANSI C78.377: nominalna temperatura barwowa klasy oraz
    # informacja, czy próbka mieści się w jej tolerancji i w pasie |Duv| ≤ 0,006
    ansi_nominal_cct_K: int | None = None
    ansi_compliant: bool = False
    scotopic_lux: float | None = None    # Natężenie skotopowe [lm/m²]
    # Stosunek skotopowo-fotopowy — o ile lepiej źródło oświetla przy niskiej
    # luminancji, gdy widzenie przechodzi na pręciki (oświetlenie drogowe)
    scotopic_photopic_ratio: float | None = None
    # Skuteczność świetlna promieniowania [lm/W]: ile lumenów daje wat
    # promieniowania o tym kształcie widma. Cecha samego widma, niezależna od
    # tego, jak mocno źródło świeciło przy pomiarze — dlatego porównywalna
    # między próbkami zmierzonymi przy różnych prądach. Pokazuje kompromis,
    # wokół którego projektuje się białe diody: szersze widmo lepiej oddaje
    # barwy, ale mniej jego mocy trafia tam, gdzie oko jest czułe.
    luminous_efficacy_lm_per_w: float | None = None
    # Korekty wprowadzone przy odczycie pliku i przygotowaniu danych: zamiana
    # kolumn, pominięte wiersze, uśrednione duplikaty, przeliczenie jednostek,
    # zawężenie wspólnej siatki. Wynik policzony z poprawionych danych trzeba
    # czytać razem z informacją, co w nich poprawiono.
    parser_notes: str | None = None
    # Warunki pomiaru odczytane z nagłówka pliku — patrz `conditions`. Nie
    # wchodzą do żadnego wzoru; stoją obok wyników, żeby dało się sprawdzić,
    # czy rozrzut w partii nie pochodzi z okoliczności pomiaru. Każde z pól
    # jest puste, gdy nagłówek danej wielkości nie podał.
    measured_at: str | None = None            # moment pomiaru (ISO 8601)
    device_type: str | None = None            # model przyrządu
    device_serial: str | None = None          # numer seryjny przyrządu
    calibrated_at: str | None = None          # data ostatniej kalibracji
    calibration_age_days: int | None = None   # ile dni przed pomiarem kalibrowano
    detector_temperature_C: float | None = None
    integration_time_s: float | None = None
    signal_level_pct: float | None = None     # wypełnienie zakresu przetwornika
    # Ile odczytów przyrząd uśrednił w jednym pomiarze. Wpływa na poziom szumu,
    # więc zestawienie widma uśrednionego z pojedynczym obarczone jest różnicą,
    # której z samego widma nie widać.
    repeat_count: int | None = None

    @property
    def rendering_valid(self) -> bool:
        """Czy wskaźniki oddawania barw (Ra, R₉, Rf, Rg) opisują to źródło.

        Wszystkie cztery porównują źródło ze wzorcem dobranym po jego
        temperaturze barwowej: CIE 13.3 z promiennikiem Plancka albo
        iluminantem dziennym, TM-30 z mieszanką obu. Gdy temperatura barwowa
        nie opisuje barwy źródła, takiego wzorca nie ma i liczby przestają
        cokolwiek znaczyć — dla nasyconej czerwieni wychodzi Ra = −40, a TM-30
        uśrednia wtedy puste przedziały odcieni. Warunek jest więc dokładnie
        ten sam co przy temperaturze barwowej.

        Nie jest polem, tylko właściwością, żeby nie dokładać kolumny do
        eksportów — `asdict` bierze same pola.
        """
        return self.cct_valid
