"""
What the window edits: one FileRecord per file, holding the values read from
SOLIDWORKS and the changes waiting to be applied. No Tk and no COM here.

Editing several files at once is the main use: a value set while N files are
selected becomes a pending change on each of them, except on files that
already have that value. A property whose values differ between the selected
files is "mixed" and is left alone until the user types a value.
"""

from dataclasses import dataclass, field
from pathlib import Path

from propman import scanner

GLOBAL = "Global"
CONFIG = "Config"


def scope_of(apply_to):
    return CONFIG if str(apply_to).strip().lower() == "config" else GLOBAL


@dataclass
class FileRecord:
    path: str
    file_type: str
    source: str = ""
    read_only: bool = False

    loaded: bool = False
    load_error: str = ""
    properties: dict = field(default_factory=dict)         # file-level, as read
    config_properties: dict = field(default_factory=dict)  # active configuration, as read
    configurations: list = field(default_factory=list)
    active_configuration: str = ""
    material: tuple = ("", "")                             # (name, database)

    pending: dict = field(default_factory=dict)            # {prop: {"value", "apply_to"}}
    pending_material: dict | None = None                   # {"value", "database_name", "database_path", "all_configurations"}
    pending_removals: dict = field(default_factory=dict)   # {(scope, old_prop): target prop or ""}

    @property
    def name(self):
        return Path(self.path).name

    @property
    def key(self):
        return self.path.lower()

    @property
    def is_part(self):
        return self.file_type == scanner.PART

    def apply_info(self, info):
        self.properties = dict(info.get("properties", {}))
        self.config_properties = dict(info.get("config_properties", {}))
        self.configurations = list(info.get("configurations", []))
        self.active_configuration = info.get("active_configuration", "")
        self.material = tuple(info.get("material", ("", "")))
        self.loaded, self.load_error = True, ""

    def current(self, prop, apply_to=GLOBAL):
        source = self.config_properties if scope_of(apply_to) == CONFIG else self.properties
        return source.get(prop, "")

    def effective(self, prop, apply_to=GLOBAL):
        if prop in self.pending:
            return self.pending[prop]["value"]
        return self.current(prop, apply_to)

    @property
    def change_count(self):
        return len(self.pending) + (1 if self.pending_material else 0) + len(self.pending_removals)

    @property
    def has_changes(self):
        return self.change_count > 0

    def clear_changes(self):
        self.pending.clear()
        self.pending_material = None
        self.pending_removals.clear()


# -- editing several records at once ------------------------------------------

@dataclass
class FieldState:
    value: str          # the shared value ("" when mixed)
    mixed: int          # number of distinct values when they differ, else 0
    changed: int        # records with a pending change on this property
    was: str            # the shared value before the change ("" when mixed or unchanged)


def field_state(records, prop, apply_to=GLOBAL):
    records = [r for r in records if r.loaded]
    if not records:
        return FieldState("", 0, 0, "")
    effective = {r.effective(prop, apply_to) for r in records}
    changed = [r for r in records if prop in r.pending]
    before = {r.current(prop, apply_to) for r in changed}
    return FieldState(
        value=next(iter(effective)) if len(effective) == 1 else "",
        mixed=len(effective) if len(effective) > 1 else 0,
        changed=len(changed),
        was=next(iter(before)) if len(before) == 1 else "",
    )


def set_value(records, prop, apply_to, value):
    """Sets `value` on every loaded record. An empty value changes nothing. Returns records touched."""
    value = str(value).strip()
    if not value:
        return 0
    touched = 0
    for r in records:
        if not r.loaded:
            continue
        if r.current(prop, apply_to) == value:
            if r.pending.pop(prop, None) is not None:
                touched += 1
        elif r.pending.get(prop, {}).get("value") != value:
            r.pending[prop] = {"value": value, "apply_to": scope_of(apply_to)}
            touched += 1
    return touched


def revert_value(records, prop):
    for r in records:
        r.pending.pop(prop, None)


def material_state(records):
    """(shared material name or "", number of distinct materials, parts with a pending material)."""
    parts = [r for r in records if r.loaded and r.is_part]
    names = {(r.pending_material or {}).get("value") or r.material[0] for r in parts}
    changed = sum(1 for r in parts if r.pending_material)
    if len(names) == 1:
        return next(iter(names)), 0, changed
    return "", len(names), changed


def set_material(records, material):
    touched = 0
    for r in records:
        if r.loaded and r.is_part:
            r.pending_material = dict(material) if material else None
            touched += 1
    return touched


# -- old properties ------------------------------------------------------------

def old_properties(records, known_names):
    """
    Properties found in the files that the property file does not define.
    Returns {(scope, name): {"files": n, "example": value}} sorted by name.
    """
    known = {n.lower() for n in known_names}
    found = {}
    for r in records:
        if not r.loaded:
            continue
        for scope, values in ((GLOBAL, r.properties), (CONFIG, r.config_properties)):
            for name, value in values.items():
                if name.lower() in known:
                    continue
                entry = found.setdefault((scope, name), {"files": 0, "example": ""})
                entry["files"] += 1
                entry["example"] = entry["example"] or value
    return dict(sorted(found.items(), key=lambda kv: (kv[0][1].lower(), kv[0][0])))


def plan_removal(records, scope, name, target=""):
    """Removes an old property on apply; with a target, its value is first copied there."""
    touched = 0
    for r in records:
        values = r.config_properties if scope == CONFIG else r.properties
        if r.loaded and name in values:
            r.pending_removals[(scope, name)] = target
            touched += 1
    return touched


def cancel_removal(records, scope, name):
    for r in records:
        r.pending_removals.pop((scope, name), None)


# -- review --------------------------------------------------------------------

def change_groups(records):
    """
    Every pending change grouped by what it does, for the review window:
    [{"what": "ProjectCode", "value": "PRJ001", "files": [names], "read_only": [names]}]
    in the order the changes appear.
    """
    groups = {}

    def add(what, value, record):
        group = groups.setdefault((what, value), {"what": what, "value": value, "files": [], "read_only": []})
        group["read_only" if record.read_only else "files"].append(record.name)

    for r in records:
        for prop, data in r.pending.items():
            add(prop, data["value"], r)
        if r.pending_material:
            add("Material", r.pending_material["value"], r)
        for (_scope, old), target in r.pending_removals.items():
            add(f"Remove {old}", f"copy value to {target}" if target else "", r)
    return list(groups.values())


# -- summary -------------------------------------------------------------------

@dataclass
class PendingSummary:
    properties: int      # distinct properties with a pending value
    writable: int        # files with changes that can be saved
    read_only: list      # names of files with changes that will be skipped
    changes: int         # total single changes on writable files


def pending_summary(records):
    props, writable, read_only, changes = set(), 0, [], 0
    for r in records:
        if not r.has_changes:
            continue
        props.update(r.pending)
        if r.read_only:
            read_only.append(r.name)
        else:
            writable += 1
            changes += r.change_count
    return PendingSummary(len(props), writable, read_only, changes)
