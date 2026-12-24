# Exercise the real [Files] rule with a disposable Inno wrapper. No existing
# installation ID, shell integration, uninstaller, elevation or registry entry.
param([string]$Iscc = 'ISCC.exe')
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$source = Join-Path $root 'dist\ColliderTalk-Independent'
if (!(Test-Path -LiteralPath "$source\_internal\licenses\NOTICES.txt")) { throw 'Build notices first.' }
if (!(Get-Command $Iscc -ErrorAction SilentlyContinue)) {
    foreach ($base in @("${env:ProgramFiles(x86)}", "$env:LOCALAPPDATA\Programs", "$env:ProgramFiles")) {
        $candidate = Join-Path $base 'Inno Setup 6\ISCC.exe'
        if (Test-Path -LiteralPath $candidate) { $Iscc = $candidate; break }
    }
}
$id = [guid]::NewGuid().ToString()
$work = Join-Path $root "build\install-$id"
$target = Join-Path $work 'payload'
$rule = 'Source: "..\dist\ColliderTalk-Independent\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs'
$iss = Get-Content -LiteralPath "$root\installer\ColliderTalk-Independent.iss" -Raw
if (($iss -split '\[Files\]')[1].Split('[')[0].Trim() -cne $rule) { throw 'Review changed Inno file rules.' }
$rule = $rule.Replace('..\dist\ColliderTalk-Independent', $source)
New-Item -ItemType Directory -Path $work | Out-Null
@"
[Setup]
AppName=ColliderTalk Payload Test
AppId=$id
AppVersion=1
DefaultDirName=$target
UsePreviousAppDir=no
PrivilegesRequired=lowest
CreateUninstallRegKey=no
Uninstallable=no
CloseApplications=no
RestartApplications=no
Compression=none
OutputDir=$work
OutputBaseFilename=Check
[Files]
$rule
"@ | Set-Content -LiteralPath "$work\check.iss" -Encoding utf8BOM
& $Iscc /Q "$work\check.iss"
if ($LASTEXITCODE) { throw 'Could not compile the isolated payload check.' }
$run = Start-Process -FilePath "$work\Check.exe" -WindowStyle Hidden -Wait -PassThru -ArgumentList '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP-'
if ($run.ExitCode) { throw 'Payload installation failed.' }
$files = Get-ChildItem -LiteralPath $source -File -Recurse
foreach ($file in $files) {
    $installed = $target + $file.FullName.Substring($source.Length)
    if ((Get-FileHash -LiteralPath $installed).Hash -ne (Get-FileHash -LiteralPath $file.FullName).Hash) {
        throw "Mismatch in $installed"
    }
}
if ((Get-ChildItem -LiteralPath $target -Recurse -File).Count -ne $files.Count) { throw 'Unexpected extra files.' }
Write-Output "Verified $($files.Count) installed files including notices in $target"
