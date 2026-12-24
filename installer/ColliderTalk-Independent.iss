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
MinVersion=10.0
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
Name: "sounds"; Description: "Additional sound schemes"; Types: full

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\ColliderTalk-Independent\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Components: client
Source: "..\backend\sound_schemes\*"; DestDir: "{app}\_internal\backend\sound_schemes"; Flags: ignoreversion recursesubdirs; Components: sounds
Source: "ffmpeg-prerequisite.ps1"; Flags: dontcopy

[InstallDelete]
Type: files; Name: "{app}\_internal\backend\ffmpeg.exe"
Type: files; Name: "{app}\_internal\av.libs\*.dll"

[Icons]
Name: "{group}\ColliderTalk-Independent"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall ColliderTalk-Independent"; Filename: "{uninstallexe}"
Name: "{autodesktop}\ColliderTalk-Independent"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

Name: "{group}\Third-party notices"; Filename: "{app}\_internal\licenses\NOTICES.txt"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent unchecked
Filename: "{app}\_internal\licenses\NOTICES.txt"; Description: "Read third-party notices and source information"; Flags: shellexec postinstall skipifsilent unchecked

[Code]
const
  FFmpegURL = 'https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-full_build.zip';
  FFmpegArchive = 'ffmpeg-9.1-full_build.zip';
  FFmpegHash = 'f9a83be8f97b8989a223a15e4af234accd0842bacf7c126af5a3aae759785e48';

var
  FFmpegPage: TDownloadWizardPage;

procedure InitializeWizard;
begin
  FFmpegPage := CreateDownloadPage('Download separate FFmpeg',
    'FFmpeg is required for advanced media compatibility, recording and media bot processing.', nil);
  FFmpegPage.ShowBaseNameInsteadOfUrl := True;
end;

function RunFFmpegHelper(const Mode: String; var ExitCode: Integer): Boolean;
var
  Params: String;
begin
  Params := '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' +
    ExpandConstant('{tmp}\ffmpeg-prerequisite.ps1') + '" -Mode ' + Mode;
  if Mode = 'Install' then
    Params := Params + ' -Archive "' + ExpandConstant('{tmp}\') + FFmpegArchive + '"';
  Result := Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    Params, ExpandConstant('{tmp}'), SW_HIDE, ewWaitUntilTerminated, ExitCode);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ExitCode: Integer;
begin
  Result := '';
  try
    ExtractTemporaryFile('ffmpeg-prerequisite.ps1');
    if not RunFFmpegHelper('Detect', ExitCode) then
      RaiseException('Could not check for a separate FFmpeg installation.');
    if ExitCode = 0 then
      Exit;
    if ExitCode <> 2 then
      RaiseException('FFmpeg detection failed. Check your Windows configuration.');
    if WizardSilent then
      DownloadTemporaryFile(FFmpegURL, FFmpegArchive, FFmpegHash, nil)
    else begin
      FFmpegPage.Clear;
      FFmpegPage.Add(FFmpegURL, FFmpegArchive, FFmpegHash);
      FFmpegPage.Show;
      try
        FFmpegPage.Download;
      finally
        FFmpegPage.Hide;
      end;
    end;
    if not RunFFmpegHelper('Install', ExitCode) then
      RaiseException('Could not launch the separate FFmpeg installer.');
    if ExitCode <> 0 then
      RaiseException('Could not install FFmpeg. Install a compatible FFmpeg build separately and retry Setup.');
  except
    Result := GetExceptionMessage;
  end;
end;