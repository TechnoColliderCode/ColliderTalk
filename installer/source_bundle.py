"""Stage verified third-party archives and the exact local build instructions."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import tarfile
import tempfile
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CACHE = ROOT / "build/source-cache"
LOCK = json.loads((HERE / "source-lock.json").read_text())
CODECS = ("FFmpeg-", "libvpx-", "zlib-")
NAME = "ColliderTalk-Independent-Sources.zip"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check(name, fetch=False):
    meta = LOCK[name]
    if Path(name).name != name or not meta["url"].startswith("https://"):
        raise ValueError("Unexpected source entry")
    target = CACHE / name
    if fetch and not target.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
            part = Path(tmp) / name
            with urllib.request.urlopen(meta["url"], timeout=180) as response, part.open("wb") as out:
                shutil.copyfileobj(response, out)
            if digest(part) != meta["sha256"]:
                raise ValueError("Source download mismatch " + name)
            part.replace(target)
    if not target.is_file() or digest(target) != meta["sha256"]:
        raise ValueError("Missing or incorrect source " + name + ". Run installer/source_bundle.py --fetch")
    return target


def inputs():
    for name in LOCK:
        if name.startswith(CODECS):
            yield name


def bundle():
    output = ROOT / "dist_installer" / NAME
    output.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        staged = Path(tmp) / NAME
        with zipfile.ZipFile(staged, "w") as z:
            for name in LOCK:
                z.write(check(name), "build/source-cache/" + name)
            for name in ("source-lock.json", "source_bundle.py", "build_codecs.sh", "build_av.py",
                         "verify_media.py", "ffmpeg-prerequisite.ps1", "requirements-independent.txt", "THIRD_PARTY.md",
                         "DISTRIBUTION.md", "SOURCE_DOWNLOADS.md"):
                z.write(HERE / name, "installer/" + name)
            for name in ("prepare_independent.ps1", "native/audio_processing/CMakeLists.txt",
                         "native/audio_processing/exports.def", "native/collider_transport/Cargo.lock",
                         "native/windows_media/CMakeLists.txt", "native/windows_media/reader.cpp"):
                z.write(ROOT / name, name)
            z.write(HERE / "SOURCES.md", "README.txt")
            z.write(HERE / "SOURCES.md", "installer/SOURCES.md")
            notices = ROOT / "dist/ColliderTalk-Independent/_internal/licenses"
            if not (notices / "NOTICES.txt").is_file():
                raise ValueError("Generate the binary inventory first")
            for path in sorted(notices.rglob("*")):
                if path.is_file():
                    z.write(path, "licenses/" + path.relative_to(notices).as_posix())
        with zipfile.ZipFile(staged) as z:
            if z.testzip():
                raise ValueError("Invalid source ZIP")
            for name, entry in LOCK.items():
                with z.open("build/source-cache/" + name) as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() != entry["sha256"]:
                        raise ValueError("Mismatched source bundle " + name)
        staged.replace(output)
    output.with_suffix(".zip.sha256").write_text(digest(output) + "  " + NAME + "\n", encoding="ascii")
    print(f"Verified {len(LOCK)} source inputs in {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--extract-codecs", action="store_true")
    parser.add_argument("--bundle", action="store_true")
    parser.add_argument("--codec-id", action="store_true")
    args = parser.parse_args()
    if args.codec_id:
        identity = {name: LOCK[name]["sha256"] for name in inputs()}
        identity["script"] = digest(HERE / "build_codecs.sh")
        print(hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest())
        raise SystemExit
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda n: check(n, args.fetch), inputs() if args.extract_codecs else LOCK))
    if args.extract_codecs:
        for name in inputs():
            with tarfile.open(check(name)) as archive:
                archive.extractall(ROOT / "build/recorder", filter="data")
    if args.bundle:
        bundle()
