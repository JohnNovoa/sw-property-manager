"""COM-free tests: config, property file, file filter, materials."""

import json
import tempfile
import unittest
from pathlib import Path

from propman import scanner
from propman.config import ConfigError, load_config
from propman.materials import read_material_databases
from propman.property_file import editable_controls, read_property_file

FIXTURES = Path(__file__).parent / "fixtures"
PRTPRP = FIXTURES / "Part.prtprp"


def write_config(folder, data):
    path = Path(folder) / "config.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


class ConfigTests(unittest.TestCase):
    def test_defaults_without_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = load_config(base_dir=tmp)
        self.assertIsNone(cfg.source_path)
        self.assertIsNone(cfg.part_property_file)
        self.assertEqual(cfg.part_properties, ())
        self.assertFalse(cfg.has_naming_rule)
        self.assertEqual(cfg.branding["app_title"], "SW Property Manager")

    def test_relative_paths_follow_config_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(tmp, {"property_file": "Property Tabs\\Part.prtprp",
                                      "material_folders": ["Materials"]})
            cfg = load_config(path)
            self.assertEqual(cfg.part_property_file, Path(tmp) / "Property Tabs" / "Part.prtprp")
            self.assertEqual(cfg.material_folders, (Path(tmp) / "Materials",))

    def test_assembly_file_defaults_to_part_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = load_config(write_config(tmp, {"property_file": str(PRTPRP)}))
        self.assertEqual(cfg.assembly_property_file, PRTPRP)

    def test_comment_keys_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = load_config(write_config(tmp, {"_readme": "x", "assemblies": {"_note": "y",
                                                 "fixed_values": {"Finish": "N/A"}}}))
        self.assertEqual(cfg.assembly_fixed_values, {"Finish": "N/A"})

    def test_invalid_regex_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(tmp, {"file_filter": {"part_regex": "([a-"}})
            with self.assertRaises(ConfigError):
                load_config(path)

    def test_invalid_json_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text("{ not json", encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(path)


class PropertyFileTests(unittest.TestCase):
    def test_reads_lists_and_flags(self):
        controls = read_property_file(PRTPRP)
        self.assertIn("Laser Cut", controls["ManufacturingProcess"].values)
        self.assertTrue(controls["Finish"].user_definable)
        self.assertFalse(controls["PartType"].user_definable)
        self.assertTrue(controls["Material"].is_linked)
        self.assertFalse(controls["Weight"].is_editable)

    def test_all_editable_excludes_linked(self):
        controls, warnings = editable_controls(PRTPRP)
        names = [c.prop_name for c in controls]
        self.assertEqual(warnings, [])
        self.assertEqual(names[0], "Description")
        self.assertIn("ProjectCode", names)
        self.assertNotIn("Material", names)
        self.assertNotIn("Weight", names)

    def test_wanted_list_keeps_order_and_warns(self):
        controls, warnings = editable_controls(PRTPRP, ("finish", "Description", "Nope", "Weight"))
        self.assertEqual([c.prop_name for c in controls], ["Finish", "Description"])
        self.assertEqual(len(warnings), 2)


class ScannerTests(unittest.TestCase):
    def test_file_types(self):
        self.assertEqual(scanner.get_file_type("a.SLDPRT"), scanner.PART)
        self.assertEqual(scanner.get_file_type("a.sldasm"), scanner.ASSEMBLY)
        self.assertIsNone(scanner.get_file_type("~$a.SLDPRT"))
        self.assertIsNone(scanner.get_file_type("a.SLDDRW"))

    def test_naming_rule(self):
        rule = scanner.NamingRule(part_regex=r"^PRJ\d{3}\.P\d{3}\.SLDPRT$")
        self.assertTrue(rule.matches("PRJ001.P100.SLDPRT"))
        self.assertFalse(rule.matches("bracket.SLDPRT"))
        self.assertTrue(rule.matches("anything.SLDASM"))  # empty assembly regex accepts all

    def test_scan_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sub").mkdir()
            for name in ("A.SLDPRT", "sub/B.SLDASM", "C.SLDDRW", "~$A.SLDPRT"):
                (root / name).write_bytes(b"")
            names = [e["file_name"] for e in scanner.scan_folder(root)]
            self.assertEqual(names, ["B.SLDASM", "A.SLDPRT"])
            self.assertEqual(len(scanner.scan_folder(root, include_subfolders=False)), 1)


class MaterialTests(unittest.TestCase):
    def test_reads_sldmat(self):
        databases = read_material_databases([FIXTURES, FIXTURES / "missing"])
        self.assertEqual(len(databases), 1)
        self.assertIn("AISI 304", databases[0]["materials"])
        self.assertEqual(len(databases[0]["materials"]), 3)


if __name__ == "__main__":
    unittest.main()
