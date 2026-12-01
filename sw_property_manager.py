import os
import sys

# PyInstaller windowed builds (console=False) leave sys.stdout/stderr as
# None. This must run before tkinter (imported via propman.ui.app) is
# ever touched.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

from propman.ui.app import run

if __name__ == "__main__":
    run()
