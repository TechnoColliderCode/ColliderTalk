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
WizardStyle=classic dynamic
DisableWelcomePage=no
DisableDirPage=no
DisableProgramGroupPage=no
DisableReadyPage=no
DisableFinishedPage=no
AlwaysShowDirOnReadyPage=yes
AlwaysShowGroupOnReadyPage=yes
ArchitecturesAllowed=x64compatible
InfoBeforeFile=BeforeInstall.txt
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\{#MyAppExeName}
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription=ColliderTalk-Independent Local Evaluation Installer
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion={#MyAppVersion}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Types]
Name: "full"; Description: "Client with additional notification sounds"
Name: "client"; Description: "Client with standard sounds"
Name: "custom"; Description: "Custom installation"; Flags: iscustom

[Components]
Name: "client"; Description: "ColliderTalk client, standard sounds and third-party notices"; Types: full client custom; Flags: fixed
Name: "sounds"; Description: "Additional sound schemes (Bell and Soft)"; Types: full

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\ColliderTalk-Independent\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Components: client
Source: "..\build\notification-tones\schemes\*"; DestDir: "{app}\_internal\backend\sound_schemes"; Flags: ignoreversion recursesubdirs; Components: sounds

[Icons]
Name: "{group}\ColliderTalk-Independent"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall ColliderTalk-Independent"; Filename: "{uninstallexe}"
Name: "{autodesktop}\ColliderTalk-Independent"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

Name: "{group}\Third-party notices"; Filename: "{app}\_internal\licenses\NOTICES.txt"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent unchecked
Filename: "{app}\_internal\licenses\NOTICES.txt"; Description: "Read third-party notices and source information"; Flags: shellexec postinstall skipifsilent unchecked
