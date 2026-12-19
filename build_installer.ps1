$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $projectRoot

$env:PYINSTALLER_CONFIG_DIR = Join-Path $projectRoot "build\pyinstaller_cache"
New-Item -ItemType Directory -Force -Path $env:PYINSTALLER_CONFIG_DIR | Out-Null

python -m PyInstaller --noconfirm .\ColliderTalk.spec

$installerOutDir = Join-Path $projectRoot "dist_installer"
$payloadDir = Join-Path $projectRoot "build\installer_payload"
$zipPath = Join-Path $payloadDir "ColliderTalk.zip"
$sedPath = Join-Path $payloadDir "ColliderTalk.sed"
$installCmd = Join-Path $projectRoot "installer\install_collider.cmd"
$distDir = Join-Path $projectRoot "dist\ColliderTalk"
$iexpress = Join-Path $env:WINDIR "System32\iexpress.exe"

New-Item -ItemType Directory -Force -Path $installerOutDir | Out-Null
New-Item -ItemType Directory -Force -Path $payloadDir | Out-Null

if (Test-Path $zipPath) {
    Remove-Item -LiteralPath $zipPath -Force
}

Compress-Archive -Path (Join-Path $distDir "*") -DestinationPath $zipPath -Force

$packagePath = Join-Path $installerOutDir "ColliderTalk-Setup.exe"

$sed = @"
[Version]
Class=IEXPRESS
SEDVersion=3
[Options]
PackagePurpose=InstallApp
ShowInstallProgramWindow=1
HideExtractAnimation=0
UseLongFileName=1
InsideCompressed=0
CAB_FixedSize=0
CAB_ResvCodeSigning=0
RebootMode=N
InstallPrompt=
DisplayLicense=
FinishMessage=ColliderTalk has been installed.
TargetName=$packagePath
FriendlyName=ColliderTalk Setup
AppLaunched=install_collider.cmd
PostInstallCmd=<None>
AdminQuietInstCmd=
UserQuietInstCmd=
SourceFiles=SourceFiles
VersionInfoVersion=1.0.0.0
VersionInfoCompany=Techno Collider/Blazy Enterprises
VersionInfoDescription=ColliderTalk Installer
[SourceFiles]
SourceFiles0=$payloadDir
[SourceFiles0]
%FILE0%= 
%FILE1%= 
[Strings]
FILE0=ColliderTalk.zip
FILE1=install_collider.cmd
"@

Set-Content -LiteralPath $sedPath -Value $sed -Encoding ASCII

if (-not (Test-Path $iexpress)) {
    throw "IExpress was not found at $iexpress"
}

& $iexpress /N /Q $sedPath

Write-Host "Installer created at $packagePath" -ForegroundColor Green
