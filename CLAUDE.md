# CLAUDE.md

Guidance for Claude Code when working in this repository.

## What this is

A Windows-only tkinter app that batch-writes SOLIDWORKS custom properties (and, for parts, the physical material) to `.SLDPRT` / `.SLDASM` files through COM (`pywin32`). Files come from an assembly's references, a folder scan or a manual pick.

The tool is company-neutral: which properties exist, their order and dropdown values come from the user's Property Tab Builder file (`.prtprp`); everything else (assembly fixed values, naming rule, material folders, branding) lives in `config.json`. Do not hardcode company names, people, network drives, property names or naming conventions.

## Commands

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt

.venv\Scripts\python sw_property_manager.py [--config path]
.venv\Scripts\python -m unittest discover tests     # COM-free tests
.venv\Scripts\python build.py                       # .exe + example config in dist/
```

Anything that touches SOLIDWORKS can only be verified against a live session. **Test writes on copies of files, never on files you cannot afford to change**: the app saves every file it processes.

## Architecture

```
propman/
  paths.py          base dir (frozen or source), {DESKTOP}/%VAR%/~ resolution
  config.py         DEFAULTS + deep merge, validation (ConfigError), lookup order
                    (--config, SWPM_CONFIG, config.json next to the program). Immutable Config.
  property_file.py  .prtprp/.asmprp parser -> PropertyControl (lists inline or from Excel,
                    ApplyTo, ReadOnly, Mode, UserDefineable); editable_controls() applies the
                    config list or "every editable control"
  scanner.py        accepted file types, optional NamingRule (regex), folder scan, path filter
  materials.py      .sldmat databases -> material names
  run_log.py        text log per Apply run
  model.py          FileRecord (values read + pending changes) and the multi-file editing rules:
                    field_state (shared / Mixed), set_value, material, old properties, summary. No Tk, no COM.
  sw/api.py         SolidWorksAPI: open (read-only too)/save/close, find_open_document,
                    GetDocumentDependencies2, read_file_info, CustomPropertyManager.Add3/Delete2,
                    SetMaterialPropertyName2
  sw/worker.py      ComWorker: the one thread that owns every COM object; the UI polls it
  previews/windows_thumbnail.py   Shell thumbnail of the file, then of a temp copy (PDM views)
  previews/sw_render.py           on-demand render through SOLIDWORKS (SaveAs3 to PNG)
  ui/app.py         the window: file tree + quick selects, preview/facts, footer, COM jobs
  ui/inspector.py   centre panel: edits every selected file at once (Properties / Material / Old properties)
  ui/theme.py       default palette (graphite, teal, amber = pending) + branding overrides
```

### Rules

- **Config contract:** add new keys to `DEFAULTS` in `config.py`, validate them in `build_config`, document them in `config.example.json` (keys starting with `_` are comments) and in the README. A missing key must never crash the app.
- **Previews:** selecting a row must never open SOLIDWORKS. Keep `SIIGBF_THUMBNAILONLY` (without it the shell returns the generic SOLIDWORKS icon for PDM files); identical thumbnails across files are treated as that generic icon. Keep `SaveAs3` in `sw_render.py`: `SaveBMP` / `Extension.SaveAs` silently fail.
- **COM out-parameters** need `win32com.client.VARIANT(VT_BYREF | VT_I4, 0)` (or `VT_BSTR, ""` for strings, as in `get_part_material`). Some COM members arrive as callables, others as plain values (`GetConfigurationNames`, `CustomPropertyManager.GetNames` are tuples): always use `get_com_value`, never call them directly.
- **COM threading:** every SOLIDWORKS call runs as a job on `ComWorker` (`sw/worker.py`); COM objects are created and used only on that thread. The Tk thread never touches COM; it submits jobs and gets `on_progress`/`on_done`/`on_error` back through `poll()`.
- **Never close a document the user has open:** use `find_open_document` first and close only what the job opened (reading, applying and rendering all follow this).
- **Main use is bulk editing:** a value set in the inspector becomes a pending change on every selected file that does not already have it; Mixed fields and empty values never write. Read-only files keep their pending changes but are skipped on Apply.
- **Windowed builds:** `sw_property_manager.py` redirects `sys.stdout`/`sys.stderr` to `os.devnull` before importing tkinter. Keep it.
- `.spec` files are ignored except `sw_property_manager.spec`.
