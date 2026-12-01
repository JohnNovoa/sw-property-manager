"""Reads material names from SOLIDWORKS .sldmat databases (XML)."""

import xml.etree.ElementTree as ET
from pathlib import Path


def find_sldmat_files(folders):
    """Every .sldmat under the given folders (missing folders are skipped)."""
    found = {}
    for folder in folders:
        folder = Path(folder)
        if not folder.is_dir():
            continue
        for file in folder.rglob("*.sldmat"):
            if file.is_file():
                found.setdefault(str(file.resolve()).lower(), file.resolve())
    return sorted(found.values(), key=lambda p: str(p).lower())


def read_material_names(database_path):
    """Material names in one database, sorted. Unreadable files return []."""
    try:
        root = ET.parse(database_path).getroot()
    except Exception:
        return []

    names = set()
    for element in root.iter():
        if str(element.tag).lower().endswith("material"):
            name = (element.attrib.get("name") or element.attrib.get("Name")
                    or element.attrib.get("displayname") or element.attrib.get("DisplayName"))
            if name and name.strip():
                names.add(name.strip())
    return sorted(names)


def read_material_databases(folders):
    """
    [{"database_name": "<stem> | <folder>", "database_path": "...", "materials": [...]}]
    Databases without materials are left out.
    """
    databases = []
    for file in find_sldmat_files(folders):
        materials = read_material_names(file)
        if materials:
            databases.append({
                "database_name": f"{file.stem} | {file.parent}",
                "database_path": str(file),
                "materials": materials,
            })
    return databases
