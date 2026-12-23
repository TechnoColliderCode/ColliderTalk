param(
    [string]$TeamTalkDll = "$PSScriptRoot\backend\TeamTalk5.dll",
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
    if (-not (Test-Path -LiteralPath $TeamTalkDll -PathType Leaf) -or
        (Split-Path -Leaf $TeamTalkDll) -ne 'TeamTalk5.dll') {
        throw "Supply the matching SDK library at backend\TeamTalk5.dll or use -TeamTalkDll."
    }
    $version = python -c "import sys; sys.path.insert(0, 'backend'); from config import APP_VERSION; print(APP_VERSION)"
    if ($LASTEXITCODE -ne 0 -or $version -notmatch '^\d+\.\d+\.\d+$') { throw 'Invalid app version.' }

    $options = @(
        '--noconfirm', '--noupx', '--onedir', '--windowed', '--name', 'ColliderTalk',
        '--specpath', 'build', '--paths', "$PSScriptRoot\backend",
        '--add-binary', "$((Resolve-Path -LiteralPath $TeamTalkDll).Path);backend",
        '--add-data', "$PSScriptRoot\backend\sounds;backend/sounds",
        '--add-data', "$PSScriptRoot\backend\sound_schemes;backend/sound_schemes",
        '--collect-data', 'imageio_ffmpeg'
    )
    if (Test-Path backend\nvdaControllerClient.dll) {
        $options += @('--add-binary', "$PSScriptRoot\backend\nvdaControllerClient.dll;backend",
                      '--add-data', "$PSScriptRoot\backend\nvdaControllerClient_LICENSE.txt;backend")
    }
    python -m PyInstaller @options main.py
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }

    & $Iscc /Q "/DMyAppVersion=$version" installer\ColliderTalk.iss
    if ($LASTEXITCODE -ne 0) { throw 'Inno Setup failed.' }
    $package = Join-Path $PSScriptRoot 'dist_installer\ColliderTalk-Setup.exe'
    $hash = (Get-FileHash -LiteralPath $package -Algorithm SHA256).Hash.ToLower()
    Set-Content -LiteralPath "$package.sha256" -Value "$hash  ColliderTalk-Setup.exe" -Encoding ASCII
    Write-Host "Installer created at $package"
} finally {
    Pop-Location
}
