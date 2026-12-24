param(
    [string]$Iscc = "ISCC.exe",
    [switch]$Release,
    [switch]$SourceArchive
)
$ErrorActionPreference = "Stop"
if ($Release) {
    throw 'Release blocked. Complete the dependency review, source hosting and publisher approval in installer/THIRD_PARTY.md before enabling distribution.'
}
Push-Location $PSScriptRoot
try {
    $recipe = python installer/source_bundle.py --codec-id
    $stamp = 'build/recorder/recipe.txt'
    if ($LASTEXITCODE -or !$recipe -or !(Test-Path $stamp) -or (Get-Content $stamp -Raw).Trim() -ne $recipe) {
        throw 'Codec source or recipe changed. Run prepare_independent.ps1 in a clean build tree.'
    }
    python -c "from installer.verify_media import preflight; import sysconfig, pathlib; preflight(pathlib.Path(sysconfig.get_path('platlib')))"
    if ($LASTEXITCODE -ne 0) { throw 'Independent PyAV preflight failed.' }
    if (-not (Get-Command $Iscc -ErrorAction SilentlyContinue)) {
        foreach ($base in @("${env:ProgramFiles(x86)}", "$env:LOCALAPPDATA\Programs", "$env:ProgramFiles")) {
            $candidate = Join-Path $base 'Inno Setup 6\ISCC.exe'
            if (Test-Path -LiteralPath $candidate) {
                $Iscc = $candidate
                break
            }
        }
    }
    if (-not (Get-Command $Iscc -ErrorAction SilentlyContinue)) {
        throw "Install Inno Setup 6 or supply -Iscc with the path to ISCC.exe."
    }
    if (-not $env:LIBCLANG_PATH) {
        $clang = python -c "import importlib.util,pathlib; s=importlib.util.find_spec('clang'); print(pathlib.Path(s.origin).parent/'native' if s and s.origin else '')"
        if ($clang -and (Test-Path "$clang\libclang.dll")) { $env:LIBCLANG_PATH = $clang }
    }
    cmake -S native/audio_processing -B build/dsp -G 'Visual Studio 17 2022' -A x64
    if ($LASTEXITCODE -ne 0) { throw 'SpeexDSP configuration failed.' }
    cmake --build build/dsp --config Release
    if ($LASTEXITCODE -ne 0) { throw 'SpeexDSP build failed.' }
    cargo build --manifest-path native/collider_transport/Cargo.toml --release --locked
    if ($LASTEXITCODE -ne 0) { throw 'Transport build failed.' }
    $version = python -c "import sys; sys.path.insert(0, 'backend'); from config import APP_VERSION; print(APP_VERSION)"
    if ($LASTEXITCODE -ne 0 -or $version -notmatch '^\d+\.\d+\.\d+$') { throw 'Invalid app version.' }

    cmake -S native/windows_media -B build/windows_media -G 'Visual Studio 17 2022' -A x64
    if ($LASTEXITCODE) { throw 'Windows Media Foundation configuration failed.' }
    cmake --build build/windows_media --config Release
    if ($LASTEXITCODE) { throw 'Windows Media Foundation build failed.' }
    python -m PyInstaller --noconfirm installer/ColliderTalk-Independent.spec
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }

    $folder = 'dist\ColliderTalk-Independent'
    if (-not (Test-Path "$folder\_internal\collider_transport.dll") -or
        (Get-ChildItem -LiteralPath $folder -Recurse -File -Filter 'TeamTalk5*') -or
        (Select-String -Path 'build\ColliderTalk-Independent\PYZ-00.toc' -Pattern "'(backend\.)?(TeamTalk5|teamtalk_client)'")) {
        throw 'Unexpected client transport in independent package.'
    }

    python installer/package_notices.py
    if ($LASTEXITCODE -ne 0) { throw 'Independent package inventory failed.' }

    python tests/check_codec_payload.py
    if ($LASTEXITCODE) { throw 'Packaged audio or video check failed.' }

    if ($SourceArchive) {
        python installer/source_bundle.py --bundle
        if ($LASTEXITCODE) { throw 'Corresponding source archive failed.' }
    } else {
        Write-Host 'Local evaluation build: third-party source ZIP generation skipped. Any existing source ZIP is from a previous build. Use -SourceArchive when preparing matching release sources.'
    }

    & $Iscc /Q /DLocalEvaluation "/DMyAppVersion=$version" installer\ColliderTalk-Independent.iss
    if ($LASTEXITCODE -ne 0) { throw 'Inno Setup failed.' }
    $package = Join-Path $PSScriptRoot 'dist_installer\ColliderTalk-Independent-Setup.exe'
    $hash = (Get-FileHash -LiteralPath $package -Algorithm SHA256).Hash.ToLower()
    Set-Content -LiteralPath "$package.sha256" -Value "$hash  ColliderTalk-Independent-Setup.exe" -Encoding ASCII
    Write-Host "Installer created at $package"
} finally {
    Pop-Location
}
