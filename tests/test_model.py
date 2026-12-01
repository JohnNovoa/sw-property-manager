"""COM-free tests of the multi-file editing model."""

import unittest
from pathlib import Path

from propman import model, scanner
from propman.property_file import read_property_file

FIXTURES = Path(__file__).parent / "fixtures"


def part(name, read_only=False, **props):
    record = model.FileRecord(path=f"C:\\demo\\{name}.SLDPRT", file_type=scanner.PART, read_only=read_only)
    record.apply_info({"properties": props, "config_properties": {}, "configurations": ["Default"],
                       "active_configuration": "Default", "material": ("1060 Alloy", "SOLIDWORKS Materials")})
    return record


class FieldStateTests(unittest.TestCase):
    def test_shared_value(self):
        records = [part("A", ProjectCode="PRJ001"), part("B", ProjectCode="PRJ001")]
        state = model.field_state(records, "ProjectCode")
        self.assertEqual((state.value, state.mixed, state.changed), ("PRJ001", 0, 0))

    def test_mixed_values(self):
        records = [part("A", Finish="None"), part("B", Finish="Painted"), part("C")]
        state = model.field_state(records, "Finish")
        self.assertEqual((state.value, state.mixed), ("", 3))

    def test_unloaded_records_are_ignored(self):
        waiting = model.FileRecord(path="C:\\demo\\X.SLDPRT", file_type=scanner.PART)
        state = model.field_state([waiting, part("A", Finish="None")], "Finish")
        self.assertEqual(state.value, "None")


class SetValueTests(unittest.TestCase):
    def test_sets_only_where_different(self):
        a, b = part("A", Status="In Work"), part("B", Status="Released")
        touched = model.set_value([a, b], "Status", "Global", "Released")
        self.assertEqual(touched, 1)
        self.assertEqual(a.pending["Status"], {"value": "Released", "apply_to": "Global"})
        self.assertNotIn("Status", b.pending)
        state = model.field_state([a, b], "Status")
        self.assertEqual((state.value, state.changed, state.was), ("Released", 1, "In Work"))

    def test_setting_back_the_original_value_clears_the_change(self):
        a = part("A", Status="In Work")
        model.set_value([a], "Status", "Global", "Released")
        model.set_value([a], "Status", "Global", "In Work")
        self.assertFalse(a.has_changes)

    def test_empty_value_changes_nothing(self):
        a = part("A", Status="In Work")
        self.assertEqual(model.set_value([a], "Status", "Global", "  "), 0)
        self.assertFalse(a.has_changes)

    def test_config_scope(self):
        a = part("A")
        model.set_value([a], "Weight", "config", "1")
        self.assertEqual(a.pending["Weight"]["apply_to"], model.CONFIG)


class MaterialAndOldPropertyTests(unittest.TestCase):
    def test_material_state(self):
        a, b = part("A"), part("B")
        model.set_material([a], {"value": "AISI 304", "database_name": "db", "database_path": "x.sldmat",
                                 "all_configurations": True})
        name, distinct, changed = model.material_state([a, b])
        self.assertEqual((name, distinct, changed), ("", 2, 1))

    def test_old_properties_and_removal(self):
        a = part("A", Description="Plate", Description1="Plate old")
        b = part("B", Description1="Bracket old")
        found = model.old_properties([a, b], {"Description"})
        self.assertEqual(list(found), [(model.GLOBAL, "Description1")])
        self.assertEqual(found[(model.GLOBAL, "Description1")]["files"], 2)
        self.assertEqual(model.plan_removal([a, b], model.GLOBAL, "Description1", "Description"), 2)
        self.assertEqual(a.pending_removals[(model.GLOBAL, "Description1")], "Description")
        model.cancel_removal([a], model.GLOBAL, "Description1")
        self.assertFalse(a.has_changes)


class SummaryTests(unittest.TestCase):
    def test_read_only_files_are_counted_apart(self):
        a, b, c = part("A"), part("B"), part("C", read_only=True)
        model.set_value([a, b, c], "ProjectCode", "Global", "PRJ001")
        model.set_value([a], "Status", "Global", "In Work")
        summary = model.pending_summary([a, b, c])
        self.assertEqual(summary.properties, 2)
        self.assertEqual(summary.writable, 2)
        self.assertEqual(summary.read_only, ["C.SLDPRT"])
        self.assertEqual(summary.changes, 3)


class ReviewTests(unittest.TestCase):
    def test_changes_grouped_by_property_and_value(self):
        plate, bracket, screw = part("Plate"), part("Bracket"), part("Screw", read_only=True)
        model.set_value([plate, bracket, screw], "ProjectCode", "Global", "PRJ001")
        model.set_value([screw], "PartType", "Global", "Fastener")
        model.set_value([plate, bracket], "PartType", "Global", "Manufactured")
        groups = {(g["what"], g["value"]): g for g in model.change_groups([plate, bracket, screw])}
        self.assertEqual(groups[("ProjectCode", "PRJ001")]["files"], ["Plate.SLDPRT", "Bracket.SLDPRT"])
        self.assertEqual(groups[("ProjectCode", "PRJ001")]["read_only"], ["Screw.SLDPRT"])
        self.assertEqual(groups[("PartType", "Manufactured")]["files"], ["Plate.SLDPRT", "Bracket.SLDPRT"])
        self.assertEqual(groups[("PartType", "Fastener")]["read_only"], ["Screw.SLDPRT"])


class PropertyFileGroupTests(unittest.TestCase):
    def test_controls_know_their_group(self):
        controls = read_property_file(FIXTURES / "Part.prtprp")
        groups = {c.group for c in controls.values()}
        self.assertTrue(any(groups), "the fixture should have <GroupBox> labels")


if __name__ == "__main__":
    unittest.main()
