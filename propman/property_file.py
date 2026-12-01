"""
Reader for SOLIDWORKS Property Tab Builder files (.prtprp / .asmprp).

The file is XML. Each <Control> has a PropName; ComboBox controls carry their
allowed values either inline (<Data SourceType="List"><Item>..</Item></Data>)
or in an Excel range (<Data SourceType="Excel" Path=".." SheetIndex=".." Range="..">).

The tab file is the single source of truth for which properties the app
offers: every control that the user can type into is editable, unless the
config narrows the list.
"""

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class PropertyControl:
    prop_name: str
    label: str
    control_type: str
    apply_to: str = "Global"
    read_only: bool = False
    mode: str = ""
    default_value: str = ""
    user_definable: bool = False
    source_type: str = ""
    values: list = field(default_factory=list)
    error: str = ""
    group: str = ""  # label of the enclosing <GroupBox>, "" when there is none

    @property
    def is_linked(self):
        """Linked to a SOLIDWORKS value (e.g. SW-Material, SW-Mass): never typed by hand."""
        return self.mode.lower() == "swproperty"

    @property
    def is_editable(self):
        return not self.read_only and not self.is_linked


def _flag(value):
    return str(value).strip().lower() == "true"


def _read_excel_range(excel_path, sheet_index, cell_range):
    from openpyxl import load_workbook

    excel_file = Path(excel_path.strip())
    if not excel_file.exists():
        raise FileNotFoundError(f"Excel source not found: {excel_file}")

    workbook = load_workbook(excel_file, data_only=True, read_only=True)
    try:
        sheet_names = workbook.sheetnames
        # Property Tab Builder uses a 1-based sheet index.
        index = sheet_index - 1
        if index < 0 or index >= len(sheet_names):
            raise IndexError(
                f"Sheet index {sheet_index} is out of range. Sheets: {sheet_names}"
            )

        values = []
        for row in workbook[sheet_names[index]][cell_range]:
            for cell in row:
                if cell.value is not None:
                    text = str(cell.value).strip()
                    if text and text not in values:
                        values.append(text)
        return values
    finally:
        workbook.close()


def read_property_file(property_file):
    """
    Returns {prop_name: PropertyControl} in file order.
    Excel-backed lists that cannot be read keep an `error` and no values.
    """
    property_file = Path(property_file)
    if not property_file.is_file():
        raise FileNotFoundError(f"Property file not found: {property_file}")

    root = ET.parse(property_file).getroot()
    controls = {}
    group_of = {
        id(control): group.attrib.get("Label", "").strip()
        for group in root.iter("GroupBox")
        for control in group.iter("Control")
    }

    for control in root.iter("Control"):
        prop_name = control.attrib.get("PropName", "").strip()
        if not prop_name:
            continue

        item = PropertyControl(
            prop_name=prop_name,
            label=control.attrib.get("Label", "").strip() or prop_name,
            control_type=control.attrib.get("Type", "").strip(),
            apply_to=control.attrib.get("ApplyTo", "").strip() or "Global",
            read_only=_flag(control.attrib.get("ReadOnly", "False")),
            mode=control.attrib.get("Mode", "").strip(),
            default_value=control.attrib.get("DefaultValue", "").strip(),
            user_definable=_flag(control.attrib.get("UserDefineable", "False")),
            group=group_of.get(id(control), ""),
        )

        data = control.find("Data")
        if data is not None:
            item.source_type = data.attrib.get("SourceType", "").strip()

            if item.source_type == "List":
                item.values = [
                    i.text.strip() for i in data.findall("Item") if i.text and i.text.strip()
                ]
            elif item.source_type == "Excel":
                try:
                    item.values = _read_excel_range(
                        data.attrib.get("Path", ""),
                        int(data.attrib.get("SheetIndex", "0") or 0),
                        data.attrib.get("Range", "").strip(),
                    )
                except Exception as e:
                    item.error = str(e)

        controls.setdefault(prop_name, item)

    return controls


def editable_controls(property_file, wanted=()):
    """
    Returns (controls, warnings).

    `wanted` empty: every editable control, in file order.
    `wanted` given: those properties in that order (names match ignoring case);
    unknown or read-only names produce a warning instead of an error.
    """
    warnings = []

    if property_file is None:
        return [], ["No property file is configured."]

    controls = read_property_file(property_file)

    for control in controls.values():
        if control.error:
            warnings.append(f"Values of '{control.prop_name}' could not be read: {control.error}")

    if not wanted:
        return [c for c in controls.values() if c.is_editable], warnings

    lowered = {name.lower(): control for name, control in controls.items()}
    selected = []
    for name in wanted:
        control = lowered.get(name.lower())
        if control is None:
            warnings.append(f"'{name}' is not in {Path(property_file).name}; skipped.")
        elif not control.is_editable:
            warnings.append(f"'{name}' is read-only or linked to a SOLIDWORKS value; skipped.")
        else:
            selected.append(control)
    return selected, warnings
