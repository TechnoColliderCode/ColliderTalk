"""Build and exercise the Android-facing JNI API on a desktop JVM."""
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from backend.platforms.runtime import native_library_path, target


def run(args, env=None):
    subprocess.run(args, cwd=ROOT, check=True, env=env)


def main():
    library = native_library_path("collider_transport", ROOT)
    if not library.is_file():
        raise SystemExit("Build the native transport first.")
    folder = ROOT / "build/android-bridge-host"
    run(["cmake", "-S", "native/android_bridge", "-B", str(folder),
         f"-DCOLLIDER_TRANSPORT_LIBRARY={library}", "-DCMAKE_BUILD_TYPE=Release"])
    run(["cmake", "--build", str(folder), "--config", "Release"])
    classes = folder / "classes"
    run(["javac", "-encoding", "UTF-8", "-d", str(classes),
         "native/android_bridge/src/main/java/org/collidertalk/transport/TransportSession.java",
         "native/android_bridge/tests/BridgeTest.java"])
    bridge = folder / "Release" if target() == "windows" else folder
    paths = os.pathsep.join(map(str, (library.parent, bridge)))
    env = os.environ.copy()
    for key in ("PATH", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
        env[key] = paths + (os.pathsep + env[key] if env.get(key) else "")
    run(["java", "--enable-native-access=ALL-UNNAMED", f"-Djava.library.path={paths}",
         "-cp", str(classes), "BridgeTest"], env)


if __name__ == "__main__":
    main()
