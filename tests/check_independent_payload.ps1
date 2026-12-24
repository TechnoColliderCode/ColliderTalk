# Exercise the real payload and shortcut tasks with a disposable Inno wrapper.
# Shortcut targets are redirected to the test folder. No production shell integration,
# installation ID, uninstaller, elevation or registry entry.
param([string]$Iscc = 'ISCC.exe', [switch]$SourceArchive)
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
$artifacts = @('ColliderTalk-Independent-Setup.exe')
if ($SourceArchive) { $artifacts += 'ColliderTalk-Independent-Sources.zip' }
foreach ($name in $artifacts) {
    $path = Join-Path $output $name
    $checksum = ((Get-Content -LiteralPath "$path.sha256" -Raw).Trim() -split '\s+')
    if ($checksum.Count -ne 2 -or $checksum[1] -cne $name -or
        $checksum[0] -ne (Get-FileHash -LiteralPath $path).Hash) { throw "Invalid checksum for $name" }
}
if ($SourceArchive) {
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
} else {
    & python (Join-Path $root 'installer\source_bundle.py')
    if ($LASTEXITCODE) { throw 'Pinned source inputs failed verification.' }
    Write-Output 'Verified pinned source inputs without requiring a generated source ZIP.'
}
$id = [guid]::NewGuid().ToString()
$work = Join-Path $root "build\install-$id"
$target = Join-Path $work 'payload'
$tones = Join-Path $root 'backend\sound_schemes'
$iss = Get-Content -LiteralPath "$root\installer\ColliderTalk-Independent.iss" -Raw
$rules = ($iss -split '\[Files\]')[1].Split('[')[0].Trim()
$expected = @(
    'Source: "..\dist\ColliderTalk-Independent\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs'
    'Source: "..\backend\sound_schemes\*"; DestDir: "{app}\_internal\backend\sound_schemes"; Flags: ignoreversion recursesubdirs'
    'Source: "ffmpeg-prerequisite.ps1"; Flags: dontcopy'
)
if (($rules -replace "\r","") -cne ($expected -join "`n")) { throw 'Review changed Inno file rules.' }
$rules = $rules.Replace('..\dist\ColliderTalk-Independent', $source).Replace('..\backend\sound_schemes', $tones).Replace('ffmpeg-prerequisite.ps1', (Join-Path $root 'installer\ffmpeg-prerequisite.ps1'))
if ($iss -match '(?m)^\[(Types|Components)\]') { throw 'Unexpected component-selection page.' }
$tasks = ($iss -split '\[Tasks\]')[1].Split('[')[0].Trim()
$shortcutRoot = "$work\shortcuts\{param:TESTCASE|default}"
$icons = ($iss -split '\[Icons\]')[1].Split('[')[0].Trim()
$icons = (($icons -split '\r?\n' | Where-Object { $_ -and $_ -notmatch '\{uninstallexe\}' }) -join "`n").Replace(
    '{group}', "$shortcutRoot\StartMenu").Replace('{autodesktop}', "$shortcutRoot\Desktop").Replace(
    '{userappdata}\Microsoft\Internet Explorer\Quick Launch', "$shortcutRoot\QuickLaunch").Replace(
    '{#MyAppExeName}', 'ColliderTalk-Independent.exe')
if ($tasks -notmatch '(?m)^Name: "desktopicon";.*Flags: unchecked' -or
    $tasks -notmatch '(?m)^Name: "quicklaunchicon";.*Flags: unchecked') { throw 'Review shortcut task definitions.' }
foreach ($setting in 'WizardStyle=classic dynamic','DisableWelcomePage=no','DisableDirPage=no',
    'DisableProgramGroupPage=no','DisableReadyPage=no','DisableFinishedPage=no','AllowNoIcons=yes') {
    if ($iss -notmatch ('(?m)^' + [regex]::Escape($setting) + '\r?$')) { throw "Missing wizard setting $setting" }
}
$finish = ($iss -split '\[Run\]')[1].Split('[')[0].Trim().Replace('{#MyAppExeName}', 'ColliderTalk-Independent.exe').Replace('{#MyAppName}', 'ColliderTalk-Independent')
foreach ($line in $finish -split '\r?\n') {
    if ($line -notmatch 'Flags:.*postinstall.*skipifsilent.*unchecked') { throw 'Review changed finish-page action.' }
}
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
DisableWelcomePage=no
DisableDirPage=no
DisableReadyPage=no
DisableFinishedPage=no
InfoBeforeFile=$root\installer\BeforeInstall.txt
[Tasks]
$tasks
[Files]
$rules
[InstallDelete]
$cleanup
[Icons]
$icons
[Run]
$finish
[Code]
$code
"@ | Set-Content -LiteralPath "$work\check.iss" -Encoding utf8BOM
& $Iscc /Q "$work\check.iss"
if ($LASTEXITCODE) { throw 'Could not compile the isolated payload check.' }
foreach ($scenario in 'default','shortcuts') {
    $destination = Join-Path $target $scenario
    New-Item -ItemType Directory -Path "$destination\_internal\backend", "$destination\_internal\av.libs" -Force | Out-Null
    Set-Content -LiteralPath "$destination\_internal\backend\ffmpeg.exe" -Value 'obsolete test fixture'
    Set-Content -LiteralPath "$destination\_internal\av.libs\obsolete.dll" -Value 'obsolete test fixture'
    $chosenTasks = if ($scenario -eq 'shortcuts') { '/TASKS=desktopicon,quicklaunchicon' } else { '' }
    $run = Start-Process -FilePath "$work\Check.exe" -WindowStyle Hidden -Wait -PassThru -ArgumentList "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- /TESTCASE=$scenario $chosenTasks /DIR=`"$destination`""
    if ($run.ExitCode) { throw 'Payload installation failed.' }
    $roots = @($source, $tones)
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
    $links = Join-Path $work "shortcuts\$scenario"
    $shell = New-Object -ComObject WScript.Shell
    $client = Join-Path $destination 'ColliderTalk-Independent.exe'
    foreach ($folder in 'StartMenu','Desktop','QuickLaunch') {
        $link = Join-Path $links "$folder\ColliderTalk-Independent.lnk"
        $expectedLink = $folder -eq 'StartMenu' -or $scenario -eq 'shortcuts'
        if ((Test-Path -LiteralPath $link) -ne $expectedLink) { throw "Unexpected $folder shortcut for $scenario" }
        if ($expectedLink) {
            $shortcut = $shell.CreateShortcut($link)
            if ($shortcut.TargetPath -ne $client -or $shortcut.WorkingDirectory -ne $destination) {
                throw "Wrong shortcut target for $folder"
            }
        }
    }
    $notice = $shell.CreateShortcut((Join-Path $links 'StartMenu\Third-party notices.lnk'))
    if ($notice.TargetPath -ne (Join-Path $destination '_internal\licenses\NOTICES.txt')) {
        throw 'Wrong third-party notice shortcut.'
    }
    Write-Output "Verified $count installed files including every sound scheme and expected shortcuts for $scenario."
}
