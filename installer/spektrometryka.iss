; Inno Setup script for SpektroMetryka
; Uwaga: sciezki sa liczone wzgledem katalogu tego pliku (installer\),
; dlatego prowadza przez ".." do katalogu projektu. Bez tego kompilacja
; konczyla sie bledem "No files found matching dist\SpektroMetryka\*".
; Build command example:
;   iscc installer\spektrometryka.iss

#define MyAppName "SpektroMetryka"
; Wersje podaje build_release.ps1 przez /DMyAppVersion=..., czytajac ja z
; src\spektrometryka\__init__.py. Ponizsza wartosc jest tylko dla recznego
; wywolania iscc i ma sie zgadzac z tamtym numerem.
#ifndef MyAppVersion
	#define MyAppVersion "1.2.4"
#endif
#ifndef MyAppPublisher
	#define MyAppPublisher "Agnieszka Żłobińska"
#endif
#define MyAppExeName "SpektroMetryka.exe"

[Setup]
AppId={{F0AC2604-96FB-4A82-B8D8-B67CA96F5558}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
; Program zapisuje archiwum do %LOCALAPPDATA% a wyniki do Dokumentow, wiec
; do swojego katalogu nic nie pisze i nie musi stac w Program Files. Na
; pulpicie recenzent widzi jeden folder z programem, instrukcja i
; przykladami, bez szukania i bez monitu o prawa administratora.
DefaultDirName={userdesktop}\{#MyAppName}
PrivilegesRequired=lowest
DefaultGroupName={#MyAppName}
OutputDir=..\dist_installer
OutputBaseFilename=SpektroMetryka-Setup
Compression=lzma
SolidCompression=yes
WizardStyle=modern

; Wlasciwosci samego Setup.exe. AppVersion wypelnia tylko ProductVersion, wiec
; w zakladce Szczegoly pole "Wersja pliku" zostawalo puste - a tym numerem
; odbiorca rozpoznaje, ktory instalator ma przed soba. Program (SpektroMetryka.exe)
; swoje metadane ma z osobnego zrodla: patrz spektrometryka-gui.spec.
VersionInfoVersion={#MyAppVersion}
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion={#MyAppVersion}
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription={#MyAppName} - instalator

[Languages]
Name: "polish"; MessagesFile: "compiler:Languages\Polish.isl"

; Napisy z pliku jezykowego Inno Setup ({cm:...}) zamiast wpisanych tutaj:
; wpisane nie mialy polskich znakow ("Utworz ikone na pulpicie"), a plik
; jezykowy ma je poprawnie i zgodnie z reszta kreatora
[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\SpektroMetryka\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
; Instrukcja i przyklady jada razem z programem, ale lezaly dotad tylko
; w katalogu instalacji - bez skrotu trzeba ich szukac w Program Files.
Name: "{group}\Instrukcja"; Filename: "{app}\SpektroMetryka-Instrukcja.html"
Name: "{group}\Przykładowe pomiary"; Filename: "{app}\przyklady"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent
; Otwarcie folderu po instalacji: recenzent od razu widzi instrukcje
; i katalog przykladow, nawet jesli programu nie uruchomi.
Filename: "{win}\explorer.exe"; Parameters: """{app}"""; Description: "Otwórz folder programu"; Flags: nowait postinstall skipifsilent
