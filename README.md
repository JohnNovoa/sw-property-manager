# SW Property Manager

Bulk editor for SOLIDWORKS custom properties and materials. Open an assembly, select the parts that should share a value — all of them, every fastener, every file missing a description — type the value once, review, apply. No more opening parts one by one.

The properties, their groups, order and dropdown values come from your own **Property Tab Builder** files (`.prtprp` / `.asmprp`), so the tool follows your company standard without code changes.

![Several parts edited at once: pending values in amber, with the previous value under each field](docs/screenshots/main.png)

- Windows + SOLIDWORKS (tested with SOLIDWORKS 2023), Python 3.12+.
- Works inside a SOLIDWORKS PDM vault view: read-only (checked-in) files are flagged and skipped when applying.

## Quick start

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy config.example.json config.json     # then point property_file to your .prtprp
.venv\Scripts\python sw_property_manager.py [--config path\to\config.json]
```

## How it works

1. **Open assembly** (or *Add files* / *Add folder*). The assembly, its sub-assemblies and parts appear in the tree on the left and their current values are read in the background; every part is selected.
2. **Select the files** that should get a value: Ctrl/Shift+click, or a quick select — *All files*, *All parts*, *Assemblies*, *Same PartType* (every file with the same value as the one you clicked; the property comes from `group_by_property`), *Missing a value* (files with an empty property), *With changes*.
3. **Edit in the centre panel.** It shows the value the selected files share, or *Mixed* when they differ. A value you type or pick becomes a pending change on every selected file that does not already have it: the field turns amber and shows the previous value, with *Revert* next to it. Mixed fields and empty fields are never written. Change the selection and repeat: different groups of files can get different values before you apply.
   - **Material** tab: a SOLIDWORKS material from any `.sldmat` database, for the active or for all configurations.

     ![Material tab: one SOLIDWORKS material for every selected part](docs/screenshots/material.png)

   - **Old properties** tab: properties in the files that your property file does not define (left over from an older template). Copy their value to a current property and remove them, or just remove them.
4. **Review changes** lists every pending value and the files it goes to. **Apply** shows the same review as its confirmation, then opens, writes and saves each file in SOLIDWORKS. Files the user already has open stay open. A log is written to `logs_folder`.

   ![Review changes: one line per property and value, with the files that get it](docs/screenshots/review.png)

The window never freezes: everything that talks to SOLIDWORKS runs on its own thread. Previews come from the Windows thumbnail of each file; *Render in SOLIDWORKS* renders one on demand.

## Configuration

Everything is optional; see [`config.example.json`](config.example.json). The config is found in this order: `--config <file>`, the `SWPM_CONFIG` environment variable, `config.json` next to the program. Relative paths are resolved against the config file's folder, and paths accept `{DESKTOP}`, `%VARIABLES%` and `~`.

Another company or department only needs its own property files: point `property_file` (and `assemblies.property_file`) to them and the window follows.

| Key | Meaning |
|---|---|
| `property_file` | `.prtprp` that defines the part properties. Each control's `PropName`, `Label`, `GroupBox`, list values (inline or Excel range), `ApplyTo` (`Global`/`Config`) and `UserDefineable` are used. Read-only controls and controls linked to SOLIDWORKS values (`Mode="SWProperty"`, e.g. material or mass) are never offered. |
| `properties` | Property names to offer, in this order. Empty = every editable control of the file. |
| `assemblies.property_file` | Tab file for assemblies (`.asmprp`). Empty = same as `property_file`. |
| `assemblies.properties` | Like `properties`, for assemblies. |
| `assemblies.fixed_values` | `{name: value}` every assembly must have. When an assembly is loaded with a different value, the change is proposed (amber) and written on Apply. |
| `group_by_property` | Adds the *Same &lt;property&gt;* quick select (e.g. `"PartType"`). Empty = no button. |
| `file_filter.part_regex` / `assembly_regex` | Optional naming rule. When set, a checkbox lets the user load only files whose name matches. |
| `material_folders` | Folders searched recursively for `.sldmat` databases. |
| `logs_folder` | Where run logs are written. |
| `branding` | `app_title`, `logo_path` / `icon_path` (PNG/GIF; without `icon_path` the window uses the built-in gear icon), `font_family`, `colors` (`accent`, `header`, `background`, ... see `propman/ui/theme.py`). |

## Build

```powershell
.venv\Scripts\python build.py     # dist\sw-property-manager\ with the .exe and config.example.json
```

## Tests

```powershell
.venv\Scripts\python -m unittest discover tests     # no SOLIDWORKS needed
```

## License

MIT
