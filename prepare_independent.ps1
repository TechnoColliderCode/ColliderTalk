# Provision a separate preview environment without the stock PyAV codec wheel.
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    function Invoke-PreviewUv {
        & uv @args
        if ($LASTEXITCODE) { throw 'Preview dependency preparation failed.' }
    }
    foreach ($name in 'avtools', 'independent-env') {
        if (-not (Test-Path "build/$name/Scripts/python.exe")) {
            Invoke-PreviewUv venv --python 3.14 "build/$name"
        }
    }
    $tools = 'build/avtools/Scripts/python.exe'
    $python = 'build/independent-env/Scripts/python.exe'
    Invoke-PreviewUv pip install --python $tools --only-binary :all: setuptools==84.2.1 cython==3.3.2 wheel==0.48.0 delvewheel==1.13.4 packaging==26.4 pefile==2024.8.26 meson==1.13.1 ninja==1.13.2 pkgconf==3.0.7.post0
    & $tools installer/source_bundle.py --fetch
    if ($LASTEXITCODE) { throw 'Source verification failed.' }
    $recipe = & $tools installer/source_bundle.py --codec-id
    if ($LASTEXITCODE -or !$recipe) { throw 'Codec recipe check failed.' }
    $cache = "build/recorder/recipe.txt"
    if (!(Test-Path $cache) -or (Get-Content $cache -Raw).Trim() -ne $recipe) {
        if (Test-Path 'build/recorder/FFmpeg-n9.0.2') {
            throw 'Use a clean build directory for changed or incomplete codec sources.'
        }
        & $tools installer/source_bundle.py --extract-codecs
        if ($LASTEXITCODE) { throw 'Codec extraction failed.' }
        $make = 'build/recorder/make.exe'
        if (!(Test-Path $make)) {
            Invoke-WebRequest 'https://raw.githubusercontent.com/git-for-windows/git-sdk-64/b96cdf1d62480fed9b20678817120185cec5ed4e/usr/bin/make.exe' -OutFile $make
        }
        if ((Get-FileHash $make).Hash -ne '91B7E155590D59DB22E5EB0A3FFEEC6350149F70F9ED2C242D133E584EB72FEE') {
            throw 'GNU Make checksum mismatch.'
        }
        & "$env:ProgramFiles/Git/bin/bash.exe" installer/build_codecs.sh
        if ($LASTEXITCODE) { throw 'Codec build failed.' }
        Set-Content -LiteralPath $cache -Value $recipe -Encoding ascii
    }
    & $tools installer/build_av.py
    if ($LASTEXITCODE) { throw 'Private PyAV build failed.' }
    Invoke-PreviewUv pip install --python $python --only-binary :all: --reinstall-package av -r installer/requirements-independent.txt build/media-wheels/av-19.1.0-cp314-cp314-win_amd64.whl
    Invoke-PreviewUv pip check --python $python
} finally {
    Pop-Location
}
