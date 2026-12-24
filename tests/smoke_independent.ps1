# Check the independent package before starting it on the offscreen Qt platform.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$dist = Join-Path $root 'dist\ColliderTalk-Independent'
$exe = Join-Path $dist 'ColliderTalk-Independent.exe'
$library = Join-Path $dist '_internal\collider_transport.dll'
$release = Join-Path $root 'native\collider_transport\target\release\collider_transport.dll'
if ((Get-FileHash $library).Hash -ne (Get-FileHash $release).Hash) {
    throw 'Packaged transport differs from the local release build.'
}
if ((Get-FileHash "$dist/_internal/collider_dsp.dll").Hash -ne (Get-FileHash "$root/build/dsp/Release/collider_dsp.dll").Hash) {
    throw 'Packaged speech processor differs from the local release build.'
}
if (Get-ChildItem -LiteralPath $dist -Recurse -File -Filter 'TeamTalk5*') {
    throw 'Vendor files found. Refusing to start.'
}
@"
import sys, pathlib, pefile
from PyInstaller.archive.readers import CArchiveReader
exe = pathlib.Path(sys.argv[1])
modules = CArchiveReader(str(exe)).open_embedded_archive('PYZ.pyz').toc
if not {'prism', 'prism.core', 'independent_client', 'bearware_store', 'ui.bearware_dialog'}.issubset(modules) or any(
    name.lower().split('.')[-1] in ('teamtalk5', 'teamtalk_client', 'imageio_ffmpeg', 'tkinter') for name in modules
):
    sys.exit('Unexpected backend modules. Refusing to start.')
licenses = exe.parent / '_internal/licenses'
notice = (licenses / 'NOTICES.txt').read_text(encoding='utf-8')
for required in ['PySide6_Essentials ', 'PySide6_Addons ', 'shiboken6 ', 'av ', 'numpy ',
                 'backend/ffmpeg.exe', 'Local FFmpeg recorder SHA-256', 'ColliderTalk-Independent-Sources.zip',
                 'qt5-6.12.1-ci.tar.gz', 'qt-ffmpeg-9.0.2.tar.gz', 'libvpx-1.17.0.tar.gz',
                 'Qt6Core.dll', 'qwindows.dll', 'ffmpegmediaplugin.dll', 'FFmpeg runtime reports',
                 'prismatoid 0.18.4 ', 'prism/_native/prism.dll', 'prism/_native/_prism_cffi.pyd', 'opusic-sys ', 'speex-sys ', 'speexdsp-resampler ']:
    if required not in notice:
        sys.exit('Missing inventory entry: ' + required)
for name in ['upstream/FFmpeg-n9.0.2.tar.gz.txt', 'upstream/llvm-3.6.2.src.tar.xz.txt',
             'upstream/mesa-11.2.2.tar.xz.txt', 'upstream/qtbase-everywhere-src-6.12.1.tar.xz.txt',
             'upstream/x264-c24e06c2e184345ceb33eb20a15d1024d9fd3497.tar.gz.txt', 'LGPL-3.0.txt', 'GPL-3.0.txt', 'LGPL-2.1.txt', 'MPL-2.0.txt', 'cargo/Opus.txt',
             'prismatoid/NOTICE', 'prismatoid/LICENSE', 'prismatoid/LICENSES/nvdaController/lgpl-2.1.txt',
             'prismatoid/LICENSES/simdutf/apache-2.0.txt', 'cargo/Speex.txt', 'SpeexDSP-upstream.txt', 'KissFFT.txt', 'python/CPython.txt']:
    if not (licenses / name).stat().st_size:
        sys.exit('Missing license: ' + name)
count = 0
for path in exe.parent.rglob('*'):
    if path.suffix.lower() not in ('.dll', '.exe', '.pyd'):
        continue
    if 'virtualkeyboard' in path.name.lower() or path.relative_to(exe.parent).as_posix() not in notice:
        sys.exit('Unexpected or unlisted component: ' + path.name)
    with pefile.PE(str(path), fast_load=True) as pe:
        pe.parse_data_directories(directories=[1, 13])
        for group in ('DIRECTORY_ENTRY_IMPORT', 'DIRECTORY_ENTRY_DELAY_IMPORT'):
            if any(b'teamtalk5' in entry.dll.lower() for entry in getattr(pe, group, [])):
                sys.exit('Unexpected vendor dependency. Refusing to start.')
    count += 1
print(f'Checked {count} native binaries and the Python archive.')
"@ | python - $exe
if ($LASTEXITCODE -ne 0) { throw 'Package verification failed.' }
$previousProfile = $env:APPDATA
$previousQt = $env:QT_QPA_PLATFORM
$temp = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))
$process = $null
try {
    $env:APPDATA = $temp.FullName
    $env:QT_QPA_PLATFORM = 'offscreen'
    $process = Start-Process -FilePath $exe -WorkingDirectory $dist -PassThru -WindowStyle Hidden
    Start-Sleep -Seconds 5
    $process.Refresh()
    if ($process.HasExited) { throw 'The preview exited during startup.' }
    $modules = $process.Modules.ModuleName
    if ($modules -contains 'TeamTalk5.dll' -or $modules -notcontains 'qoffscreen.dll' -or
        -not (Test-Path (Join-Path $temp.FullName 'ColliderTalk-Independent\recordings')) -or
        (Test-Path (Join-Path $temp.FullName 'ColliderTalk'))) {
        throw 'Unexpected application startup state.'
    }
    Write-Output 'Independent preview started offscreen with an isolated profile and no TeamTalk5.dll.'
} finally {
    $env:APPDATA = $previousProfile
    $env:QT_QPA_PLATFORM = $previousQt
    if ($process -and -not $process.HasExited) {
        $process.Kill()
        $process.WaitForExit()
    }
    if ($temp.Parent.FullName -eq ([IO.Path]::GetTempPath()).TrimEnd('\') -and
        $temp.Name -match '^[a-f0-9-]{36}$') {
        Remove-Item -LiteralPath $temp.FullName -Recurse -Force
    }
}
