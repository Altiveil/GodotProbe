"""Run: python -B -m unittest discover -s tests -v (no games launched)."""
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from desktop_worker import json_value
from pack_loader import isolated_project, prepare_copy
from runtime_session import runtime_version
from protocol import Property, TypedValue, VariantReader, encode_variant, EDITABLE_COMPONENTS


def settings(values):
    result = bytearray(b"ECFG" + struct.pack("<I", len(values)))
    for name, value in values.items():
        key, data = name.encode(), encode_variant(value)
        result.extend(struct.pack("<I", len(key)) + key + struct.pack("<I", len(data)) + data)
    return bytes(result)


def v2_pack(files, prefix=b"", relative=True):
    paths = {name: name.encode() + b"\0" * (-len(name.encode()) % 4) for name in files}
    base = 100 + sum(40 + len(path) for path in paths.values())
    header = b"GDPC" + struct.pack("<5IQ", 2, 4, 3, 0, 2 if relative else 0,
                                  base if relative else base + len(prefix)) + bytes(64)
    index, payload = bytearray(struct.pack("<I", len(files))), bytearray()
    for name, data in files.items():
        path = paths[name]
        index.extend(struct.pack("<I", len(path)) + path)
        index.extend(struct.pack("<QQ16sI", len(payload), len(data), hashlib.md5(data).digest(), 0))
        payload.extend(data)
    pack = header + index + payload
    return prefix + pack + (struct.pack("<Q", len(pack)) + b"GDPC" if prefix else b"")


class CompatibilityTests(unittest.TestCase):
    def test_isolated_settings_replace_platform_overrides(self):
        base = settings({
            "application/config/name": "My Game",
            "application/config/custom_user_dir_name": "original",
            "application/config/custom_user_dir_name.windows": "override",
        })
        isolated = isolated_project(base, {"application/config/custom_user_dir_name": "GodotExplorer"})
        self.assertEqual(struct.unpack_from("<I", isolated, 4)[0], 2)
        self.assertIn(b"My Game", isolated)
        self.assertIn(b"GodotExplorer", isolated)
        self.assertNotIn(b"original", isolated)
        self.assertNotIn(b"override", isolated)

    def test_runtime_version_rejects_unsupported_series_before_copying(self):
        self.assertTrue(runtime_version("3.5.3.stable.custom_build"))
        self.assertFalse(runtime_version("4.0.stable.official"))
        with self.assertRaisesRegex(ValueError, "Godot 3.0"):
            runtime_version("3.0.stable.official")

    def test_extended_variant_roundtrips(self):
        values = [TypedValue(22, path) for path in ("", ".", "../Player:position:x", "/root/日本語:値")]
        values += [TypedValue(21, "日本語ノード")]
        values += [TypedValue(kind, tuple(range(count))) for kind, count in EDITABLE_COMPONENTS.items()]
        for value in values:
            with self.subTest(value=value):
                self.assertEqual(VariantReader(encode_variant(value)).variant(), value)

    def test_property_usage_is_not_editor_permission(self):
        self.assertTrue(Property("name", 21, 2, None).editable)
        self.assertTrue(Property("path", 22, 0, None).editable)
        for flag in (1 << 28, 1 << 6, 1 << 7, 1 << 8):
            self.assertFalse(Property("metadata", 4, flag, None).editable)

    def test_nonfinite_json(self):
        result = json_value([float("nan"), TypedValue(5, (float("inf"), 1))])
        json.dumps(result, allow_nan=False)
        self.assertEqual(result[0]["value"], "nan")

    def test_large_integer_json_is_lossless(self):
        self.assertEqual(json_value(2**63 - 1), {"type": "Int", "value": str(2**63 - 1)})
        self.assertIs(json_value(True), True)
        self.assertEqual(json_value(42), 42)

    def test_v2_relative_and_absolute_embedded_and_external(self):
        original = settings({"application/config/name": "Fixture"})
        for embedded in (False, True):
            for relative in (False, True):
                with self.subTest(embedded=embedded, relative=relative), tempfile.TemporaryDirectory() as temp:
                    root = Path(temp)
                    exe = root / "fixture.exe"
                    source = exe if embedded else exe.with_suffix(".pck")
                    exe.write_bytes(b"MZ" + bytes(126))
                    source.write_bytes(v2_pack({"project.binary": original, "keep.txt": b"keep me"},
                                              prefix=exe.read_bytes() if embedded else b"", relative=relative))
                    before = source.read_bytes()
                    output = prepare_copy(exe, root / "prepared")
                    result = (output if embedded else output.with_suffix(".pck")).read_bytes()
                    start = 128 if embedded else 0
                    base = struct.unpack_from("<Q", result, start + 24)[0] + start
                    self.assertEqual(struct.unpack_from("<I", result, start + 20)[0], 2)
                    pos, contents = start + 100, {}
                    for _ in range(struct.unpack_from("<I", result, start + 96)[0]):
                        length = struct.unpack_from("<I", result, pos)[0]
                        pos += 4
                        name = result[pos:pos + length].rstrip(b"\0").decode()
                        pos += length
                        offset, size, digest, flags = struct.unpack_from("<QQ16sI", result, pos)
                        pos += 36
                        content = result[base + offset:base + offset + size]
                        self.assertEqual(hashlib.md5(content).digest(), digest)
                        contents[name] = content
                    self.assertEqual(contents["keep.txt"], b"keep me")
                    self.assertIn(b"autoload/GodotProbeRuntime", contents["project.binary"])
                    self.assertIn("res://godot_probe_runtime.gd", contents)
                    self.assertEqual(source.read_bytes(), before)

    def test_bad_pack_is_rejected_without_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            exe = root / "fixture.exe"
            exe.write_bytes(b"MZ")
            pack = bytearray(v2_pack({"project.binary": settings({})}))
            struct.pack_into("<I", pack, 96, 0xFFFFFFFF)
            exe.with_suffix(".pck").write_bytes(pack)
            with self.assertRaisesRegex(ValueError, "count"):
                prepare_copy(exe, root / "prepared")
            self.assertFalse((root / "prepared").exists())

    def test_low_disk_space_is_reported_before_writing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            exe = root / "fixture.exe"
            exe.write_bytes(b"MZ")
            exe.with_suffix(".pck").write_bytes(v2_pack({"project.binary": settings({})}))
            assets = root / "assets"
            assets.mkdir()
            destination = root / "prepared"
            with patch("pack_loader._dependency_size", return_value=10 * 1024 ** 3), \
                    patch("pack_loader.shutil.disk_usage") as disk_usage:
                disk_usage.return_value.free = 9 * 1024 ** 3
                with self.assertRaisesRegex(ValueError, r"空き容量不足.*10\.25 GiB.*9\.00 GiB"):
                    prepare_copy(exe, destination)
                disk_usage.assert_called_once_with(root)
            self.assertFalse(destination.exists())


if __name__ == "__main__":
    unittest.main()
