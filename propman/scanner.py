"""
Decides which files enter the list.

Any .SLDPRT / .SLDASM is accepted. When the config defines a naming rule
(file_filter.part_regex / assembly_regex) and the user keeps the
"only files that follow the naming rule" box ticked, names must also match it.
An empty regex accepts every name of that type.
"""

import re
from dataclasses import dataclass
from pathlib import Path

PART = "Part"
ASSEMBLY = "Assembly"


@dataclass(frozen=True)
class NamingRule:
    part_regex: str = ""
    assembly_regex: str = ""

    def matches(self, path):
        path = Path(path)
        file_type = get_file_type(path)
        if file_type == PART:
            pattern = self.part_regex
        elif file_type == ASSEMBLY:
            pattern = self.assembly_regex
        else:
            return False
        return not pattern or re.match(pattern, path.name, re.IGNORECASE) is not None


def get_file_type(path):
    path = Path(path)
    if path.name.startswith("~$"):  # SOLIDWORKS lock/temporary file
        return None
    suffix = path.suffix.lower()
    if suffix == ".sldprt":
        return PART
    if suffix == ".sldasm":
        return ASSEMBLY
    return None


def is_accepted(path, rule=None):
    if get_file_type(path) is None:
        return False
    return rule is None or rule.matches(path)


def make_entry(path, source):
    path = Path(path)
    return {
        "file_name": path.name,
        "file_path": str(path.resolve()),
        "file_type": get_file_type(path),
        "source_folder": source,
        "selected": True,
    }


def _unique_sorted(entries):
    unique = {e["file_path"].lower(): e for e in entries}
    return sorted(unique.values(), key=lambda e: (e["file_type"], e["file_name"].lower()))


def scan_folder(folder, include_subfolders=True, rule=None):
    folder = Path(folder)
    if not folder.is_dir():
        raise FileNotFoundError(f"Folder does not exist: {folder}")

    pattern = "**/*" if include_subfolders else "*"
    entries = [
        make_entry(f, f.parent.name)
        for f in folder.glob(pattern)
        if f.is_file() and is_accepted(f, rule)
    ]
    return _unique_sorted(entries)


def filter_paths(paths, source, rule=None):
    """Keeps the existing, accepted files of a list of paths."""
    entries = [
        make_entry(p, source)
        for p in paths
        if Path(p).is_file() and is_accepted(p, rule)
    ]
    return _unique_sorted(entries)
