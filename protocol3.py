"""Godot 3 Variant wire adapter, normalized to the desktop's Godot 4 type IDs."""
import struct
from protocol import VariantReader, TypedValue, encode_variant, EDITABLE_COMPONENTS

TO4 = dict(enumerate([0, 1, 2, 3, 4, 5, 7, 9, 11, 14, 15, 16, 17, 18, 20, 22, 23, 24, 27, 28, 29, 30, 32, 34, 35, 36, 37]))
TO3 = {value: key for key, value in TO4.items()}


class VariantReader3(VariantReader):
    def __init__(self, data):
        super().__init__(bytearray(data))

    def variant(self, depth=0):
        if self.offset + 4 > len(self.data):
            raise ValueError("Incomplete Godot 3 Variant")
        header = struct.unpack_from('<I', self.data, self.offset)[0]
        kind = header & 0xffff
        if kind not in TO4:
            raise ValueError(f"Unsupported Godot 3 Variant {kind}")
        if kind == 16:  # RID carries no payload in Godot 3 serialization.
            self.offset += 4
            return TypedValue(23, 0)
        struct.pack_into('<I', self.data, self.offset, (header & ~0xffff) | TO4[kind])
        return super().variant(depth)


def encode_variant3(value):
    if isinstance(value, list):
        return struct.pack('<II', 19, len(value)) + b''.join(encode_variant3(item) for item in value)
    if isinstance(value, dict):
        return struct.pack('<II', 18, len(value)) + b''.join(encode_variant3(k) + encode_variant3(v) for k, v in value.items())
    if isinstance(value, TypedValue):
        if value.kind not in TO3:
            raise ValueError("This value type does not exist in Godot 3")
        if value.kind in EDITABLE_COMPONENTS:
            return struct.pack('<I' + 'f' * EDITABLE_COMPONENTS[value.kind], TO3[value.kind], *value.value)
        data = bytearray(encode_variant(value))
        struct.pack_into('<I', data, 0, TO3[value.kind])
        return bytes(data)
    return encode_variant(value)
