#define MyAppName "Bibliotheque"
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{87D0DA50-E143-46B3-9CB5-9738398B7716}
AppName={#MyAppName}
AppVersion={#AppVersion}
AppVerName={#MyAppName} {#AppVersion}
DefaultDirName={localappdata}\Programs\Bibliotheque
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
; a running copy holds the global shortcut and its files
AppMutex=BibliothequeApp
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=..\assets\images\biblio.ico
UninstallDisplayIcon={app}\Bibliotheque.exe
OutputBaseFilename=Bibliotheque-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"

[Files]
Source: "..\dist\Bibliotheque\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Bibliotheque"; Filename: "{app}\Bibliotheque.exe"
Name: "{autodesktop}\Bibliotheque"; Filename: "{app}\Bibliotheque.exe"; Tasks: desktopicon

[Registry]
; The app adds these only when asked (Paramètres › Ouverture). Uninstalling removes them.
Root: HKCU; Subkey: "Software\Classes\*\shell\Bibliotheque.Preview"; ValueType: none; Flags: dontcreatekey uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Directory\shell\Bibliotheque.Search"; ValueType: none; Flags: dontcreatekey uninsdeletekey

; The choice of the global search shortcut (Paramètres › Recherche).
Root: HKCU; Subkey: "Software\bibliotheque\global-search"; ValueType: none; Flags: dontcreatekey uninsdeletekey

[Run]
Filename: "{app}\Bibliotheque.exe"; Description: "Launch Bibliotheque"; Flags: postinstall nowait skipifsilent

[Code]
var
  Spaces: TInputOptionWizardPage;

procedure InitializeWizard;
begin
  Spaces := CreateInputOptionPage(wpSelectTasks, 'Espaces de travail', 'Quels espaces voulez-vous ?',
    'Vous pourrez toujours ajouter ou retirer un espace plus tard dans l''application.', False, False);
  Spaces.Add('Enseignant');
  Spaces.Add('Personnel / Maison');
  Spaces.Add('Études / Recherche');
  Spaces.Add('Créatif / Design');
  Spaces.Add('Admin / Juridique');
  Spaces.Add('Programmeur');
  Spaces.Values[0] := True;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Ids: TArrayOfString;
  Chosen: String;
  I: Integer;
begin
  if CurStep <> ssPostInstall then exit;
  SetArrayLength(Ids, 6);
  Ids[0] := 'enseignant'; Ids[1] := 'personnel'; Ids[2] := 'etudes'; Ids[3] := 'creatif'; Ids[4] := 'admin'; Ids[5] := 'programmeur';
  Chosen := '';
  for I := 0 to 5 do
    if Spaces.Values[I] then Chosen := Chosen + Ids[I] + ',';
  SaveStringToFile(ExpandConstant('{app}\workspaces.txt'), Chosen, False);
end;
