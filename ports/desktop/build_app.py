"""Create and check a local developer bundle after the native and media builds."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend.platforms.runtime import target


def main():
    system = target()
    if system not in ("macos", "linux"):
        raise SystemExit("Use build_independent.ps1 on Windows.")
    output = ROOT / "dist" / f"desktop-{system}"
    work = ROOT / "build" / f"pyinstaller-{system}"
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--distpath", str(output),
                    "--workpath", str(work), "ports/desktop/ColliderTalk-Desktop.spec"], cwd=ROOT, check=True)
    name = "ColliderTalk-Independent"
    executable = (output / f"{name}.app/Contents/MacOS/{name}" if system == "macos"
                  else output / name / name)
    subprocess.run([str(executable), "--desktop-startup-check"], cwd=ROOT, check=True, timeout=60)
    print(f"Verified local {system} development bundle: {executable}")


if __name__ == "__main__":
    main()
