"""Build private PyAV bindings against the shared Windows LGPL FFmpeg variant."""
import hashlib
import subprocess
import sys
import tarfile
import tempfile
import json
from source_bundle import check, digest
import zipfile
from pathlib import Path

from verify_media import ROOT, AV_WHEEL, local_av, verify_av_libraries

BUILD = ROOT / "build"
NATIVE = BUILD / "recorder"


def main():
    wheels = BUILD / "media-wheels"
    wheels.mkdir(parents=True, exist_ok=True)
    ffmpeg = NATIVE / "prefix/shared"
    receipt = NATIVE / "av-inputs.json"
    inputs = {p.name: digest(p) for p in (ffmpeg / "bin").glob("*.dll")}
    if len(inputs) != 7:
        raise ValueError("Build shared FFmpeg first")
    if receipt.exists() and json.loads(receipt.read_text()) == inputs:
        with zipfile.ZipFile(local_av()) as archive:
            verify_av_libraries(archive)
        print("Reusing verified local PyAV wheel")
        return
    with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
        with tarfile.open(check("av-19.1.0.tar.gz")) as archive:
            archive.extractall(tmp, filter="data")
        source = Path(tmp) / "av-19.1.0"
        subprocess.run([sys.executable, "setup.py", f"--ffmpeg-dir={ffmpeg}", "bdist_wheel"],
                       cwd=source, check=True)
        subprocess.run([sys.executable, "-m", "delvewheel", "repair", "--add-path",
                        ffmpeg / "bin", "-w", tmp, source / "dist" / AV_WHEEL], check=True)
        built = Path(tmp) / AV_WHEEL
        with zipfile.ZipFile(built) as archive:
            entries = {Path(n).name: hashlib.sha256(archive.read(n)).hexdigest()
                       for n in archive.namelist() if n.lower().endswith(".dll")}
            (NATIVE / "av-libraries.json").write_text(json.dumps(entries, sort_keys=True, indent=2))
            verify_av_libraries(archive)
        built.replace(wheels / AV_WHEEL)
        (wheels / (AV_WHEEL + ".sha256")).write_text(
            hashlib.sha256((wheels / AV_WHEEL).read_bytes()).hexdigest() + "\n")
        receipt.write_text(json.dumps(inputs, sort_keys=True))


if __name__ == "__main__":
    main()
