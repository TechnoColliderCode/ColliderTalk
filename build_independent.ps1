param(
    [string]$Iscc = "ISCC.exe"
)
$ErrorActionPreference = "Stop"
Push-Location $PSScriptRoot
try {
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

    $options = @(
        '--noconfirm', '--noupx', '--onedir', '--windowed', '--name', 'ColliderTalk-Independent',
        '--specpath', 'build', '--paths', "$PSScriptRoot\backend",
        '--add-binary', "$PSScriptRoot\native\collider_transport\target\release\collider_transport.dll;.",
        '--add-binary', "$PSScriptRoot/build/dsp/Release/collider_dsp.dll;.",
        '--exclude-module', 'TeamTalk5', '--exclude-module', 'backend.TeamTalk5',
        '--exclude-module', 'teamtalk_client', '--exclude-module', 'backend.teamtalk_client',
        '--exclude-module', 'media_bot.runtime', '--exclude-module', 'media_bot.client',
        '--add-data', "$PSScriptRoot\backend\sounds;backend/sounds",
        '--add-data', "$PSScriptRoot\backend\sound_schemes;backend/sound_schemes",
        '--add-data', "$PSScriptRoot\native\collider_transport\licenses;licenses",
        '--collect-data', 'imageio_ffmpeg'
    )
    if (Test-Path backend\nvdaControllerClient.dll) {
        $options += @('--add-binary', "$PSScriptRoot\backend\nvdaControllerClient.dll;backend",
                      '--add-data', "$PSScriptRoot\backend\nvdaControllerClient_LICENSE.txt;backend")
    }
    python -m PyInstaller @options independent.py
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }

    $folder = 'dist\ColliderTalk-Independent'
    if (-not (Test-Path "$folder\_internal\collider_transport.dll") -or
        (Get-ChildItem -LiteralPath $folder -Recurse -File -Filter 'TeamTalk5*') -or
        (Select-String -Path 'build\ColliderTalk-Independent\PYZ-00.toc' -Pattern "'(backend\.)?(TeamTalk5|teamtalk_client)'")) {
        throw 'Unexpected client transport in independent package.'
    }

    & $Iscc /Q "/DMyAppVersion=$version" installer\ColliderTalk-Independent.iss
    if ($LASTEXITCODE -ne 0) { throw 'Inno Setup failed.' }
    $package = Join-Path $PSScriptRoot 'dist_installer\ColliderTalk-Independent-Setup.exe'
    $hash = (Get-FileHash -LiteralPath $package -Algorithm SHA256).Hash.ToLower()
    Set-Content -LiteralPath "$package.sha256" -Value "$hash  ColliderTalk-Independent-Setup.exe" -Encoding ASCII
    Write-Host "Installer created at $package"
} finally {
    Pop-Location
}
