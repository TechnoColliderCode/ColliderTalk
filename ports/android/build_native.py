"""Cross-compile the shared transport, JNI bridge and speech DSP for Android."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "ports/android/transport/build/generated/colliderJniLibs"
TARGETS = {"arm64-v8a": "aarch64-linux-android", "x86_64": "x86_64-linux-android"}
API = 26
NDK_VERSION = "27.1.12297006"


def run(*args, env=None, cwd=ROOT):
    subprocess.run(args, cwd=cwd, env=env, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("abis", nargs="*", choices=list(TARGETS))
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    abis = args.abis or list(TARGETS)
    output = args.output.resolve()
    if any(abi not in TARGETS for abi in abis):
        raise SystemExit("Supported Android ABIs: arm64-v8a, x86_64")
    ndk = os.environ.get("ANDROID_NDK_HOME")
    if not ndk:
        sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
        if not sdk:
            raise SystemExit("Set ANDROID_HOME or ANDROID_NDK_HOME to the Android SDK/NDK.")
        ndk = Path(sdk) / "ndk" / NDK_VERSION
    ndk = Path(ndk).resolve()
    toolchain = ndk / "build/cmake/android.toolchain.cmake"
    if not toolchain.is_file():
        raise SystemExit(f"Android NDK missing: {ndk}")
    env = os.environ.copy()
    env["ANDROID_NDK_HOME"] = str(ndk)
    env["RUSTFLAGS"] = (env.get("RUSTFLAGS", "") + " -C link-arg=-Wl,-z,max-page-size=16384"
                        " -C link-arg=-Wl,-soname,libcollider_transport.so").strip()
    env["OPENSSL_STATIC"] = "1"
    prebuilt = ndk / "toolchains/llvm/prebuilt"
    sysroots = list(prebuilt.glob("*/sysroot"))
    if len(sysroots) != 1:
        raise SystemExit("Expected one host NDK toolchain with a sysroot.")
    env["BINDGEN_EXTRA_CLANG_ARGS"] = f'--sysroot="{sysroots[0].as_posix()}"'
    for abi in abis:
        run("cargo", "ndk", "-t", abi, "-P", str(API), "-o", str(output),
            "build", "--release", "--locked", env=env, cwd=ROOT / "native/collider_transport")
        destination = output / abi
        common = [f"-DCMAKE_TOOLCHAIN_FILE={toolchain}", f"-DANDROID_ABI={abi}",
                  f"-DANDROID_PLATFORM=android-{API}", "-DANDROID_STL=c++_static",
                  "-DANDROID_SUPPORT_FLEXIBLE_PAGE_SIZES=ON", "-DCMAKE_BUILD_TYPE=Release"]
        for name, source, options in (
            ("collider_transport_jni", "native/android_bridge",
             [f"-DCOLLIDER_TRANSPORT_LIBRARY={destination / 'libcollider_transport.so'}"]),
            ("collider_dsp", "native/audio_processing", []),
        ):
            directory = ROOT / "build" / f"android-{abi}-{name}"
            run("cmake", "-S", source, "-B", str(directory), "-G", "Ninja", *common, *options, env=env)
            run("cmake", "--build", str(directory), "--config", "Release", env=env)
            shutil.copy2(directory / f"lib{name}.so", destination)
        print(f"Built Android {abi} libraries in {destination}")


if __name__ == "__main__":
    main()
