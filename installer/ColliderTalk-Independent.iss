#ifndef LocalEvaluation
  #error Redistribution review incomplete. Use build_independent.ps1 for a local evaluation build.
#endif
#define MyAppName "ColliderTalk-Independent"
#define MyAppPublisher "Techno Collider/Blazy Enterprises"
#define MyAppExeName "ColliderTalk-Independent.exe"

[Setup]
AppId={{20DE6C74-8E29-45DA-A861-230D089151FA}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\ColliderTalk-Independent
DefaultGroupName=ColliderTalk-Independent
AllowNoIcons=yes
OutputDir=..\dist_installer
OutputBaseFilename=ColliderTalk-Independent-Setup
Compression=lzma
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\{#MyAppExeName}
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription=ColliderTalk-Independent Local Evaluation Installer
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion={#MyAppVersion}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop icon"; GroupDescription: "Additional icons:"; Flags: unchecked

[Files]
Source: "..\dist\ColliderTalk-Independent\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\ColliderTalk-Independent"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall ColliderTalk-Independent"; Filename: "{uninstallexe}"
Name: "{autodesktop}\ColliderTalk-Independent"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
