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
$output = Join-Path $root 'dist_installer'
foreach ($name in 'ColliderTalk-Independent-Setup.exe', 'ColliderTalk-Independent-Sources.zip') {
    $path = Join-Path $output $name
    $checksum = ((Get-Content -LiteralPath "$path.sha256" -Raw).Trim() -split '\s+')
    if ($checksum.Count -ne 2 -or $checksum[1] -cne $name -or
        $checksum[0] -ne (Get-FileHash -LiteralPath $path).Hash) { throw "Invalid checksum for $name" }
}
@'
import hashlib, json, pathlib, sys, zipfile
root = pathlib.Path(sys.argv[1])
with zipfile.ZipFile(root / "dist_installer/ColliderTalk-Independent-Sources.zip") as archive:
    for filename in ("installer/source-lock.json", "installer/build_codecs.sh", "installer/build_av.py",
                     "prepare_independent.ps1", "installer/source_bundle.py", "installer/ffmpeg-prerequisite.ps1"):
        if archive.read(filename) != (root / filename).read_bytes():
            sys.exit("Mismatched build input " + filename)
    base = root / "dist/ColliderTalk-Independent/_internal"
    for file in (base / "licenses").rglob("*"):
        if file.is_file() and file.read_bytes() != archive.read(file.relative_to(base).as_posix()):
            sys.exit("Mismatched license " + file.name)
    lock = json.loads(archive.read("installer/source-lock.json"))
    for filename, meta in lock.items():
        with archive.open("build/source-cache/" + filename) as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != meta["sha256"]:
                sys.exit("Mismatched upstream input " + filename)
    print(f"Source ZIP matches the build scripts, notices and {len(lock)} pinned inputs.")
'@ | python - $root
if ($LASTEXITCODE) { throw 'Source archive verification failed.' }
$id = [guid]::NewGuid().ToString()
$work = Join-Path $root "build\install-$id"
$target = Join-Path $work 'payload'
$tones = Join-Path $root 'backend\sound_schemes'
$iss = Get-Content -LiteralPath "$root\installer\ColliderTalk-Independent.iss" -Raw
$rules = ($iss -split '\[Files\]')[1].Split('[')[0].Trim()
$expected = @(
    'Source: "..\dist\ColliderTalk-Independent\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Components: client'
    'Source: "..\backend\sound_schemes\*"; DestDir: "{app}\_internal\backend\sound_schemes"; Flags: ignoreversion recursesubdirs; Components: sounds'
    'Source: "ffmpeg-prerequisite.ps1"; Flags: dontcopy'
)
if (($rules -replace "\r","") -cne ($expected -join "`n")) { throw 'Review changed Inno file rules.' }
$rules = $rules.Replace('..\dist\ColliderTalk-Independent', $source).Replace('..\backend\sound_schemes', $tones).Replace('ffmpeg-prerequisite.ps1', (Join-Path $root 'installer\ffmpeg-prerequisite.ps1'))
$components = ($iss -split '\[Types\]')[1].Split('[')[0]
$choices = ($iss -split '\[Components\]')[1].Split('[')[0]
$cleanup = ($iss -split '\[InstallDelete\]')[1].Split('[')[0]
$code = ($iss -split '\[Code\]')[1]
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
WizardStyle=classic dynamic
[Types]
$components
[Components]
$choices
[Files]
$rules
[InstallDelete]
$cleanup
[Code]
$code
"@ | Set-Content -LiteralPath "$work\check.iss" -Encoding utf8BOM
& $Iscc /Q "$work\check.iss"
if ($LASTEXITCODE) { throw 'Could not compile the isolated payload check.' }
foreach ($type in 'client','full') {
    $destination = Join-Path $target $type
    New-Item -ItemType Directory -Path "$destination\_internal\backend", "$destination\_internal\av.libs" -Force | Out-Null
    Set-Content -LiteralPath "$destination\_internal\backend\ffmpeg.exe" -Value 'obsolete test fixture'
    Set-Content -LiteralPath "$destination\_internal\av.libs\obsolete.dll" -Value 'obsolete test fixture'
    $run = Start-Process -FilePath "$work\Check.exe" -WindowStyle Hidden -Wait -PassThru -ArgumentList "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- /TYPE=$type /DIR=`"$destination`""
    if ($run.ExitCode) { throw 'Payload installation failed.' }
    $roots = @($source)
    if ($type -eq 'full') { $roots += $tones }
    $count = 0
    foreach ($folder in $roots) {
        $to = $destination
        if ($folder -eq $tones) { $to = Join-Path $to '_internal\backend\sound_schemes' }
        foreach ($file in Get-ChildItem -LiteralPath $folder -File -Recurse) {
            $installed = $to + $file.FullName.Substring($folder.Length)
            if ((Get-FileHash -LiteralPath $installed).Hash -ne (Get-FileHash -LiteralPath $file.FullName).Hash) {
                throw "Mismatch in $installed"
            }
            $count++
        }
    }
    if ((Get-ChildItem -LiteralPath $destination -Recurse -File).Count -ne $count) { throw 'Unexpected extra files.' }
    Write-Output "Verified $count installed files including notices for $type."
}
