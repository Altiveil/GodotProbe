"""Prepare isolated copies of unencrypted embedded or external Godot V1/V2/V3/V4 packs."""

from contextlib import ExitStack
import hashlib
import json
import os
import mmap
from pathlib import Path
import stat
import struct
import shutil

from protocol import VariantReader, encode_variant

COPY_CHUNK = 8 * 1024 * 1024
DISK_RESERVE = 256 * 1024 * 1024
RUNTIME_AUTOLOAD = "autoload/GodotProbeRuntime"
RUNTIME_SCRIPT = "godot_probe_runtime.gd"


def checked_unpack(fmt, data, position):
    if position < 0 or position + struct.calcsize(fmt) > len(data):
        raise ValueError("Truncated PCK header or directory")
    return struct.unpack_from(fmt, data, position)


def directory_bytes(entries, version=2):
    result = bytearray(struct.pack("<I", len(entries)))
    for name, entry in entries.items():
        encoded = name.encode("utf-8")
        encoded += b"\0" * (-len(encoded) % 4)
        result.extend(struct.pack("<I", len(encoded)) + encoded + (struct.pack("<QQ16s", *entry[:3]) if version == 1 else struct.pack("<QQ16sI", *entry)))
    return result


def isolated_project(project, additions, *, linked=False):
    if len(project) < 8 or project[:4] != b"ECFG":
        raise ValueError("Unsupported project settings format")
    count = checked_unpack("<I", project, 4)[0]
    position = 8
    records = []
    for _ in range(count):
        start = position
        key_size = checked_unpack("<I", project, position)[0]
        position += 4
        key = project[position:position + key_size].decode("utf-8")
        position += key_size
        value_size = checked_unpack("<I", project, position)[0]
        value_start = position + 4
        position = value_start + value_size
        if position > len(project):
            raise ValueError("Truncated project setting")
        name = key.partition(".")[0]
        if name in (RUNTIME_AUTOLOAD, "autoload/GodotExplorerRuntime"):
            raise ValueError("GodotProbeのランタイムが既に登録されています")
        if linked and key != name and name in ("application/config/use_custom_user_dir",
                                                "application/config/custom_user_dir_name"):
            raise ValueError("プラットフォーム別の保存先設定があるため隔離コピー起動を使用してください")
        if linked and name == "application/config/project_settings_override":
            if VariantReader(project[value_start:position]).variant() != "":
                raise ValueError("プロジェクト固有の追加設定を維持するには隔離コピー起動を使用してください")
        if linked and name == "application/config/disable_project_settings_override":
            if VariantReader(project[value_start:position]).variant() is not False:
                raise ValueError("ゲームが設定オーバーライドを無効にしています")
        if name not in additions:
            records.append(project[start:position])
    if position != len(project):
        raise ValueError("Unexpected trailing project settings data")
    for key, value in additions.items():
        name = key.encode("utf-8")
        data = encode_variant(value)
        records.append(struct.pack("<I", len(name)) + name + struct.pack("<I", len(data)) + data)
    return b"ECFG" + struct.pack("<I", len(records)) + b"".join(records)


def source_pack_for(executable):
    external = executable.with_suffix(".pck")
    return external if external.is_file() else executable


def validate_source_pack(executable):
    source_pack = source_pack_for(executable)
    with source_pack.open("rb") as source:
        if source_pack.stat().st_size < 100:
            raise ValueError("Truncated PCK header")
        with mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ) as data:
            start, _, major, _ = _pack_header(data, source_pack != executable)
            return major, checked_unpack("<I", data, start + 12)[0]


def prepare_copy(executable, destination):
    source_pack = source_pack_for(executable)
    with source_pack.open("rb") as source:
        if source_pack.stat().st_size < 100:
            raise ValueError("Truncated PCK header")
        with mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ) as data:
            return _prepare_mapped(data, executable, source_pack, source_pack != executable, destination)


def _pack_header(data, external):
    if len(data) < 100 or (not external and data[-4:] != b"GDPC"):
        raise ValueError("Runtime loader requires an embedded PCK with a footer.")
    start = 0 if external else len(data) - 12 - struct.unpack_from("<Q", data, len(data) - 12)[0]
    if start < 0 or data[start:start + 4] != b"GDPC":
        raise ValueError("Invalid embedded PCK.")
    version, major, minor, patch, flags = checked_unpack("<5I", data, start + 4)
    if version == 1:
        flags = 0  # V1 has reserved words, not a flags field.
    if flags & 1:
        raise ValueError("Encrypted PCK directory. Select a developer-provided unencrypted build.")
    if not ((major == 3 and version == 1) or (major == 4 and version in (2, 3, 4))) or flags not in (0, 2):
        raise ValueError(f"Unsupported PCK format or flags: {version}, {flags}")
    return start, version, major, flags


def _pack_entries(data, external):
    start, version, major, flags = _pack_header(data, external)
    base = 0 if version == 1 else checked_unpack("<Q", data, start + 24)[0]
    absolute_base = base + (start if version >= 3 or flags & 2 else 0)
    directory = 84 if version == 1 else 96 if version == 2 else checked_unpack("<Q", data, start + 32)[0]
    if directory < (84 if version == 1 else 96 if version == 2 else 104):
        raise ValueError("PCK directory overlaps header")
    position = start + directory
    count = checked_unpack("<I", data, position)[0]
    position += 4
    if count > (len(data) - position) // (36 if version == 1 else 40):
        raise ValueError("PCK entry count exceeds directory bounds")
    entries = {}
    for _ in range(count):
        length = checked_unpack("<I", data, position)[0]
        position += 4
        if not 0 < length <= 65536 or position + length + (32 if version == 1 else 36) > len(data):
            raise ValueError("Invalid PCK path length")
        name = data[position:position + length].rstrip(b"\0").decode("utf-8")
        position += length
        if version == 1:
            offset, size, digest = checked_unpack("<QQ16s", data, position)
            entry_flags = 0
            position += 32
        else:
            offset, size, digest, entry_flags = checked_unpack("<QQ16sI", data, position)
            position += 36
        if entry_flags:
            raise ValueError("Encrypted or special PCK entries. Select a developer-provided unencrypted build.")
        if absolute_base + offset < start or absolute_base + offset + size > len(data) - (0 if external else 12):
            raise ValueError("PCK file bounds are invalid.")
        if version >= 3 and absolute_base + offset + size > start + directory:
            raise ValueError("PCK payload overlaps or follows directory")
        if name in entries:
            raise ValueError("Duplicate PCK entry")
        entries[name] = (offset, size, digest, entry_flags)
    return start, version, major, absolute_base, directory, entries


def _prepare_mapped(data, executable, source_pack, external, destination):
    start, version, major, absolute_base, directory, entries = _pack_entries(data, external)
    project_name = next((name for name in entries if name in ("project.binary", "res://project.binary")), None)
    if project_name is None:
        raise ValueError("No project.binary in embedded pack.")
    if any(name.removeprefix("res://") in (RUNTIME_SCRIPT, "godot_explorer_runtime.gd") for name in entries):
        raise ValueError("The runtime script path already exists in this pack.")
    offset, size, _, _ = entries[project_name]
    if size > 64 * 1024 * 1024:
        raise ValueError("project.binary exceeds 64 MiB")
    project = isolated_project(data[absolute_base + offset:absolute_base + offset + size], {
        RUNTIME_AUTOLOAD: "*res://" + RUNTIME_SCRIPT,
        "application/config/use_custom_user_dir": True,
        "application/config/custom_user_dir_name": "GodotExplorer",
        "application/run/disable_stdout": False,
        "application/run/disable_stderr": False,
        "application/run/flush_stdout_on_print": True,
        "debug/file_logging/enable_file_logging": True,
    })
    runtime_name = ("res://" if version <= 2 else "") + RUNTIME_SCRIPT
    additions = {project_name: project,
                 runtime_name: Path(__file__).with_name("runtime3.gd" if major == 3 else "runtime.gd").read_bytes()}
    if version <= 2:
        # Build the directory in memory. Stream original payloads from their offsets.
        rebuilt = {}
        payload = []
        payload_size = 0
        for name in dict.fromkeys([*entries, *additions]):
            if name in additions:
                content = additions[name]
                size = len(content)
                digest = hashlib.md5(content).digest()
            else:
                offset, size, digest, _ = entries[name]
                content = (absolute_base + offset, size)
            rebuilt[name] = (payload_size, size, digest, 0)
            payload.append(content)
            padding = -size % 32
            if padding:
                payload.append(bytes(padding))
            payload_size += size + padding
        index = directory_bytes(rebuilt, version)
        header_size = 84 if version == 1 else 96
        header = bytearray(data[start:start + header_size])
        if version == 1:
            payload_start = start + header_size + len(index)
            rebuilt = {name: (entry[0] + payload_start, *entry[1:]) for name, entry in rebuilt.items()}
            index = directory_bytes(rebuilt, version)
        else:
            struct.pack_into("<I", header, 20, 2)
            struct.pack_into("<Q", header, 24, 96 + len(index))
        parts = [(0, start), header, index, *payload]
    else:
        header = bytearray(data[start:start + 40])
        parts = [(0, start), header, (start + len(header), directory - len(header))]
        position = start + directory
        for name, content in additions.items():
            entries[name] = (position - absolute_base, len(content), hashlib.md5(content).digest(), 0)
            parts.append(content)
            position += len(content)
        struct.pack_into("<Q", header, 32, position - start)
        parts.append(directory_bytes(entries))
    pack_size = sum(part[1] if isinstance(part, tuple) else len(part) for part in parts)
    if not external:
        footer = struct.pack("<Q", pack_size - start) + b"GDPC"
        parts.append(footer)
        pack_size += len(footer)

    dependencies, dependency_size = _dependencies(executable, source_pack, destination)
    executable_size = executable.stat().st_size if external else 0
    required = pack_size + executable_size + dependency_size + DISK_RESERVE
    existing_parent = next(path for path in (destination, *destination.parents) if path.is_dir())
    free = shutil.disk_usage(existing_parent).free
    if free < required:
        gib = 1024 ** 3
        raise ValueError(
            f"空き容量不足 · 必要 {required / gib:.2f} GiB（予備容量込み）"
            f" · 空き {free / gib:.2f} GiB · 保存先 {destination.parent}"
        )

    destination.mkdir(parents=True, exist_ok=True)
    target = destination / executable.name
    pack_target = target.with_suffix(".pck") if external else target
    with pack_target.open("xb") as output:
        for part in parts:
            if isinstance(part, tuple):
                offset, size = part
                end = offset + size
                for position in range(offset, end, COPY_CHUNK):
                    output.write(data[position:min(end, position + COPY_CHUNK)])
            else:
                output.write(part)
    if external:
        if target.exists():
            raise ValueError("The destination executable already exists.")
        shutil.copy2(executable, target)
    _copy_dependencies(dependencies, destination)
    return target


def _copy_dependencies(dependencies, destination):
    for source in dependencies:
        if source.is_dir():
            shutil.copytree(source, destination / source.name)
        else:
            shutil.copy2(source, destination / source.name)


def _windows_read_guard(path):
    # Keep the linked PCK readable while denying writers and delete/rename handles.
    import ctypes
    from ctypes import wintypes
    import msvcrt

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel.CreateFileW
    create_file.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create_file.restype = wintypes.HANDLE
    generic_read, file_share_read, open_existing = 0x80000000, 1, 3
    handle = create_file(str(path), generic_read, file_share_read, None, open_existing, 0, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        close = kernel.CloseHandle
        close.argtypes = (wintypes.HANDLE,)
        close(handle)
        raise
    return os.fdopen(fd, "rb")


def _link_readonly(source, destination, leases):
    info = source.lstat()
    attributes = info.st_file_attributes
    if not stat.S_ISREG(info.st_mode) or attributes & (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_READONLY):
        raise ValueError("元PCK起動には、リンクや読み取り専用属性のない通常ファイルが必要です")
    if info.st_dev != destination.parent.stat().st_dev:
        raise ValueError("元PCK起動にはゲームと同じドライブ上のセッション保存先が必要です")
    try:
        os.link(source, destination)
        guard = leases.enter_context(_windows_read_guard(destination))
    except OSError as error:
        raise ValueError(f"元ファイルの読み取り保護に失敗 · 隔離コピーを選択できます · {error}") from error
    if not source.samefile(destination) or not os.path.samestat(info, os.fstat(guard.fileno())):
        raise ValueError("元ファイルが起動準備中に変更されました")
    return guard


def prepare_linked_pack(executable, destination):
    if os.name != "nt":
        raise ValueError("元PCKを利用する起動はWindows向けです")
    source = source_pack_for(executable)
    if (executable.parent / "override.cfg").exists():
        raise ValueError("既存のoverride.cfgがあるため隔離コピー起動を使用してください")
    prepared = destination / executable.name
    external = source != executable
    dependencies, dependency_size = _dependencies(executable, source, destination)
    if shutil.disk_usage(destination).free < dependency_size + 1024 * 1024:
        raise ValueError("周辺ファイルと起動設定を置く空き容量が不足しています")

    # Use normal executable/sidecar discovery, so no path override flag is needed.
    with ExitStack() as leases:
        executable_guard = _link_readonly(executable, prepared, leases)
        guard = _link_readonly(source, prepared.with_suffix(".pck"), leases) if external else executable_guard
        with mmap.mmap(guard.fileno(), 0, access=mmap.ACCESS_READ) as data:
            start, _, major, base, _, entries = _pack_entries(data, external)
            minor = checked_unpack("<I", data, start + 12)[0]
            project_name = next((name for name in ("project.binary", "res://project.binary") if name in entries), None)
            if not project_name or "project.godot" in entries or "res://project.godot" in entries:
                raise ValueError("元PCK起動には書き出し済みのproject.binaryが必要です")
            if "override.cfg" in entries or "res://override.cfg" in entries:
                raise ValueError("パック内のoverride.cfgを維持するには隔離コピー起動を使用してください")
            offset, size, _, _ = entries[project_name]
            if size > 64 * 1024 * 1024:
                raise ValueError("project.binary exceeds 64 MiB")
            isolated_project(data[base + offset:base + offset + size], {}, linked=True)
        runtime = destination / "runtime.gd"
        shutil.copyfile(Path(__file__).with_name("runtime3.gd" if major == 3 else "runtime.gd"), runtime)
        path = json.dumps("*" + runtime.as_posix(), ensure_ascii=False)
        (destination / "override.cfg").write_text(
            "[autoload]\n" + RUNTIME_AUTOLOAD.removeprefix("autoload/") + "=" + path + '\n[application]\n'
            'config/use_custom_user_dir=true\nconfig/custom_user_dir_name="GodotExplorer"\n'
            'run/disable_stdout=false\nrun/disable_stderr=false\nrun/flush_stdout_on_print=true\n',
            encoding="utf-8",
        )
        _copy_dependencies(dependencies, destination)
        return prepared, leases.pop_all(), (major, minor)


def _dependencies(executable, source_pack, destination):
    # Native extensions and Steam configuration must travel with the isolated copy.
    destination = destination.resolve()
    sources = []
    size = 0
    for source in executable.parent.iterdir():
        if destination.is_relative_to(source.resolve()):
            continue
        if source in (executable, source_pack) or source.suffix.lower() in (".exe", ".pck"):
            continue
        size += _dependency_size(source)
        sources.append(source)
    return sources, size


def _dependency_size(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) == stat.IO_REPARSE_TAG_MOUNT_POINT:
        raise ValueError("Symbolic-link and junction dependencies are not supported")
    if stat.S_ISDIR(info.st_mode):
        return sum(_dependency_size(child) for child in path.iterdir())
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Unsupported dependency file")
    return info.st_size
