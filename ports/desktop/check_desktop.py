"""Run the same isolated startup check used by the frozen desktop entry point."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]

if __name__ == "__main__":
    sys.exit(subprocess.call([sys.executable, str(ROOT / "independent.py"), "--desktop-startup-check"], cwd=ROOT))
