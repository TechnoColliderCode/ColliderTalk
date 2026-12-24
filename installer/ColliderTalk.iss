#define MyAppName "ColliderTalk"
#define MyAppPublisher "Techno Collider/Blazy Enterprises"
#define MyAppExeName "ColliderTalk.exe"

[Setup]
AppId={{1D5278A6-BB8B-4F1B-9F30-443C9B6B69A4}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\ColliderTalk
DefaultGroupName=ColliderTalk
AllowNoIcons=yes
OutputDir=..\dist_installer
OutputBaseFilename=ColliderTalk-Setup
Compression=lzma
SolidCompression=yes
WizardStyle=classic dynamic
DisableWelcomePage=no
DisableDirPage=no
DisableProgramGroupPage=no
AlwaysShowDirOnReadyPage=yes
AlwaysShowGroupOnReadyPage=yes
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
Source: "..\dist\ColliderTalk\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\ColliderTalk"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall ColliderTalk"; Filename: "{uninstallexe}"
Name: "{autodesktop}\ColliderTalk"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch ColliderTalk"; Flags: nowait postinstall skipifsilent

[InstallDelete]
Type: files; Name: "{userprograms}\ColliderTalk.lnk"; Check: IsLegacyShortcut('{userprograms}')
Type: files; Name: "{userdesktop}\ColliderTalk.lnk"; Check: IsLegacyShortcut('{userdesktop}')

[Code]
function IsLegacyShortcut(Folder: String): Boolean;
var
  Shell, Link: Variant;
  Path, Target: String;
begin
  Result := False;
  Path := ExpandConstant(Folder + '\ColliderTalk.lnk');
  Target := ExpandConstant('{localappdata}\Programs\ColliderTalk\{#MyAppExeName}');
  if not FileExists(Path) or (CompareText(ExpandConstant('{app}\{#MyAppExeName}'), Target) <> 0) then
    Exit;
  try
    Shell := CreateOleObject('WScript.Shell');
    Link := Shell.CreateShortcut(Path);
    Result := (CompareText(Link.TargetPath, Target) = 0) and
              (Link.Description = 'ColliderTalk by {#MyAppPublisher}');
  except
    Log('Could not check legacy shortcut ' + Path);
  end;
end;
