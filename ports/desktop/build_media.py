"""Build a development PyAV against a codec-restricted local FFmpeg on Unix.

Install libvpx/zlib development packages, pkg-config and compiler tools first.
The pinned FFmpeg/PyAV source archives are verified with the existing source lock.
"""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend.platforms.runtime import target
from installer.source_bundle import LOCK, check


def run(args, cwd, env=None):
    subprocess.run(args, cwd=cwd, env=env, check=True)


def main():
    if target() not in ("macos", "linux"):
        raise SystemExit("For Unix desktop development only; Windows uses prepare_independent.ps1.")
    prefix = ROOT / "build/portable-media-collider"
    prefix.mkdir(parents=True, exist_ok=True)
    ffmpeg = next(name for name in LOCK if name.startswith("FFmpeg-"))
    av = next(name for name in LOCK if name.startswith("av-") and name.endswith(".tar.gz"))
    with tempfile.TemporaryDirectory(dir=prefix) as tmp:
        source = Path(tmp)
        with tarfile.open(check(ffmpeg, fetch=True)) as archive:
            archive.extractall(source, filter="data")
        tree = next(source.glob("FFmpeg-*"))
        # Qt Multimedia can load its own FFmpeg libraries before PyAV. Keep
        # the restricted codec stack in a distinct loader namespace on Unix.
        # Mach-O links symbols to their dylib; ELF also needs distinct symbol versions.
        if target() == "linux":
            for version_script in tree.glob("lib*/lib*.v"):
                text = version_script.read_text()
                version_script.write_text(re.sub(r"(?m)^(LIB[A-Z0-9_]+_MAJOR)\s*\{", r"COLLIDER_\1 {", text))
        linker = []
        if target() == "macos":
            # Package managers may use @rpath install names for libvpx and
            # zlib. Record their actual pkg-config library directories on the
            # restricted libraries so PyAV and PyInstaller can resolve them.
            directories = set()
            for name in ("vpx", "zlib"):
                result = subprocess.run(["pkg-config", "--variable=libdir", name],
                                        capture_output=True, text=True, check=False)
                directory = Path(result.stdout.strip())
                if result.returncode == 0 and directory.is_absolute() and directory.is_dir():
                    directories.add(str(directory))
            if directories:
                linker.append("--extra-ldflags=" + " ".join(f"-Wl,-rpath,{directory}" for directory in sorted(directories)))
        run(["./configure", f"--prefix={prefix}", "--build-suffix=-collider", "--disable-autodetect", "--disable-network",
             "--disable-doc", "--disable-debug", "--disable-programs", "--enable-shared",
             "--disable-static", "--enable-libvpx", "--enable-zlib", "--disable-indevs",
             "--disable-outdevs", "--disable-encoders", "--enable-encoder=libvpx_vp8,wrapped_avframe,pcm_s16le,rawvideo",
             "--disable-muxers", "--enable-muxer=wav,mp4,ogg,flac,rawvideo,matroska",
             "--disable-filters", "--enable-filter=scale,aformat,aresample,format,trim,atrim,null,anull,fps",
             "--disable-demuxers", "--enable-demuxer=matroska", "--disable-decoders",
             "--enable-decoder=vp8,ffv1,pcm_s16le", *linker], tree)
        run(["make", f"-j{min(os.cpu_count() or 1, 8)}"], tree)
        run(["make", "install"], tree)
        # PyAV queries canonical pkg-config package names. Alias the metadata
        # rather than aliasing the actual shared libraries, whose names must stay distinct.
        for metadata in (prefix / "lib/pkgconfig").glob("*-collider.pc"):
            shutil.copy2(metadata, metadata.with_name(metadata.name.replace("-collider.pc", ".pc")))
        env = os.environ.copy()
        for key, value in (("PKG_CONFIG_PATH", str(prefix / "lib/pkgconfig")),
                           ("LD_LIBRARY_PATH", str(prefix / "lib")),
                           ("DYLD_LIBRARY_PATH", str(prefix / "lib"))):
            env[key] = value + (os.pathsep + env[key] if env.get(key) else "")
        env["LDFLAGS"] = f"-Wl,-rpath,{prefix / 'lib'} " + env.get("LDFLAGS", "")
        run([sys.executable, "-m", "pip", "install", "--no-build-isolation", "--no-deps",
             "--force-reinstall", "--no-cache-dir", str(check(av, fetch=True))], ROOT, env)
        run([sys.executable, "-c", "import av; assert {'vp8', 'ffv1', 'pcm_s16le', 'libvpx'} <= av.codecs_available; "
             "assert not {'h264', 'hevc', 'aac', 'av1', 'vp9'} & av.codecs_available"], ROOT, env)
    print("Development media libraries built. Keep this prefix available to the PyAV bindings.")


if __name__ == "__main__":
    main()
