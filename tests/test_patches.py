import copy
from pathlib import Path
import tempfile
import unittest

from patches import PatchLibrary, make_wire, validate_patch


def sample():
    return {"format": "godot-probe-patch", "version": 1, "operations": [{
        "path": "/root/Game/Player", "class": "Node2D", "scene": "res://game.tscn",
        "property": "points", "type": "Int", "before": "9223372036854775806",
        "after": "9223372036854775807"
    }]}


class PatchTests(unittest.TestCase):
    def test_legacy_document_normalizes_without_changing_values(self):
        document = sample()
        legacy = {**document, "format": "godot-explorer-patch"}
        self.assertEqual(validate_patch(legacy), document)
        self.assertEqual(make_wire(legacy, False), make_wire(document, False))

    def test_exact_int64_and_duplicate_guard(self):
        document = sample()
        for legacy in (False, True):
            row, = make_wire(document, legacy)
            self.assertEqual(row["after"] - row["before"], 1)
        document["operations"].append(dict(document["operations"][0]))
        with self.assertRaisesRegex(ValueError, "重複"):
            validate_patch(document)

    def test_rejects_nonfinite_unsupported_paths_and_version(self):
        operations = [
            {"type": "Float", "before": "inf"},
            {"path": "/root/World/../Player"},
            {"property": "name"},
            {"after": str(2**63)},
        ]
        for patch in operations:
            document = sample()
            document["operations"][0].update(patch)
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                validate_patch(document)
        document = sample()
        document["version"] = True
        with self.assertRaises(ValueError):
            validate_patch(document)

    def test_library_persists_per_game_and_overwrite_is_explicit(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary, "patches.sqlite3")
            library = PatchLibrary(path)
            initial = sample()
            self.assertEqual(library.list("game1"), [])
            self.assertEqual(library.access("game1", "調整", "patch_save", initial), ["調整"])
            self.assertEqual(PatchLibrary(path).access("game1", "調整", "patch_load"), initial)
            self.assertEqual(library.list("game2"), [])
            updated = copy.deepcopy(initial)
            updated["operations"][0]["after"] = "5"
            with self.assertRaisesRegex(ValueError, "同名"):
                library.access("game1", "調整", "patch_save", updated)
            library.access("game1", "調整", "patch_save", updated, overwrite=True)
            self.assertEqual(library.access("game1", "調整", "patch_load"), updated)
            self.assertEqual(library.access("game1", "調整", "patch_remove"), [])
