"""Runtime bridge for Godot 3/4 exports with external GDScript support."""

import os
from pathlib import Path
import socket
import struct
import subprocess
import time
import tempfile
from collections import deque
from threading import Thread, Lock, Event
import uuid
import shutil
import sys
from protocol3 import VariantReader3, encode_variant3, TO4
from script_console import instrument_body
from pack_loader import _dependency_size, prepare_copy, prepare_linked_pack, validate_source_pack

from protocol import Godot47Session, Property, SceneNode, TypedValue, VariantReader, encode_variant
from windows_profile import ProfileAlias, needs_profile_alias


RUNTIME_PROTOCOL = 4
SCRIPT_RESPONSE_SECONDS = 20
# These commands request observation only. Game-defined getters may still have side effects.
READ_COMMANDS = frozenset({
    "capture_page", "collection", "get", "inspect", "inspect_batch", "methods", "patch_pick", "patch_preview", "pick_status",
    "runtime_metrics", "signals", "singletons", "snapshot", "state", "stop_capture", "stop_status", "trace_read", "tree", "user_data_dir",
})


class RuntimeLinkError(ConnectionError):
    def __init__(self, command, sequence, recoverable=False):
        super().__init__(f"ゲームとの通信が切断されました · {command} #{sequence}")
        self.code = "session_lost"
        self.recoverable = recoverable


class UnknownOperationResult(RuntimeLinkError):
    def __init__(self, command, sequence, recoverable=False):
        super().__init__(command, sequence, recoverable)
        self.args = (f"操作結果を確認できません · {command} #{sequence} · 自動で再実行しません",)
        self.code = "outcome_unknown"


class RuntimeCommandError(ValueError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _decode_reply(result, sequence):
    if not isinstance(result, list) or len(result) != 2 or type(result[0]) is not int or result[0] != sequence:
        raise ValueError("Runtime reply did not match the request")
    return result[1]


def runtime_version(version):
    major, minor = map(int, version.split(".")[:2])
    if major == 3 and minor >= 4:
        return True
    if major == 4:
        return False
    raise ValueError(f"Godot {version} は対象外 · Godot 3.4以降の3系または4系が必要")


def object_key(object_id):
    # Godot uses the high bit for RefCounted IDs, while Variant integers are signed.
    return object_id if object_id < (1 << 63) else object_id - (1 << 64)


def lock_profile(profile):
    profile.mkdir(parents=True, exist_ok=True)
    lease = (profile / ".lock").open("a+b")
    try:
        lease.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lease.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        lease.close()
        raise ValueError("このゲームの保存プロファイルは使用中です") from error
    return lease


def import_profile(source, destination):
    source = Path(source)
    if not source.is_dir():
        raise ValueError("取り込むセーブフォルダーが存在しません")
    if destination.exists():
        raise ValueError("既存の保存プロファイルがあります · 取り込みは空のプロファイルのみ")
    if destination.resolve().is_relative_to(source.resolve()):
        raise ValueError("保存先を含むフォルダーは取り込めません")
    _dependency_size(source)
    with tempfile.TemporaryDirectory(prefix=".import-", dir=destination.parent) as temporary:
        copy = Path(temporary) / "save-data"
        shutil.copytree(source, copy, symlinks=True)
        _dependency_size(copy)
        copy.rename(destination)


class RuntimeSession(Godot47Session):
    def __init__(self, executable, extra_args=(), session_dir=None, *, profile_dir=None, save_import=None,
                 launch_method="copy"):
        self.peer = None
        self.listener = None
        self.source_guard = None
        self.process = None
        self.sequence = 0
        self.session_id = uuid.uuid4().hex
        self.copy_directory = None
        self.cleanup_lock = Lock()
        self.profile_lease = None
        self.profile_alias = None
        self.output_thread = None
        self.launch_method = launch_method
        try:
            self._start(executable, extra_args, session_dir, profile_dir, save_import)
            Thread(target=self._cleanup_after_exit, daemon=True).start()
        except Exception:
            self.close()
            raise

    def _drop_peer(self):
        peer, self.peer = self.peer, None
        if peer is not None:
            peer.close()
        if hasattr(self, "buffer"):
            self.buffer.clear()

    def _close_listener(self):
        listener, self.listener = self.listener, None
        if listener is not None:
            listener.close()

    def can_reconnect(self):
        return self.listener is not None and self.process is not None and self.process.poll() is None

    def reconnect(self):
        if not self.can_reconnect():
            return "exited"
        if self.peer is not None or self._accept_runtime(time.monotonic() + 1.0):
            return "connected"
        return "waiting" if self.can_reconnect() else "exited"

    def close(self):
        self._drop_peer()
        self._close_listener()
        if self.process is not None and self.process.poll() is None:
            try:
                self.process.terminate()
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired) as error:
                if self.process.poll() is None:
                    print(f"Could not stop isolated game: {error}", file=sys.stderr)
                    return
        self._remove_copy()

    def _cleanup_after_exit(self):
        self.process.wait()
        self._close_listener()
        self._remove_copy()

    def _remove_copy(self):
        with self.cleanup_lock:
            if self.process is not None and self.process.poll() is None:
                return
            if self.output_thread is not None:
                self.output_thread.join(timeout=0.3)
                self.output_thread = None
            if self.source_guard is not None:
                self.source_guard.close()
                self.source_guard = None
            if self.profile_alias is not None:
                try:
                    self.profile_alias.close()
                except OSError as error:
                    print(f"Could not remove temporary profile junction: {error}", file=sys.stderr)
                else:
                    self.profile_alias = None
            if self.profile_lease is not None:
                self.profile_lease.close()
                self.profile_lease = None
            directory = self.copy_directory
            if directory is None:
                return
            root = self.session_root
            if (directory.parent != root or not directory.name.startswith("session-")
                    or directory.resolve() != directory):
                print(f"Unexpected session directory: {directory}", file=sys.stderr)
                return
            # A process handle can signal before Windows releases all filesystem handles.
            deadline = time.monotonic() + 3
            delay = 0.05
            while True:
                try:
                    shutil.rmtree(directory)
                except OSError as error:
                    if isinstance(error, FileNotFoundError) and not directory.exists():
                        break
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        print(f"Could not remove session copy {directory}: {error}", file=sys.stderr)
                        return
                    time.sleep(min(delay, remaining))
                    delay = min(delay * 2, 0.4)
                    continue
                break
            self.copy_directory = None

    def _start(self, executable, extra_args, session_dir, profile_dir, save_import):
        if self.launch_method not in ("copy", "linked"):
            raise ValueError("未対応の起動方法です")
        self.buffer = bytearray()
        self.peer = None
        self.output = deque(maxlen=30)
        self.capture_lock = Lock()
        self.capture = None
        configured_root = (session_dir or os.environ.get("GODOTPROBE_SESSIONS_DIR")
                           or os.environ.get("GODOTEXPLORER_SESSIONS_DIR"))
        home = Path(os.environ.get("GODOTPROBE_HOME") or os.environ.get("GODOTEXPLORER_HOME")
                    or Path(__file__).resolve().parent)
        self.session_root = Path(configured_root or home / "sessions").resolve()
        self.session_root.mkdir(parents=True, exist_ok=True)
        self.copy_directory = Path(tempfile.mkdtemp(prefix="session-", dir=self.session_root))
        game_dir = self.copy_directory / "game"
        if self.launch_method == "linked":
            game_dir.mkdir()
            prepared, self.source_guard, (major, minor) = prepare_linked_pack(executable, game_dir)
            self.legacy = runtime_version(f"{major}.{minor}")
        else:
            major, minor = validate_source_pack(executable)
            self.legacy = runtime_version(f"{major}.{minor}")
            prepared = prepare_copy(executable, game_dir)
        profile = self.copy_directory / ".godotprobe-profile"
        if profile_dir is not None:
            profile = profile_dir.resolve()
            self.profile_lease = lock_profile(profile)
        roaming, local = profile / "Roaming", profile / "Local"
        roaming.mkdir(parents=True, exist_ok=True)
        local.mkdir(exist_ok=True)
        save_directory = roaming / "GodotExplorer"
        self.profile_directory = profile
        self.linked_user_dir = save_directory.resolve()
        if os.name == "nt" and needs_profile_alias(profile):
            self.profile_alias = ProfileAlias(profile)
            child_profile = self.profile_alias.path
            roaming, local = child_profile / "Roaming", child_profile / "Local"
        if save_import:
            if profile_dir is None:
                raise ValueError("セーブの取り込みには保存プロファイルが必要です")
            import_profile(save_import, save_directory)
        self.token = uuid.uuid4().hex
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(4)
        environment = dict(
            os.environ, APPDATA=str(roaming), LOCALAPPDATA=str(local),
            XDG_DATA_HOME=str(roaming), XDG_CONFIG_HOME=str(roaming), XDG_CACHE_HOME=str(local),
            GODOTPROBE_PORT=str(self.listener.getsockname()[1]), GODOTPROBE_TOKEN=self.token,
        )
        started_at = time.time_ns()
        self.process = subprocess.Popen(
            [str(prepared), *extra_args], cwd=game_dir, env=environment,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        self.output_thread = Thread(target=self.read_output, daemon=True)
        self.output_thread.start()
        if not self._accept_runtime(time.monotonic() + 35):
            details = "\n".join(self.output.copy())[-2500:]
            if not details:
                log = self.linked_user_dir / "logs" / "godot.log"
                try:
                    with log.open("rb") as stream:
                        metadata = os.fstat(stream.fileno())
                        if metadata.st_mtime_ns >= started_at:
                            stream.seek(max(0, metadata.st_size - 2500))
                            details = stream.read(2500).decode("utf-8", errors="replace")
                except OSError:
                    pass
            status = self.process.poll()
            label = "応答待ちが時間切れ" if status is None else f"ゲーム終了 0x{status & 0xFFFFFFFF:08X}"
            raise RuntimeCommandError(f"ゲームとの初期通信に失敗 · {label}\n{details}", "startup_handshake")
        info = dict(self.request("state", []).value)
        self.version = str(info["version"])
        if runtime_version(self.version) != self.legacy:
            raise ValueError("実行中のGodotとPCKのメジャー版が一致しません")

    def _accept_runtime(self, deadline):
        decoder = VariantReader3 if self.legacy else VariantReader
        while self.can_reconnect():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            listener = self.listener
            if listener is None:
                break
            try:
                listener.settimeout(min(remaining, 0.2))
                peer, _ = listener.accept()
            except TimeoutError:
                continue
            except OSError:
                if not self.can_reconnect():
                    break
                raise
            self.peer = peer
            self.buffer.clear()
            peer.settimeout(0.2)
            try:
                hello = decoder(self.receive(min(deadline, time.monotonic() + 0.5))).variant()
                if not isinstance(hello, list) or len(hello) != 4 or hello[0] != self.token:
                    self._drop_peer()
                    continue
                if hello[2] != RUNTIME_PROTOCOL or hello[3] != self.process.pid:
                    raise RuntimeCommandError("ランタイムの通信版または起動プロセスが一致しません", "handshake")
                user_dir = Path(hello[1]).resolve() if isinstance(hello[1], str) else None
                if (user_dir is None or not user_dir.is_relative_to(self.profile_directory) or
                        self.launch_method == "linked" and user_dir != self.linked_user_dir):
                    raise RuntimeCommandError("ゲームの user:// をセッション内に設定できませんでした", "handshake")
            except RuntimeCommandError:
                self._drop_peer()
                raise
            except (OSError, ValueError):
                self._drop_peer()
                continue
            peer.settimeout(1)
            return True
        return False

    def read_output(self):
        with self.process.stdout as output:
            while line := output.readline(8192):
                text = line.decode("utf-8", errors="replace").rstrip("\r\n")
                with self.capture_lock:
                    capture = self.capture
                    if capture and text == "__GE_BEGIN_" + capture["token"]:
                        capture["started"] = True
                        continue
                    if capture and text == "__GE_END_" + capture["token"]:
                        capture["done"].set()
                        capture["started"] = False
                        continue
                    if capture and capture["started"]:
                        if len(capture["lines"]) < 200:
                            capture["lines"].append(text[:2048])
                            if len(text) > 2048:
                                capture["truncated"] = True
                        else:
                            capture["truncated"] = True
                        if text.lstrip().startswith(("SCRIPT ERROR:", "ERROR:")):
                            capture["errors"] = True
                self.output.append(text)

    def execute_script(self, object_id, code):
        code = instrument_body(code)
        capture = {"token": uuid.uuid4().hex, "started": False, "done": Event(),
                   "lines": [], "truncated": False, "errors": False}
        with self.capture_lock:
            self.capture = capture
        try:
            response = self.request("exec", [object_key(object_id), code, capture["token"]])
            result = dict(response.value) if isinstance(response, TypedValue) else dict(response)
            complete = capture["done"].wait(1)
            with self.capture_lock:
                result["output"] = list(capture["lines"])
                result["output_complete"] = complete
                result["output_truncated"] = capture["truncated"]
                result["output_source"] = "engine"
                if not complete and "console_output" in result:
                    result["output"] = result["console_output"]
                    result["output_complete"] = True
                    result["output_source"] = "console-print-only"
                    result["output_truncated"] = result.get("console_truncated", False)
                if capture["errors"]:
                    result["success"] = False
                    result["uncertain"] = False
                    result["message"] = "GDScript error · see output"
            return result
        finally:
            with self.capture_lock:
                self.capture = None

    def request(self, command, args):
        encode = encode_variant3 if self.legacy else encode_variant
        decode = VariantReader3 if self.legacy else VariantReader
        if self.peer is None:
            raise RuntimeLinkError(command, self.sequence, self.can_reconnect())
        sequence = self.sequence + 1
        body = encode([sequence, command, args])
        self.sequence = sequence
        try:
            self.peer.sendall(struct.pack("<I", len(body)) + body)
            timeout = 60 if command in ("capture_state", "stop_add", "stop_status") else 8
            if command == "exec":
                timeout = SCRIPT_RESPONSE_SECONDS
            result = _decode_reply(decode(self.receive(time.monotonic() + timeout)).variant(), sequence)
        except (OSError, ValueError) as error:
            self._drop_peer()
            failure = RuntimeLinkError if command in READ_COMMANDS else UnknownOperationResult
            raise failure(command, sequence, self.can_reconnect()) from error
        if isinstance(result, TypedValue) and result.kind == 27:
            fields = dict(result.value)
            if fields.get("error"):
                raise RuntimeCommandError(fields["error"], fields.get("code"))
        return result

    def scene(self):
        return [SceneNode(object_id, parent or None, str(name), kind, scene)
                for object_id, parent, name, kind, scene in self.request("tree", [])]

    def inspect(self, object_id):
        result = self.request("inspect", [object_key(object_id)])
        if not isinstance(result, list):
            raise ValueError("Object no longer exists or could not be inspected.")
        return self.decode_properties(result)

    def inspect_batch(self, object_ids, names_only=False):
        rows = self.request("inspect_batch", [[object_key(object_id) for object_id in object_ids], names_only])
        if not isinstance(rows, list) or not rows or len(rows) > len(object_ids):
            raise ValueError("Invalid inspection response")
        return [self.decode_properties(properties) if isinstance(properties, list) else None for properties in rows]

    def decode_properties(self, result):
        return [Property(str(name), TO4[kind] if self.legacy else kind,
                         ((usage & ~960) | (64 if usage & (128 | 256 | 512) else 0)) if self.legacy else usage, value)
                for name, kind, usage, value in result]

    def edit(self, object_id, prop, text):
        self.set_value(object_id, prop.name, prop.parse(text))
        return self.inspect(object_id)

    def get_value(self, object_id, name):
        return self.request("get", [object_key(object_id), name])

    def set_value(self, object_id, name, value):
        return self.request("set", [object_key(object_id), name, value])

    def methods(self, object_id):
        return self.request("methods", [object_key(object_id)])

    def call(self, object_id, method, arguments):
        return self.request("call", [object_key(object_id), method, arguments])

    def create_node(self, parent_id, kind, name):
        return self.request("create", [parent_id, kind, name])

    def delete_node(self, object_id):
        return self.request("delete", [object_id])
