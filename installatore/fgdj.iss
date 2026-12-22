; Installatore di FG DJ STUDIO. Si crea con crea.py, che passa:
;   Versione, Motore (cartella con python e modello), Preparati, Uscita,
;   Leggero (se c'è: solo i file dell'app, per gli aggiornamenti)

[Setup]
AppId={{7C0B8E52-5B0E-4C39-9E0C-FD6D15D1A0F6}
AppName=FG DJ STUDIO
AppVersion={#Versione}
AppVerName=FG DJ STUDIO {#Versione}
AppPublisher=FG DJ STUDIO
VersionInfoVersion={#Versione}
DefaultDirName={localappdata}\Programs\FG DJ STUDIO
DisableDirPage=no
UsePreviousAppDir=yes
DisableProgramGroupPage=yes
DefaultGroupName=FG DJ STUDIO
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern
SetupIconFile={#Preparati}\app\assets\logo.ico
UninstallDisplayIcon={app}\FG DJ STUDIO.exe
UninstallDisplayName=FG DJ STUDIO
OutputDir={#Uscita}
Compression=lzma2/normal
LZMAUseSeparateProcess=yes
LZMANumBlockThreads=2
SolidCompression=yes
CloseApplications=no
#ifdef Leggero
OutputBaseFilename=FG-DJ-STUDIO-aggiornamento
#else
OutputBaseFilename=Installa-FG-DJ-STUDIO
#endif

[Languages]
Name: "it"; MessagesFile: "compiler:Languages\Italian.isl"

[Tasks]
Name: "desktop"; Description: "Metti l'icona sul desktop"

[Files]
Source: "{#Preparati}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
#ifndef Leggero
Source: "{#Motore}\python\*"; DestDir: "{app}\python"; Excludes: "__pycache__"; Flags: recursesubdirs ignoreversion
Source: "{#Motore}\app\modello\*"; DestDir: "{app}\app\modello"; Flags: recursesubdirs ignoreversion
#endif

[Icons]
Name: "{group}\FG DJ STUDIO"; Filename: "{app}\FG DJ STUDIO.exe"
Name: "{group}\Installa chat AI"; Filename: "{app}\app\install_ai.bat"
Name: "{group}\Istruzioni"; Filename: "{app}\LEGGIMI.txt"
Name: "{autodesktop}\FG DJ STUDIO"; Filename: "{app}\FG DJ STUDIO.exe"; Tasks: desktop

[Run]
Filename: "{app}\FG DJ STUDIO.exe"; Description: "Apri FG DJ STUDIO"; Flags: nowait postinstall skipifsilent
Filename: "{app}\FG DJ STUDIO.exe"; Flags: nowait; Check: Riavvia

[UninstallDelete]
; File che Python crea da solo usando l'app; i dati stanno altrove.
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\app"
Type: files; Name: "{app}\errore.txt"
Type: dirifempty; Name: "{app}"

[Code]
const
  Aperto = 'FGDJSTUDIO-aperto';

function Riavvia: Boolean;
begin
  Result := ExpandConstant('{param:RIAVVIA|0}') = '1';
end;

function AttendiChiusura(Secondi: Integer): Boolean;
var
  Volte: Integer;
begin
  Volte := 0;
  while CheckForMutexes(Aperto) and (Volte < Secondi * 4) do begin
    Sleep(250);
    Volte := Volte + 1;
  end;
  Result := not CheckForMutexes(Aperto);
end;

function InitializeSetup: Boolean;
begin
  Result := True;
  if Riavvia then begin
    { L'app ha appena avviato l'aggiornamento e si sta chiudendo. }
    Result := AttendiChiusura(90);
    Sleep(1500);
  end else
    while Result and CheckForMutexes(Aperto) do
      Result := SuppressibleMsgBox('FG DJ STUDIO è aperto. Chiudilo e premi OK per continuare.',
        mbInformation, MB_OKCANCEL, IDCANCEL) = IDOK;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
#ifdef Leggero
  if not FileExists(ExpandConstant('{app}\python\python.exe')) then
    Result := 'Questo file aggiorna soltanto. Installa prima FG DJ STUDIO con Installa-FG-DJ-STUDIO.exe.';
#endif
end;

function InitializeUninstall: Boolean;
begin
  Result := True;
  while Result and CheckForMutexes(Aperto) do
    Result := SuppressibleMsgBox('FG DJ STUDIO è aperto. Chiudilo e premi OK per continuare.',
      mbInformation, MB_OKCANCEL, IDCANCEL) = IDOK;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Dati: String;
begin
  Dati := ExpandConstant('{localappdata}\FG DJ STUDIO');
  if (CurUninstallStep = usPostUninstall) and DirExists(Dati) then
    if SuppressibleMsgBox('Vuoi cancellare anche libreria, scalette, brani separati e chat AI?' + #13#10 +
      'Se pensi di reinstallare l''app scegli No. I tuoi file musicali non vengono toccati in nessun caso.',
      mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
      DelTree(Dati, True, True, True);
end;
