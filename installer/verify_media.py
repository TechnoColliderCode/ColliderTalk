"""Compare packaged native files against verified wheels without executing them."""
import argparse
import hashlib
import json
import re
from pathlib import Path
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
AV_WHEEL = "av-19.1.0-cp314-cp314-win_amd64.whl"
WHEELS = {
    AV_WHEEL: None,
    "prismatoid-0.18.4-cp310-abi3-win_amd64.whl": "a143b223f9fc39c0401a03819b7d829544a90232c103cb85683985f881741540",
    "pyside6_addons-6.12.1-cp310-abi3-win_amd64.whl": "14c5264550e47d0a0647cee989bb1568021c37c8cec976c39a492a14e9ca2bb7",
}


def verify_av_libraries(archive):
    expected = json.loads((ROOT / "build/recorder/av-libraries.json").read_text())
    libraries = {re.sub(r"-[a-f0-9]{32}\.dll$", "", n) for n in expected}
    if len(expected) != 7 or libraries != {"avcodec-63", "avformat-63", "avdevice-63", "avfilter-12",
                                          "avutil-61", "swresample-7", "swscale-10"}:
        raise ValueError("Unexpected codec dependencies")
    actual = {Path(n).name: hashlib.sha256(archive.read(n)).hexdigest()
              for n in archive.namelist() if n.lower().endswith(".dll")}
    if actual != expected:
        raise ValueError("Unexpected PyAV shared libraries. Run prepare_independent.ps1.")


def wheel(filename, digest, fetch):
    path = ROOT / "build/media-wheels" / filename
    if not path.exists() and fetch:
        package, version = filename.split("-")[:2]
        with urllib.request.urlopen(f"https://pypi.org/pypi/{package}/{version}/json", timeout=20) as reply:
            files = json.load(reply)["urls"]
        url, = [f["url"] for f in files if f["filename"] == filename and f["digests"]["sha256"] == digest]
        if not url.startswith("https://files.pythonhosted.org/"):
            raise ValueError("Unexpected PyPI wheel host")
        with urllib.request.urlopen(url, timeout=60) as reply:
            data = reply.read(64 * 1024 * 1024)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("Unverified download " + filename)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError("Missing or incorrect wheel in build/media-wheels, run verify_media.py --fetch")
    return path


def local_av():
    receipt = ROOT / "build/media-wheels" / (AV_WHEEL + ".sha256")
    if not receipt.is_file():
        raise ValueError("Missing local PyAV build. Run prepare_independent.ps1.")
    return wheel(AV_WHEEL, receipt.read_text().strip(), False)


def preflight(base):
    with zipfile.ZipFile(local_av()) as archive:
        verify_av_libraries(archive)
        expected = {n for n in archive.namelist() if n.startswith(("av/", "av.libs/")) and media(n)}
        actual = {p.relative_to(base).as_posix() for folder in ("av", "av.libs")
                  for p in (base / folder).rglob("*") if media(p.relative_to(base).as_posix())}
        if actual != expected or any((base / n).read_bytes() != archive.read(n) for n in expected):
            raise ValueError("Activate build/independent-env after running prepare_independent.ps1.")


def media(name):
    if name.startswith(("av/", "prism/_native/")):
        return name.endswith((".pyd", ".dll"))
    if name.startswith("av.libs/"):
        return name.endswith(".dll")
    if name.startswith("imageio_ffmpeg/"):
        return name.endswith(".exe")
    return (name.startswith("PySide6/") and name.endswith(".dll") and
            Path(name).name.startswith(("avcodec-", "avformat-", "avutil-", "swscale-",
                                        "swresample-", "avdevice-", "avfilter-", "ffmpegmedia", "windowsmedia")))


def verify(base, fetch=False):
    actual = {p.relative_to(base).as_posix() for p in base.rglob("*") if media(p.relative_to(base).as_posix())}
    report = []
    for filename, digest in WHEELS.items():
        path = local_av() if filename == AV_WHEEL else wheel(filename, digest, fetch)
        with zipfile.ZipFile(path) as z:
            if filename == AV_WHEEL:
                verify_av_libraries(z)
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
            names = sorted(n for n in z.namelist() if media(n))
            if filename.startswith("pyside6_addons-"):
                names = [n for n in names if Path(n).name.lower() == "windowsmediaplugin.dll"]
            if not names:
                raise ValueError("Empty media wheel " + filename)
            for name in names:
                if name not in actual or (base / name).read_bytes() != z.read(name):
                    raise ValueError("Missing or different packaged binary " + name)
                actual.remove(name)
            report.append(f"{filename} | SHA-256 {digest} | {len(names)} matching native files")
    if AV_WHEEL in WHEELS:
        recorder = ROOT / "build/recorder/FFmpeg-n9.0.2/ffmpeg.exe"
        if (base / "backend/ffmpeg.exe").read_bytes() != recorder.read_bytes():
            raise ValueError("Wrong standalone FFmpeg recorder")
        report.append("Local FFmpeg recorder SHA-256 " + hashlib.sha256(recorder.read_bytes()).hexdigest())
        reader = ROOT / "build/windows_media/Release/collider_windows_media.exe"
        if (base / "backend/collider_windows_media.exe").read_bytes() != reader.read_bytes():
            raise ValueError("Wrong Windows Media Foundation reader")
        report.append("Local Windows Media Foundation reader SHA-256 " + hashlib.sha256(reader.read_bytes()).hexdigest())
    if actual:
        raise ValueError("Unreviewed media files " + str(sorted(actual)))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fetch", action="store_true", help="Fetch missing hash-pinned wheels from PyPI")
    args = parser.parse_args()
    print("\n".join(verify(ROOT / "dist/ColliderTalk-Independent/_internal", args.fetch)))
