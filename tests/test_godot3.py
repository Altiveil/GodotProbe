import hashlib
from pathlib import Path
import struct
import tempfile
import unittest

from pack_loader import prepare_copy
from protocol import TypedValue
from protocol3 import VariantReader3, encode_variant3


def v1_pack(files, prefix=b''):
    paths = {name: name.encode() + b'\0' * (-len(name.encode()) % 4) for name in files}
    offset = len(prefix) + 88 + sum(36 + len(path) for path in paths.values())
    directory = bytearray(struct.pack('<I', len(files)))
    payload = bytearray()
    for name, content in files.items():
        directory.extend(struct.pack('<I', len(paths[name])) + paths[name])
        directory.extend(struct.pack('<QQ16s', offset + len(payload), len(content), hashlib.md5(content).digest()))
        payload.extend(content)
    pack = b'GDPC' + struct.pack('<4I', 1, 3, 5, 0) + bytes(64) + directory + payload
    return prefix + pack + (struct.pack('<Q', len(pack)) + b'GDPC' if prefix else b'')


class Godot3Tests(unittest.TestCase):
    def test_variant_math_paths_and_nested_values(self):
        values = [None, True, 2**45, -2**40, 1.25, '日本語',
                  TypedValue(5, (1.0, 2.0)), TypedValue(11, (1., 0., 0., 1., 3., 4.)),
                  TypedValue(18, tuple(float(i) for i in range(12))), TypedValue(22, '/root/Node:position:x'),
                  ['nested', [1, False]]]
        for value in values:
            self.assertEqual(VariantReader3(encode_variant3(value)).variant(), value)
        self.assertEqual(VariantReader3(encode_variant3({42: ['value']})).variant().value, [(42, ['value'])])
        self.assertEqual(VariantReader3(struct.pack('<IIQ', 16, 0x10011, 123)).variant(), TypedValue(23, 0))
        self.assertEqual(VariantReader3(struct.pack('<IQ', 0x10011, 123)).variant(), TypedValue(24, 123))

    def test_v1_rebuild_keeps_payload_and_native_dependencies(self):
        for embedded in (False, True):
            with self.subTest(embedded=embedded), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                exe = root / 'game.exe'
                exe.write_bytes(b'MZ' + bytes(126))
                pack = exe if embedded else exe.with_suffix('.pck')
                original = v1_pack({'res://project.binary': b'ECFG' + struct.pack('<I', 0), 'res://keep': b'unchanged'}, exe.read_bytes() if embedded else b'')
                pack.write_bytes(original)
                (root / 'steam_api64.dll').write_bytes(b'fixture dll')
                output = prepare_copy(exe, root / 'prepared')
                data = (output if embedded else output.with_suffix('.pck')).read_bytes()
                start = 128 if embedded else 0
                count = struct.unpack_from('<I', data, start + 84)[0]
                pos, entries = start + 88, {}
                for _ in range(count):
                    length = struct.unpack_from('<I', data, pos)[0]; pos += 4
                    name = data[pos:pos + length].rstrip(b'\0').decode(); pos += length
                    offset, size, digest = struct.unpack_from('<QQ16s', data, pos); pos += 32
                    entries[name] = data[offset:offset + size]
                    self.assertEqual(hashlib.md5(entries[name]).digest(), digest)
                self.assertEqual(entries['res://keep'], b'unchanged')
                self.assertIn(b'pause_mode = Node.PAUSE_MODE_PROCESS', entries['res://godot_probe_runtime.gd'])
                self.assertEqual((output.parent / 'steam_api64.dll').read_bytes(), b'fixture dll')
                self.assertEqual(pack.read_bytes(), original)
