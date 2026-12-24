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
    Invoke-PreviewUv pip install --python $tools --only-binary :all: setuptools==84.2.1 cython==3.3.2 wheel==0.48.0 delvewheel==1.13.4 packaging==26.4 pefile==2024.8.26
    & $tools installer/build_av.py
    if ($LASTEXITCODE) { throw 'Private PyAV build failed.' }
    Invoke-PreviewUv pip install --python $python --only-binary :all: --reinstall-package av -r installer/requirements-independent.txt build/media-wheels/av-19.1.0-cp314-cp314-win_amd64.whl
    Invoke-PreviewUv pip check --python $python
} finally {
    Pop-Location
}
