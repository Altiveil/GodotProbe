"""Godot 4.7 desktop debugger wire protocol and scene commands."""

from collections import deque
from dataclasses import dataclass
from pathlib import Path
import re
import socket
import struct
import subprocess
from threading import Thread
import time


MAX_PACKET = 8 * 1024 * 1024
TYPE_NAMES = (
    "Nil Bool Int Float String Vector2 Vector2i Rect2 Rect2i Vector3 Vector3i "
    "Transform2D Vector4 Vector4i Plane Quaternion AABB Basis Transform3D Projection "
    "Color StringName NodePath RID Object Callable Signal Dictionary Array PackedByteArray "
    "PackedInt32Array PackedInt64Array PackedFloat32Array PackedFloat64Array PackedStringArray "
    "PackedVector2Array PackedVector3Array PackedColorArray PackedVector4Array"
).split()
REAL_COMPONENTS = {5: 2, 7: 4, 9: 3, 11: 6, 12: 4, 14: 4, 15: 4, 16: 6, 17: 9, 18: 12, 19: 16}
INTEGER_COMPONENTS = {6: 2, 8: 4, 10: 3, 13: 4}
EDITABLE_COMPONENTS = REAL_COMPONENTS | INTEGER_COMPONENTS | {20: 4}
EDITABLE_TYPES = {1, 2, 3, 4, 21, 22} | EDITABLE_COMPONENTS.keys()


@dataclass(frozen=True)
class TypedValue:
    kind: int
    value: object

    def __str__(self):
        return f"{TYPE_NAMES[self.kind]}{self.value}" if isinstance(self.value, tuple) else str(self.value)


class VariantReader:
    def __init__(self, data):
        self.data = data
        self.offset = 0

    def take(self, count):
        if count < 0:
            raise ValueError("Negative Godot Variant length")
        end = self.offset + count
        if end > len(self.data):
            raise ValueError("Incomplete Godot Variant")
        start, self.offset = self.offset, end
        return self.data[start:end]

    def unpack(self, fmt):
        return struct.unpack("<" + fmt, self.take(struct.calcsize("<" + fmt)))

    def uint(self):
        return self.unpack("I")[0]

    def string(self):
        length = self.uint()
        data = self.take((length + 3) & ~3)
        return data[:length].removesuffix(b"\0").decode("utf-8")

    def container_type(self, kind):
        if kind == 1:
            self.uint()
        elif kind:
            self.string()

    def variant(self, depth=0):
        if depth > 64:
            raise ValueError("Godot Variant nesting is too deep")
        header = self.uint()
        kind = header & 0xffff
        wide = bool(header & 0x10000)
        real = "d" if wide else "f"
        if kind == 0:
            return None
        if kind == 1:
            return bool(self.uint())
        if kind == 2:
            return self.unpack("q" if wide else "i")[0]
        if kind == 3:
            return self.unpack(real)[0]
        if kind == 4:
            return self.string()
        if kind in REAL_COMPONENTS:
            return TypedValue(kind, self.unpack(real * REAL_COMPONENTS[kind]))
        if kind in INTEGER_COMPONENTS:
            return TypedValue(kind, self.unpack("i" * INTEGER_COMPONENTS[kind]))
        if kind == 20:
            return TypedValue(kind, self.unpack("ffff"))
        if kind == 21:
            return TypedValue(kind, self.string())
        if kind == 22:
            names, subnames, flags = self.unpack("III")
            if not names & 0x80000000 or flags & 2:
                raise ValueError("Unsupported legacy NodePath")
            names &= 0x7fffffff
            path = "/".join(self.string() for _ in range(names))
            suffix = "".join(":" + self.string() for _ in range(subnames))
            return TypedValue(kind, ("/" if flags & 1 else "") + path + suffix)
        if kind in (23, 24, 25, 26):
            if kind == 24 and not wide:
                raise ValueError("Unsupported serialized Godot object")
            value = {23: lambda: self.unpack("Q")[0], 24: lambda: self.unpack("Q")[0],
                     25: lambda: "Callable", 26: lambda: (self.string(), self.unpack("Q")[0])}[kind]()
            return TypedValue(kind, value)
        if kind in (27, 28):
            self.container_type((header >> 16) & 3)
            if kind == 27:
                self.container_type((header >> 18) & 3)
            count = self.uint() & 0x7fffffff
            if kind == 28:
                return [self.variant(depth + 1) for _ in range(count)]
            return TypedValue(kind, [(self.variant(depth + 1), self.variant(depth + 1)) for _ in range(count)])
        if 29 <= kind < len(TYPE_NAMES):
            count = self.uint()
            if kind == 34:
                return TypedValue(kind, [self.string() for _ in range(count)])
            widths = {29: 1, 30: 4, 31: 8, 32: 4, 33: 8, 35: 16 if wide else 8,
                      36: 24 if wide else 12, 37: 16, 38: 32 if wide else 16}
            length = count * widths[kind]
            self.take((length + 3) & ~3)
            return TypedValue(kind, f"{TYPE_NAMES[kind]} [{count}]")
        raise ValueError(f"Unknown Godot Variant type {kind}")


def encode_variant(value):
    if value is None:
        return struct.pack("<I", 0)
    if isinstance(value, dict):
        return struct.pack("<II", 27, len(value)) + b"".join(
            encode_variant(key) + encode_variant(item) for key, item in value.items()
        )
    if isinstance(value, TypedValue):
        if value.kind == 21:
            return struct.pack("<I", 21) + encode_variant(value.value)[4:]
        if value.kind == 22:
            path, *subnames = value.value.split(":")
            names = [part for part in path.split("/") if part]
            return struct.pack("<IIII", 22, len(names) | 0x80000000, len(subnames),
                               int(path.startswith("/"))) + b"".join(
                encode_variant(part)[4:] for part in names + subnames)
        count = EDITABLE_COMPONENTS[value.kind]
        fmt = "i" if value.kind in INTEGER_COMPONENTS else "f" if value.kind == 20 else "d"
        header = value.kind | (0x10000 if fmt == "d" else 0)
        return struct.pack("<I" + fmt * count, header, *value.value)
    if isinstance(value, bool):
        return struct.pack("<II", 1, value)
    if isinstance(value, int):
        return struct.pack("<Ii", 2, value) if -(2**31) <= value < 2**31 else struct.pack("<Iq", 0x10002, value)
    if isinstance(value, float):
        return struct.pack("<Id", 0x10003, value)
    if isinstance(value, str):
        data = value.encode("utf-8")
        return struct.pack("<II", 4, len(data)) + data + b"\0" * (-len(data) % 4)
    if isinstance(value, list):
        return struct.pack("<II", 28, len(value)) + b"".join(map(encode_variant, value))
    raise ValueError(f"Unsupported outbound value: {type(value).__name__}")


@dataclass(frozen=True)
class SceneNode:
    object_id: int
    parent_id: int | None
    name: str
    kind: str
    scene: str


@dataclass(frozen=True)
class Property:
    name: str
    kind: int
    usage: int
    value: object

    @property
    def editable(self):
        # EDITOR is a presentation hint, not write permission (e.g. Node.name).
        metadata = (1 << 6) | (1 << 7) | (1 << 8)
        return self.kind in EDITABLE_TYPES and not (self.usage & ((1 << 28) | metadata))

    def parse(self, text):
        if not self.editable:
            raise ValueError("Select a writable property with a supported type.")
        if self.kind == 1:
            return {"true": True, "false": False}[text.strip().lower()]
        if self.kind in (2, 3):
            return int(text) if self.kind == 2 else float(text)
        if self.kind in (4, 21, 22):
            return text if self.kind == 4 else TypedValue(self.kind, text)
        components = tuple(text.replace(",", " ").split())
        if len(components) != EDITABLE_COMPONENTS[self.kind]:
            raise ValueError(f"Enter {EDITABLE_COMPONENTS[self.kind]} components separated by commas.")
        convert = int if self.kind in INTEGER_COMPONENTS else float
        return TypedValue(self.kind, tuple(map(convert, components)))


def godot_version(executable):
    try:
        output = subprocess.check_output([str(executable), "--version"], cwd=executable.parent,
                                         timeout=8, stderr=subprocess.STDOUT)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        raise ValueError("Could not detect the Godot version with --version.") from error
    match = re.search(rb"\b\d+\.\d+(?:\.\d+)?\.[\w.]+", output)
    if not match:
        raise ValueError("The executable did not report a Godot version.")
    return match[0].decode("ascii")


class Godot47Session:
    """Single game launched with the engine's official debugger flag."""

    def __init__(self, executable: Path, extra_args=()):
        if not executable.is_file() or executable.suffix.lower() != ".exe":
            raise ValueError("Select a Windows Godot executable.")
        self.version = godot_version(executable)
        if self.version.split(".")[:2] != ["4", "7"]:
            raise ValueError(f"Detected Godot {self.version}. This prototype has a Godot 4.7 adapter.")
        self.peer = None
        self.output = deque(maxlen=20)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listener.settimeout(0.2)
            port = listener.getsockname()[1]
            self.process = subprocess.Popen(
                [str(executable), "--remote-debug", f"tcp://127.0.0.1:{port}", *extra_args],
                cwd=executable.parent, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            )
            output_reader = Thread(target=self.read_output, daemon=True)
            output_reader.start()
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline:
                try:
                    self.peer, _ = listener.accept()
                    break
                except TimeoutError:
                    if self.process.poll() is not None:
                        break
        if self.peer is None:
            if self.process.poll() is not None:
                output_reader.join(timeout=0.5)
            details = "\n".join(self.output.copy())
            if "compiled without debug" in details:
                raise ValueError(f"Godot {self.version} — this game was exported without remote debugging.")
            first_line = details.splitlines()[0] if details else "No debugger connection received."
            raise ValueError(f"Godot {self.version} — {first_line}")
        self.peer.settimeout(1)
        self.buffer = bytearray()

    def read_output(self):
        with self.process.stdout as output:
            while line := output.readline(8192):
                self.output.append(line.decode("utf-8", errors="replace").strip())

    def close(self):
        self.peer.close()

    def receive(self, deadline):
        while time.monotonic() < deadline:
            if len(self.buffer) >= 4:
                length = struct.unpack_from("<I", self.buffer)[0]
                if not 0 < length <= MAX_PACKET:
                    raise ValueError("Invalid Godot debugger packet size")
                if len(self.buffer) >= 4 + length:
                    packet = bytes(self.buffer[4:4 + length])
                    del self.buffer[:4 + length]
                    return packet
            try:
                chunk = self.peer.recv(65536)
            except TimeoutError:
                continue
            if not chunk:
                raise ConnectionError("The game disconnected.")
            self.buffer.extend(chunk)
        raise TimeoutError("The game did not respond to the debugger.")

    def send(self, command, args):
        body = encode_variant([command, 1, args])
        self.peer.sendall(struct.pack("<I", len(body)) + body)

    def response(self, expected):
        deadline = time.monotonic() + 8
        while True:
            reader = VariantReader(self.receive(deadline))
            header = reader.uint()
            if header != 28 or reader.uint() != 3:
                raise ValueError("Unexpected Godot debugger message")
            name = reader.variant()
            reader.variant()  # Thread ID.
            if name == expected:
                return reader.variant()

    def scene(self):
        self.send("scene:request_scene_tree", [])
        data = self.response("scene:scene_tree")
        if len(data) % 6:
            raise ValueError("Unexpected scene tree format")
        nodes = []
        parents = []
        for index in range(0, len(data), 6):
            children, name, kind, object_id, scene, _ = data[index:index + 6]
            while parents and not parents[-1][1]:
                parents.pop()
            parent = parents[-1][0] if parents else None
            if parents:
                parents[-1][1] -= 1
            nodes.append(SceneNode(object_id, parent, str(name), str(kind), scene))
            if children:
                parents.append([object_id, children])
        return nodes

    def starting_scene(self):
        deadline = time.monotonic() + 5
        nodes = self.scene()
        while len(nodes) <= 1 and time.monotonic() < deadline:
            time.sleep(0.2)
            nodes = self.scene()
        return nodes

    def inspect(self, object_id):
        self.send("scene:inspect_objects", [[object_id], False])
        data = self.response("scene:inspect_objects")
        for found_id, _, properties in data:
            if found_id == object_id:
                return [Property(str(name), kind, usage, value) for name, kind, _, _, usage, value in properties]
        raise ValueError("The selected node is no longer available.")

    def edit(self, object_id, prop, text):
        value = prop.parse(text)
        self.send("scene:set_object_property", [object_id, prop.name, value])
        return self.inspect(object_id)
