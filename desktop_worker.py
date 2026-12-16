"""Line-delimited JSON bridge used by the Wails desktop application."""

import base64
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import time
import uuid
import zlib

from protocol import TypedValue, TYPE_NAMES
from runtime_session import RuntimeCommandError, RuntimeSession, object_key
from practical import Bookmarks, Snippets, compare_states
from patches import IDENTITY_FIELDS, PATCH_FORMAT, PatchLibrary, make_wire, portable_text, validate_patch


def json_value(value):
    if isinstance(value, int) and not isinstance(value, bool) and abs(value) > (1 << 53) - 1:
        return {"type": "Int", "value": str(value)}
    if isinstance(value, float) and not math.isfinite(value):
        return {"type": "Float", "value": str(value)}
    if isinstance(value, TypedValue):
        if value.kind == 27:
            return {str(key): json_value(item) for key, item in value.value}
        return {"type": TYPE_NAMES[value.kind], "value": str(value.value) if value.kind == 24 else json_value(value.value)}
    if isinstance(value, (list, tuple)):
        return [json_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): json_value(item) for key, item in value.items()}
    return value


def inspector_properties(properties):
    return [{"name": prop.name, "type": TYPE_NAMES[prop.kind], "editable": prop.editable,
             "value": json_value(prop.value)} for prop in properties]


MAX_CAPTURE_PAGE_BYTES = 2 * 1024 * 1024


def decode_capture_page(payload):
    size = payload.get("size")
    if type(size) is not int or not 2 <= size <= MAX_CAPTURE_PAGE_BYTES:
        raise ValueError("状態記録ページのサイズが無効です")
    compressed = base64.b64decode(payload["data"], validate=True)
    decoder = zlib.decompressobj()
    try:
        data = decoder.decompress(compressed, size + 1)
    except zlib.error as error:
        raise ValueError("状態記録ページを展開できません") from error
    if len(data) != size or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
        raise ValueError("状態記録ページのサイズが一致しません")
    page = json.loads(data)
    if not isinstance(page, list):
        raise ValueError("状態記録ページの構造が無効です")
    return page


def read_capture(session, meta, page_command, page_args=()):
    if not meta:
        raise ValueError("条件停止の記録がありません")
    nodes = {}
    for index in range(meta["pages"]):
        payload = json_value(session.request(page_command, [*page_args, index]))
        page = decode_capture_page(payload)
        for fragment in page:
            node = nodes.get(fragment["id"])
            if node is None:
                nodes[fragment["id"]] = fragment
            else:
                if any(node.get(key) != fragment.get(key) for key in ("path", "class", "node")):
                    raise ValueError("状態記録のページ間でObjectの情報が一致しません")
                if not node["properties"].keys().isdisjoint(fragment["properties"]):
                    raise ValueError("状態記録に重複したプロパティがあります")
                node["properties"].update(fragment["properties"])
    if len(nodes) != meta["count"]:
        raise ValueError("状態の取得が途中で終了しました")
    return {**meta, "nodes": list(nodes.values())}


class DesktopWorker:
    def __init__(self):
        self.session = None
        self.pane = None
        self.clipboard = None
        self.undo = []
        self.undo_serial = 0
        self.captures = {}
        self.game_key = None
        data = Path(os.environ.get("GODOTPROBE_HOME") or os.environ.get("GODOTEXPLORER_HOME")
                    or Path(__file__).resolve().parent) / "data"
        self.profile_root = data / "profiles"
        self.snippets = Snippets(data / "snippets.json")
        self.bookmarks = Bookmarks(data / "bookmarks.sqlite3")
        self.patches = PatchLibrary(data / "patches.sqlite3")
        self.patch_plan = None
        self.patch_revisions = set()

    def require_session(self):
        if self.session is None:
            raise ValueError("ゲームを起動してください")
        return self.session

    def dispatch(self, request):
        command = request["command"]
        args = request.get("args", {})
        if command not in ("launch", "snippets", "snippet_save", "snippet_delete"):
            if not self.session or request.get("session") != self.session.session_id:
                raise RuntimeCommandError("現在のセッションに属さない操作です", "stale_session")
        if command == "launch" and "extra_args" in args:
            raise ValueError("GUI起動では追加の起動引数を受け付けません")
        return self.execute(command, args)

    def execute(self, command, args):
        if command == "snippets":
            return self.snippets.read()
        if command == "snippet_save":
            return self.snippets.update(args["name"], args["code"], args["mode"])
        if command == "snippet_delete":
            return self.snippets.update(args["name"])
        if command == "launch":
            self.close()
            self.undo.clear()
            self.captures.clear()
            extra_args = list(args.get("extra_args", []))
            if args.get("embedded"):
                extra_args.append("--windowed")
            executable = Path(args["path"]).resolve()
            directory = args.get("session_dir")
            session_dir = Path(directory) / "GodotProbe-sessions" if directory else None
            game_key = os.path.normcase(str(executable))
            profile_dir = None
            if args.get("persist_save") is True:
                profile_dir = self.profile_root / hashlib.sha256(game_key.encode()).hexdigest()
            session = RuntimeSession(executable, extra_args, session_dir,
                                     profile_dir=profile_dir, save_import=args.get("save_import"),
                                     launch_method=args.get("launch_method", "copy"))
            try:
                session.starting_scene()
                if args.get("embedded"):
                    from game_pane import GamePane
                    self.pane = GamePane(session.process.pid, args["bounds"])
            except Exception:
                session.close()
                raise
            self.session = session
            self.game_key = game_key
            return {"version": session.version, "pid": session.process.pid, "session": session.session_id,
                    "launch_method": session.launch_method}
        if command == "game_pane":
            if not self.pane or not self.session or self.session.process.pid != args["pid"]:
                return False
            if self.session.process.poll() is not None:
                self.pane.close()
                self.pane = None
                return False
            mode = self.pane.update(args["bounds"], args["visible"], args["move"], args.get("input_action"))
            if self.pane.consume_mouse_refocus():
                self.session.request("pane_mouse_refocus", [])
            return {"input_mode": mode, "visible": self.pane.is_visible(),
                    "focus_target": self.pane.consume_game_focus()}
        session = self.require_session()
        if command == "reconnect":
            return {"state": session.reconnect(), "version": session.version}
        if command == "patch_list":
            return self.patches.list(self.game_key)
        if command in ("patch_save", "patch_load", "patch_remove"):
            return self.patches.access(self.game_key, args["name"], command, args.get("patch"), args.get("overwrite") is True)
        if command == "patch_validate":
            return validate_patch(args.get("patch"))
        if command == "patch_pick":
            return self.patch_pick(session, args)
        if command == "patch_preview":
            return self.preview_patch(session, args.get("patch"))
        if command == "patch_apply":
            return self.apply_patch(session, args.get("token"))
        if command == "patch_undo":
            return self.undo_patch(session)
        if command == "bookmarks":
            return self.bookmarks.read(self.game_key)
        if command == "bookmark_set":
            return self.bookmarks.set(self.game_key, args.get("bookmark"), args.get("pinned"))
        if command == "trace_start":
            return session.request(command, [])
        if command in ("trace_read", "trace_stop"):
            cursor = args.get("cursor", 0)
            if type(cursor) is not int or not 0 <= cursor < (1 << 53):
                raise ValueError("タイムラインの位置が無効です")
            return session.request(command, [cursor])
        if command == "runtime_metrics":
            return session.request(command, [])
        if command in ("undo_info", "undo_drop", "undo"):
            return self.handle_undo(session, command, args)
        if command == "capture":
            started = time.perf_counter_ns()
            slot = args["slot"]
            if slot not in ("A", "B"):
                raise ValueError("Invalid capture slot")
            meta = json_value(session.request("capture_state", []))
            capture = read_capture(session, meta, "capture_page")
            session.request("capture_release", [])
            self.captures[slot] = capture
            return {"nodes": len(capture["nodes"]), "total_us": (time.perf_counter_ns() - started) // 1000,
                    **{name: capture[name] for name in ("truncated", "time", "frame", "frame_end", "elapsed_us", "paused")}}
        if command == "capture_diff":
            if args.get("stop"):
                event = [int(args["event"])] if args.get("event") is not None else []
                meta = json_value(session.request("stop_capture", ["before", *event]))
                if not meta:
                    raise ValueError("条件停止の記録がありません")
                key = meta["event"]
                before = read_capture(session, meta, "stop_capture", ["before", key])
                after_meta = json_value(session.request("stop_capture", ["after", key]))
                after = read_capture(session, after_meta, "stop_capture", ["after", key])
                return compare_states(before, after)
            if "A" not in self.captures or "B" not in self.captures:
                raise ValueError("A と B を取得してください")
            return compare_states(self.captures["A"], self.captures["B"])
        if command == "stop_status":
            return session.request(command, [])
        if command == "stop_remove":
            return session.request(command, [int(args["key"])])
        if command == "stop_add":
            code = args.get("code", "")
            if args.get("kind") not in ("expression", "missing") or not isinstance(code, str) or len(code) > 8192:
                raise ValueError("Invalid stop condition")
            scope = args.get("scope", "scene")
            if scope not in ("target", "scene"):
                raise ValueError("記録範囲を選択してください")
            hold = args.get("hold_ms", 0)
            if type(hold) is not int or not 0 <= hold <= 600000:
                raise ValueError("継続時間は0〜600000 msで入力してください")
            return session.request(command, [object_key(int(args["id"])), args["kind"], code, scope, hold])
        if command == "highlight":
            return session.request(command, [object_key(int(args["id"]))])
        if command in ("collection", "collection_edit", "collection_undo"):
            values = [object_key(int(args["id"]))]
            if command != "collection_undo":
                path = args.get("path", [])
                if not isinstance(path, list) or len(path) > 32:
                    raise ValueError("Collection path is too deep")
                values += [str(args["name"]), path]
                if command == "collection_edit":
                    if len(args["text"]) > 4096 or len(args["before"]) > 4096:
                        raise ValueError("Value is too long")
                    values += [args["before"], args["text"]]
                else:
                    values.append(max(0, int(args.get("offset", 0))))
            return session.request(command, values)
        if command == "pause_key":
            key = args.get("key")
            if key not in ("OFF", "F6", "F8", "F10"):
                raise ValueError("停止キーを選択してください")
            return session.request(command, [key])
        if command == "pick_arm":
            if not isinstance(args.get("armed"), bool):
                raise ValueError("armed must be boolean")
            return session.request(command, [args["armed"]])
        if command == "pick_status":
            return session.request(command, [])
        if command == "logs":
            return list(session.output.copy())
        if command == "singletons":
            return session.request("singletons", [])
        if command == "snapshot":
            return session.request("snapshot", [])
        if command == "inspect_batch":
            ids = args.get("ids")
            if not isinstance(ids, list) or not 1 <= len(ids) <= 32:
                raise ValueError("Invalid inspection batch")
            return [inspector_properties(properties) if properties is not None else None
                    for properties in session.inspect_batch([int(value) for value in ids], args.get("names_only") is True)]
        if command in ("state", "pause", "time_scale"):
            values = []
            if command == "pause":
                if not isinstance(args.get("paused"), bool):
                    raise ValueError("paused must be boolean")
                values = [args["paused"]]
            elif command == "time_scale":
                value = float(args["value"])
                if not math.isfinite(value) or not 0.01 <= value <= 10:
                    raise ValueError("速度は0.01〜10で指定してください")
                values = [value]
            return session.request(command, values)
        if command == "preview_stop":
            return session.request(command, [])
        if command == "clipboard_clear":
            self.clipboard = None
            return True
        target = int(args["id"])
        if command == "exec":
            code = args.get("code", "")
            if not isinstance(code, str) or not code.strip() or len(code) > 32768:
                raise ValueError("コードを1〜32768文字で入力してください")
            return session.execute_script(target, code)
        if command == "evaluate":
            expression = args.get("expression", "")
            if not isinstance(expression, str) or not expression.strip() or len(expression) > 8192:
                raise ValueError("式を1〜8192文字で入力してください")
            return session.request("evaluate", [object_key(target), expression])
        if command == "resource_preview":
            return session.request(command, [object_key(target)])
        if command == "reparent":
            return session.request("reparent", [object_key(target), str(args["path"])])
        if command == "toggle":
            return session.request("toggle", [object_key(target)])
        if command == "inspect":
            return inspector_properties(session.inspect(target))
        if command == "get":
            if args.get("watch") is True:
                return session.request("get", [object_key(target), args["name"], True])
            return session.get_value(target, args["name"])
        if command in ("edit", "clipboard_copy", "clipboard_paste"):
            prop = next((prop for prop in session.inspect(target) if prop.name == args["name"]), None)
            if prop is None:
                raise ValueError("プロパティが存在しません")
            if not prop.editable:
                raise ValueError("このプロパティは編集対象外です")
            if command == "clipboard_copy":
                before = session.get_value(target, prop.name)
                self.clipboard = (prop.kind, before)
                return {"type": TYPE_NAMES[prop.kind], "value": json_value(before)}
            if command == "clipboard_paste":
                if self.clipboard is None or self.clipboard[0] != prop.kind:
                    raise ValueError("同じ型のプロパティをコピーしてください")
                value = self.clipboard[1]
            else:
                value = prop.parse(args["text"])
            after, before_token, after_token = session.request("edit_value", [object_key(target), prop.name, value])
            if before_token != after_token:
                self.undo_serial += 1
                self.undo.append((self.undo_serial, target, prop.name, before_token, after_token))
            return after
        if command == "signals":
            return session.request(command, [object_key(target)])
        if command == "methods":
            return session.methods(target)
        if command == "call":
            if not isinstance(args["arguments"], list):
                raise ValueError("引数はJSON配列で指定してください")
            return session.call(target, args["method"], args["arguments"])
        if command == "create":
            return str(session.create_node(target, args["class"], args["name"]))
        if command == "delete":
            return session.delete_node(target)
        raise ValueError("Unknown desktop command")

    def patch_pick(self, session, args):
        name = args["name"]
        if type(name) is not str or name in IDENTITY_FIELDS or len(name.encode("utf-8")) > 1024:
            raise ValueError("このプロパティは状態パッチに追加できません")
        path, kind, scene, native_kind, usage, value = session.request(
            "patch_pick", [object_key(int(args["id"])), name])
        prop, = session.decode_properties([[name, native_kind, usage, value]])
        if not prop.editable:
            raise ValueError("このプロパティは状態パッチに追加できません")
        row = {"path": path, "class": kind, "scene": scene, "property": name,
               "type": TYPE_NAMES[prop.kind], "before": portable_text(value), "after": args["after"]}
        validate_patch({"format": PATCH_FORMAT, "version": 1, "operations": [row]})
        return row

    def preview_patch(self, session, document):
        self.patch_plan = None
        rows = make_wire(document, session.legacy)
        reports = json_value(session.request("patch_preview", [rows]))
        if len(rows) != len(reports):
            raise ValueError("すべての適用前チェックを確認できませんでした")
        token = None
        if (any(item["state"] == "ready" for item in reports) and
                all(item["state"] in ("ready", "same") for item in reports)):
            token = uuid.uuid4().hex
            for row, report in zip(rows, reports):
                row["id"] = report["id"]
            self.patch_plan = (session.session_id, token, rows)
        return {"token": token, "reports": reports}

    def apply_patch(self, session, token):
        plan = self.patch_plan
        if plan is None or plan[:2] != (session.session_id, token):
            raise ValueError("適用前チェックをやり直してください")
        self.patch_plan = None
        rows = plan[2]
        reports = json_value(session.request("patch_apply", [rows]))
        if len(rows) != len(reports):
            raise ValueError("すべての適用結果を確認できませんでした")
        revisions = set()
        for row, report in zip(rows, reports):
            undo = report.pop("undo", None)
            if undo is not None:
                before, after = undo
                self.undo_serial += 1
                revisions.add(self.undo_serial)
                instance_id = int(report["id"])
                self.undo.append((self.undo_serial, instance_id, row["property"], before, after))
        if revisions:
            self.patch_revisions = revisions
        return {"reports": reports, "undoable": len(revisions)}

    def undo_patch(self, session):
        if not self.undo or self.undo[-1][0] not in self.patch_revisions:
            raise ValueError("最新のUndo履歴に一括適用がありません")
        count = 0
        while self.undo and self.undo[-1][0] in self.patch_revisions:
            revision = self.undo[-1][0]
            try:
                self.handle_undo(session, "undo", {"revision": revision})
            except RuntimeCommandError as error:
                return {"restored": count, "error": str(error), "pending": len(self.patch_revisions)}
            count += 1
        return {"restored": count, "pending": 0}

    def handle_undo(self, session, command, args):
        if not self.undo:
            if command == "undo_info":
                return None
            raise ValueError("戻せる編集がありません")
        revision, object_id, name, before, after = self.undo[-1]
        if command == "undo_info":
            return {"revision": revision, "id": str(object_id), "name": name}
        if args.get("revision", revision) != revision:
            raise ValueError("Undo履歴が更新されました · もう一度選択してください")
        if command == "undo_drop":
            self.undo.pop()
            self.patch_revisions.discard(revision)
            return True
        restored, _, _ = session.request("undo_value", [object_key(object_id), name, before, after])
        self.undo.pop()
        self.patch_revisions.discard(revision)
        return restored

    def close(self):
        self.patch_plan = None
        self.patch_revisions.clear()
        self.game_key = None
        self.clipboard = None
        if self.pane:
            self.pane.close()
            self.pane = None
        if self.session:
            self.session.close()
            self.session = None


def main():
    worker = DesktopWorker()
    try:
        for line in sys.stdin:
            try:
                request = json.loads(line)
                result = worker.dispatch(request)
                response = {"ok": True, "result": json_value(result)}
            except Exception as error:
                response = {"ok": False, "error": str(error), "code": getattr(error, "code", None),
                            "recoverable": getattr(error, "recoverable", False)}
            print(json.dumps(response, ensure_ascii=True, allow_nan=False), flush=True)
    finally:
        worker.close()


if __name__ == "__main__":
    main()
