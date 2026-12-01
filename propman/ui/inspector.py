"""
Centre panel: edits the files selected in the tree, all at once.

A field shows the value the selected files share. When they differ it is
empty and says "Mixed"; it is left alone until a value is typed. A typed or
picked value becomes a pending change on every selected file that does not
already have it (amber, with the previous value underneath). Nothing is
written to SOLIDWORKS here: the footer's Apply does that.
"""

import tkinter as tk
from tkinter import ttk

from propman import model
from propman.ui import theme


def no_wheel(combobox, scroll_frame=None):
    """A closed combobox must not change its value with the mouse wheel (ttk does that by
    default): the wheel scrolls the form instead. The list only changes when it is clicked."""
    def wheel(event):
        if scroll_frame is not None:
            scroll_frame._wheel(event)
        return "break"
    combobox.bind("<MouseWheel>", wheel)


class ScrollFrame(ttk.Frame):
    """A vertically scrolling frame; put widgets in `.body`."""

    def __init__(self, parent, style="Surface"):
        super().__init__(parent, style=f"{style}.TFrame")
        bg = theme.COLORS["surface" if style == "Surface" else "background"]
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, borderwidth=0)
        scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.body = ttk.Frame(self.canvas, style=f"{style}.TFrame")
        self.body.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        window = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(window, width=e.width))
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        for widget in (self.canvas, self.body):
            widget.bind("<Enter>", lambda e: self.canvas.bind_all("<MouseWheel>", self._wheel))
            widget.bind("<Leave>", lambda e: self.canvas.unbind_all("<MouseWheel>"))

    def _wheel(self, event):
        if self.body.winfo_height() > self.canvas.winfo_height():
            self.canvas.yview_scroll(int(-event.delta / 120), "units")


class Inspector(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.records = []
        self.forms = {}          # kind -> {"frame", "fields"}
        self.current_kind = None
        self._loading = False
        self._committing = False
        self.old_entries = {}
        self._build()

    # ------------------------------------------------------------------ layout

    def _build(self):
        head = ttk.Frame(self)
        head.pack(fill="x", pady=(0, 8))
        self.title_label = ttk.Label(head, text="", style="Heading.TLabel")
        self.title_label.pack(side="left")
        self.revert_button = ttk.Button(head, text="Revert selection", command=self.revert_selection)
        self.revert_button.pack(side="right")
        self.subtitle_label = ttk.Label(self, text="", style="Muted.TLabel")
        self.subtitle_label.pack(fill="x", pady=(0, 8))

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True)

        self.properties_tab = ttk.Frame(self.notebook, style="Surface.TFrame")
        self.material_tab = ttk.Frame(self.notebook, style="Surface.TFrame", padding=18)
        self.old_tab = ttk.Frame(self.notebook, style="Surface.TFrame", padding=18)
        self.notebook.add(self.properties_tab, text="Properties")
        self.notebook.add(self.material_tab, text="Material")
        self.notebook.add(self.old_tab, text="Old properties")
        self.notebook.bind("<<NotebookTabChanged>>", self._tab_changed)

        self.empty_label = ttk.Label(self.properties_tab, style="Surface.Muted.TLabel", justify="left",
                                     text="Select files in the tree on the left.\n\n"
                                          "Everything you set here is written to every selected file "
                                          "when you click Apply.")
        self.scroll = ScrollFrame(self.properties_tab)

        self._build_material_tab()
        self._build_old_tab()

    def _build_form(self, kind):
        controls = self.app.controls_for(kind)
        frame = ttk.Frame(self.scroll.body, style="Surface.TFrame", padding=(20, 14))
        frame.columnconfigure(1, weight=1)
        fields = {}

        if not controls:
            ttk.Label(frame, style="Surface.Muted.TLabel",
                      text="No editable properties. Check property_file in the configuration."
                      ).grid(row=0, column=0, sticky="w")

        row, group = 0, None
        for control in controls:
            if control.group != group:
                group = control.group
                if group:
                    ttk.Label(frame, text=group, style="Surface.Group.TLabel").grid(
                        row=row, column=0, columnspan=3, sticky="w", pady=(14 if row else 0, 2))
                    row += 1
                    ttk.Separator(frame).grid(row=row, column=0, columnspan=3, sticky="ew", pady=(0, 6))
                    row += 1

            var = tk.StringVar()
            ttk.Label(frame, text=control.label.rstrip(" *"), style="Surface.TLabel", width=26).grid(
                row=row, column=0, sticky="w", padx=(0, 12), pady=(4, 0))
            if control.values or control.control_type.lower() == "combobox":
                widget = ttk.Combobox(frame, textvariable=var, values=control.values,
                                      state="normal" if control.user_definable else "readonly")
                widget.bind("<<ComboboxSelected>>", lambda e, n=control.prop_name: self._commit(n))
                no_wheel(widget, self.scroll)
            else:
                widget = ttk.Entry(frame, textvariable=var)
            widget.grid(row=row, column=1, sticky="ew", pady=(4, 0))
            widget.bind("<Return>", lambda e, n=control.prop_name: self._commit(n))
            widget.bind("<FocusOut>", lambda e, n=control.prop_name: self._commit(n))
            widget.bind("<Escape>", lambda e, n=control.prop_name: self._load_field(n))

            revert = ttk.Button(frame, text="Revert", style="Link.TButton",
                                command=lambda n=control.prop_name: self._revert_field(n))
            revert.grid(row=row, column=2, sticky="w", padx=(6, 0), pady=(4, 0))
            row += 1
            info = ttk.Label(frame, text="", style="Surface.Was.TLabel")
            info.grid(row=row, column=1, columnspan=2, sticky="w")
            row += 1

            fields[control.prop_name] = {"control": control, "var": var, "widget": widget,
                                         "info": info, "revert": revert, "shown": ""}
        return {"frame": frame, "fields": fields}

    def _build_material_tab(self):
        tab = self.material_tab
        tab.columnconfigure(1, weight=1)
        self.material_now = ttk.Label(tab, text="", style="Surface.TLabel")
        self.material_now.grid(row=0, column=0, columnspan=3, sticky="w")
        self.material_was = ttk.Label(tab, text="", style="Surface.Was.TLabel")
        self.material_was.grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 14))

        self.material_db_var = tk.StringVar()
        self.material_name_var = tk.StringVar()
        self.material_all_configs = tk.BooleanVar(value=True)

        ttk.Label(tab, text="Database", style="Surface.TLabel").grid(row=2, column=0, sticky="w", padx=(0, 12))
        self.material_db_combo = ttk.Combobox(tab, textvariable=self.material_db_var, state="readonly")
        self.material_db_combo.grid(row=2, column=1, sticky="ew", pady=4)
        self.material_db_combo.bind("<<ComboboxSelected>>", self._material_db_changed)
        no_wheel(self.material_db_combo)

        ttk.Label(tab, text="Material", style="Surface.TLabel").grid(row=3, column=0, sticky="w", padx=(0, 12))
        self.material_combo = ttk.Combobox(tab, textvariable=self.material_name_var, state="readonly")
        self.material_combo.grid(row=3, column=1, sticky="ew", pady=4)
        no_wheel(self.material_combo)

        ttk.Checkbutton(tab, text="All configurations", variable=self.material_all_configs,
                        style="Surface.TCheckbutton").grid(row=4, column=1, sticky="w", pady=4)

        buttons = ttk.Frame(tab, style="Surface.TFrame")
        buttons.grid(row=5, column=1, sticky="w", pady=(10, 0))
        self.material_set_button = ttk.Button(buttons, text="Set material", command=self._set_material)
        self.material_set_button.pack(side="left")
        ttk.Button(buttons, text="Revert material", command=self._revert_material).pack(side="left", padx=8)

        self.material_hint = ttk.Label(tab, text="", style="Surface.Muted.TLabel")
        self.material_hint.grid(row=6, column=0, columnspan=3, sticky="w", pady=(16, 0))

    def _build_old_tab(self):
        tab = self.old_tab
        ttk.Label(tab, style="Surface.Muted.TLabel", wraplength=640, justify="left",
                  text="Properties in the selected files that the property file does not define, "
                       "usually left over from an older template. Copy their value to a current "
                       "property and remove them, or just remove them. Nothing changes until you apply."
                  ).pack(fill="x", pady=(0, 10))

        columns = ("prop", "where", "files", "example", "plan")
        self.old_tree = ttk.Treeview(tab, columns=columns, show="headings", height=10,
                                     selectmode="extended", style="Data.Treeview")
        for col, text, width in (("prop", "Property", 180), ("where", "Stored in", 110),
                                 ("files", "Files", 60), ("example", "Example value", 220),
                                 ("plan", "On apply", 170)):
            self.old_tree.heading(col, text=text, anchor="w")
            self.old_tree.column(col, width=width, anchor="w", stretch=col in ("example", "plan"))
        self.old_tree.tag_configure("planned", background=theme.COLORS["changed"],
                                    foreground=theme.COLORS["changed_text"])
        self.old_tree.pack(fill="both", expand=True)

        actions = ttk.Frame(tab, style="Surface.TFrame")
        actions.pack(fill="x", pady=(10, 0))
        ttk.Label(actions, text="Copy value to", style="Surface.TLabel").pack(side="left")
        self.old_target_var = tk.StringVar()
        self.old_target_combo = ttk.Combobox(actions, textvariable=self.old_target_var,
                                             state="readonly", width=24)
        self.old_target_combo.pack(side="left", padx=6)
        no_wheel(self.old_target_combo)
        ttk.Button(actions, text="Copy and remove", command=lambda: self._plan_old(True)).pack(side="left")
        ttk.Button(actions, text="Remove", command=lambda: self._plan_old(False)).pack(side="left", padx=6)
        ttk.Button(actions, text="Keep", command=self._keep_old).pack(side="left")

    # ------------------------------------------------------------------ showing

    def show(self, records):
        """Called when the tree selection changes (and after every change)."""
        self.commit_typed()
        self.records = list(records)
        loaded = [r for r in self.records if r.loaded]
        parts = sum(1 for r in loaded if r.is_part)
        assemblies = len(loaded) - parts
        waiting = len(self.records) - len(loaded)

        if not self.records:
            title = "Nothing selected"
        elif assemblies and parts:
            title = f"{len(loaded)} files selected"
        elif assemblies:
            title = f"{assemblies} assembl{'y' if assemblies == 1 else 'ies'} selected"
        else:
            title = f"{parts} part{'' if parts == 1 else 's'} selected"
        self.title_label.config(text=title)

        subtitle = []
        if assemblies and parts:
            subtitle.append(f"{parts} parts and {assemblies} assemblies: only the properties they share are shown.")
        elif len(loaded) > 1:
            subtitle.append("Fields showing Mixed stay as they are in each file until you type a value.")
        if waiting:
            subtitle.append(f"{waiting} still reading or could not be read.")
        self.subtitle_label.config(text="  ".join(subtitle))

        kind = None
        if loaded:
            kind = "mixed" if parts and assemblies else ("part" if parts else "assembly")
        self._show_form(kind)
        self._refresh_material()
        self._refresh_old()

    def _show_form(self, kind):
        if kind is None:
            self.scroll.pack_forget()
            self.empty_label.pack(anchor="nw", padx=20, pady=20)
            self.current_kind = None
            return
        self.empty_label.pack_forget()
        self.scroll.pack(fill="both", expand=True)
        if kind not in self.forms:
            self.forms[kind] = self._build_form(kind)
        if kind != self.current_kind:
            for other, form in self.forms.items():
                if other != kind:
                    form["frame"].pack_forget()
            self.forms[kind]["frame"].pack(fill="both", expand=True)
            self.current_kind = kind
            self.scroll.canvas.yview_moveto(0)
        for name in self.forms[kind]["fields"]:
            self._load_field(name)

    def _fields(self):
        return self.forms[self.current_kind]["fields"] if self.current_kind else {}

    def _load_field(self, name):
        field = self._fields().get(name)
        if field is None:
            return
        control = field["control"]
        loaded = [r for r in self.records if r.loaded]
        state = model.field_state(loaded, name, control.apply_to)

        self._loading = True
        try:
            field["var"].set(state.value)
            field["shown"] = state.value
        finally:
            self._loading = False

        is_combo = isinstance(field["widget"], ttk.Combobox)
        base = "TCombobox" if is_combo else "TEntry"
        field["widget"].configure(style=f"Changed.{base}" if state.changed else base)

        info = ""
        if state.changed:
            info = f"Was: {state.was}" if state.was else "Was: different values"
            if not state.was and state.changed == 1 and len(loaded) == 1:
                info = "Was: (empty)"
            if state.changed < len(loaded):
                info += f"  ·  changes {state.changed} of {len(loaded)} files"
        elif state.mixed:
            info = f"Mixed — {state.mixed} different values. Type or pick a value to set it on all {len(loaded)}."
        field["info"].config(text=info)
        if state.changed:
            field["revert"].grid()
        else:
            field["revert"].grid_remove()

    # ------------------------------------------------------------------ editing

    def _commit(self, name):
        field = self._fields().get(name)
        if field is None or self._loading or self._committing:
            return
        value = field["var"].get().strip()
        if value == field["shown"]:
            return
        if self.app.applying:
            self.app.set_status("Wait until the files are saved before changing values.")
            self._load_field(name)
            return
        if not value:
            self._load_field(name)  # an empty field never clears a value
            return
        # Mark the value as shown before redrawing: the redraw calls commit_typed(),
        # which would otherwise commit this same field again, forever.
        field["shown"] = value
        self._committing = True
        try:
            model.set_value([r for r in self.records if r.loaded], name, field["control"].apply_to, value)
        finally:
            self._committing = False
        self.app.on_changes()

    def commit_typed(self):
        """Keeps what was typed in a field that still has the focus when the selection changes."""
        if self._loading or self._committing:
            return
        for name, field in list(self._fields().items()):
            if field["var"].get().strip() != field["shown"]:
                self._commit(name)

    def _revert_field(self, name):
        if self.app.applying:
            return
        model.revert_value(self.records, name)
        self.app.on_changes()

    def revert_selection(self):
        if self.app.applying or not self.records:
            return
        for r in self.records:
            r.clear_changes()
        self.app.on_changes()

    # ------------------------------------------------------------------ material

    def _tab_changed(self, _event=None):
        if self.notebook.select() == str(self.old_tab):
            self._refresh_old()
        if self.notebook.select() == str(self.material_tab) and not self.app.material_databases:
            self.app.load_material_databases()
            names = list(self.app.material_databases)
            self.material_db_combo["values"] = names
            if names:
                self.material_db_var.set(names[0])
                self._material_db_changed()
            self._refresh_material()

    def _material_db_changed(self, _event=None):
        db = self.app.material_databases.get(self.material_db_var.get())
        self.material_combo["values"] = db["materials"] if db else []
        self.material_name_var.set("")

    def _refresh_material(self):
        parts = [r for r in self.records if r.loaded and r.is_part]
        if not parts:
            self.material_now.config(text="Material only applies to parts. Select one or more parts.")
            self.material_was.config(text="")
            self.material_set_button.state(["disabled"])
            self.material_hint.config(text="")
            return
        self.material_set_button.state(["!disabled"])
        self.material_set_button.config(text=f"Set material on {len(parts)} part{'' if len(parts) == 1 else 's'}")
        name, distinct, changed = model.material_state(parts)
        now = (name or "(none)") if not distinct else f"Mixed — {distinct} different materials"
        self.material_now.config(text=f"Material: {now}")
        if changed:
            before = {r.material[0] or "(none)" for r in parts if r.pending_material}
            was = next(iter(before)) if len(before) == 1 else "different materials"
            self.material_was.config(text=f"Was: {was}  ·  changes {changed} of {len(parts)} parts")
        else:
            self.material_was.config(text="")
        if not self.app.material_databases:
            folders = ", ".join(str(p) for p in self.app.cfg.material_folders) or "(none configured)"
            self.material_hint.config(text=f"Material databases are searched in: {folders}")
        else:
            self.material_hint.config(text="")

    def _set_material(self):
        if self.app.applying:
            return
        db = self.app.material_databases.get(self.material_db_var.get())
        material = self.material_name_var.get().strip()
        if not db or not material:
            self.app.set_status("Pick a database and a material first.")
            return
        model.set_material(self.records, {"value": material, "database_name": db["database_name"],
                                          "database_path": db["database_path"],
                                          "all_configurations": self.material_all_configs.get()})
        self.app.on_changes()

    def _revert_material(self):
        if self.app.applying:
            return
        model.set_material(self.records, None)
        self.app.on_changes()

    # ------------------------------------------------------------------ old properties

    def _refresh_old(self):
        found = model.old_properties(self.records, self.app.known_property_names)
        self.notebook.tab(self.old_tab, text=f"Old properties ({len(found)})" if found else "Old properties")
        if self.notebook.select() != str(self.old_tab):
            return  # the list itself is only rebuilt while it is visible
        self.old_entries = {f"{scope}\x1f{name}": (scope, name) for scope, name in found}
        selected = set(self.old_tree.selection())
        self.old_tree.delete(*self.old_tree.get_children())
        for iid, (scope, name) in self.old_entries.items():
            info = found[(scope, name)]
            plans = {r.pending_removals[(scope, name)] for r in self.records if (scope, name) in r.pending_removals}
            plan = ""
            if plans:
                target = next(iter(plans)) if len(plans) == 1 else None
                plan = f"Copy to {target}, remove" if target else ("Remove" if target == "" else "Mixed plans")
            self.old_tree.insert("", "end", iid=iid, tags=("planned",) if plan else (), values=(
                name, "File" if scope == model.GLOBAL else "Configuration",
                info["files"], info["example"], plan))
        keep = [i for i in selected if self.old_tree.exists(i)]
        if keep:
            self.old_tree.selection_set(keep)
        self.notebook.tab(self.old_tab, text=f"Old properties ({len(found)})" if found else "Old properties")

        targets = sorted({name for kind in ("part", "assembly") for name in
                          (c.prop_name for c in self.app.controls_for(kind))}, key=str.lower)
        self.old_target_combo["values"] = targets

    def _plan_old(self, copy_value):
        if self.app.applying:
            return
        chosen = [self.old_entries[i] for i in self.old_tree.selection() if i in self.old_entries]
        if not chosen:
            self.app.set_status("Select one or more old properties in the list first.")
            return
        target = self.old_target_var.get().strip() if copy_value else ""
        if copy_value and not target:
            self.app.set_status("Pick the property to copy the value to.")
            return
        for scope, name in chosen:
            model.plan_removal(self.records, scope, name, target)
        self.app.on_changes()

    def _keep_old(self):
        if self.app.applying:
            return
        for iid in self.old_tree.selection():
            if iid in self.old_entries:
                model.cancel_removal(self.records, *self.old_entries[iid])
        self.app.on_changes()
