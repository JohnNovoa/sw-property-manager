"""
Main window.

Left: the files (an assembly and everything it references, or files/folders
added by hand) with quick selections. Centre: the inspector, which edits every
selected file at once. Right: preview and facts of the focused file. Footer:
what Apply will do, progress, Apply.

Reading and saving run on the COM worker thread (propman.sw.worker), so the
window stays responsive. Which properties appear comes from the Property Tab
Builder files in the config (property_file / assemblies.property_file).
"""

import argparse
import os
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import ImageTk

from propman import model, scanner
from propman.config import ConfigError, load_config
from propman.materials import read_material_databases
from propman.paths import get_resource_dir, resolve_path
from propman.previews.windows_thumbnail import (
    cleanup_leftover_temp_copies,
    get_windows_thumbnail,
    get_windows_thumbnail_via_copy,
)
from propman.property_file import editable_controls, read_property_file
from propman.run_log import RunLog
from propman.sw.worker import ComWorker
from propman.ui import theme
from propman.ui.inspector import Inspector

DEFAULT_TITLE = "SW Property Manager"
PREVIEW_SIZE = 260
POLL_MS = 60


def _make_api():
    from propman.sw.api import SolidWorksAPI  # pywin32 is imported on the worker thread only
    return SolidWorksAPI(visible=True)


# -- jobs (run on the COM worker thread) -----------------------------------------

def _read_files_job(items, assembly=None):
    """items: [(path, file_type)]. Reads each file read-only; progress(i, total, path, info, error)."""
    def job(sw, progress):
        opened = []
        try:
            if assembly and sw.find_open_document(assembly) is None:
                # Loading the assembly once brings its parts into memory: much faster than one by one.
                try:
                    opened.append(sw.open_document(assembly, scanner.ASSEMBLY, read_only=True))
                except Exception:
                    pass
            for index, (path, file_type) in enumerate(items):
                try:
                    doc = sw.find_open_document(path)
                    if doc is None:
                        doc = sw.open_document(path, file_type, read_only=True)
                        opened.append(doc)
                    progress(index, len(items), path, sw.read_file_info(doc, file_type), "")
                except Exception as e:
                    progress(index, len(items), path, None, str(e))
        finally:
            for doc in reversed(opened):
                try:
                    sw.close_model(doc)
                except Exception:
                    pass
    return job


def _apply_job(tasks):
    """tasks: [{"path", "file_type", "properties", "material", "removals"}]."""
    def job(sw, progress):
        for index, task in enumerate(tasks):
            path, file_type = task["path"], task["file_type"]
            progress("start", index, len(tasks), path, None, "")
            doc, opened = None, False
            try:
                doc = sw.find_open_document(path)
                if doc is None:
                    doc, opened = sw.open_document(path, file_type), True
                if task["properties"]:
                    sw.write_custom_properties(doc, task["properties"])
                for (scope, old), move in task["removals"].items():
                    if move:
                        sw.write_custom_properties(doc, {move["target"]: {"value": move["value"],
                                                                          "apply_to": move["apply_to"]}})
                    sw.delete_custom_property(doc, old, scope)
                material = task["material"]
                if material and file_type == scanner.PART:
                    sw.set_part_material(doc, material["database_path"], material["value"],
                                         material["all_configurations"])
                sw.save_model(doc)
                progress("done", index, len(tasks), path, sw.read_file_info(doc, file_type), "")
            except Exception as e:
                progress("done", index, len(tasks), path, None, str(e))
            finally:
                if doc is not None and opened:
                    try:
                        sw.close_model(doc)
                    except Exception:
                        pass
    return job


def _list_references_job(assembly):
    def job(sw, _progress):
        return sw.get_assembly_references(assembly, include_assemblies=True)
    return job


def _render_job(path, file_type):
    def job(sw, _progress):
        from propman.previews.sw_render import render_preview
        return render_preview(sw, path, file_type)
    return job


# -- window ------------------------------------------------------------------------

class PropertyManagerApp(tk.Tk):
    def __init__(self, config_path=None):
        super().__init__()
        self.withdraw()
        self.title(DEFAULT_TITLE)

        try:
            self.cfg = load_config(config_path)
        except ConfigError as e:
            messagebox.showerror(DEFAULT_TITLE, f"Configuration error:\n\n{e}")
            self.after(1, self.destroy)
            return

        branding = self.cfg.branding or {}
        self.app_title = (branding.get("app_title") or DEFAULT_TITLE).strip()
        self.title(self.app_title)
        self.geometry("1400x860")
        self.minsize(1120, 680)

        theme.configure(branding)
        theme.apply_style(ttk.Style(self))
        self.configure(bg=theme.COLORS["background"])
        self.logo_image = self._load_image(branding.get("logo_path"), 30)
        icon = self._load_image(branding.get("icon_path"), 64)
        if icon is None:
            icon = self._load_image(str(get_resource_dir() / "assets" / "app.png"), 64)
        if icon is not None:
            self._icon_image = icon
            self.iconphoto(True, icon)

        cleanup_leftover_temp_copies()

        self.records = {}            # key -> FileRecord, in insertion order
        self.root_key = None         # the loaded assembly, shown as the tree root
        self.applying = False
        self.load_warnings_for_status = ""
        self.material_databases = {}
        self.preview_cache = {}
        self.preview_ref = None
        self.preview_job = None
        self.preview_failed = set()
        self.thumb_requests = set()
        self.thumb_results = queue.Queue()   # (key, image or None) from thumbnail threads
        self.select_job = None

        self.part_controls, warnings = self._load_controls(self.cfg.part_property_file, self.cfg.part_properties)
        self.assembly_controls, more = self._load_controls(self.cfg.assembly_property_file,
                                                           self.cfg.assembly_properties)
        self.load_warnings = list(dict.fromkeys(warnings + more))
        self.known_property_names = self._all_property_names()

        self.worker = ComWorker(_make_api)
        self.naming_rule_var = tk.BooleanVar(value=self.cfg.has_naming_rule)
        self.filter_var = tk.StringVar()
        self.filter_var.trace_add("write", lambda *_: self.refresh_tree())

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(POLL_MS, self._poll)
        self.deiconify()
        self.refresh_all()

        if self.load_warnings:
            messagebox.showwarning(self.app_title, "\n".join(self.load_warnings))

    # ------------------------------------------------------------------ setup helpers

    def _load_image(self, raw_path, max_height):
        path = resolve_path(raw_path, self.cfg.relative_root)
        if path is None or not path.is_file():
            return None
        try:
            image = tk.PhotoImage(file=str(path))
            factor = max(1, image.height() // max_height)
            return image.subsample(factor, factor) if factor > 1 else image
        except Exception:
            return None

    @staticmethod
    def _load_controls(property_file, wanted):
        try:
            return editable_controls(property_file, wanted)
        except Exception as e:
            return [], [f"Could not read property file {property_file}: {e}"]

    def _all_property_names(self):
        """Every property the property files define, editable or not (Material, Weight...)."""
        names = set()
        for path in {self.cfg.part_property_file, self.cfg.assembly_property_file}:
            if path is not None:
                try:
                    names.update(read_property_file(path))
                except Exception:
                    pass
        return names | {c.prop_name for c in self.part_controls + self.assembly_controls}

    def controls_for(self, kind):
        if kind == "part":
            return self.part_controls
        if kind == "assembly":
            return self.assembly_controls
        shared = {c.prop_name.lower() for c in self.assembly_controls}
        return [c for c in self.part_controls if c.prop_name.lower() in shared]

    def _naming_rule(self):
        if self.cfg.has_naming_rule and self.naming_rule_var.get():
            return scanner.NamingRule(self.cfg.part_regex, self.cfg.assembly_regex)
        return None

    # ------------------------------------------------------------------ layout

    def _build_ui(self):
        self._build_header()
        self._build_footer()  # packed before the body so the body can't push it out

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        nav = ttk.Frame(body, style="Raised.TFrame", padding=(10, 12), width=330)
        nav.grid(row=0, column=0, sticky="ns")
        nav.grid_propagate(False)
        tk.Frame(body, bg=theme.COLORS["border"], width=1).grid(row=0, column=0, sticky="nse")
        self._build_nav(nav)

        self.inspector = Inspector(body, self)
        self.inspector.configure(padding=(22, 16, 16, 12))
        self.inspector.grid(row=0, column=1, sticky="nsew")

        aside = ttk.Frame(body, padding=(4, 16, 18, 12), width=310)
        aside.grid(row=0, column=2, sticky="ns")
        aside.grid_propagate(False)
        self._build_aside(aside)

    def _build_header(self):
        bar = tk.Frame(self, bg=theme.COLORS["header"])
        bar.pack(fill="x")
        inner = ttk.Frame(bar, style="TFrame")
        inner.configure(style="HeaderBar.TFrame")
        ttk.Style(self).configure("HeaderBar.TFrame", background=theme.COLORS["header"])
        inner.pack(fill="x", padx=18, pady=10)

        if self.logo_image is not None:
            ttk.Label(inner, image=self.logo_image, style="Header.TLabel").pack(side="left", padx=(0, 10))
        else:
            self._header_mark(inner).pack(side="left", padx=(0, 10))
        ttk.Label(inner, text=self.app_title, style="Header.TLabel").pack(side="left")

        self.header_buttons = []
        for text, command in (("Clear list", self.clear_files), ("Add folder", self.add_folder),
                              ("Add files", self.add_files), ("Open assembly", self.open_assembly)):
            button = ttk.Button(inner, text=text, style="Header.TButton", command=command)
            button.pack(side="right", padx=(8, 0))
            self.header_buttons.append(button)

        source = self.cfg.part_property_file
        profile = source.name if source else "no property file configured"
        if self.cfg.assembly_property_file and self.cfg.assembly_property_file != source:
            profile += f" · {self.cfg.assembly_property_file.name}"
        ttk.Label(inner, text=profile, style="HeaderMuted.TLabel").pack(side="right", padx=16)

    def _header_mark(self, parent):
        c = tk.Canvas(parent, width=24, height=24, bg=theme.COLORS["header"], highlightthickness=0)
        stroke = "#7FD3CC"
        c.create_polygon(12, 2, 21, 7, 21, 17, 12, 22, 3, 17, 3, 7, outline=stroke, fill="", width=1.6)
        c.create_line(3, 7, 12, 12, 21, 7, fill=stroke, width=1.6)
        c.create_line(12, 12, 12, 22, fill=stroke, width=1.6)
        return c

    def _build_nav(self, nav):
        ttk.Label(nav, text="Filter", style="Raised.Muted.TLabel").pack(anchor="w")
        ttk.Entry(nav, textvariable=self.filter_var).pack(fill="x", pady=(2, 10))

        ttk.Label(nav, text="Select", style="Raised.Muted.TLabel").pack(anchor="w")
        chips = ttk.Frame(nav, style="Raised.TFrame")
        chips.pack(fill="x", pady=(2, 8))
        quick = [("All files", self.select_all), ("All parts", self.select_parts),
                 ("Assemblies", self.select_assemblies)]
        if self.cfg.group_by_property:
            quick.append((f"Same {self.cfg.group_by_property}", self.select_same_group))
        quick += [("Missing a value", self.select_missing), ("With changes", self.select_changed)]
        for index, (text, command) in enumerate(quick):
            ttk.Button(chips, text=text, style="Chip.TButton", command=command).grid(
                row=index // 3, column=index % 3, sticky="ew", padx=(0, 4), pady=(0, 4))
        for col in range(3):
            chips.columnconfigure(col, weight=1)

        tree_box = ttk.Frame(nav, style="Raised.TFrame")
        tree_box.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(tree_box, columns=("state",), show="tree", selectmode="extended")
        self.tree.column("#0", width=200, stretch=True)
        self.tree.column("state", width=62, anchor="e", stretch=False)
        c = theme.COLORS
        self.tree.tag_configure("changed", background=c["changed"], foreground=c["changed_text"])
        self.tree.tag_configure("ro", foreground=c["danger"])
        self.tree.tag_configure("waiting", foreground="#8C98A3")
        self.tree.tag_configure("root", font=theme.font(10, bold=True))
        scroll = ttk.Scrollbar(tree_box, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.on_tree_select)

        if self.cfg.has_naming_rule:
            ttk.Checkbutton(nav, text="Only files that follow the naming rule", variable=self.naming_rule_var,
                            style="Raised.TCheckbutton").pack(anchor="w", pady=(8, 0))
        ttk.Label(nav, style="Raised.Muted.TLabel", wraplength=300, justify="left",
                  text="Everything you set in the centre goes to every selected file. "
                       "Ctrl/Shift+click to adjust the selection. Amber rows have changes "
                       "waiting to be applied.").pack(fill="x", pady=(8, 0))

    def _build_aside(self, aside):
        card = ttk.Frame(aside, style="Surface.TFrame", padding=12)
        card.pack(fill="x")
        self.preview_title = ttk.Label(card, text="No file", style="Surface.Group.TLabel", wraplength=270)
        self.preview_title.pack(anchor="w")
        self.preview_label = tk.Label(card, text="Select a file to see it", bg=theme.COLORS["raised"],
                                      fg=theme.COLORS["muted"], font=theme.font(9),
                                      width=36, height=13, wraplength=240)
        self.preview_label.pack(fill="x", pady=8)
        self.render_button = ttk.Button(card, text="Render in SOLIDWORKS", command=self.render_preview)
        self.render_button.pack(fill="x")

        facts = ttk.Frame(aside, style="Surface.TFrame", padding=12)
        facts.pack(fill="x", pady=(12, 0))
        ttk.Label(facts, text="In this file", style="Surface.Group.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
        self.fact_labels = {}
        for row, key in enumerate(("Configurations", "Active", "Material", "File", "Folder"), start=1):
            ttk.Label(facts, text=key, style="Surface.Muted.TLabel").grid(row=row, column=0, sticky="nw",
                                                                         padx=(0, 10), pady=2)
            label = ttk.Label(facts, text="—", style="Surface.TLabel", wraplength=190, justify="left")
            label.grid(row=row, column=1, sticky="w", pady=2)
            self.fact_labels[key] = label

    def _build_footer(self):
        footer = ttk.Frame(self, style="Footer.TFrame", padding=(18, 10))
        footer.pack(side="bottom", fill="x")
        tk.Frame(self, bg=theme.COLORS["header"], height=2).pack(side="bottom", fill="x")

        self.dot = tk.Canvas(footer, width=10, height=10, bg=theme.COLORS["surface"], highlightthickness=0)
        self.dot.create_oval(1, 1, 9, 9, fill=theme.COLORS["changed_mark"], outline="")
        self.dot.pack(side="left", padx=(0, 8))
        self.summary_label = ttk.Label(footer, text="", style="FooterStrong.TLabel")
        self.summary_label.pack(side="left")
        self.review_button = ttk.Button(footer, text="Review changes", style="Link.TButton",
                                        command=self.review_changes)
        self.review_button.pack(side="left", padx=(10, 0))
        self.readonly_label = ttk.Label(footer, text="", style="Danger.TLabel")

        self.apply_button = ttk.Button(footer, text="Apply", style="Primary.TButton", command=self.apply)
        self.apply_button.pack(side="right")
        self.discard_button = ttk.Button(footer, text="Discard all", command=self.discard_all)
        self.discard_button.pack(side="right", padx=8)
        self.status_label = ttk.Label(footer, text="", style="FooterMuted.TLabel")
        self.status_label.pack(side="right", padx=12)
        self.progress = ttk.Progressbar(footer, length=180, mode="determinate")
        self.progress.pack(side="right")

    # ------------------------------------------------------------------ worker plumbing

    def _poll(self):
        try:
            self.worker.poll()
            self._drain_thumbnails()
        except Exception as e:  # a bug in a callback must not stop the polling loop
            self.set_status(f"Internal error: {e}")
            if not self.worker.busy:
                self.applying = False
                self._set_busy(False)
        finally:
            self.after(POLL_MS, self._poll)

    def set_status(self, text):
        self.status_label.config(text=text)

    def _set_busy(self, busy):
        state = ["disabled"] if busy else ["!disabled"]
        for button in self.header_buttons:
            button.state(state)
        self.render_button.state(state)
        self.refresh_footer()

    # ------------------------------------------------------------------ loading files

    def _confirm_discard(self, action):
        if not any(r.has_changes for r in self.records.values()):
            return True
        return messagebox.askyesno(self.app_title,
                                   f"There are changes that were not applied.\n\nDiscard them and {action}?")

    def _new_record(self, path, source):
        path = str(Path(path).resolve())
        return model.FileRecord(path=path, file_type=scanner.get_file_type(path), source=source,
                                read_only=not os.access(path, os.W_OK))

    def open_assembly(self):
        if self.worker.busy or not self._confirm_discard("open another assembly"):
            return
        path = filedialog.askopenfilename(title="Open a SOLIDWORKS assembly",
                                          filetypes=[("SOLIDWORKS assemblies", "*.SLDASM"), ("All files", "*.*")])
        if not path:
            return
        if scanner.get_file_type(path) != scanner.ASSEMBLY:
            messagebox.showwarning(self.app_title, "Please pick a SOLIDWORKS assembly (.SLDASM).")
            return

        self.set_status(f"Finding the files of {Path(path).name}…")
        self._set_busy(True)

        def done(references):
            name = Path(path).name
            entries = scanner.filter_paths([path] + list(references), name, self._naming_rule())
            self.records, self.preview_cache = {}, {}
            for entry in entries:
                record = self._new_record(entry["file_path"], name)
                self.records[record.key] = record
            self.root_key = str(Path(path).resolve()).lower()
            missing = sum(1 for p in references if not Path(p).is_file())
            if missing:
                self.load_warnings_for_status = f"{missing} referenced files were not found on disk."
            self._read_records(list(self.records.values()), assembly=path)

        self.worker.submit(_list_references_job(path), on_done=done, on_error=self._job_failed)

    def add_files(self):
        if self.worker.busy:
            return
        paths = filedialog.askopenfilenames(title="Add SOLIDWORKS files",
                                            filetypes=[("SOLIDWORKS files", "*.SLDPRT *.SLDASM"), ("All files", "*.*")])
        if paths:
            self._add_paths(scanner.filter_paths(paths, "Added by hand", self._naming_rule()))

    def add_folder(self):
        if self.worker.busy:
            return
        folder = filedialog.askdirectory(title="Add every part and assembly in a folder (and its subfolders)")
        if not folder:
            return
        try:
            entries = scanner.scan_folder(folder, True, self._naming_rule())
        except Exception as e:
            messagebox.showerror(self.app_title, str(e))
            return
        self._add_paths(entries)

    def _add_paths(self, entries):
        new = []
        for entry in entries:
            record = self._new_record(entry["file_path"], entry["source_folder"])
            if record.key not in self.records:
                self.records[record.key] = record
                new.append(record)
        if not new:
            self.set_status("No new files to add.")
            return
        self._read_records(new)

    def _read_records(self, records, assembly=None):
        self.refresh_all()
        if records and not self.tree.selection():
            parts = [r.key for r in records if r.is_part and self.tree.exists(r.key)]
            if parts:
                self.tree.selection_set(parts)
        self._set_busy(True)
        self.progress.configure(maximum=max(1, len(records)), value=0)
        items = [(r.path, r.file_type) for r in records]

        def progress(index, total, path, info, error):
            record = self.records.get(path.lower())
            if record is not None:
                if info is not None:
                    record.apply_info(info)
                    if not record.is_part:
                        self._apply_fixed_values(record)
                else:
                    record.load_error = error or "Could not read the file."
            self.progress.configure(value=index + 1)
            self.set_status(f"Reading {index + 1} of {total} · {Path(path).name}")
            if record is not None:
                self.update_tree([record])
                if record.key in self.tree.selection():
                    self.on_tree_select()

        def done(_result):
            try:
                failed = [r.name for r in records if r.load_error]
                text = f"Read {len(records) - len(failed)} files"
                if failed:
                    text += f" · {len(failed)} could not be read"
                extra = self.load_warnings_for_status
                self.load_warnings_for_status = ""
                self.set_status(f"{text}. {extra}".strip())
            finally:
                self.progress.configure(value=0)
                self._set_busy(False)
                self.refresh_all()

        self.worker.submit(_read_files_job(items, assembly), on_done=done, on_error=self._job_failed,
                           on_progress=progress)

    def _apply_fixed_values(self, record):
        for name, value in self.cfg.assembly_fixed_values.items():
            model.set_value([record], name, model.GLOBAL, value)

    def _job_failed(self, error):
        self.applying = False
        self._set_busy(False)
        self.progress.configure(value=0)
        self.set_status("SOLIDWORKS did not respond.")
        messagebox.showerror(self.app_title, f"SOLIDWORKS could not complete the operation:\n\n{error}")
        self.refresh_all()

    def clear_files(self):
        if self.worker.busy or not self._confirm_discard("clear the list"):
            return
        self.records, self.root_key, self.preview_cache = {}, None, {}
        self.refresh_all()
        self.set_status("")

    # ------------------------------------------------------------------ tree

    def _visible(self, record):
        text = self.filter_var.get().strip().lower()
        return not text or text in record.name.lower()

    def refresh_tree(self):
        selection = set(self.tree.selection())
        focus = self.tree.focus()
        self.tree.delete(*self.tree.get_children())

        root = self.records.get(self.root_key) if self.root_key else None
        parent = ""
        if root is not None:
            self.tree.insert("", "end", iid=root.key, text=root.name, open=True,
                             values=(self._state_text(root),), tags=self._tags(root) + ("root",))
            parent = root.key
        for record in self.records.values():
            if record is root or not self._visible(record):
                continue
            self.tree.insert(parent, "end", iid=record.key, text=record.name,
                             values=(self._state_text(record),), tags=self._tags(record))

        keep = [k for k in selection if self.tree.exists(k)]
        if keep:
            self.tree.selection_set(keep)
        if focus and self.tree.exists(focus):
            self.tree.focus(focus)

    def update_tree(self, records=None):
        """Refreshes the state text and colours of existing rows, without rebuilding the tree."""
        for record in (self.records.values() if records is None else records):
            if self.tree.exists(record.key):
                tags = self._tags(record) + (("root",) if record.key == self.root_key else ())
                self.tree.item(record.key, values=(self._state_text(record),), tags=tags)

    @staticmethod
    def _state_text(record):
        if record.load_error:
            return "not read"
        if not record.loaded:
            return "reading…"
        parts = []
        if record.read_only:
            parts.append("read-only")
        if record.has_changes:
            parts.append(f"● {record.change_count}")
        return "  ".join(parts)

    @staticmethod
    def _tags(record):
        tags = []
        if not record.loaded:
            tags.append("waiting")
        elif record.has_changes:
            tags.append("changed")
        if record.read_only:
            tags.append("ro")
        return tuple(tags)

    def selected_records(self):
        return [self.records[k] for k in self.tree.selection() if k in self.records]

    def on_tree_select(self, _event=None):
        # Shift/Ctrl selections and tree refreshes fire several events in a row: draw once.
        if self.select_job is not None:
            self.after_cancel(self.select_job)
        self.select_job = self.after(40, self._show_selection)

    def _show_selection(self):
        self.select_job = None
        self.inspector.show(self.selected_records())
        self.show_focused()

    def _select(self, records, empty_message):
        keys = [r.key for r in records if self.tree.exists(r.key)]
        if not keys:
            self.set_status(empty_message)
            return
        self.tree.selection_set(keys)
        self.tree.focus(keys[0])
        self.tree.see(keys[0])

    def select_all(self):
        self._select(self.records.values(), "No files loaded.")

    def select_parts(self):
        self._select([r for r in self.records.values() if r.is_part], "No parts loaded.")

    def select_assemblies(self):
        self._select([r for r in self.records.values() if not r.is_part], "No assemblies loaded.")

    def select_changed(self):
        self._select([r for r in self.records.values() if r.has_changes], "No file has changes.")

    def select_same_group(self):
        prop = self.cfg.group_by_property
        focus = self.records.get(self.tree.focus())
        if focus is None or not focus.loaded:
            self.set_status(f"Click a file first: files with the same {prop} will be selected.")
            return
        value = focus.effective(prop)
        same = [r for r in self.records.values() if r.loaded and r.effective(prop) == value]
        self._select(same, "")
        self.set_status(f"{len(same)} files with {prop} = {value or '(empty)'}")

    def select_missing(self):
        missing = []
        for r in self.records.values():
            if not r.loaded:
                continue
            controls = self.part_controls if r.is_part else self.assembly_controls
            if any(not r.effective(c.prop_name, c.apply_to).strip() for c in controls):
                missing.append(r)
        self._select(missing, "Every file has a value in every property.")

    # ------------------------------------------------------------------ preview and facts

    def show_focused(self):
        record = self.records.get(self.tree.focus())
        if record is None:
            selected = self.selected_records()
            record = selected[0] if selected else None
        if record is None:
            self.preview_title.config(text="No file")
            self.preview_label.config(image="", text="Select a file to see it")
            self.preview_ref = None
            for label in self.fact_labels.values():
                label.config(text="—")
            return

        self.preview_title.config(text=record.name)
        facts = self.fact_labels
        facts["Configurations"].config(text=str(len(record.configurations)) if record.loaded else "—")
        facts["Active"].config(text=record.active_configuration or "—")
        facts["Material"].config(text=(record.material[0] or "(none)") if record.is_part and record.loaded
                                 else ("—" if record.is_part else "Assemblies have none"))
        facts["File"].config(text="Read-only: will be skipped" if record.read_only else "Writable")
        facts["Folder"].config(text=str(Path(record.path).parent))

        if self.preview_job is not None:
            self.after_cancel(self.preview_job)
        image = self.preview_cache.get(record.key)
        if image is not None:
            self._show_image(image)
        else:
            self.preview_label.config(image="", text="Loading preview…")
            self.preview_ref = None
            self.preview_job = self.after(200, lambda: self._fast_preview(record))

    def _fast_preview(self, record):
        """Windows thumbnail on a background thread (the shell can take a while, and a PDM
        file is copied first), so clicking through the tree never waits for it."""
        self.preview_job = None
        if record.key in self.preview_failed:
            self.preview_label.config(image="", text="No Windows thumbnail.\nUse 'Render in SOLIDWORKS'.")
            return
        if record.key in self.thumb_requests:
            return
        self.thumb_requests.add(record.key)
        threading.Thread(target=self._thumbnail_thread, args=(record.key, record.path), daemon=True).start()

    def _thumbnail_thread(self, key, path):
        image = None
        for getter in (get_windows_thumbnail, get_windows_thumbnail_via_copy):
            try:
                image = getter(path, size=320)  # initialises COM on this thread itself
                break
            except Exception:
                continue
        self.thumb_results.put((key, image))

    def _drain_thumbnails(self):
        while True:
            try:
                key, image = self.thumb_results.get_nowait()
            except queue.Empty:
                return
            self.thumb_requests.discard(key)
            if image is not None:
                self._store_preview(key, image)
                continue
            self.preview_failed.add(key)
            if self.tree.focus() == key:
                self.preview_label.config(image="", text="No Windows thumbnail.\nUse 'Render in SOLIDWORKS'.")

    def _store_preview(self, key, image):
        image = image.copy()
        image.thumbnail((PREVIEW_SIZE, PREVIEW_SIZE))
        self.preview_cache[key] = image
        if self.tree.focus() == key or (not self.tree.focus() and key in self.tree.selection()):
            self._show_image(image)

    def _show_image(self, image):
        self.preview_ref = ImageTk.PhotoImage(image)
        self.preview_label.config(image=self.preview_ref, text="", width=PREVIEW_SIZE, height=200)

    def render_preview(self):
        record = self.records.get(self.tree.focus())
        if record is None or self.worker.busy:
            return
        self.preview_label.config(image="", text="Rendering in SOLIDWORKS…")
        self.render_button.state(["disabled"])

        def done(image):
            self.render_button.state(["!disabled"])
            self.preview_failed.discard(record.key)
            self._store_preview(record.key, image)

        def failed(error):
            self.render_button.state(["!disabled"])
            self.preview_label.config(image="", text=f"Preview not available:\n{error}")

        self.worker.submit(_render_job(record.path, record.file_type), on_done=done, on_error=failed)

    # ------------------------------------------------------------------ changes

    def on_changes(self):
        """Called by the inspector after it changed pending values."""
        self.update_tree()
        self.inspector.show(self.selected_records())
        self.refresh_footer()

    def refresh_all(self):
        self.refresh_tree()
        self.inspector.show(self.selected_records())
        self.show_focused()
        self.refresh_footer()

    def refresh_footer(self):
        summary = model.pending_summary(self.records.values())
        if summary.writable or summary.read_only:
            what = f"{summary.properties} propert{'y' if summary.properties == 1 else 'ies'}"
            if not summary.properties:
                what = f"{summary.changes} change{'' if summary.changes == 1 else 's'}"
            self.summary_label.config(text=f"{what} → {summary.writable} file{'' if summary.writable == 1 else 's'}")
            self.dot.pack(side="left", padx=(0, 8), before=self.summary_label)
        else:
            loaded = sum(1 for r in self.records.values() if r.loaded)
            self.summary_label.config(text=f"No changes · {loaded} files loaded" if self.records else
                                      "Open an assembly to start")
            self.dot.pack_forget()

        if summary.read_only:
            names = summary.read_only
            text = (f"{names[0]} is read-only and will be skipped" if len(names) == 1
                    else f"{len(names)} read-only files will be skipped")
            self.readonly_label.config(text=text)
            self.readonly_label.pack(side="left", padx=12)
        else:
            self.readonly_label.pack_forget()

        busy = self.worker.busy
        self.apply_button.config(text=f"Apply to {summary.writable} file{'' if summary.writable == 1 else 's'}"
                                 if summary.writable else "Apply")
        self.apply_button.state(["!disabled"] if summary.writable and not busy else ["disabled"])
        self.discard_button.state(["!disabled"] if (summary.writable or summary.read_only) and not busy
                                  else ["disabled"])
        if summary.writable or summary.read_only:
            self.review_button.pack(side="left", padx=(10, 0), after=self.summary_label)
        else:
            self.review_button.pack_forget()

    def review_changes(self, confirm=False):
        """Lists every pending change and the files it goes to. With confirm=True it is the
        Apply confirmation and returns True when the user clicks Apply."""
        self.inspector.commit_typed()
        groups = model.change_groups(self.records.values())
        summary = model.pending_summary(self.records.values())
        if not groups:
            self.set_status("There are no changes to review.")
            return False

        win = tk.Toplevel(self)
        win.title("Review changes")
        win.transient(self)
        win.configure(bg=theme.COLORS["background"])
        win.geometry(f"780x540+{self.winfo_rootx() + 300}+{self.winfo_rooty() + 120}")
        frame = ttk.Frame(win, padding=18)
        frame.pack(fill="both", expand=True)

        ttk.Label(frame, text="Review changes", style="Heading.TLabel").pack(anchor="w")
        text = (f"{summary.changes} change{'' if summary.changes == 1 else 's'} in "
                f"{summary.writable} file{'' if summary.writable == 1 else 's'}. "
                "Each line is one value; open it to see the files that get it.")
        if summary.read_only:
            text += f" Read-only files ({len(summary.read_only)}) are listed but will be skipped."
        ttk.Label(frame, text=text, style="Muted.TLabel", wraplength=730, justify="left").pack(
            anchor="w", pady=(4, 10))

        box = ttk.Frame(frame)
        box.pack(fill="both", expand=True)
        tree = ttk.Treeview(box, columns=("value", "files"), show="tree headings", style="Data.Treeview")
        tree.heading("#0", text="Property", anchor="w")
        tree.heading("value", text="New value", anchor="w")
        tree.heading("files", text="Files", anchor="w")
        tree.column("#0", width=260)
        tree.column("value", width=300)
        tree.column("files", width=150, stretch=False)
        tree.tag_configure("ro", foreground=theme.COLORS["danger"])
        tree.tag_configure("group", font=theme.font(10, bold=True))
        scroll = ttk.Scrollbar(box, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)

        for group in groups:
            count = f"{len(group['files'])} file{'' if len(group['files']) == 1 else 's'}"
            if group["read_only"]:
                count += f" + {len(group['read_only'])} skipped"
            parent = tree.insert("", "end", text=group["what"], values=(group["value"], count),
                                 open=len(groups) <= 3, tags=("group",))
            for name in group["files"]:
                tree.insert(parent, "end", text=name)
            for name in group["read_only"]:
                tree.insert(parent, "end", text=f"{name}  (read-only, skipped)", tags=("ro",))

        result = {"apply": False}
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(12, 0))
        if confirm:
            def do_apply():
                result["apply"] = True
                win.destroy()
            ttk.Button(buttons, text=f"Apply to {summary.writable} file{'' if summary.writable == 1 else 's'}",
                       style="Primary.TButton", command=do_apply).pack(side="right")
            ttk.Button(buttons, text="Cancel", command=win.destroy).pack(side="right", padx=8)
        else:
            ttk.Button(buttons, text="Close", command=win.destroy).pack(side="right")
        ttk.Button(buttons, text="Expand all",
                   command=lambda: [tree.item(i, open=True) for i in tree.get_children()]).pack(side="left")

        win.grab_set()
        win.wait_window()
        return result["apply"]

    def discard_all(self):
        if self.worker.busy:
            return
        if not messagebox.askyesno(self.app_title, "Discard every change that was not applied?"):
            return
        for r in self.records.values():
            r.clear_changes()
        self.refresh_all()

    def _control(self, name, is_part):
        for control in (self.part_controls if is_part else self.assembly_controls):
            if control.prop_name == name:
                return control
        return None

    def _task_for(self, record):
        removals = {}
        for (scope, old), target in record.pending_removals.items():
            move = None
            value = record.current(old, scope)
            if target and value and target not in record.pending:
                control = self._control(target, record.is_part)
                move = {"target": target, "value": value,
                        "apply_to": control.apply_to if control else model.GLOBAL}
            removals[(scope, old)] = move
        return {"path": record.path, "file_type": record.file_type,
                "properties": {k: dict(v) for k, v in record.pending.items()},
                "material": dict(record.pending_material) if record.pending_material else None,
                "removals": removals}

    def apply(self):
        self.inspector.commit_typed()
        targets = [r for r in self.records.values() if r.has_changes and not r.read_only and r.loaded]
        if not targets or self.worker.busy:
            return
        if not self.review_changes(confirm=True):
            return

        tasks = [self._task_for(r) for r in targets]
        log = RunLog(self.cfg.logs_folder)
        for r in self.records.values():
            if r.has_changes and r.read_only:
                log.add(f"Skipped (read-only): {r.name}")
        results = {"saved": 0, "errors": []}

        self.applying = True
        self._set_busy(True)
        self.progress.configure(maximum=len(tasks), value=0)

        def progress(stage, index, total, path, info, error):
            record = self.records.get(path.lower())
            name = Path(path).name
            if stage == "start":
                self.set_status(f"Writing {index + 1} of {total} · {name}")
                return
            self.progress.configure(value=index + 1)
            task = tasks[index]
            if info is not None:
                results["saved"] += 1
                log.add(f"{name}: " + ", ".join(f"{k}={v['value']}" for k, v in task["properties"].items()))
                if task["material"]:
                    log.add(f"{name}: material {task['material']['value']}")
                for (scope, old), move in task["removals"].items():
                    log.add(f"{name}: removed {old}" + (f" (value copied to {move['target']})" if move else ""))
                if record is not None:
                    record.clear_changes()
                    record.apply_info(info)
                    self.preview_cache.pop(record.key, None)
                    self.preview_failed.discard(record.key)
            else:
                results["errors"].append(f"{name}: {error}")
                log.add(f"ERROR {name}: {error}")
            if record is not None:
                self.update_tree([record])

        def done(_result):
            self.applying = False
            self.progress.configure(value=0)
            log_path = log.save()
            errors = results["errors"]
            self.set_status(f"Saved {results['saved']} of {len(tasks)} files"
                            + (f" · {len(errors)} failed" if errors else "") + " · log written")
            try:
                self.refresh_all()
            finally:
                self._set_busy(False)
            if errors:
                messagebox.showwarning(self.app_title, "Some files could not be saved:\n\n"
                                       + "\n".join(errors[:12])
                                       + (f"\n… and {len(errors) - 12} more" if len(errors) > 12 else "")
                                       + f"\n\nLog: {log_path or 'could not be written'}")

        self.worker.submit(_apply_job(tasks), on_done=done, on_error=self._job_failed, on_progress=progress)

    # ------------------------------------------------------------------ materials and closing

    def load_material_databases(self):
        self.config(cursor="watch")
        self.update_idletasks()
        try:
            databases = read_material_databases(self.cfg.material_folders)
        finally:
            self.config(cursor="")
        self.material_databases = {db["database_name"]: db for db in databases}

    def on_close(self):
        if self.applying:
            if not messagebox.askyesno(self.app_title, "Files are being saved. Close anyway?"):
                return
        elif any(r.has_changes for r in self.records.values()):
            if not messagebox.askyesno(self.app_title, "There are changes that were not applied. Close anyway?"):
                return
        self.destroy()


def run(argv=None):
    parser = argparse.ArgumentParser(description="SW Property Manager")
    parser.add_argument("--config", help="Path to a config.json")
    args, _unknown = parser.parse_known_args(sys.argv[1:] if argv is None else argv)
    app = PropertyManagerApp(args.config)
    app.mainloop()
