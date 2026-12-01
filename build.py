"""
Builds the executable and lays out a ready-to-copy folder:

    dist/sw-property-manager/
        sw-property-manager.exe
        config.example.json      rename to config.json and edit

Usage:  .venv\Scripts\python build.py
"""

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
PACKAGE = DIST / "sw-property-manager"
EXE = "sw-property-manager.exe"


def main():
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "sw_property_manager.spec"],
                   cwd=ROOT, check=True)

    if PACKAGE.exists():
        shutil.rmtree(PACKAGE)
    PACKAGE.mkdir(parents=True)

    shutil.move(str(DIST / EXE), PACKAGE / EXE)
    shutil.copy2(ROOT / "config.example.json", PACKAGE / "config.example.json")

    print(f"\nPackage ready: {PACKAGE}")


if __name__ == "__main__":
    main()
