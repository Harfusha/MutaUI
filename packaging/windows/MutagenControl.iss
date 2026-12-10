#define MyAppName "Mutagen Control"
#ifndef MyAppVersion
#error MyAppVersion must be supplied by the build
#endif
#define MyAppPublisher "Mutagen Control"
#define MyAppExeName "MutagenControl.exe"

[Setup]
AppId={{A247AF73-13F8-4D45-B7FC-F0AB374677A0}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\Mutagen Control
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
OutputDir=..\..\dist
OutputBaseFilename=MutagenControl-{#MyAppVersion}-windows-x64-setup
ArchitecturesInstallIn64BitMode=x64compatible
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#MyAppExeName}
DisableProgramGroupPage=yes
LicenseFile=..\..\LICENSE

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "czech"; MessagesFile: "compiler:Languages\Czech.isl"

[CustomMessages]
english.AdditionalShortcuts=Additional shortcuts:
english.ExplorerSendToTask=Add "Mutagen Control" to File Explorer Send To menu (optional)
czech.AdditionalShortcuts=Další zástupci:
czech.ExplorerSendToTask=Přidat „Mutagen Control“ do nabídky Odeslat v Průzkumníku (volitelné)

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalShortcuts}"; Flags: unchecked
Name: "explorersendto"; Description: "{cm:ExplorerSendToTask}"; GroupDescription: "{cm:AdditionalShortcuts}"; Flags: unchecked

[Files]
Source: "..\..\dist-fast\MutagenControl\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\NOTICE.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\licenses\LGPL-3.0.txt"; DestDir: "{app}\licenses"; Flags: ignoreversion
Source: "..\..\licenses\LGPL-2.1.txt"; DestDir: "{app}\licenses"; Flags: ignoreversion

[Icons]
Name: "{group}\Mutagen Control"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\Mutagen Control"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
Name: "{usersendto}\Mutagen Control.lnk"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--open-folder"; Tasks: explorersendto

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: postinstall nowait skipifsilent unchecked
