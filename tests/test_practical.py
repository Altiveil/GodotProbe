import base64
import json
import math
import random
import zlib
import tempfile
import unittest
from pathlib import Path
from practical import Bookmarks, Snippets, compare_states, numeric_change
from desktop_worker import decode_capture_page, read_capture
from protocol import encode_variant


def capture_payload(rows):
    data = json.dumps(rows, ensure_ascii=False).encode("utf-8")
    return {"size": len(data), "data": base64.b64encode(zlib.compress(data)).decode("ascii")}


class PracticalTests(unittest.TestCase):
    def test_snippets_survive_new_instance_and_preserve_unicode(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "snippets.json"
            Snippets(path).update("停止中の調査", "return target.name", "exec")
            self.assertEqual(Snippets(path).read()["停止中の調査"]["code"], "return target.name")
            Snippets(path).update("停止中の調査", "target.name", "evaluate")
            self.assertEqual(len(Snippets(path).read()), 1)
            Snippets(path).update("停止中の調査")
            self.assertEqual(Snippets(path).read(), {})

    def test_invalid_save_does_not_destroy_existing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Snippets(Path(directory) / "snippets.json")
            store.update("valid", "return 1")
            with self.assertRaises(ValueError): store.update("invalid", "", "exec")
            self.assertEqual(list(store.read()), ["valid"])

    def test_bookmarks_are_persistent_idempotent_and_separate_per_game(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "data" / "bookmarks.sqlite3"
            store = Bookmarks(database)
            pin = {"path": "/root/ステージ/Player", "kind": "Node2D", "scene": "res://stage.tscn", "property": "position"}
            self.assertEqual(store.read("game-one"), [])
            self.assertFalse(database.exists())
            self.assertEqual(store.set("game-one", pin, True), [pin])
            self.assertEqual(store.set("game-one", pin, True), [pin])
            self.assertEqual(Bookmarks(database).read("game-two"), [])
            self.assertEqual(Bookmarks(database).read("game-one"), [pin])
            self.assertEqual(Bookmarks(database).set("game-one", pin, False), [])
            self.assertEqual(store.read("game-one"), [])

    def test_collects_node_properties_split_across_capture_pages(self):
        class Session:
            def request(self, command, args):
                self_test.assertEqual(command, "stop_capture")
                self_test.assertEqual(args[:2], ["after", 12])
                return capture_payload([{"id": "1", "properties": {f"value{args[2]}": args[2]}}])

        self_test = self
        record = read_capture(Session(), {"count": 1, "pages": 2}, "stop_capture", ["after", 12])
        self.assertEqual(record["nodes"], [{"id": "1", "properties": {"value0": 0, "value1": 1}}])

    def test_capture_payload_checks_expansion_size_and_end(self):
        page = capture_payload([{"id": "1", "path": "/概要/💡"}])
        self.assertEqual(decode_capture_page(page), [{"id": "1", "path": "/概要/💡"}])
        tail = base64.b64decode(page["data"]) + b"tail"
        for bad in ({**page, "size": 2}, {**page, "size": 2**24},
                    {**page, "data": base64.b64encode(tail)}, capture_payload({"id": "1"})):
            with self.assertRaises(ValueError):
                decode_capture_page(bad)

    def test_numeric_change_retains_int64_precision(self):
        left = {"number":{"type":"Int","value":str(2**63-2)}}
        right = {"number":{"type":"Int","value":str(2**63-1)}}
        self.assertEqual(numeric_change(left, right), {"direction":"increase","delta":"1"})
        self.assertEqual(numeric_change(right, left), {"direction":"decrease","delta":"-1"})
        self.assertEqual(numeric_change({"number": -1e308}, {"number": 1e308})["direction"], "increase")

    def test_numeric_evidence_keeps_integer_and_adjacent_double_values(self):
        def evidence(number):
            return {"type": 2 if type(number) is int else 3, "numeric": True,
                    "key": "V" + base64.b64encode(encode_variant(number)).decode("ascii")}

        self.assertEqual(numeric_change(evidence(2**63-2), evidence(2**63-1)),
                         {"direction": "increase", "delta": "1"})
        self.assertEqual(numeric_change(evidence(1.0), evidence(math.nextafter(1.0, 2.0)))["direction"],
                         "increase")

    def test_diff_uses_identity_and_flags_partial_result(self):
        def node(id, path, value):
            return {"id": id, "path": path, "class": "Node", "properties": {"hp": {"type": 2, "text": value, "key": value, "evidence": "exact"}}}
        result = compare_states({"nodes": [node("1", "/a", "10"), node("2", "/b", "2")]}, {"nodes": [node("1", "/new", "9"), node("3", "/b", "2")], "truncated": True, "nodes_truncated": False})
        self.assertTrue(result["truncated"])
        self.assertEqual([change["kind"] for change in result["changes"]], ["changed", "changed", "removed", "added"])

    def test_diff_uses_evidence_and_reports_matching_hashes_separately(self):
        def value(key, evidence, preview):
            return {"type": 4, "text": preview, "key": key, "evidence": evidence}

        before = {"same": value("equal", "exact", "first"),
                  "different": value("left", "exact", "identical preview"),
                  "digest": value("h1", "sha256", "old preview"),
                  "omitted": value("", "unknown", "old")}
        after = {"same": value("equal", "exact", "second"),
                 "different": value("right", "exact", "identical preview"),
                 "digest": value("h1", "sha256", "new preview"),
                 "omitted": value("", "unknown", "new")}
        node = {"id": "1", "path": "/a", "class": "Node"}
        result = compare_states({"nodes": [{**node, "properties": before}]},
                                {"nodes": [{**node, "properties": after}]})
        self.assertEqual([change["property"] for change in result["changes"]], ["different"])
        self.assertEqual(result["digest_equal"], 1)
        self.assertEqual(result["unknown"], {"nodes": 0, "properties": 0, "values": 1})
        self.assertNotIn("key", result["changes"][0]["before"])

    def test_diff_matches_reference_model_and_reverses_on_complete_captures(self):
        rng = random.Random(4127)

        def capture(values):
            return {"nodes": [{"id": str(id), "path": f"/n{id}", "class": "Node",
                               "properties": {"v": {"type": 2, "text": "same preview", "evidence": "exact", "key": str(value)}}}
                              for id, value in values.items()]}

        def projected(result):
            return {int(change["id"]): change["kind"] for change in result["changes"]}

        for _ in range(400):
            a = {id: rng.randrange(4) for id in rng.sample(range(12), rng.randrange(13))}
            b = {id: rng.randrange(4) for id in rng.sample(range(12), rng.randrange(13))}
            oracle = {id: "added" if id not in a else "removed" if id not in b else "changed"
                      for id in a.keys() | b.keys() if a.get(id) != b.get(id)}
            before, after = capture(a), capture(b)
            self.assertEqual(projected(compare_states(before, after)), oracle)
            reverse = {"added": "removed", "removed": "added", "changed": "changed"}
            self.assertEqual(projected(compare_states(after, before)),
                             {id: reverse[kind] for id, kind in oracle.items()})
            self.assertEqual(compare_states(before, before)["changes"], [])
            self.assertEqual(compare_states(before, after), compare_states(
                {"nodes": before["nodes"][::-1]}, {"nodes": after["nodes"][::-1]}
            ))

    def test_diff_does_not_infer_deletion_from_an_incomplete_capture(self):
        start = {"id": "1", "path": "/a", "class": "Node", "properties": {"hp": {"type": 2, "text": "10"}}}
        incomplete = {"id": "1", "path": "/a", "class": "Node", "properties": {}, "properties_truncated": True}
        absent = {"id": "2", "path": "/b", "class": "Node", "properties": {}}
        result = compare_states({"nodes": [start, absent]}, {"nodes": [incomplete], "truncated": True, "nodes_truncated": True})
        self.assertTrue(result["truncated"])
        self.assertEqual(result["changes"], [])
        self.assertEqual(result["unknown"], {"nodes": 1, "properties": 1, "values": 0})
        self.assertTrue(result["coverage_incomplete"])


if __name__ == "__main__":
    unittest.main()
