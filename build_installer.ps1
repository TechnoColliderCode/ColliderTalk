param(
    [switch]$SkipExe
)

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $projectRoot

$distDir = Join-Path $projectRoot "dist\ColliderTalk"
$distExe = Join-Path $distDir "ColliderTalk.exe"
$distExeHashFile = Join-Path $distDir "ColliderTalk.exe.sha256"

# Read the app version from backend\config.py so exe and installer stay in sync.
$configPath = Join-Path $projectRoot "backend\config.py"
$configText = Get-Content -LiteralPath $configPath -Raw
if ($configText -match 'APP_VERSION\s*=\s*"([0-9]+\.[0-9]+\.[0-9]+)"') {
    $appVersion = $Matches[1]
} else {
    throw "APP_VERSION was not found in $configPath"
}
$fileVersion = "$appVersion.0"
$versionTuple = (($appVersion.Split('.') + @('0', '0', '0'))[0..3]) -join ', '

# Regenerate the exe version resource so it always matches APP_VERSION.
$versionInfoPath = Join-Path $projectRoot "build\version_info.txt"
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $versionInfoPath) | Out-Null
$versionInfo = @"
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=($versionTuple),
    prodvers=($versionTuple),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '040904B0',
        [
          StringStruct('CompanyName', 'Techno Collider/Blazy Enterprises'),
          StringStruct('FileDescription', 'ColliderTalk TeamTalk5 Client'),
          StringStruct('FileVersion', '$fileVersion'),
          StringStruct('InternalName', 'ColliderTalk'),
          StringStruct('LegalCopyright', 'Techno Collider/Blazy Enterprises'),
          StringStruct('OriginalFilename', 'ColliderTalk.exe'),
          StringStruct('ProductName', 'ColliderTalk'),
          StringStruct('ProductVersion', '$fileVersion')
        ]
      )
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"@
Set-Content -LiteralPath $versionInfoPath -Value $versionInfo -Encoding ASCII

# Always rebuild the exe unless -SkipExe is given. This stops old code from
# being packed into a new installer.
if (-not $SkipExe -or -not (Test-Path $distExe)) {
    $env:PYINSTALLER_CONFIG_DIR = Join-Path $projectRoot "build\pyinstaller_cache"
    New-Item -ItemType Directory -Force -Path $env:PYINSTALLER_CONFIG_DIR | Out-Null
    python -m PyInstaller --noconfirm .\ColliderTalk.spec
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $distExe)) {
        throw "PyInstaller failed with exit code $LASTEXITCODE"
    }
}

# PyInstaller --noconfirm deletes the old hash file, so always write a new one.
$exeHash = (Get-FileHash -LiteralPath $distExe -Algorithm SHA256).Hash.ToLower()
Set-Content -LiteralPath $distExeHashFile -Value "$exeHash  ColliderTalk.exe" -Encoding ASCII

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

Compress-Archive -Path (Join-Path $distDir '*') -DestinationPath $zipPath -Force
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
VersionInfoVersion=$fileVersion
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
