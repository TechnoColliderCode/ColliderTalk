"""Inventory the actual frozen tree without loading the TeamTalk client SDK."""
import ast
import ctypes
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib
import urllib.request

import pefile
from verify_media import verify

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "dist/ColliderTalk-Independent"
BIN = APP / "_internal"
OUT = BIN / "licenses"
NATIVE = ROOT / "native/collider_transport"
SPDX = "https://raw.githubusercontent.com/spdx/license-list-data/v3.26.0/text/"
TEXTS = {
    "LGPL-3.0": "996af0513df21f7496288951c41428a03c174e9e4a9d63665c57d670f845ccb1",
    "GPL-3.0": "fb981668c18a279e285fc4d83fba1e836cc84dd4daa73c9697d3cfd2d8aca6e0",
    "GPL-2.0": "aaf135472f81c5b4a0dca9367e5bb5e9750032b5bebe5442b36e4c0a47430df3",
    "LGPL-2.1": "5749785c8bdefafcb5d798270ed0a967036fe2ca63dcedade1627565dfef81d2",
    "MPL-2.0": "66a3107d5ad6a058aab753eaac2047ccb2ed0e39465dd0fe5844da3e300d5172",
}


def copy(source, dest):
    path = OUT / dest
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, path)


def texts():
    for key, expected in TEXTS.items():
        path = ROOT / "build" / (key + ".txt")
        if not path.exists():
            url = SPDX + key + (".txt" if key == "MPL-2.0" else "-only.txt")
            with urllib.request.urlopen(url, timeout=20) as response:
                blob = response.read(100000)
            if hashlib.sha256(blob).hexdigest() != expected:
                raise ValueError("Unexpected license download " + key)
            path.write_bytes(blob)
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError("Incorrect cached license " + key)
        copy(path, path.name)


def python_packages(lines):
    copy(Path(sys.base_prefix) / "LICENSE.txt", "python/CPython.txt")
    version = sys.version.split()[0]
    lines.extend(["", "Python and frozen dependencies", f"CPython {version} https://www.python.org/ftp/python/{version}/"])
    toc = ast.literal_eval((ROOT / "build/ColliderTalk-Independent/Analysis-00.toc").read_text())
    site = Path(sys.prefix) / "Lib/site-packages"
    files = {Path(path) for table in toc if isinstance(table, list) for item in table
             if isinstance(item, tuple) and len(item) == 3 and isinstance(item[1], str)
             for path in [item[1]] if Path(path).is_relative_to(site)}
    # Filter automatic Qt plugins discarded by the spec.
    files = {p for p in files if p.suffix.lower() != ".dll" or (BIN / p.relative_to(site)).exists()}
    for dist in sorted(metadata.distributions(), key=lambda d: d.name.lower()):
        paths = dist.files or []
        if not any(dist.locate_file(f) in files for f in paths):
            continue
        name = dist.name
        license_id = dist.metadata.get("License-Expression") or dist.metadata.get("License") or "See included notice"
        lines.append(f"{name} {dist.version} | {license_id.splitlines()[0][:140]} | https://pypi.org/project/{name}/{dist.version}/")
        for f in paths:
            if ".." in f.parts or not f.name.lower().startswith(("license", "authors", "copying", "notice")):
                continue
            if f.name.startswith("LicenseRef-Qt-Commercial"):
                continue
            copy(dist.locate_file(f), Path("python") / name / f)


def crates(lines):
    meta = json.loads(subprocess.check_output(["cargo", "metadata", "--locked", "--offline",
        "--format-version", "1", "--filter-platform", "x86_64-pc-windows-msvc"], cwd=NATIVE))
    lock = tomllib.loads((NATIVE / "Cargo.lock").read_text())["package"]
    selected = set()
    lines.extend(["", "Windows Cargo graph including build tools (not all are linked)"])
    for crate in sorted(meta["packages"], key=lambda p: p["name"]):
        name, version = crate["name"], crate["version"]
        if name == "collider_transport":
            continue
        selected.add((name, version))
        folder = Path(crate["manifest_path"]).parent
        lines.append(f"{name} {version} | {crate['license']} | https://crates.io/crates/{name}/{version}")
        notices = [p for p in folder.iterdir() if p.is_file() and p.name.upper().startswith(("LICENSE", "COPYING", "NOTICE"))]
        if not notices:
            raise ValueError("Review missing crate license " + name)
        for path in notices:
            copy(path, f"cargo/{name}-{version}/{path.name}")
        if name == "opusic-sys":
            copy(folder / "opus/COPYING", "cargo/Opus.txt")
            lines.append("Vendored Opus " + (folder / "opus/package_version").read_text().strip())
        if name == "speex-sys":
            copy(folder / "speex/COPYING", "cargo/Speex.txt")
    lines.extend(["", "Additional lockfile entries outside this Windows graph"])
    for package in lock:
        n, v = package["name"], package["version"]
        if (n, v) not in selected and "source" in package:
            lines.append(f"{n} {v} https://crates.io/crates/{n}/{v}")
    copy(NATIVE / "Cargo.lock", "cargo/Cargo.lock")
    dsp = ROOT / "build/dsp/_deps/speexdsp-src"
    copy(dsp / "COPYING", "SpeexDSP-upstream.txt")
    kiss = (dsp / "libspeexdsp/kiss_fft.c").read_text().split("*/", 1)[0]
    (OUT / "KissFFT.txt").write_text(kiss.removeprefix("/*"), encoding="utf-8")


def multimedia(lines):
    lines.extend(["", "FFmpeg runtime reports"])
    exe, = (BIN / "imageio_ffmpeg/binaries").glob("ffmpeg*.exe")
    for option in ("-version", "-L"):
        lines.append(subprocess.check_output([exe, option], stderr=subprocess.STDOUT).decode(errors="replace"))
    for folder in ("av.libs", "PySide6"):
        base = BIN / folder
        lines.append(folder)
        with os.add_dll_directory(str(base)):
            for file in sorted(base.glob("*.dll")):
                lib = file.name.split("-")[0]
                if lib not in ("avutil", "avcodec", "avdevice", "avformat", "avfilter", "swresample", "swscale"):
                    continue
                dll = ctypes.CDLL(str(file))
                for suffix in ("license", "configuration"):
                    fn = getattr(dll, lib + "_" + suffix)
                    fn.restype = ctypes.c_char_p
                    if suffix == "license" or lib == "avcodec":
                        value = fn().decode()
                        if suffix == "license" and "LGPL" not in value:
                            raise ValueError("Review linked FFmpeg license for " + file.name)
                        if suffix == "configuration" and any(flag in value.split() for flag in
                                ("--enable-gpl", "--enable-nonfree", "--enable-libx264", "--enable-libx265")):
                            raise ValueError("Review linked FFmpeg options for " + file.name)
                        lines.append(file.name + " " + value)
                if lib == "avutil":
                    dll.av_version_info.restype = ctypes.c_char_p
                    lines.append("FFmpeg " + dll.av_version_info().decode())


def inventory(lines):
    paths = sorted(p for p in APP.rglob("*") if p.suffix.lower() in (".dll", ".exe", ".pyd"))
    names = {p.name.lower() for p in paths}
    if any("virtualkeyboard" in n or n.startswith("teamtalk5") for n in names):
        raise ValueError("Unexpected Qt Virtual Keyboard or vendor binary")
    if "nvdacontrollerclient.dll" in names or not {"prism.dll", "_prism_cffi.pyd"} <= names:
        raise ValueError("Unexpected screen reader dependencies")
    lines.extend(["", "NVDA speech and braille via Prism. See prismatoid/NOTICE.",
                  "", "Native files including Qt plugins and bindings, SHA-256"])
    for file in paths:
        with pefile.PE(str(file), fast_load=True) as pe:
            pe.parse_data_directories(directories=[1, 13])
            for table in ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT"):
                for item in getattr(pe, table, []):
                    dep = item.dll.decode().lower()
                    if dep.startswith("qt6") and dep not in names:
                        raise ValueError(f"{file.name} requires missing {dep}")
        lines.append(hashlib.sha256(file.read_bytes()).hexdigest() + "  " + file.relative_to(APP).as_posix())


if __name__ == "__main__":
    lines = [(ROOT / "installer/THIRD_PARTY.md").read_text(encoding="utf-8")]
    texts()
    python_packages(lines)
    crates(lines)
    multimedia(lines)
    lines.append("Media wheel checks (byte identity only, not redistribution rights)")
    lines.extend(verify(BIN, fetch=True))
    inventory(lines)
    (OUT / "NOTICES.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
