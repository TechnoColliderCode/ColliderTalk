"""Build the shared transport and speech DSP for the current desktop host."""
import ctypes
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend.platforms.runtime import native_library_path, target


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True)


def main():
    system = target()
    if system == "android":
        raise SystemExit("Use the explicit Android NDK build documented in ports/android/README.md.")
    run("cargo", "build", "--manifest-path", "native/collider_transport/Cargo.toml", "--release", "--locked")
    run("cmake", "-S", "native/audio_processing", "-B", "build/dsp", "-DCMAKE_BUILD_TYPE=Release")
    run("cmake", "--build", "build/dsp", "--config", "Release")
    transport = ctypes.CDLL(str(native_library_path("collider_transport", ROOT)))
    transport.ct_abi_version.restype = ctypes.c_uint32
    if transport.ct_abi_version() != 1:
        raise SystemExit("Built transport returned an incompatible ABI.")
    dsp = ctypes.CDLL(str(native_library_path("collider_dsp", ROOT)))
    for name in ("speex_preprocess_state_init", "speex_echo_state_init", "speex_preprocess_run"):
        getattr(dsp, name)
    print(f"Verified {system} transport and speech DSP exports.")


if __name__ == "__main__":
    main()
