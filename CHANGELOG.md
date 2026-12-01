# Changelog

## Unreleased

First generic version, rebuilt from an in-house tool.

### Bulk editing interface
- New window: assembly tree with quick selects, an inspector that edits every selected file at once, preview and file facts, and a footer that says what Apply will do.
- The inspector shows the shared value or *Mixed*; typed values become pending changes (amber, previous value, *Revert*) on the selected files only, so different groups can get different values before one Apply.
- Quick selects: all files, all parts, assemblies, same value of `group_by_property`, files with an empty property, files with changes.
- *Review changes* window, grouped by property and value; it is also the Apply confirmation.
- Current values are read from every file when it is loaded.
- *Old properties* tab: find properties the property file does not define; copy their value to a current property and/or remove them.
- Read-only (checked-in) files are flagged and skipped when applying.
- SOLIDWORKS runs on its own thread: the window never freezes. Documents the user has open are never closed.
- Closed dropdowns ignore the mouse wheel.
- Own app icon (gear with a hex-nut hole) for the `.exe` and the window.

### Configuration
- Properties come from the configured `.prtprp` / `.asmprp` (every editable control, or a list from the config), grouped as in the file. No property names in code.
- `ApplyTo="Config"` controls are written to the active configuration; `UserDefineable="True"` lists accept typed values.
- New `group_by_property`. `assemblies.fixed_values` is now proposed as a pending change when an assembly is loaded.
- Optional naming rule (`file_filter`), material folders and logs folder in `config.json`.
- Default theme (graphite, teal, amber for pending changes) with optional branding (title, logo, icon, font, colours).

### Engine
- *Open assembly* lists the assembly itself, its sub-assemblies and parts.
- Fix: "all configurations" material assignment only reached the active configuration (`GetConfigurationNames` is a COM property, not a method).
- `SolidWorksAPI.read_file_info()`, `get_part_material()`, `delete_custom_property()`, `find_open_document()`.
- COM-free unit tests (25).
