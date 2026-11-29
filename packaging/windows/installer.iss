; installer.iss
; -------------
; Inno Setup recipe for the Windows installer (PGSL-PDF-Toolkit-<version>-Windows-Setup.exe).
;
; Build the app first, then the installer (on Windows, with Inno Setup 6):
;     uv run pyinstaller pdf-toolkit.spec --noconfirm
;     "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" /DAppVersion=0.3.1 packaging\windows\installer.iss
;
; GitHub's "Build apps" workflow does both steps by itself.
;
; What the installer does for the user:
;   - Next -> Install -> Finish, no admin password needed (installs just for
;     them; an admin can choose "all users" instead)
;   - Start menu entry, optional desktop icon
;   - "Launch PGSL PDF Toolkit" tick box at the end
;   - an uninstaller (Settings -> Apps, or the Start menu)
;   - installing a newer version over an older one just updates it

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

#define AppName "PGSL PDF Toolkit"
#define ExeName "pgsl-pdf-toolkit.exe"
#define Root "..\.."

[Setup]
; AppId identifies the app for updates and uninstall. Never change it.
AppId={{4B96025E-12D3-4168-969F-5D62A7DE6350}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=PGSL Team, IIT Ropar
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; Install without admin rights by default; admins may pick "all users".
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=commandline dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#Root}
OutputBaseFilename=PGSL-PDF-Toolkit-{#AppVersion}-Windows-Setup
SetupIconFile={#Root}\src\pdf_toolkit\resources\icons\app.ico
UninstallDisplayIcon={app}\{#ExeName}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; Close the app if it is running while updating or uninstalling.
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
; The whole PyInstaller folder: the .exe and the _internal folder it needs.
Source: "{#Root}\dist\pgsl-pdf-toolkit\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; Remove the old program files before updating, so no stale files are left.
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#ExeName}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#ExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#ExeName}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent
