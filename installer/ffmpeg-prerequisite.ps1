param(
    [ValidateSet('Detect','Install')][string]$Mode = 'Detect',
    [string]$Archive
)
$ErrorActionPreference = 'Stop'
$expectedHash = 'f9a83be8f97b8989a223a15e4af234accd0842bacf7c126af5a3aae759785e48'
$programs = Join-Path $env:LOCALAPPDATA 'Programs'
$target = Join-Path $programs 'ColliderTalk-FFmpeg-9.1'

function Test-Provider([string]$Executable) {
    if (-not (Test-Path -LiteralPath $Executable -PathType Leaf)) { return $false }
    $required = @{
        '-encoders' = @('ffv1','pcm_s16le','h264_mf','aac_mf')
        '-decoders' = @('h264','hevc','aac','vp8')
        '-filters' = @('atempo','scale')
        '-devices' = @('gdigrab')
    }
    foreach ($flag in $required.Keys) {
        $report = & $Executable -hide_banner $flag 2>$null
        if ($LASTEXITCODE -ne 0) { return $false }
        foreach ($name in $required[$flag]) {
            if (-not ($report -match ('^\s*\S+\s+(?:d\s+)?' + [regex]::Escape($name) + '\s'))) {
                return $false
            }
        }
    }
    return $true
}

function Find-Provider {
    $candidates = @()
    foreach ($entry in $env:PATH.Split(';')) {
        $folder = $entry.Trim('"')
        if ([IO.Path]::IsPathRooted($folder)) { $candidates += Join-Path $folder 'ffmpeg.exe' }
    }
    foreach ($base in @($env:LOCALAPPDATA,$env:ProgramFiles)) {
        if (-not $base) { continue }
        foreach ($root in @('Microsoft\WinGet','WinGet')) {
            $candidates += Join-Path $base "$root\Links\ffmpeg.exe"
            $packages = Join-Path $base "$root\Packages"
            $candidates += @(Get-ChildItem -Path "$packages\Gyan.FFmpeg_*\*\bin\ffmpeg.exe" -File -ErrorAction SilentlyContinue | ForEach-Object FullName)
        }
        $candidates += @(Get-ChildItem -Path "$base\Programs\ColliderTalk-FFmpeg-*\bin\ffmpeg.exe" -File -ErrorAction SilentlyContinue | ForEach-Object FullName)
    }
    foreach ($candidate in $candidates | Select-Object -Unique) {
        if ($candidate -match '\\ColliderTalk(?:-Independent)?\\(?:_internal|backend)\\') { continue }
        if (Test-Provider $candidate) { return $candidate }
    }
}

try {
    $existing = Find-Provider
    if ($existing) { Write-Output "Compatible FFmpeg: $existing"; exit 0 }
    if ($Mode -eq 'Detect') { exit 2 }
    if (-not $Archive -or (Get-FileHash -LiteralPath $Archive -Algorithm SHA256).Hash -ne $expectedHash) {
        throw 'FFmpeg archive hash does not match the pinned upstream release.'
    }
    New-Item -ItemType Directory -Path $programs -Force | Out-Null
    if (Test-Path -LiteralPath $target) { throw "An incompatible installation already exists at $target. Move it or install a compatible FFmpeg separately." }
    $staging = Join-Path $programs ("ColliderTalk-FFmpeg-stage-" + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $staging | Out-Null
    try {
        Expand-Archive -LiteralPath $Archive -DestinationPath $staging
        $extracted = Join-Path $staging 'ffmpeg-9.1-full_build'
        if (-not (Test-Provider (Join-Path $extracted 'bin\ffmpeg.exe'))) { throw 'Downloaded FFmpeg lacks required features.' }
        Move-Item -LiteralPath $extracted -Destination $target
    } finally {
        $resolved = (Resolve-Path -LiteralPath $staging).Path
        if ($resolved -eq $staging -and $resolved.StartsWith($programs + '\', [StringComparison]::OrdinalIgnoreCase)) {
            Remove-Item -LiteralPath $resolved -Recurse -Force
        }
    }
    Write-Output "Installed separate FFmpeg: $target"
    exit 0
} catch {
    Write-Error $_ -ErrorAction Continue
    exit 1
}
