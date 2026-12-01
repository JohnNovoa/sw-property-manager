"""Plain-text log of one "Apply" run."""

from datetime import datetime
from pathlib import Path


class RunLog:
    def __init__(self, logs_folder):
        self.logs_folder = Path(logs_folder)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.path = self.logs_folder / f"property_update_{timestamp}.txt"
        self.lines = []

    def add(self, message):
        self.lines.append(f"[{datetime.now():%H:%M:%S}] {message}")

    def save(self):
        """Writes the log and returns its path (or None if it could not be written)."""
        try:
            self.logs_folder.mkdir(parents=True, exist_ok=True)
            self.path.write_text("\n".join(self.lines) + "\n", encoding="utf-8")
            return str(self.path)
        except OSError:
            return None
