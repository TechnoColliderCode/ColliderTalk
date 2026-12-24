"""Build private PyAV bindings against the shared Windows LGPL FFmpeg variant."""
import hashlib
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from verify_media import ROOT, AV_WHEEL, local_av, verify_av_libraries

SOURCE = "https://files.pythonhosted.org/packages/source/a/av/av-19.1.0.tar.gz"
SOURCE_SHA = "ad3b5d28670c1fe1ea8d4754f723ed9a05748fc882ff1af41455c9c76e6262b8"
BINARY = "https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/autobuild-2026-12-23-12-40/ffmpeg-n9.1-56-ge31618adba-win64-lgpl-shared-9.1.zip"
BINARY_SHA = "34a0ddaa6fb0332271b75da9f5f8cc75a08155990e5be2786678d6719e08a926"
BUILD = ROOT / "build"


def cached(name, url, digest):
    path = BUILD / name
    if not path.exists():
        with urllib.request.urlopen(url, timeout=120) as response:
            data = response.read(160 * 1024 * 1024)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("Unexpected download " + name)
        path.write_bytes(data)
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError("Wrong cached archive " + name)
    return path


def main():
    wheels = BUILD / "media-wheels"
    wheels.mkdir(parents=True, exist_ok=True)
    if (wheels / (AV_WHEEL + ".sha256")).exists():
        with zipfile.ZipFile(local_av()) as archive:
            verify_av_libraries(archive)
        print("Reusing verified local PyAV wheel")
        return
    with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
        with tarfile.open(cached("av.tar.gz", SOURCE, SOURCE_SHA)) as archive:
            archive.extractall(tmp, filter="data")
        with zipfile.ZipFile(cached("av-pinned.zip", BINARY, BINARY_SHA)) as archive:
            archive.extractall(tmp)
        source = Path(tmp) / "av-19.1.0"
        ffmpeg, = Path(tmp).glob("ffmpeg-*")
        subprocess.run([sys.executable, "setup.py", f"--ffmpeg-dir={ffmpeg}", "bdist_wheel"],
                       cwd=source, check=True)
        subprocess.run([sys.executable, "-m", "delvewheel", "repair", "--add-path",
                        ffmpeg / "bin", "-w", tmp, source / "dist" / AV_WHEEL], check=True)
        built = Path(tmp) / AV_WHEEL
        with zipfile.ZipFile(built) as archive:
            verify_av_libraries(archive)
        built.replace(wheels / AV_WHEEL)
        (wheels / (AV_WHEEL + ".sha256")).write_text(
            hashlib.sha256((wheels / AV_WHEEL).read_bytes()).hexdigest() + "\n")


if __name__ == "__main__":
    main()
