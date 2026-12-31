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

[InstallDelete]
; program files only: an upgrade must not keep the libraries of the previous version
Type: filesandordirs; Name: "{app}\_internal"

[UninstallDelete]
; written by this installer (the workspaces chosen), not by the user
Type: files; Name: "{app}\workspaces.txt"

[Registry]
; The app adds these only when asked (Paramètres › Ouverture). Uninstalling removes them.
Root: HKCU; Subkey: "Software\Classes\*\shell\Bibliotheque.Preview"; ValueType: none; Flags: dontcreatekey uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Directory\shell\Bibliotheque.Search"; ValueType: none; Flags: dontcreatekey uninsdeletekey

; Settings (HKCU\Software\bibliotheque), libraries in Documents and application data are
; the user's: uninstalling leaves all of them.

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
