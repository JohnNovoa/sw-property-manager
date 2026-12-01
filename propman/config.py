"""
Configuration loading.

The config file is optional: every key has a generic default, so the app
runs out of the box and a company only writes the keys it wants to change.

Search order:
    1. explicit path (--config argument)
    2. SWPM_CONFIG environment variable
    3. config.json next to the .exe (or the repository root when running from source)

Nothing runs at import time, so a broken config can be reported in a dialog.
"""

import copy
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from propman.paths import get_base_dir, resolve_path

CONFIG_ENV_VAR = "SWPM_CONFIG"
CONFIG_FILE_NAME = "config.json"

DEFAULTS = {
    "property_file": "",
    "properties": [],
    "assemblies": {
        "property_file": "",
        "properties": [],
        "fixed_values": {},
    },
    "file_filter": {
        "part_regex": "",
        "assembly_regex": "",
    },
    "material_folders": [
        "C:\\Program Files\\SOLIDWORKS Corp\\SOLIDWORKS\\lang\\english\\sldmaterials",
    ],
    "logs_folder": "%LOCALAPPDATA%\\sw-property-manager\\logs",
    "group_by_property": "",
    "branding": {
        "app_title": "SW Property Manager",
        "logo_path": "",
        "icon_path": "",
        "font_family": "",
        "colors": {},
    },
}


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    data: dict
    source_path: Path | None
    base_dir: Path

    part_property_file: Path | None
    part_properties: tuple
    assembly_property_file: Path | None
    assembly_properties: tuple
    assembly_fixed_values: dict

    part_regex: str
    assembly_regex: str

    material_folders: tuple
    logs_folder: Path
    group_by_property: str = ""

    branding: dict = field(default_factory=dict)

    @property
    def relative_root(self):
        return self.source_path.parent if self.source_path else self.base_dir

    @property
    def has_naming_rule(self):
        return bool(self.part_regex or self.assembly_regex)


def find_config_file(explicit_path=None, base_dir=None):
    """Returns the config file to use, or None when there is none."""
    if explicit_path:
        path = Path(explicit_path)
        if not path.is_file():
            raise ConfigError(f"Configuration file was not found: {path}")
        return path

    env_value = os.environ.get(CONFIG_ENV_VAR, "").strip()
    if env_value:
        path = Path(env_value)
        if not path.is_file():
            raise ConfigError(
                f"{CONFIG_ENV_VAR} points to a file that does not exist: {path}"
            )
        return path

    path = Path(base_dir or get_base_dir()) / CONFIG_FILE_NAME
    return path if path.is_file() else None


def _deep_merge(base, override):
    result = copy.deepcopy(base)
    for key, value in override.items():
        if key.startswith("_"):
            continue
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _expect(condition, key, expected):
    if not condition:
        raise ConfigError(f"Invalid value for '{key}': expected {expected}.")


def _name_list(value, key):
    _expect(isinstance(value, list) and all(isinstance(x, str) and x.strip() for x in value),
            key, "a list of custom property names (empty = every editable property)")
    return tuple(x.strip() for x in value)


def _regex(value, key):
    _expect(isinstance(value, str), key, "a regular expression string (empty = accept any name)")
    value = value.strip()
    if value:
        try:
            re.compile(value)
        except re.error as e:
            raise ConfigError(f"Invalid regular expression in '{key}': {e}") from e
    return value


def build_config(data, source_path=None, base_dir=None):
    """Validates a merged config dict and builds the immutable Config."""
    base_dir = Path(base_dir or get_base_dir())
    relative_root = Path(source_path).parent if source_path else base_dir

    _expect(isinstance(data["property_file"], str), "property_file", "a path to a .prtprp file")
    part_property_file = resolve_path(data["property_file"], relative_root)
    part_properties = _name_list(data["properties"], "properties")

    assemblies = data["assemblies"]
    _expect(isinstance(assemblies, dict), "assemblies", "an object")
    _expect(isinstance(assemblies["property_file"], str),
            "assemblies.property_file", "a path to a .asmprp/.prtprp file (empty = same as property_file)")
    assembly_property_file = (resolve_path(assemblies["property_file"], relative_root)
                              or part_property_file)
    assembly_properties = _name_list(assemblies["properties"], "assemblies.properties")

    fixed = assemblies["fixed_values"]
    _expect(isinstance(fixed, dict) and all(isinstance(k, str) and k.strip() for k in fixed),
            "assemblies.fixed_values", "an object such as {\"Finish\": \"N/A\"}")
    fixed_values = {k.strip(): str(v) for k, v in fixed.items()}

    file_filter = data["file_filter"]
    part_regex = _regex(file_filter["part_regex"], "file_filter.part_regex")
    assembly_regex = _regex(file_filter["assembly_regex"], "file_filter.assembly_regex")

    folders = data["material_folders"]
    _expect(isinstance(folders, list) and all(isinstance(x, str) for x in folders),
            "material_folders", "a list of folders that contain .sldmat files")
    material_folders = tuple(
        p for p in (resolve_path(x, relative_root) for x in folders) if p is not None
    )

    _expect(isinstance(data["logs_folder"], str) and data["logs_folder"].strip(),
            "logs_folder", "a folder path")
    logs_folder = resolve_path(data["logs_folder"], relative_root)

    _expect(isinstance(data["group_by_property"], str), "group_by_property",
            "a custom property name (empty = no 'Same ...' quick select)")

    return Config(
        data=data,
        source_path=Path(source_path) if source_path else None,
        base_dir=base_dir,
        part_property_file=part_property_file,
        part_properties=part_properties,
        assembly_property_file=assembly_property_file,
        assembly_properties=assembly_properties,
        assembly_fixed_values=fixed_values,
        part_regex=part_regex,
        assembly_regex=assembly_regex,
        material_folders=material_folders,
        logs_folder=logs_folder,
        group_by_property=data["group_by_property"].strip(),
        branding=data["branding"],
    )


def load_config(explicit_path=None, base_dir=None):
    """
    Loads the config (or the defaults when no file exists).
    Raises ConfigError with a readable message when the file is invalid.
    """
    source_path = find_config_file(explicit_path, base_dir)

    user_data = {}
    if source_path is not None:
        try:
            with source_path.open("r", encoding="utf-8-sig") as config_file:
                user_data = json.load(config_file)
        except json.JSONDecodeError as e:
            raise ConfigError(
                f"{source_path} is not valid JSON (line {e.lineno}, column {e.colno}): {e.msg}"
            ) from e

        if not isinstance(user_data, dict):
            raise ConfigError(f"{source_path} must contain a JSON object.")

    data = _deep_merge(DEFAULTS, user_data)
    return build_config(data, source_path, base_dir)
