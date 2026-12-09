# SpektroMetryka

Narzędzie do automatycznego przetwarzania i archiwizacji pomiarów
spektrofotometrycznych. Wczytuje pliki TXT eksportowane ze spektrofotometru,
wylicza parametry fotometryczne i kolorymetryczne, porównuje próbki między sobą
i składa raport gotowy do dokumentacji.

Dostępne jako okno aplikacji oraz jako polecenie wiersza poleceń.

## Co liczy

**Fotometria i widmo**

- długość fali i wartość maksimum,
- szerokość połówkowa FWHM wyznaczana z interpolacją zboczy,
- całka widmowa oraz natężenie oświetlenia [lx],
- natężenie skotopowe oraz stosunek skotopowo-fotopowy S/P,
- skuteczność świetlna promieniowania [lm/W],
- długość fali centroidu.

**Barwa**

- współrzędne chromatyczności CIE 1931 x, y oraz CIE 1976 u', v',
- temperatura barwowa CCT metodą Ohno (2013) w przestrzeni CIE 1960 uv,
  wraz z oceną, czy w ogóle opisuje ona barwę źródła,
- odległość od krzywej Plancka Duv (Ohno 2013) ze znakiem,
- długość fali dominującej i czystość wzbudzenia względem iluminantu
  równoenergetycznego E.

**Oddawanie barw**

- wskaźnik ogólny Ra oraz wskaźniki szczegółowe R1–R14 wg CIE 13.3,
- wskaźniki wierności Rf i nasycenia Rg wg ANSI/IES TM-30-18.

**Ocena zgodności**

- przypisanie próbki do nominalnej klasy barwy wg ANSI C78.377 oraz
  rozstrzygnięcie, czy mieści się w jej tolerancji i w pasie |Duv| ≤ 0,006.

**Porównanie próbek**

- kąt spektralny SAM, błędy RMSE, MAE i NRMSE, różnice parametrów dla każdej
  pary,
- współczynnik korelacji liniowej Pearsona między wartościami obu widm,
  liczony punkt po punkcie na wspólnej siatce długości fali, w części wspólnej
  zakresów obu pomiarów,
- macierz odległości między wszystkimi widmami.

Miary liczone z przebiegu widm — SAM, RMSE, MAE, NRMSE i korelacja — biorą widma
po przetworzeniu, a więc w tej postaci, w jakiej są porównywane; po włączeniu
normalizacji RMSE i MAE są więc w jednostce znormalizowanej. Różnice parametrów
(Δ CCT, Δ natężenia oświetlenia, Δ piku, Δ barwy) pochodzą natomiast z metryk,
czyli z wielkości w skali pomiaru.

Kąt SAM liczony jest z odczytami ujemnymi zastąpionymi zerem: wartość ujemna
poza pasmem emisji to błąd zera przyrządu, a nie światło, a sama miara
jest zdefiniowana dla wektorów nieujemnych. Nie jest to kosmetyka — na 1485
parach z tych pomiarów zerowanie zmienia kąt średnio o 0,52°, a w skrajnym
przypadku o 4,5°, przy progach werdyktów 1°, 3° i 5°. Kto przeliczy kąt wprost
z kolumn pliku, bez zerowania, dostanie więc inną liczbę niż program.

Miarą wiodącą jest SAM, bo zależy wyłącznie od kształtu widma. Korelacja jest
miarą pomocniczą i nie wolno czytać jej jako procentu podobieństwa: na 360
parach z czterech zestawów pomiarowych przyjmuje wartości od 0,726 do 0,9999
przy medianie 0,957, podczas gdy SAM rozkłada te same pary od 0,32° do 31,7°.
Pary różniące się o ponad 10° osiągają korelację do 0,975 — wysoka wartość nie
dowodzi więc podobieństwa, natomiast niska (poniżej mniej więcej 0,9) wskazuje
na różnicę, której nie da się wytłumaczyć samym poziomem sygnału.

Skuteczność świetlna promieniowania (lm/W) to strumień świetlny przypadający na
wat mocy promieniowania: 683 · ∫S(λ)·V(λ)dλ ⁄ ∫|S(λ)|dλ. Opisuje **kształt
widma**, a nie to, jak mocno źródło świeciło podczas pomiaru — ta sama oprawa
zmierzona przy prądzie 0480 i 0960 daje 300,3 i 300,7 lm/W, choć natężenie
oświetlenia różni się dwukrotnie. Maksimum teoretyczne, 683 lm/W, osiąga tylko
światło jednobarwne 555 nm; promiennik Plancka 2700 K daje 148 lm/W, a białe
diody z tych pomiarów 270–321 lm/W (55 próbek). Wszystkie te liczby dotyczą
zakresu, który zapisał przyrząd — tutaj 339–780 nm — ponieważ mianownik całkuje
całą zarejestrowaną moc. Dla promiennika Plancka ma to znaczenie zasadnicze: ten
sam wzór policzony dla całego jego widma, razem z podczerwienią, daje dla 2700 K
około 12 lm/W. Nie jest to ta sama liczba co podawana w tablicach skuteczność
żarówki (około 15 lm/W) — tamta liczy lumeny na wat mocy *elektrycznej*, więc
obejmuje także straty samego włókna. Sprawdzianem metody jest natomiast
maksimum skuteczności promieniowania ciała doskonale czarnego: literatura podaje
96,1 lm/W przy 6640 K, a ten program liczy 95,4 lm/W przy 6620 K. Przy białych diodach różnica jest
niewielka, bo prawie cała ich moc mieści się w zakresie widzialnym — i dlatego
zestawienie tych liczb obok siebie ma sens tylko przy jednakowym zakresie.
Wielkość pokazuje kompromis, wokół którego projektuje się białe diody: szersze
widmo lepiej oddaje barwy, ale większa część jego mocy przypada tam, gdzie oko
jest mało czułe. Mianownik liczony jest z modułu — z tego samego powodu co przy
normalizacji do pola.

**Warunki pomiaru**

Wszystkie wielkości powyżej powstają wyłącznie z dwóch kolumn tabeli — długości
fali i wartości. Blok `;status` na początku pliku nie wchodzi do żadnego wzoru,
ale rozstrzyga o czymś, czego z samego widma nie widać: czy pomiary wolno
porównywać ze sobą. Program odczytuje z niego datę pomiaru, model i numer
seryjny przyrządu, temperaturę detektora, czas integracji, wypełnienie zakresu
przetwornika oraz datę ostatniej kalibracji, a następnie zgłasza:

- pomiary wykonane różnymi przyrządami albo na różnych kalibracjach — zmiana
  kalibracji przesuwa skalę bezwzględną, więc wartości fotometryczne między
  takimi grupami nie są wprost porównywalne,
- rozstęp temperatury detektora powyżej 5 °C, kalibrację starszą niż rok
  i zestawy rozciągnięte na więcej niż 30 dni,
- pomiary wykorzystujące poniżej 10% albo powyżej 95% zakresu przetwornika,
- wyraźną zależność między warunkami a wynikami (|r| ≥ 0,7 przy co najmniej
  ośmiu próbkach) — jako wskazanie, co sprawdzić, nie jako dowód przyczyny.
  Zestawiane są cztery warunki (temperatura detektora, czas integracji, wiek
  kalibracji, wypełnienie zakresu) z czterema wynikami: temperaturą barwową,
  położeniem piku, Duv i Ra. Natężenie oświetlenia i całka widmowa są z tego
  zestawienia celowo wyłączone — czas integracji dobiera się właśnie do
  jasności źródła, więc ich zależność jest odwrotna do badanej i niczego
  nie tłumaczy.

Zestaw pól zależy od modelu przyrządu i wersji jego oprogramowania, dlatego
każda z tych wielkości jest opcjonalna. Brak pola oznacza „nie wiadomo", nigdy
zero: wniosek, którego nie da się wyciągnąć, zostaje niewyciągnięty, a analiza
widma przebiega bez zmian. Dla plików bez bloku `;status` odpowiednie strony
raportu i karta w oknie po prostu nie powstają.

## Wyniki analizy

W folderze wynikowym powstają:

| Plik | Zawartość |
| --- | --- |
| `summary_metrics.csv` / `.json` | wszystkie wyliczone parametry próbek oraz warunki pomiaru odczytane z nagłówka |
| `summary_sets.csv` / `.json` | średnia, odchylenie standardowe i liczba wartości metryk w każdym folderze |
| `spectra_matrix.csv` / `.json` | widma na wspólnej siatce długości fali |
| `status_metadata.csv` / `.json` | pola statusu odczytane z nagłówków plików |
| `comparison_pairwise_deltas.csv` / `.json` | różnice dla każdej pary próbek |
| `comparison_distance_matrix_sam.csv` | macierz kąta spektralnego |
| `comparison_vs_reference.csv` | różnice względem wzorca — tylko gdy go wskazano |
| `parse_errors.csv` | pliki odrzucone przy wczytywaniu — tylko gdy jakieś odpadły |
| `run_info.json` | nazwa i wersja programu, data oraz ustawienia przebiegu |
| `spectra_overlay.png` / `.svg` | wszystkie widma na jednym wykresie |
| `set_mean_spectra.png` / `.svg` | widma średnie w podziale na foldery |
| `cie1931_xy.png` / `.svg` | położenie próbek na diagramie chromatyczności |
| `raport_spektrometr.pdf` | raport zbiorczy z tabelami i wykresami |

Jedna wielkość ma w plikach inną jednostkę niż w oknie: **czystość wzbudzenia**
zapisywana jest jako ułamek (kolumna `purity`, zakres 0–1), a w tabelach okna
i w raporcie pokazywana w procentach, z nagłówkiem „Czystość [%]". Ta sama
próbka ma więc w CSV `0,0742`, a na ekranie `7,4`. Ułamek jest postacią
kanoniczną — tak podaje tę wielkość definicja CIE i tak liczone są tolerancje
w walidacji. Pozostałe kolumny mają jednostkę w nazwie (`illuminance_lux`,
`peak_wavelength_nm`, `cct_K`, `fwhm_nm`) i w oknie są w tej samej skali.

Nazwy plików są stałe, żeby dało się je czytać skryptami. Nazwę i wersję
programu, którym je wytworzono, zapisuje `run_info.json` (pola `app_name`
i `app_version`) oraz strona tytułowa raportu.

Folder wynikowy nie jest czyszczony przed przebiegiem. Plik, którego dany
przebieg nie wytworzył — na przykład `comparison_vs_reference.csv` sprzed
wskazania wzorca — zostaje na dysku z poprzedniego razu i wygląda jak część
świeżego wyniku. Program wypisuje wtedy jego nazwę w dzienniku, rozpoznając
tylko własne nazwy plików wynikowych (`comparison_vs_reference.csv`,
`parse_errors.csv`, wykresy, raport i pozostałe z tabeli wyżej). Niczego nie
usuwa: wynik cudzej pracy w tym folderze nie jest jego do kasowania.

## Instalacja

W folderze z programem (tym, w którym leży `pyproject.toml`):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -e .
```

## Uruchomienie okna aplikacji

```powershell
spektrometryka-gui
```

Bez instalacji pakietu:

```powershell
.venv\Scripts\pythonw.exe -m spektrometryka.gui
```

Program pyta o język przy każdym uruchomieniu — dostępne są polski, angielski
i niemiecki. Wybór nie jest zapamiętywany celowo: to samo okno służy jako ekran
powitalny i zostaje na wierzchu z napisem „Wczytywanie…", dopóki ładują się
numpy, pandas i matplotlib. W wersji spakowanej trwa to od dwóch do sześciu
sekund, a bez tego okna program wyglądałby w tym czasie na zawieszony.

### Praca z oknem

Górny pasek służy do wczytywania danych: pojedynczych plików, całego folderu,
wpisu z archiwum albo zapisanej wcześniej sesji.

Panel po lewej ma trzy zakładki. **Lista** pokazuje wczytane pliki oraz te
wybrane do analizy. Klik w nazwę wyświetla podgląd. Przy prawym brzegu każdego
wpisu stoi znak do kliknięcia: na liście wczytanych **+** dodaje plik do
wybranych, a plik już wybrany ma zieloną nazwę i haczyk ✓, którego kliknięcie
zdejmuje go z wybranych. Na liście wybranych nazwy też są zielone, a ✕ usuwa
wpis. Pod
kursorem znak pokazuje, co się stanie po kliknięciu. Dawne sposoby działają
nadal: dwuklik na liście wczytanych i klawisz Delete na liście wybranych.
**Miniatury** pokazują pierwsze dwanaście widm jako małe wykresy. Klik
w miniaturę wybranego widma podświetla je na wykresie (drugi klik zdejmuje
podświetlenie), a wybór zmieniają przyciski **Wybierz** i **Usuń**. **Ustawienia**
zawierają typ i skalę wykresu, zakresy osi, kroki przetwarzania oraz styl
poszczególnych widm.

Ustawienia widoku obowiązują wszędzie tam, gdzie mają co opisywać. Siatka,
paleta, krój i wielkość pisma oraz kolor tła działają na **każdym**
wykresie bez wyjątku — w podglądzie, na miniaturach, w **Analizie**, na
macierzy odległości w **Porównaniu** i na wykresie **Mieszania**, a także na
obrazkach z **Eksportuj PNG**, na wykresach zapisywanych przez **Uruchom
analizę** i na ich kopiach w raporcie PDF. Na macierzy odległości siatka nie
ma czego rysować: barwne kwadraty wypełniają całe pole wykresu.

Tryb focus, czyli przygaszenie pozostałych widm, obejmuje podgląd oraz te
wykresy **Analizy**, na których widma leżą jedno na drugim. Na miniaturach
wyróżnione widmo i tak widać po ramce i kolorze nazwy, a na macierzy
odległości i na wykresie **Mieszania** nie ma czego przygaszać: każde widmo
ma tam własne miejsce, a nie wspólny układ współrzędnych.

Skala i zakres osi oraz tło w barwach widma dotyczą wykresów, na których oś
pozioma jest długością fali: podglądu, widoków „Nałożenie widm", „Widma
znormalizowane" i „Widmo średnie ± std" oraz wykresu **Mieszania** (tło także
diagramu chromatyczności, który tym samym przełącznikiem wypełnia wnętrze
podkowy barwami). Na wykresach parametrów oś pozioma jest numerem próbki, więc
te ustawienia nie mają tam zastosowania; przełącznik tła jest wtedy wyszarzony.
Skala logarytmiczna wymaga dodatnich wartości w całym zakresie — przy ujemnym
szumie poza pasmem emisji program zostaje przy skali liniowej i odnotowuje to
w dzienniku.

Typ wykresu (liniowy albo punktowy) obejmuje te same widoki **z wyjątkiem
Mieszania**. Tam rodzaj linii niesie treść — składniki są kreskowane, mieszanka
gruba ciągła, a wskazany pomiar kropkowany — więc zamiana na punkty zatarłaby,
która krzywa jest którą.

Skala, zakres osi i typ wykresu zostają natomiast w oknie. Trzy wykresy, które
zapisuje **Uruchom analizę** (`spectra_overlay`, `set_mean_spectra`,
`cie1931_xy`), powstają zawsze w skali liniowej, na całym zakresie wczytanych
danych i liniami — tak samo przy każdym przebiegu, niezależnie od tego, jak w
danej chwili ustawiony jest podgląd. Przygaszenie pozostałych widm (tryb focus)
też ich nie dotyczy. Rysunek dokładnie taki jak na ekranie — z wybraną skalą,
zakresem osi, rodzajem serii i przygaszeniem — daje przycisk **Eksportuj PNG**
w zakładce **Analiza**: ten obrazek rysuje ten sam kod co widok w oknie.

Przełącznik **Auto odświeżanie** dotyczy rysunków, nie stanu programu. Przy
wyłączonym podgląd i karta Analiza czekają na przycisk **Odśwież wykres** —
przy kilkudziesięciu widmach każde przerysowanie trwa kilka sekund. Lista
wybranych, pasek stanu, miniatury, zakładka Styl oraz otwarte karty Porównanie
i Mieszanie nadążają za wyborem zawsze, niezależnie od tego przełącznika: mają
mówić, z czym program pracuje w tej chwili, a nie co było rysowane ostatnio.

Panel po prawej ma cztery zakładki. **Podgląd** rysuje wybrane widma.
Kolor widma wynika z kolejności wczytania, więc nie zmienia się, gdy inne widma
są dodawane do wybranych albo z nich usuwane — i jest ten sam w zakładce
**Analiza** oraz w zakładce **Styl**. Gdy legenda przy kilkudziesięciu widmach
zasłoniłaby wykres, zostaje ukryta, a napis na wykresie podpowiada, że widmo
wyróżnia się wtedy kliknięciem pliku na liście.

Pod wykresem jest pasek narzędzi z podpowiedziami w języku programu. Lupa
powiększa prostokąt zaznaczony lewym przyciskiem myszy, a prostokąt zaznaczony
prawym przyciskiem oddala. Domek wraca do widoku początkowego, strzałki cofają
i ponawiają kolejne powiększenia. Zakładka **Styl** pokazuje tylko widma
wybrane do wykresu.

W zakładce **Ustawienia** pola **Czcionka** i **Wielkość czcionki** działają jak
w edytorze tekstu. Do wyboru jest domyślny krój DejaVu Sans oraz Arial, Calibri,
Cambria, Garamond, Georgia, Palatino Linotype i Times New Roman — te z nich,
które są zainstalowane w systemie — w jednej z wielkości 8, 9, 10, 11, 12 lub 14 pt. Przy 10 pt opisy
osi mają około 10 pt, tytuł jest nieco większy, a legenda mniejsza; inna wielkość
zmienia wszystkie napisy w tej samej proporcji. Czcionka obejmuje wszystkie
wykresy w oknie, obrazki zapisywane z zakładek **Analiza** i **Mieszanie** oraz
wykresy zapisywane przez **Uruchom analizę**, a legendy i podpisy dopasowują się
do niej. Raport PDF dostaje ten sam krój, ale zachowuje swój układ i wykresy
w wielkości 10 pt. Znaki, których wybrany krój nie ma (na przykład strzałkę),
program bierze z DejaVu Sans. W trakcie analizy pole kroju jest wyszarzone, bo
analiza rysuje nim swoje pliki. Wybór zapisuje się w sesji; sesja z krojem,
którego na danym komputerze nie ma, zostawia obecny i zapisuje o tym uwagę w logu.

Pole **Paleta kolorów** zmienia barwy wszystkich wykresów naraz — w oknie, na
zapisywanych obrazkach, na wykresach zapisywanych przez **Uruchom analizę**
i w raporcie PDF. **Kolorowa** to dotychczasowe barwy. **Czarno-biała do druku**
rysuje widma trzema odcieniami szarości i czterema rodzajami linii (dwanaście
rozróżnialnych serii), średnią grubą czarną linią z długimi kreskami, punkty
próbek różnymi znacznikami, słupki Ra na szaro, a R9 na biało z kreskowaniem;
romby FWHM są białe z czarnym obrysem, a diagram CIE i macierz kąta spektralnego
— w odcieniach szarości. **Bezpieczna dla daltonistów** bierze siedem barw Okabe
i Ito, rozróżnialnych przy każdym rodzaju zaburzeń widzenia barw (bez żółtej,
która na białym tle prawie ginie); przy więcej niż siedmiu widmach barwy wracają
z innym rodzajem linii. Kolor ustawiony ręcznie w zakładce **Styl** ma pierwszeństwo
przed paletą, a pas barw widmowych i barwne wypełnienie diagramu CIE, jeśli są
włączone, zostają barwne. Wybór zapisuje się w sesji i w `run_info.json`.

Przy zapisie wykresu okno wyboru rozmiaru ma po prawej pola z tytułami wykresów
i wyglądem obrazka. Tytuł można zmienić albo wyczyścić, żeby obrazek wyszedł bez
tytułu. Wygląd to położenie legendy (na wykresie, pod wykresem albo bez legendy),
siatka, liczby przy słupkach, rombach i pikach, przezroczyste tło (np. do slajdów
z kolorowym tłem) oraz czcionka obrazka. Czcionka na starcie jest taka jak
w ustawieniach. Inna, wybrana w tym oknie, dotyczy tylko zapisywanych obrazków
i zostaje zaznaczona przy następnym zapisie; wybranie z powrotem czcionki
z ustawień znowu wiąże obrazki z ustawieniami. Obrazek „tak jak w oknie" z inną
czcionką rysuje się od nowa w wymiarach wykresu z okna. Wykres w oknie się nie
zmienia, a wygląd obrazka okno pamięta do zamknięcia programu.

**Analiza** daje osiem widoków: nałożenie widm, widma znormalizowane, widmo
średnie z odchyleniem, diagram chromatyczności, natężenie oświetlenia
z temperaturą barwową, wierność i nasycenie barw wg TM-30 (Rf–Rg), wskaźniki
oddawania barw Ra i R9 obok siebie oraz całkę z szerokością połówkową.
**Porównanie** pokazuje macierz kąta spektralnego, tabelę metryk,
różnice par, statystykę zestawów oraz — gdy nagłówki plików o nich mówią —
warunki pomiaru wraz z oceną porównywalności zestawu. Tabela metryk ma obok
piku, całki, FWHM, natężenia oświetlenia i CCT także Duv, klasę ANSI C78.377,
Ra, R9, Rf, Rg, S/P i skuteczność świetlną promieniowania — dla białych diod to
najważniejsze liczby — a dominująca długość fali i czystość zostają dla diod
barwnych. Różnice par i odchylenia od
wzorca podają różnicę barwy także w Δu′v′ (CIE 1976), bo w technice
oświetleniowej wyraża się ją właśnie w tym układzie; w raporcie PDF Δu′v′
zastępuje Δxy, a w plikach CSV są obie. Karta **Zestawy** pokazuje dla każdego
folderu liczbę pomiarów oraz średnią ± odchylenie standardowe z próby (n − 1)
natężenia oświetlenia, całki, CCT, Duv, piku, FWHM, Ra, R9, Rf, Rg oraz
skuteczności świetlnej promieniowania. CCT
oraz wskaźniki oddawania barw liczone są tylko z próbek, dla których temperatura
barwowa ma sens — tych samych, które w tabelach stoją bez gwiazdki — a przy
jednym pomiarze stoi sama wartość. **Eksportuj zestawy (CSV)** zapisuje tę
statystykę razem z liczbą wartości każdej wielkości, a raport PDF dostaje ją na
dwóch stronach, gdy któryś folder ma więcej niż jeden pomiar. Otwarta zakładka odświeża się sama przy zmianie
wyboru widm i zostaje na oglądanej karcie. Macierz dopasowuje się do miejsca
w oknie: gdy pochylone nazwy pod kolumnami się nie mieszczą, kolumny dostają
numery, a przy wierszach stoi „numer. nazwa"; wartości są wpisane w komórki tylko
wtedy, gdy da się je odczytać (dokładne liczby zawsze są w tabeli różnic par).
Na karcie warunków pomiaru opis (razem z podpowiedzią w pierwszym wierszu) ma
własny pasek przewijania, żeby przy niskim oknie zostało miejsce na tabelę.
Kolumny wszystkich tabel dostają szerokość zmierzoną na nagłówku i treści, czcionką
okna — także przy powiększonym skalowaniu ekranu nic nie jest ucięte, a tabelę,
która się nie mieści, przewija się w poziomie. Opis nad kartami zawija się, gdy
nazwy dwóch najbardziej różnych widm nie mieszczą się w jednym wierszu.

Na wykresach z drugą osią (natężenie z CCT, całka z FWHM) wartości nad słupkami,
romby i legenda omijają się nawzajem, a legenda nie staje na wierzchołkach słupków —
gdy przy dużej czcionce w niskim panelu nie ma dla niej takiego miejsca, wykres
zostaje bez legendy.
Podpis rombu stoi tuż nad nim albo tuż pod nim — gdy tam nie ma miejsca, znika,
a wartość da się odczytać z prawej skali. Wykres całki i FWHM pokazuje wszystkie
próbki.

Podpisy osi poziomej dopasowują się do szerokości w ustalonej kolejności: najpierw
odpada przedrostek i końcówka wspólne dla wszystkich nazw, potem — gdy pochylone
nazwy nadal się nie mieszczą — podpisy ustawiane są pionowo, bo pionowy napis
zajmuje w poziomie tyle, co wysokość wiersza. Dopiero dalej idzie skracanie
wielokropkiem, a na końcu przerzedzanie co drugi lub co trzeci słupek. Obrót
wyprzedza skracanie celowo: `Oprawa-30-0480` i `Oprawa-30-0960` przycięte
do siedmiu znaków są nie do odróżnienia. Na ciasnym wykresie w oknie obrotu nie
ma — tam brakuje miejsca w pionie — więc zostaje skracanie.

Próbki są wszędzie podpisane tak samo: nazwą pliku z listy, a gdy dwa pliki
w różnych folderach mają tę samą nazwę — z dopisanym folderem („partia_A/pomiar").
Dotyczy to wykresów w oknie, tabel Porównania, raportu PDF i wykresów zapisywanych
przez analizę; nazwa z nagłówka pomiaru zostaje w `summary_metrics.csv`. Nazwy
skracane pod osią zostają od siebie różne — gdy obcięcie końca dałoby wszystkim
to samo „m2024-…", program zostawia początek z końcówką („m2…120921"). Po
ostatecznym ułożeniu wykresu program sprawdza jeszcze, czy opis osi, tytuł
i podpisy mieszczą się w rysunku, i w razie potrzeby skraca opis do jednostki,
zmniejsza tytuł albo przerzedza podpisy.

Widoki z zakładki **Analiza** a pliki z przebiegu to nie to samo. Do folderu
wynikowego trafiają trzy wykresy: `spectra_overlay` odpowiada „Nałożeniu widm",
`cie1931_xy` odpowiada „Chromatyczności CIE 1931" (oba rysowane z tych samych
danych i tych samych ustawień przetwarzania), a `set_mean_spectra` pokazuje
widmo średnie osobno dla każdego folderu i w oknie nie ma odpowiednika.
Pozostałe sześć widoków służy oglądaniu — liczby, na których się opierają,
zapisuje `summary_metrics.csv` i tabele w raporcie PDF. Każdy widok z okna
można zapisać osobno przyciskiem **Eksportuj PNG** nad wykresem.

Po kliknięciu **Eksportuj PNG** program najpierw pyta o rozmiar obrazka, a dopiero
potem o miejsce zapisu. Pozycje w tym oknie są pogrupowane według przeznaczenia —
tak, żeby rozmiar dało się wybrać bez wiedzy, ile ma mieć centymetrów — a wymiar
stoi przy każdej w nawiasie, po jej opisie. Okno pamięta ostatni wybór.

| Grupa | Pozycja | Wymiar | dpi |
| --- | --- | --- | --- |
| — | Tak jak w oknie programu *(domyślne)* | proporcje z ekranu | 180 |
| Do dokumentu Word (A4) | Cała szerokość strony | 16 × 10 cm | 300 |
| | Cała szerokość, wyższy — pod wykresy słupkowe | 16 × 13 cm | 300 |
| | Mniejszy rysunek | 12 × 8 cm | 300 |
| | Kwadrat — pod diagram chromatyczności CIE | 12 × 12 cm | 300 |
| | Dwa rysunki obok siebie | 7,7 × 6 cm | 300 |
| | Strona obrócona poziomo | 24 × 14 cm | 300 |
| Do publikacji | Jedna kolumna artykułu | 8,5 × 6,5 cm | 300 |
| Do prezentacji | Slajd panoramiczny 16:9 | 25,4 × 14,3 cm | 200 |
| | Slajd klasyczny 4:3 | 25,4 × 19 cm | 200 |
| — | Własny rozmiar | wpisywany | wpisywana |

Pełna szerokość strony to kolumna A4 przy marginesach 2,5 cm. Obrazek zapisany
w tych wymiarach wchodzi do dokumentu bez skalowania, a skalowanie w edytorze
tekstu psuje grubości linii i wielkość pisma.

Wykres powstaje od nowa w rozmiarze docelowym, a nie przez pomniejszenie tego
z okna — o tym, czy podpisy pików się zmieszczą, ile kolumn ma legenda i czy dwa
wykresy stoją obok siebie czy jeden pod drugim, decyduje rozmiar w chwili
rysowania. Przy 7,7 cm program skraca opis osi do samej jednostki i pomija
podpisy pików, zamiast zostawiać je nieczytelnymi.

Pozycja **Własny rozmiar** stoi na końcu listy, a jej pola szerokości, wysokości
i rozdzielczości dają się wypełnić dopiero po jej wybraniu. Wymiary muszą
mieścić się między 2 a 60 cm, rozdzielczość między 72 a 600 dpi, a obrazek nie
może przekroczyć 30 megapikseli — 60 cm kwadratu przy 600 dpi miałoby ich 201
i zajęłoby w pamięci blisko gigabajt. Wpisane wymiary wracają w polach przy
następnym otwarciu okna, do zamknięcia programu.

Wykresy zapisywane przez **Uruchom analizę** mają osobny rozmiar. Gdy analiza
zapisuje wykresy, po naciśnięciu **Uruchom analizę** (albo Ctrl+R, F5) otwiera się
to samo okno wyboru rozmiaru, z zaznaczonym ostatnim wyborem — **Uruchom**
(albo Enter) startuje przebieg, **Anuluj** rezygnuje. Pierwsza pozycja to rozmiar
standardowy, taki jak dotąd. Wybrany rozmiar dotyczy plików PNG i SVG. Raport
PDF zachowuje swój układ i dostaje wykresy standardowe — obrazek dobrany pod
dokument, rozciągnięty na stronę raportu, wyglądałby jak powiększony zrzut.
Rozmiar trafia do `run_info.json` i zapisuje się w sesji. Na mniejszych
obrazkach pismo maleje razem z szerokością, zbyt długi tytuł łamie się na dwa
wiersze, a na ciasnym rysunku znikają podpisy pików i opisy tła diagramu CIE.
Legenda diagramu CIE, która nie mieści się na nim (także przy więcej niż
szesnastu próbkach), staje obok niego — diagram ma równe skale osi, więc na
prostokątnym obrazku z boku zostaje wolny pas; gdy i tam się nie mieści, punkty
zostają bez numerów, zamiast nieść numery bez klucza —
a nazwy próbek skracają się wtedy o wspólny początek i koniec — ucięty zawsze na
granicy fragmentu nazwy (po myślniku, dwukropku, między literami a cyframi), tak
że z „2024-03-15T13:00:57" zostaje „13:00:57", a nie „3:00:57". Punkty diagramu
dostają numery zgodne z legendą.

W zakładce **Porównanie** można wskazać wzorzec. Pojawia się wtedy dodatkowa
karta z odchyleniami wszystkich widm od niego, a **Uruchom analizę** dopisuje do
folderu wynikowego plik `comparison_vs_reference.csv`. Wzorzec spoza
uruchamianego zestawu plików zostaje pominięty — informacja o tym trafia do logu.

### Mieszanie widm

Zakładka **Mieszanie** składa widmo wypadkowe kilku źródeł świecących jednocześnie
— tak jak w oprawie „tunable white", w której osobno ściemnia się kanał ciepły
i zimny. Widmo mieszanki to suma wybranych widm pomnożonych przez wagi:

S(λ) = w₁·S₁(λ) + w₂·S₂(λ) + w₃·S₃(λ)

Waga 1 oznacza widmo tak, jak je zmierzono, a 0,5 — to samo źródło przyciemnione
o połowę. Składniki wybiera się spośród widm z listy „Wybrane pliki". Na starcie są
dwa pola; przycisk **+ Dodaj składnik** dokłada kolejne, do sześciu (np. oprawy
RGBW, RGBA i wielokanałowe), a dołożone pole usuwa się znakiem ✕.
Karta **Widma i barwa** pokazuje widma składników już pomnożone przez wagi,
mieszankę i ewentualnie wskazany pomiar, a obok ich punkty na diagramie
chromatyczności. Mieszanka leży zawsze na odcinku między dwoma składnikami, a przy
trzech i więcej — wewnątrz wielokąta, którego wierzchołkami są składniki. Karta **Parametry** podaje dla każdego widma natężenie
oświetlenia, CCT, Duv, Ra, R9, Rf, Rg, współrzędne x, y i kąt spektralny (SAM) do
wskazanego pomiaru.

- **Dopasuj wagi do pomiaru** szuka nieujemnych wag, przy których mieszanka
  najwierniej odtwarza wskazane widmo (najmniejsze kwadraty na wartościach
  bezwzględnych; przy kilku składnikach rozwiązanie jest dokładne).
- **Dobierz wagi** wyznacza dla dokładnie dwóch składników udziały sumujące się do
  jedności, przy których mieszanka ma wpisaną temperaturę barwową. Temperatury,
  której tymi dwoma źródłami osiągnąć się nie da, program nie zgaduje, tylko podaje
  osiągalny zakres. Mieszanka dwóch źródeł leży na odcinku między nimi, a nie na
  krzywej Plancka — gdy odsunie się od niej o więcej niż |Duv| = 0,006, pasek stanu
  mówi, że uzyskana temperatura barwowa jest tylko orientacyjna.
- **Zapisz** otwiera menu z trzema pozycjami:
  - **Mieszankę jako widmo (TXT)…** zapisuje widmo w formacie eksportu przyrządu,
    z komentarzem, że to widmo syntetyczne. Plik da się dodać do listy i przepuścić
    przez całą analizę.
  - **Wykres (PNG lub PDF)…** zapisuje rysunek z karty Widma i barwa — tak jak
    w oknie albo w rozmiarze do dokumentu, wybieranym w tym samym oknie co przy
    wykresie z zakładki Analiza.
  - **Tabelę parametrów (CSV)…** zapisuje składniki, mieszankę i pomiar ze wszystkimi
    parametrami w pełnej dokładności (kolumny jak w `summary_metrics.csv`),
    poprzedzonymi kolumnami `mix_role` (składnik, mieszanka, pomiar), `mix_weight`
    i `sam_to_target_deg`.

Mieszane są widma surowe, bez normalizacji z ustawień. Rachunek zakłada, że widma
są w wartościach bezwzględnych, zmierzone w tej samej geometrii i że przyciemnienie
nie zmienia kształtu widma — dla diod to tylko przybliżenie. Gdy składniki albo
pomiar do porównania zmierzono po różnych kalibracjach przyrządu (w zestawie 2 są
pomiary z kalibracją z 2022-07-21 i z 2023-07-09) albo różnymi przyrządami, nad
wykresem pojawia się ostrzeżenie — różnice mogą wtedy wynikać z kalibracji, a nie
ze źródeł. Temperatura barwowa
i wskaźniki oddawania barw mieszanki nie są średnią wartości składników: widma
Plancka 2700 K i 6500 K (przeskalowane do tego samego szczytu) zmieszane po połowie
dają 4808 K, a nie 4600 K.

Przykład z zestawu 1, przy oznaczeniu prądu 0480: mieszanka Oprawa-27 i Oprawa-50
dopasowana do Oprawa-35 ma SAM 3,3° i CCT 3369 K wobec zmierzonych 3452 K, ale
R9 wynosi 85 wobec 69. Widmo dwóch diod nie odtwarza więc diody o pośredniej barwie,
choć barwą jest do niej zbliżone. Z kolei widmo Oprawa-40 przy oznaczeniu 1440 to
widmo przy 0480 pomnożone przez 2,87 z SAM 1,55° — kształt widma zmienia się z prądem
nieznacznie, co jest warunkiem traktowania wagi jako przyciemnienia.

Na dole ustawia się folder wynikowy oraz zakres eksportu, a przycisk
**Uruchom analizę** przetwarza wybrane widma. Zamknięcie programu w trakcie
analizy wymaga potwierdzenia — przerwany przebieg zostawiłby w folderze
wyników niekompletne pliki.

### Skróty klawiszowe

Klawisz **F1** otwiera spis skrótów. Dostępne są:

| Skrót | Działanie |
| --- | --- |
| `Ctrl+O` | dodaj pliki |
| `Ctrl+Shift+O` | wczytaj cały folder |
| `Ctrl+A` | zaznacz wszystkie widma |
| `Ctrl+F` | kursor do pola filtra |
| `Ctrl+S` | zapisz do archiwum |
| `Ctrl+R` lub `F5` | uruchom analizę |
| `Delete` | usuń wybrane widmo z listy |
| `Esc` | zdejmij wyróżnienie i zaznaczenie |

Skróty milczą podczas pisania w polach tekstowych, żeby nie przechwytywać znaków,
i działają tylko w oknie głównym — `Esc`, `Delete` czy `Ctrl+A` wciśnięte
w oknie archiwum, spisu skrótów albo rozmiaru obrazka nie ruszają listy widm.

Osobno działa **Ctrl + kółko myszy**: przybliża wykres w miejscu kursora, czyli
punkt pod kursorem zostaje tam, gdzie był. Obsługują to wszystkie duże wykresy —
podgląd, wykresy zakładki **Analiza**, macierz odległości w **Porównaniu** oraz
wykres **Mieszania**. Samo kółko, bez klawisza, przewija panele jak zwykle.
Do pełnego widoku wraca się przyciskiem „dom" na pasku narzędzi wykresu. To gest
myszy, a nie skrót klawiszowy, więc nie ma go w spisie pod F1. Miniatury służą
do wybierania widm kliknięciem i zoomu nie mają — przewijanie nad nimi przewija
listę.

### Tło w barwach widma

W zakładce **Ustawienia** można włączyć opcję **Tło w barwach widma**. Pod
krzywymi pojawia się wtedy pas barw odpowiadających długościom fali, dzięki
czemu od razu widać, w której części widma leży dany pik.

Na diagramie chromatyczności CIE 1931 oś pozioma nie jest długością fali, więc
ta sama opcja działa tam inaczej: wypełnia wnętrze podkowy barwami, które
odpowiadają danym współrzędnym x, y. Widać wtedy, czy próbka leży w bieli,
w żółci czy w czerwieni. Każda barwa jest pokazana w najjaśniejszej postaci
możliwej na ekranie (chromatyczność nie niesie jasności), a barwy spoza gamy
sRGB — prawie cały brzeg podkowy — są przycięte do najbliższych wyświetlanych.
Znaczniki próbek dostają wtedy ciemną obwódkę, żeby nie ginęły na tle.

Barwy nie są dobrane na oko: wyliczane są z funkcji dopasowania barw CIE 1931
i przeliczane na sRGB macierzą wg IEC 61966-2-1, a przezroczystość odwzorowuje
krzywą czułości oka. Opcja obejmuje podgląd, miniatury, te wykresy analizy,
których oś pozioma jest długością fali, wykres
**Mieszania** (pas barw pod krzywymi oraz wnętrze podkowy na jego diagramie) oraz
wykresy zapisywane do plików i raportu, w tym `cie1931_xy`. Nie wpływa na żadną
wyliczaną wartość.

Diagram chromatyczności ma w obu osiach tę samą skalę, bo tylko wtedy odległości
na nim nie są zniekształcone. W szerokim i niskim panelu okna program zwęża więc
pole wykresu do samego diagramu — zakres osi obejmuje podkowę z niewielkim
marginesem — a wolne miejsce z prawej oddaje legendzie. Gdy legenda się tam nie
mieści, trafia do pustego narożnika nad czerwonym końcem podkowy, a gdy i tam
zasłaniałaby za dużo, zostaje pominięta (nazwy są w tabeli metryk).

## Archiwum pomiarów

Przycisk **Zapisz do archiwum** zapamiętuje bieżący zestaw danych wraz
z ustawieniami w bazie SQLite. **Wczytaj z archiwum** otwiera okno historii,
w którym można:

- wyszukiwać po nazwie i komentarzu,
- filtrować po dacie w formacie `RRRR-MM-DD`,
- obejrzeć szczegóły wpisu,
- wczytać wpis do bieżącej analizy,
- porównać bieżące dane z archiwalnymi — widma, których plików nie ma na tym
  komputerze, program bierze z danych zapisanych we wpisie,
- zmienić nazwę lub komentarz,
- usunąć wpis.

Archiwum można wymieniać między stanowiskami przez pliki ZIP — służą do tego
przyciski **Eksportuj archiwum (.zip)** oraz **Importuj archiwum (.zip)**.

## Sesje

**Zapisz sesję (.json)** zapisuje listę plików, zaznaczenie, ustawienia wykresu
(także kolor tła i tryb wyróżniania), wykresy wybrane w zakładce Analiza,
zakresy osi, operację przetwarzania, opcje eksportu oraz wybrany wzorzec.
Wzorzec jest tu nie dla wygody, a dlatego, że zmienia zestaw plików wynikowych:
z nim analiza dopisuje `comparison_vs_reference.csv`. Gdy wzorca nie ma już
w zestawie, program wraca do braku wzorca zamiast porównywać z widmem, którego
nie wczytano. Sesję zapisaną w jednym
języku można wczytać w innym. **Importuj sesję (.json)**
przywraca ten stan.

Gdy z zapisu nie da się odtworzyć żadnego widma — pliki leżą na innym komputerze,
a zapis nie zawiera ich danych — program zgłasza błąd i niczego nie zmienia:
bieżąca lista widm i ustawienia zostają takie, jak były. To samo dotyczy
wczytania wpisu z archiwum.

## Uruchomienie z wiersza poleceń

Wybrane pliki:

```powershell
spektrometryka --files "..\zestaw 1\Oprawa-27-0480.txt" --output .\output
```

Cały folder:

```powershell
spektrometryka --input "..\zestaw 1" --output .\output
```

Najważniejsze przełączniki:

| Przełącznik | Znaczenie |
| --- | --- |
| `--baseline`, `--smooth`, `--normalize max`, `--normalize area` | kroki przetwarzania — łączą się i wykonują w kolejności tło → wygładzanie → normalizacja |
| `--operation` | jedna operacja w starszej postaci: `none`, `normalize_max`, `normalize_area`, `baseline_subtract`, `smooth` |
| `--smooth-window-nm` | szerokość okna wygładzania w nanometrach |
| `--reference` | nazwa próbki traktowanej jako wzorzec |
| `--unify-grid`, `--grid-start`, `--grid-end`, `--grid-step` | wspólna siatka długości fali |
| `--pattern` | wzorzec nazw plików przy `--input`, domyślnie `*.txt` |
| `--spectral-background` | tło w barwach widma na wykresach |
| `--no-plots`, `--no-pdf`, `--no-json`, `--no-svg` | pominięcie wybranych wyników |
| `--language` | język raportu PDF i meldunków: `pl`, `en`, `de`; domyślnie `pl` (nagłówki tabel CSV zostają angielskie, bo czyta je program, nie człowiek) |

Zakres wspólnej siatki jest przycinany do części wspólnej zakresów wczytanych
widm. Poza nią nie ma czego odczytać, a interpolacja podtrzymywałaby tam
wartość skrajną — wynik wyglądałby jak pomiar, którym nie jest. Gdy przycięcie
nastąpi, informacja o nim trafia do kolumny `parser_notes`, do raportu i do logu.
Jeśli części wspólnej nie ma wcale — bo widma pokrywają rozłączne zakresy, na
przykład ultrafioletowe 200–360 nm obok widzialnego 380–780 nm — wspólnej osi nie
da się zbudować i program odmawia, wyjaśniając przyczynę zamiast liczyć na pustym
zakresie. Same widma dają się wtedy porównać bez ujednolicania siatki: miary
różnicy, których nie ma z czego policzyć, pokazują kreskę, a nie zero.

## Operacje przetwarzania

Kroki można łączyć — w oknie (pola **Odejmowanie tła**, **Wygładzanie**
i **Normalizacja** w zakładce **Ustawienia**) i w wierszu poleceń. Wykonują się
zawsze w tej samej kolejności: najpierw odejmowanie tła, potem wygładzanie, na
końcu normalizacja. Normalizacja przed odjęciem tła dzieliłaby przez szczyt
razem z przesunięciem zera, a wygładzanie po normalizacji do maksimum ścinałoby
szczyt poniżej jedności. Wybrane kroki trafiają do raportu (połączone strzałką),
do `run_info.json` (lista `steps`) i do sesji; sesje i wpisy archiwum zapisane
z jedną operacją wczytują się tak jak dawniej.

| Operacja | Działanie |
| --- | --- |
| `normalize_max` | skaluje widmo tak, aby szczyt wypadł na wartości 1 |
| `normalize_area` | skaluje tak, aby pole pod modułem krzywej wynosiło 1 |
| `baseline_subtract` | odejmuje błąd zera widma oszacowany medianą obszaru przed początkiem emisji |
| `smooth` | średnia ruchoma z oknem o stałej szerokości w nanometrach |

Odejmowanie tła szuka obszaru bez emisji na krótkofalowym końcu zakresu:
początek emisji to pierwszy odczyt powyżej 2% szczytu, a poziom błędu zera —
mediana odczytów przed nim (potrzeba co najmniej pięciu). W 55 pomiarach z tych
zestawów obszar ten ma 37–44 punkty, a poziom wypada między −2,93% i +0,32%
szczytu; odjęcie go zmienia całkę widmową od −0,8% do +14,7%, w medianie
o +5,3%. Gdy obszaru bez emisji nie ma, poziom szacowany jest z 5%
krótkofalowego skraju zakresu i widmo dostaje notatkę, że odjęta wartość może
zawierać sygnał. Gdy takie oszacowanie sięga 20% szczytu, krok nie wykonuje się
wcale: na widmie płaskim wyzerowałby cały pomiar, a na malejącym — ze szczytem
przy początku zakresu — zepchnąłby pod zero 97% punktów i odwrócił znak całki.
Program zostawia wtedy dane nietknięte i zapisuje powód w dzienniku. Próg 20%
jest nasz, nie z normy; poziom błędu zera tych pomiarów jest od niego o rząd
wielkości mniejszy.

Normalizacja działa na widmie w jego własnych punktach pomiarowych, **przed**
ujednoliceniem wspólnej siatki. Dzielnik liczony z rzeczywistych odczytów jest
dokładniejszy niż z danych już zinterpolowanych, ale skutek jest taki, że przy
włączonej **wspólnej siatce** szczyt ani pole nie wychodzą dokładnie równe
jedności — interpolacja na inną siatkę trochę je przesuwa. Na pomiarach z tych
zestawów pole po normalizacji do pola mieści się wtedy między 0,997 a 0,999
(krok 2 nm), a szczyt po normalizacji do maksimum między 0,984 a 1,000; przy
kroku 5 nm szczyt spada do 0,979, bo grubsza siatka nie musi mieć punktu
dokładnie w wierzchołku. Bez wspólnej siatki obie wielkości wynoszą równo 1.

Szerokość okna podaje się w nanometrach, bo spektrometr próbkuje nierównomiernie
(krok od 1,42 do 2,38 nm) i okno liczone w punktach wygładzałoby raz mocniej, raz
słabiej. Wartość musi być dodatnia. Przy zerowej albo ujemnej program zostawia widmo
nietknięte i mówi o tym w dzienniku — przełącznik **Wygładzanie** pozostaje
wtedy bez skutku. Wpis, który nie jest liczbą, program zastępuje domyślnymi
10 nm, poprawia pole i też to odnotowuje, powtarzając, czego nie zrozumiał;
bez takiego komunikatu pole zmieniałoby się samo. W wierszu poleceń wartość
ujemna albo nieliczbowa przerywa przebieg komunikatem, bo tam nie ma pola,
które dałoby się poprawić. Okno szersze niż
zmierzony zakres spłaszcza widmo do prostej — program wykonuje to polecenie, ale
również zapisuje ostrzeżenie, bo wynik nie opisuje już żadnego pomiaru.

Normalizacja jest wyborem prezentacji, a nie korektą pomiaru, więc **nie zmienia
wielkości fotometrycznych**: natężenie oświetlenia, natężenie skotopowe, całka
widmowa i wartość piku liczone są z widma sprzed normalizacji i zachowują
jednostki pomiaru. Gdyby brać je z widma po normalizacji, ta sama lampa dawałaby
344,52 lx bez przetwarzania i 0,29 „lx" po normalizacji do pola, przy
niezmienionym nagłówku kolumny. Odjęcie tła i wygładzanie to co innego — poprawiają
sam pomiar, więc wpływają na wszystkie wielkości.

Znormalizowane są natomiast widma na wykresach i w pliku `spectra_matrix.csv`,
bo po to normalizację się włącza. Tabela metryk w oknie i strona jakości danych
w raporcie mówią o tym osobną notą, żeby zestawienie wykresu z tabelą nie
wyglądało na niezgodność. Barwa, temperatura barwowa i wskaźniki oddawania barw
nie zależą od skali, więc normalizacja nie dotyczy ich w żadnym ujęciu.

Pole, przez które dzieli normalizacja, liczone jest z modułu, bo poza pasmem
emisji detektor zwraca odczyty ujemne sięgające 20% wysokości szczytu. Całka ze
znakiem zmieniałaby się przez to o kilka procent między próbkami i krzywe
znormalizowane tą samą operacją przestałyby być porównywalne.

Dotyczy to wyłącznie dzielnika normalizacji. Kolumna **Całka [mW/m²]** w tabeli
metryk podaje natomiast całkę **ze znakiem**, czyli pole widma z uwzględnieniem
części ujemnej — tak jak zmierzył je przyrząd. Stąd dwie rzeczy, które mogą
zaskoczyć: po normalizacji do pola całka w tabeli nie wynosi dokładnie 1, lecz
tyle, ile zostaje po odjęciu udziału ujemnego, a dla widma z dużym szumem poza
pasmem emisji całka bywa wyraźnie mniejsza od pola samego piku. Udział części
ujemnej pokazują dwie osobne kolumny, które mierzą co innego: `negative_share`
to ułamek **punktów** pomiarowych poniżej zera, a `negative_area_ratio` mówi,
o ile część ujemna **zaniża całkę**. Jedno nie przekłada się wprost na drugie,
bo odczyty ujemne biorą się spoza pasma emisji, gdzie sygnał i tak jest bliski
zeru: na 55 pomiarach udział punktów dochodzi do 36,6%, a zaniżenie całki do
10,26%, przy czym 25% ujemnych punktów dawało 1,9% zaniżenia, a 34% już 6,4%.

## Wersja dla użytkownika końcowego

Aplikację można zbudować jako program Windows:

```powershell
.\build_exe.ps1
```

Gotowy folder trafia do `dist\SpektroMetryka\`, plik uruchomieniowy to
`dist\SpektroMetryka\SpektroMetryka.exe`.

Instalator wymaga zainstalowanego Inno Setup:

```powershell
iscc installer\spektrometryka.iss
```

Pełne wydanie — program, instalator i folder dystrybucyjny — buduje jedno
polecenie:

```powershell
.\build_release.ps1
```

Bez argumentu skrypt czyta numer wersji z `src\spektrometryka\__init__.py` —
z tego samego miejsca, które program zapisuje w raporcie i w `run_info.json`,
więc po pliku wynikowym da się poznać, z którego wydania pochodzi. Wcześniej
instalator dostawał datę budowania, a program swój własny numer, i te same
wyniki opisywały dwie różne wersje. Numer można podać wprost:

```powershell
.\build_release.ps1 -Version "1.2.4"
```

Nazwa wydawcy siedzi w `installer\spektrometryka.iss`. Ikonę należy umieścić
w `assets\app.ico` przed budowaniem.

Pierwsze uruchomienie zainstalowanego programu trwa dłużej niż kolejne —
zmierzone 6 s do okna i 27 s do pełnego interfejsu, przy kolejnych startach
0,7 s i 4,4 s. Windows skanuje wtedy świeżo zapisane pliki. Warto o tym
uprzedzić osobę, która dostaje instalator, bo inaczej wygląda to na zawieszenie.

## Testy

```powershell
Get-ChildItem tests\test_*.py | ForEach-Object { .venv\Scripts\python.exe $_.FullName }
```

Jeden test wymaga dodatkowej biblioteki: `test_reporting.py` czyta gotowy
raport PDF i sprawdza, czy wydrukowane w nim liczby są tymi, które policzono.
Potrzebuje do tego `pypdf`:

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-test.txt
```

Bez niej ten jeden test wypisuje „POMINIETO" i nie sprawdza treści raportu —
reszta zestawu działa bez zmian. Program sam `pypdf` nie importuje.

Każdy plik testowy uruchamia się też samodzielnie:

```powershell
.venv\Scripts\python.exe tests\test_reference_validation.py
```

Zestaw liczy 65 plików. Najważniejszy, `test_reference_validation.py`, porównuje
wyliczone wartości z tabelami eksportowanymi przez oprogramowanie producenta
spektrofotometru — 1760 porównań w czterech zestawach pomiarowych. Liczba
porównań jest w nim wpisana wprost, bo wielkość, której nie udało się policzyć,
zostaje pominięta bez zgłoszenia odchylenia: bez tej kontroli błąd wyłączający
całą metrykę przeszedłby niezauważony.

Uruchomiony samodzielnie test wypisuje tabelę zgodności: obok przyjętej
tolerancji podaje **rzeczywistą** różnicę względem eksportu producenta, dla
każdej wielkości z osobna. Tolerancja mówi tylko, ile dopuszczamy — dopiero
druga kolumna mówi, ile naprawdę wychodzi.

| wielkość | tolerancja | maks. różnica | średnia różnica |
|---|---|---|---|
| x, y | 0,002 | 0,00015 | 0,00006 |
| u′, v′ | 0,002 | 0,00011 | 0,00004 |
| CCT [K] | 5 | 3,73 | 0,80 |
| Duv | 0,0002 | 0,00008 | 0,00003 |
| natężenie oświetlenia [lx] | 2 | 0,39 | 0,13 |
| natężenie skotopowe [lx] | 2 | 0,82 | 0,23 |
| S/P | 0,01 | 0,0052 | 0,0028 |
| długość fali piku [nm] | 0,5 | 0,005 | 0,004 |
| wartość piku | 0,05 | 0,0048 | 0,0024 |
| FWHM [nm] | 2 | 0,0053 | 0,0027 |
| dominująca długość fali [nm] | 2 | 0,065 | 0,030 |
| środek ciężkości [nm] | 2 | 0,37 | 0,12 |
| czystość wzbudzenia | 0,02 | 0,0008 | 0,0003 |
| Ra | 0,2 | 0,067 | 0,026 |
| R₉ | 0,6 | 0,32 | 0,086 |
| R₁–R₁₄ | 0,2 | 0,14 | ≤ 0,042 |
| Rf | 1,1 | 0,81 | 0,36 |
| Rg | 1,1 | 0,97 | 0,32 |

Rf i Rg mają szerszą tolerancję, bo referencja podaje je mniej dokładnie niż
pozostałe wskaźniki: w całych jednostkach, podczas gdy Ra oraz R₁–R₁₄ z jednym
miejscem po przecinku. Samo zaokrąglenie dopuszcza więc różnicę do 0,5. Nie ma
przy tym odchylenia systematycznego — Rf wychodzi niżej od referencji w 36
przypadkach na 55 i wyżej w 19, Rg odpowiednio w 26 i 29.

Dwa dalsze pilnują niezmienników, na których opiera się wiarygodność wyników:
`test_conditions.py` sprawdza, że warunki pomiaru odczytane z nagłówka nie
zmieniają żadnej wyliczonej wielkości, a `test_ansi_binning.py` — że przedziały
klas ANSI przylegają do siebie dokładnie, bez luk, oraz że temperatura policzona
z punktów środkowych trzech klas zgadza się z wartościami docelowymi wpisanymi
w programie. Punkty te pochodzą ze źródeł wtórnych, nie z tekstu normy, więc nie
jest to weryfikacja wobec samej normy — patrz „Znane ograniczenia".

## Znane ograniczenia

- Czas integracji przyjęto jako podany w mikrosekundach. Rozpoznano to po rzędzie
  wielkości: odczyty z 55 pomiarów mieszczą się między 397 178 a 3 724 644, co po
  przeliczeniu daje 0,40–3,72 s — wartości wiarygodne dla tego przyrządu.
  Dokumentacja formatu tego nie potwierdza.
- Progi oceny warunków pomiaru — 5 °C rozstępu temperatury, 365 dni ważności
  kalibracji, 30 dni na jedną serię, 10% i 95% zakresu przetwornika — są przyjęte
  z praktyki laboratoryjnej, nie z normy. Zmiana progu zmienia tylko to, co
  program zgłasza; wartości parametrów pozostają te same. W tych zestawach dwa
  wyniki leżą blisko progu i warto o tym wiedzieć przy ich czytaniu: zestaw 1
  ma rozstęp temperatury 4,85 °C, czyli 0,15 °C pod granicą, więc ostrzeżenia
  nie dostaje, a w zestawie 3 jeden pomiar wykorzystuje 96,8% zakresu
  przetwornika i jako jedyny przekracza górną granicę. Zestaw 2 przekracza
  progi wyraźnie: rozstęp 10,2 °C, rozpiętość 148 dni i dwie kalibracje.
- Nie każda wyliczana wielkość ma odniesienie zewnętrzne. Eksport producenta
  pozwala sprawdzić 32 z nich: chromatyczność x, y oraz u′, v′, temperaturę
  barwową, Duv, natężenie oświetlenia, pik i jego wartość, FWHM, długość fali
  dominującą, czystość, centroid, Ra, R₁–R₁₄, Rf, Rg oraz natężenie skotopowe
  i S/P. Bez takiego odniesienia zostają cztery: całka widmowa, wartość
  najniższa, obie miary udziału części ujemnej oraz skuteczność świetlna
  promieniowania. Sprawdzane są wyłącznie wewnętrznie — LER na przykład przez
  to, że światło 555 nm daje dokładnie 683 lm/W, że wynik nie zmienia się po
  przyciemnieniu źródła, że szersze widmo daje mniej i że maksimum
  teoretycznego nie przekracza żadne widmo. To mocne sprawdzenie definicji,
  ale nie potwierdzenie przez niezależny przyrząd.
- Wskaźnik R15 nie jest liczony: biblioteka implementuje podstawowy zestaw
  czternastu próbek testowych CIE 13.3. Piętnasta, opisująca odcień skóry,
  pochodzi z japońskiej normy JIS Z 8726 i nie należy do CIE 13.3; do wskaźnika
  ogólnego Ra i tak nie wchodzi, bo ten liczy się ze średniej R₁–R₈.
- Wielkości melanopowych wg CIE S 026 (melanopic EDI, mel-DER) program nie
  liczy. Użyta biblioteka nie zawiera krzywych α-opic, więc trzeba by wpisać
  tablicę czułości melanopsyny z drugiej ręki — a tekstu tej normy, podobnie
  jak ANSI C78.377, nie udało się zdobyć. Wpisanie trzeciej niesprawdzonej
  tablicy pogłębiłoby zastrzeżenie, które już obciąża dwie inne wielkości.
  Pokrewny obszar opisuje liczony stosunek S/P, oparty na krzywej widzenia
  nocnego CIE 1951, którą biblioteka ma. Jest to naturalny kierunek rozwoju
  programu po uzyskaniu dostępu do normy.
- Zgodności Rf i Rg nie da się sprawdzić ciaśniej niż do 0,5, bo referencja
  podaje oba wskaźniki w całych jednostkach, a Ra i R₁–R₁₄ z jednym miejscem po
  przecinku. Zmierzone różnice mieszczą się w tym zapasie: najwyżej 0,81 (Rf)
  i 0,97 (Rg), średnio 0,36 i 0,32, bez odchylenia systematycznego — Rf wypada
  niżej od referencji w 36 przypadkach na 55 i wyżej w 19, Rg odpowiednio w 26
  i 29. Wcześniejsza wersja tego akapitu mówiła o wartościach „niższych o około
  jednostkę" i wiązała to z nowszą wersją TM-30 w oprogramowaniu producenta;
  pomiar tego nie potwierdza i tezy nie należy powtarzać.
- Tabela tolerancji klas ANSI C78.377 została wpisana z powszechnie cytowanych
  wartości, nie z tekstu normy. Sprawdza ją test `test_ansi_binning.py` na dwa
  sposoby. Po pierwsze wewnętrznie: przedziały przylegają do siebie bez luk
  (2580–2870–3220–3710–4260–4746–5312–6022–7042 K). Przylegają dokładnie, czyli
  koniec jednego jest początkiem następnego — temperatura wypadająca na samym
  styku spełnia zatem warunek dwóch klas naraz. Takich punktów jest siedem,
  a rozstrzyga wtedy odległość od środka klasy, bo tolerancje nie są
  symetryczne: 4260 K trafia do klasy 4500 K (243 K od środka), a nie 4000 K
  (275 K); pozostałe sześć styków wypada do klasy niższej. Reguła jest
  deterministyczna, ale to rozstrzygnięcie programu, nie zapis normy. Po drugie
  krzyżowo, względem punktów środkowych klas 2700, 3000 i 3500 K podanych
  w tabeli A1 normy — policzona z nich temperatura barwowa wypada odpowiednio
  2723, 3050 i 3474 K, czyli w granicach 10 K od wartości docelowych wpisanych
  w programie, a ich Duv wychodzi zerowe, zgodnie z definicją tych punktów jako
  leżących na krzywej Plancka. Dla pozostałych pięciu klas takiego sprawdzenia
  nie wykonano — nie udało się dotrzeć do ich współrzędnych w źródle, którego
  wiarygodność dałoby się wykazać. Pięć wartości — 2725 ± 145, 3045 ± 175,
  3465 ± 245, 3985 ± 275 i 4503 ± 243 K — zgadza się ze wszystkimi znalezionymi
  źródłami wtórnymi (m.in. materiałami DOE/PNNL i IEA 4E). Przy trzech
  pozostałych źródła podają wartości niższe o 1–2 K: 5028 zamiast 5029,
  5665 zamiast 5667 i 6530 zamiast 6532 K. Podstawienie tych wariantów
  sprawdzono wprost — klasyfikacja żadnej z 55 próbek pomiarowych się nie
  zmienia, bo różnica jest o dwa rzędy wielkości mniejsza od tolerancji klasy.
- Samo kryterium zgodności jest wobec normy uproszczone. Norma wyznacza dla każdej
  klasy czworokąt w przestrzeni CIE 1931 xy, a program sprawdza przedział
  temperatury barwowej oraz pas |Duv| ≤ 0,006 — czyli prostokąt w innym układzie
  współrzędnych. Oba kryteria pokrywają się w środku klasy i rozchodzą przy jej
  narożnikach, więc dla próbki leżącej na granicy rozstrzygnięcie może wypaść
  inaczej niż przy sprawdzeniu czworokątem. W danych pomiarowych takie przypadki
  występują: `Oprawa-27-0960` leży dokładnie na dolnej granicy klasy 2700 K
  (2580 K), a `2024-03-15T14:38:46` i `2024-03-15T13:42:56` mieszczą się w pasie
  Duv z zapasem poniżej 8% jego szerokości. Dochodzi do tego przypadek, którego
  nie widać po samej klasie: `Oprawa-30-0480` ma 2874 K, czyli **4 K** powyżej
  styku klas 2700 i 3000 K, przy czym rozbieżność policzonej temperatury wobec
  eksportu producenta dochodzi na tych pomiarach do 3,7 K. Klasa tej próbki
  mieści się więc w granicach niepewności samego pomiaru i nie należy jej
  podawać jako rozstrzygniętej. Dla tych trzech próbek na wynik
  „zgodna z klasą" nie należy się powoływać bez sprawdzenia czworokątem.
- Powyżej około 700 nm długości fali dominującej nie da się odtworzyć ze
  współrzędnych chromatyczności — kontur widmowy zbiega się tam do jednego
  punktu i światło 750 nm ma tę samą barwę co 700 nm. Dla takich źródeł program
  podaje wtedy wartość z przedziału mniej więcej 700–710 nm, niezwiązaną
  z rzeczywistą długością fali. Na wąskich źródłach gaussowskich (σ = 2 nm,
  czyli FWHM około 4,7 nm) widać, gdzie przebiega granica: 660 nm wychodzi jako
  660 nm, a 700 nm jeszcze jako 698 nm, ale 720 nm podaje już jako 699 nm,
  a 750 i 770 nm jako około 709 nm. Czystości wzbudzenia to nie
  dotyczy — dla źródeł jednobarwnych pozostaje równa 1 niezależnie od długości
  fali.
- Wskaźniki oddawania barw zakładają, że źródło jest zbliżone do bieli:
  norma porównuje je ze wzorcem dobranym wyłącznie według temperatury barwowej,
  więc dla źródła leżącego daleko od krzywej Plancka takiego wzorca w istocie
  nie ma. Program liczy Ra, R9, Rf i Rg zawsze — tak jak oprogramowanie
  producenta — ale gdy temperatura barwowa przestaje opisywać barwę źródła,
  oznacza te wartości w tabelach gwiazdką, tak samo jak samą temperaturę,
  i wymienia takie próbki w raporcie. Dzieje się tak w dwóch sytuacjach:
  przy |Duv| powyżej 0,006 oraz przy temperaturze wypadającej poza zakresem
  2000–12 500 K. Druga z nich dotyczy źródeł nasyconych leżących blisko
  krzywej, których samo Duv nie wychwytuje: czerwona dioda o maksimum 630 nm
  (widmo gaussowskie o szerokości połówkowej 20 nm) dostaje 587 K, choć od
  krzywej dzieli ją zaledwie 0,0007 w mierze Duv, i do niedawna jej Ra = −39,6
  stało w tabeli bez żadnego znaku. Dla źródła jednobarwnego wychodzą bowiem
  z tych wzorów wartości bez sensu fizycznego: światło niebieskie 450 nm dostaje
  temperaturę 148 000 K i Ra −81, a czerwień 700 nm — Ra −52. Ujemne Ra łatwo
  rozpoznać jako bezsens, ale **Rf może wyglądać na dobry wynik**: dla światła
  jednobarwnego jest bliskie zera tylko do około 650 nm, a wyżej rośnie — 51,8
  przy 660 nm, 77,4 przy 700 nm i 87,5 przy 720 nm. Bierze się to stąd, że przy
  tych długościach fali czułość oka jest minimalna, więc wszystkie próbki
  testowe wyglądają niemal jednakowo i pod wzorcem, i pod badanym źródłem —
  „wierność" wychodzi więc wysoka, choć światło nie oddaje żadnych barw. Dlatego
  program oznacza te wskaźniki gwiazdką i nie wpuszcza ich do średnich zestawu,
  zamiast polegać na tym, że bezsensowna wartość będzie widoczna na pierwszy
  rzut oka.
- Temperatura barwowa i odległość Duv liczone są metodą Ohno (2013)
  w przestrzeni CIE 1960 uv. Tam krzywe izotemperaturowe są prostopadłe do
  krzywej Plancka, więc rzutowanie punktu chromatyczności na krzywą jest
  poprawne; na diagramie CIE 1931 xy te same proste przecinają ją pod kątem
  zależnym od temperatury, i to niemonotonicznie: od 62° przy 2000 K kąt maleje
  do najmniejszego, około 43° przy 4000 K, a potem rośnie do 73° przy 12 500 K.
  Przy 6500 K wynosi 54°. Prostopadłość, na której opiera się rzutowanie, jest
  więc cechą układu uv, a nie xy — w xy nie zachodzi nigdzie w tym zakresie.
- Podawanie Duv obok CCT i oznaczanie wyników odległych od krzywej Plancka
  nie są wymysłem programu. Durmus (2022) wskazuje, że niedokładność CCT
  rośnie wraz z odległością od krzywej i że obok temperatury barwowej należy
  podawać bezwzględny rozkład widmowy z wielkościami radiometrycznymi oraz
  Duv; przypomina też zalecenie CIE, by tolerancje chromatyczności źródeł
  do oświetlenia ogólnego określać przez Δu′v′, a nie w układzie xy — stąd
  Δu′v′ w raporcie. Artykuł nie podaje jednak żadnego progu liczbowego, więc
  wartości 0,006 i 2000–12 500 K nadal opierają się na źródłach wtórnych.
  D. Durmus, *Correlated color temperature: Use and limitations*, Lighting
  Research & Technology 54(3), 2022, s. 363–375, DOI 10.1177/14771535211034330.
- Próg |Duv| = 0,006 i zakres 2000–12 500 K to **dwa różne rodzaje** kryteriów
  i warto je rozdzielić. Wartość 0,006 pochodzi z tolerancji produktowej dla
  źródeł białych (ANSI C78.377, powtarzanej przez ENERGY STAR) — nie jest
  granicą policzalności temperatury barwowej. Granicę stosowalności samego CCT
  japońska norma JIS Z 8725 stawia przy |Duv| ≈ 0,02, a metoda Ohno (2013)
  deklaruje dokładność 1 K dla CCT od 1000 do 20 000 K i Duv od −0,03 do 0,03
  (Leukos 10(1), 47–55, DOI 10.1080/15502724.2014.839020). Program jest więc
  świadomie ostrzejszy od obu: oznacza gwiazdką wszystko, co wychodzi poza
  specyfikację bieli, a nie dopiero to, czego nie da się policzyć. Błąd idzie
  przez to w stronę bezpieczną — próbka nie zostanie uznana za wiarygodną
  niesłusznie, może najwyżej dostać gwiazdkę mimo że metoda jeszcze by sobie
  poradziła.
- Wcześniejsze przybliżenie McCamy'ego (1992) zostało w kodzie jako droga
  awaryjna na wypadek błędu biblioteki. Na 55 pomiarach różniło się od eksportu
  producenta średnio o 4,8 K (maksymalnie 11,3 K), podczas gdy metoda Ohno —
  średnio o 0,8 K (maksymalnie 3,7 K) i była bliższa referencji w 51 z 55
  przypadków.
- Werdykty w sekcji „Ocena jednorodności" opierają się na progach dobranych
  roboczo na potrzeby tych pomiarów, bez źródła normatywnego: rozrzut piku
  do 2 nm to zgodność bardzo wysoka, do 5 nm umiarkowana, powyżej niska;
  dla temperatury barwowej granice wynoszą 100 K i 300 K. Progi SAM (1°, 3°,
  5°) wywodzą się z praktyki analizy widm obrazowych. Sama miara pochodzi
  z pracy Kruse i in. (1993, Remote Sensing of Environment), ale **żadnych
  progów liczbowych literatura nie ustala** — dobiera się je do zadania,
  a w teledetekcji bywają o rząd wielkości luźniejsze (spotyka się 10–15°),
  bo tam odróżnia się różne materiały, a nie egzemplarze tej samej diody.
  Progi przyjęte tutaj są więc robocze i nie należy powoływać się na nie
  jako na wartości normatywne.
- Rozrzut temperatury barwowej w kelwinach nie jest miarą percepcyjną. Te same
  100 K to Δu′v′ = 0,0047 przy 2700 K i tylko 0,0012 przy 6500 K, więc ten sam
  werdykt opisuje przy ciepłym końcu skali różnicę barwy około czterokrotnie
  większą niż przy zimnym. Dlatego raport podaje obok rozrzutu w kelwinach
  największą odległość Δu′v′ między parami próbek — bez werdyktu, bo progu
  dostrzegalności nie udało się oprzeć na źródle, które dałoby się wskazać.
- **Czego nie sprawdzono u źródła.** Do tekstu żadnej z przywoływanych norm nie
  udało się dotrzeć, więc te wartości pochodzą ze źródeł wtórnych i wymagają
  weryfikacji przed powołaniem się na nie w pracy: tolerancja |Duv| = 0,006
  (cytowana za ANSI C78.377), środki i szerokości przedziałów klas ANSI oraz
  podziały słownej oceny — Ra na 90 / 80 / 70 i kąta spektralnego na 1°, 3°, 5°.
  Miara SAM pochodzi z pracy Kruse i in. (1993), ale te trzy granice nie zostały
  z niej odczytane i nie należy ich tej pracy przypisywać. Sprawdzone są
  natomiast same metody: Ra i R₁–R₁₄ liczone są według CIE 13.3, Rf i Rg według
  TM-30-18, a krzywą V(λ) porównano punkt po punkcie z tablicą CIE 1924 (81
  wartości co 5 nm). Tablica w kodzie podaje je z mniejszą precyzją niż źródło —
  od trzech do sześciu miejsc zależnie od punktu — i każda wartość jest
  zaokrągleniem normatywnej. Natężenie oświetlenia wychodzi z tego powodu
  o 0,0006% niższe, czyli tysiąc razy mniej, niż dopuszcza tolerancja walidacji.
  Pilnuje tego osobny test. Zakres 2000–12 500 K, progi oceny
  warunków pomiaru i progi jednorodności są wyborem autorskim i w dokumentacji
  nie są nikomu przypisywane.

