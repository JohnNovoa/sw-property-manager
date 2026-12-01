"""
SOLIDWORKS COM wrapper: open, save, close, assembly references,
custom properties and material.

Rules learned on a live SOLIDWORKS 2023 session:
- COM out-parameters (errors/warnings) must be VARIANT(VT_BYREF | VT_I4).
- Some COM properties arrive as callables, others as values: use get_com_value.
- Material is assigned through the PartDoc interface (SetMaterialPropertyName2).
"""

import pythoncom
import win32com.client

SW_DOC_PART = 1
SW_DOC_ASSEMBLY = 2
SW_OPEN_DOC_OPTIONS_SILENT = 1
SW_OPEN_DOC_OPTIONS_READ_ONLY = 2
SW_SAVE_AS_OPTIONS_SILENT = 1

SW_CUSTOM_INFO_TEXT = 30
SW_CUSTOM_PROPERTY_REPLACE_VALUE = 2

DOC_TYPES = {"Part": SW_DOC_PART, "Assembly": SW_DOC_ASSEMBLY}


def get_com_value(value):
    return value() if callable(value) else value


def _out_long():
    return win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)


class SolidWorksAPI:
    def __init__(self, visible=True):
        pythoncom.CoInitialize()
        self.sw_app = win32com.client.Dispatch("SldWorks.Application")
        self.sw_app.Visible = visible

    # -- documents -------------------------------------------------------

    def find_open_document(self, file_path):
        """The document if SOLIDWORKS already has it in memory (opened by the user or
        loaded as a component of an open assembly), else None."""
        try:
            return self.sw_app.GetOpenDocumentByName(str(file_path))
        except Exception:
            return None

    def open_document(self, file_path, file_type, read_only=False):
        if file_type not in DOC_TYPES:
            raise ValueError(f"Unsupported file type: {file_type}")

        options = SW_OPEN_DOC_OPTIONS_SILENT | (SW_OPEN_DOC_OPTIONS_READ_ONLY if read_only else 0)
        errors, warnings = _out_long(), _out_long()
        model = self.sw_app.OpenDoc6(
            str(file_path), DOC_TYPES[file_type], options, "", errors, warnings
        )
        if model is None:
            raise RuntimeError(
                f"Could not open file: {file_path} | "
                f"Errors: {errors.value} | Warnings: {warnings.value}"
            )
        return model

    def save_model(self, model):
        errors, warnings = _out_long(), _out_long()
        if not model.Save3(SW_SAVE_AS_OPTIONS_SILENT, errors, warnings):
            raise RuntimeError(
                f"Could not save model (read-only or checked in?). "
                f"Errors: {errors.value} | Warnings: {warnings.value}"
            )

    def close_model(self, model):
        self.sw_app.CloseDoc(get_com_value(model.GetTitle))

    def get_assembly_references(self, assembly_path, include_assemblies=True):
        """
        Every part (and, optionally, sub-assembly) referenced by an assembly,
        recursively, without opening it. GetDocumentDependencies2 returns a
        flat array [name, path, name, path, ...].
        """
        dependencies = self.sw_app.GetDocumentDependencies2(
            str(assembly_path),
            True,   # traverse sub-assemblies
            True,   # search for referenced files
            False,  # no read-only info
        )
        if not dependencies:
            return []

        suffixes = (".sldprt", ".sldasm") if include_assemblies else (".sldprt",)
        paths, seen = [], set()
        for path in list(dependencies)[1::2]:
            path = str(path)
            key = path.lower()
            if key.endswith(suffixes) and key not in seen:
                seen.add(key)
                paths.append(path)
        return paths

    # -- custom properties ----------------------------------------------

    @staticmethod
    def _manager(model, apply_to="Global"):
        if str(apply_to).strip().lower() == "config":
            config_name = model.ConfigurationManager.ActiveConfiguration.Name
            return model.Extension.CustomPropertyManager(config_name)
        return model.Extension.CustomPropertyManager("")

    def read_custom_properties(self, model, apply_to="Global"):
        """{name: value as typed} of the file (Global) or of the active configuration (Config).
        GetNames arrives as a property (a tuple or None); Get(name) needs no out-parameters."""
        manager = self._manager(model, apply_to)
        names = get_com_value(manager.GetNames) or ()
        values = {}
        for name in names:
            try:
                values[str(name)] = str(manager.Get(name) or "")
            except Exception:
                values[str(name)] = ""
        return values

    def delete_custom_property(self, model, prop_name, apply_to="Global"):
        self._manager(model, apply_to).Delete2(prop_name)

    def read_file_info(self, model, file_type):
        """What the UI shows for a file: properties, configurations and (parts) material."""
        info = {
            "properties": self.read_custom_properties(model, "Global"),
            "config_properties": self.read_custom_properties(model, "Config"),
            "configurations": self.get_configuration_names(model),
            "active_configuration": self.get_active_configuration_name(model),
            "material": ("", ""),
        }
        if file_type == "Part":
            try:
                info["material"] = self.get_part_material(model)
            except Exception:
                pass
        return info

    def write_custom_properties(self, model, properties):
        """
        properties: {prop_name: {"value": "...", "apply_to": "Global" | "Config"}}
        "Config" writes to the active configuration; anything else is file-level.
        Empty values are skipped.
        """
        for prop_name, data in properties.items():
            value = str(data.get("value", "")).strip()
            if not value:
                continue

            if str(data.get("apply_to", "Global")).strip().lower() == "config":
                config_name = model.ConfigurationManager.ActiveConfiguration.Name
                manager = model.Extension.CustomPropertyManager(config_name)
            else:
                manager = model.Extension.CustomPropertyManager("")

            manager.Add3(prop_name, SW_CUSTOM_INFO_TEXT, value, SW_CUSTOM_PROPERTY_REPLACE_VALUE)

    # -- material -------------------------------------------------------

    def get_configuration_names(self, model):
        # GetConfigurationNames arrives as a property (a tuple), not a method.
        try:
            names = get_com_value(model.GetConfigurationNames)
            return [str(n) for n in list(names)] if names else []
        except Exception:
            return []

    def get_active_configuration_name(self, model):
        return str(model.ConfigurationManager.ActiveConfiguration.Name)

    def _part_doc(self, model):
        try:
            return win32com.client.CastTo(model, "PartDoc")
        except Exception:
            return model  # some installs expose SetMaterialPropertyName2 on ModelDoc2

    def get_part_material(self, model, config_name=None):
        """(material name, database name) of a part configuration; ("", "") if none."""
        config_name = config_name or self.get_active_configuration_name(model)
        database = win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_BSTR, "")
        name = self._part_doc(model).GetMaterialPropertyName2(config_name, database)
        return str(name or ""), str(database.value or "")

    def set_part_material(self, model, database_path, material_name, all_configurations=True):
        """Assigns a .sldmat material to a part. Returns the configurations changed."""
        database_path = str(database_path).strip()
        material_name = str(material_name).strip()
        if not database_path or not material_name:
            raise ValueError("Material database and material name are required.")

        if all_configurations:
            configurations = self.get_configuration_names(model) or [
                self.get_active_configuration_name(model)
            ]
        else:
            configurations = [self.get_active_configuration_name(model)]

        part_doc = self._part_doc(model)
        for config_name in configurations:
            try:
                part_doc.SetMaterialPropertyName2(config_name, database_path, material_name)
            except Exception as first_error:
                try:
                    part_doc.SetMaterialPropertyName(config_name, database_path, material_name)
                except Exception as second_error:
                    raise RuntimeError(
                        f"Could not assign material '{material_name}' to configuration "
                        f"'{config_name}': {first_error} / {second_error}"
                    ) from second_error

        for call in (lambda: model.ForceRebuild3(False), model.GraphicsRedraw2):
            try:
                call()
            except Exception:
                pass

        return configurations
