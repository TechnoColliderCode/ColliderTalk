#define MyAppName "ColliderTalk"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "Techno Collider/Blazy Enterprises"
#define MyAppExeName "ColliderTalk.exe"

[Setup]
AppId={{1D5278A6-BB8B-4F1B-9F30-443C9B6B69A4}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL=https://example.invalid/
AppSupportURL=https://example.invalid/
AppUpdatesURL=https://example.invalid/
DefaultDirName={autopf}\ColliderTalk
DefaultGroupName=ColliderTalk
AllowNoIcons=yes
OutputDir=dist_installer
OutputBaseFilename=ColliderTalk-Setup
Compression=lzma
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\{#MyAppExeName}
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription=ColliderTalk Installer
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion={#MyAppVersion}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop icon"; GroupDescription: "Additional icons:"; Flags: unchecked

[Files]
Source: "dist\ColliderTalk\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\ColliderTalk"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall ColliderTalk"; Filename: "{uninstallexe}"
Name: "{autodesktop}\ColliderTalk"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch ColliderTalk"; Flags: nowait postinstall skipifsilent
