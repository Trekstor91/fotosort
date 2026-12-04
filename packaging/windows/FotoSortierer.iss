; Inno Setup – erzeugt FotoSortierer-Setup.exe mit Startmenü-Eintrag und Deinstallation.
; Vorher: pyinstaller packaging/FotoSortierer.spec --noconfirm   (erzeugt dist\FotoSortierer\)
; Bauen:  iscc packaging\windows\FotoSortierer.iss
; Signiert: iscc /DSIGNIEREN "/Sfotosign=pwsh -NoProfile -File $q<Pfad>\sign.ps1$q $f" packaging\windows\FotoSortierer.iss
;           (Installer und Deinstallationsprogramm werden dann mit sign.ps1 signiert)

#define AppName "FotoSortierer"
#define AppVersion "1.2.1"

[Setup]
AppId={{6C1F0E52-4F3B-4C55-9C1E-0B7F3E2A9D41}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
OutputDir=..\..\dist
OutputBaseFilename=FotoSortierer-Setup
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
WizardStyle=modern
UninstallDisplayIcon={app}\FotoSortierer.exe
#ifdef SIGNIEREN
SignTool=fotosign
SignedUninstaller=yes
#endif

[Languages]
Name: "german"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\..\dist\FotoSortierer\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\FotoSortierer.exe"
Name: "{group}\{#AppName} deinstallieren"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\FotoSortierer.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\FotoSortierer.exe"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
