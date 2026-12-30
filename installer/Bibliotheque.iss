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

[Run]
Filename: "{app}\Bibliotheque.exe"; Description: "Launch Bibliotheque"; Flags: postinstall nowait skipifsilent
