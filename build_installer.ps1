$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $projectRoot

$distExe = Join-Path $projectRoot "dist\ColliderTalk.exe"
if (-not (Test-Path $distExe)) {
    $env:PYINSTALLER_CONFIG_DIR = Join-Path $projectRoot "build\pyinstaller_cache"
    New-Item -ItemType Directory -Force -Path $env:PYINSTALLER_CONFIG_DIR | Out-Null
    python -m PyInstaller --noconfirm .\ColliderTalk.spec
}

$installerOutDir = Join-Path $projectRoot "dist_installer"
# IExpress/makecab fail on spaces in paths, so build in a temp folder without spaces.
$payloadDir = Join-Path $env:TEMP "ColliderTalkInstaller"
$zipPath = Join-Path $payloadDir "ColliderTalk.zip"
$sedPath = Join-Path $payloadDir "ColliderTalk.sed"
$tmpPackage = Join-Path $payloadDir "ColliderTalk-Setup.exe"
$packagePath = Join-Path $installerOutDir "ColliderTalk-Setup.exe"
$installCmd = Join-Path $projectRoot "installer\install_collider.cmd"
$iexpress = Join-Path $env:WINDIR "System32\iexpress.exe"

if (Test-Path $payloadDir) {
    Remove-Item -LiteralPath $payloadDir -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $installerOutDir | Out-Null
New-Item -ItemType Directory -Force -Path $payloadDir | Out-Null

Compress-Archive -Path $distExe -DestinationPath $zipPath -Force
Copy-Item -LiteralPath $installCmd -Destination (Join-Path $payloadDir "install_collider.cmd") -Force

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
TargetName=$tmpPackage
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

# LZX compression of the ~224 MB payload takes several minutes; wait for it.
$proc = Start-Process -FilePath $iexpress -ArgumentList "/N", "/Q", $sedPath -PassThru -WorkingDirectory $payloadDir
$proc.WaitForExit()
if ($proc.ExitCode -ne 0 -or -not (Test-Path $tmpPackage)) {
    throw "IExpress failed with exit code $($proc.ExitCode)"
}

Copy-Item -LiteralPath $tmpPackage -Destination $packagePath -Force
$hash = (Get-FileHash -LiteralPath $packagePath -Algorithm SHA256).Hash.ToLower()
Set-Content -LiteralPath "$packagePath.sha256" -Value "$hash  ColliderTalk-Setup.exe" -Encoding ASCII

Write-Host "Installer created at $packagePath" -ForegroundColor Green
