"""Persistent snippets and bounded scene capture comparison."""
from base64 import b64decode
from decimal import Decimal, localcontext
import json
import math
import os
from pathlib import Path
import sqlite3
from contextlib import closing
import tempfile
from protocol import VariantReader


class Snippets:
    def __init__(self, path):
        self.path = Path(path)

    def read(self):
        if not self.path.exists():
            return {}
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("コード保存ファイルの形式が不正です")
        return data

    def update(self, name, code=None, mode="exec"):
        if not isinstance(name, str) or not name.strip() or len(name) > 100:
            raise ValueError("名前は1〜100文字")
        data = self.read()
        if code is None:
            data.pop(name, None)
        else:
            if not isinstance(code, str) or not code.strip() or len(code) > 32768 or mode not in ("exec", "evaluate"):
                raise ValueError("保存するコードとモードを確認してください")
            if name not in data and len(data) >= 200:
                raise ValueError("保存コードは200件まで")
            data[name] = {"code": code, "mode": mode}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix="snippets-", suffix=".tmp", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as output:
                json.dump(data, output, ensure_ascii=False, indent=2)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, self.path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return data


class Bookmarks:
    def __init__(self, path):
        self.path = Path(path)

    @staticmethod
    def _select(connection, game):
        connection.row_factory = sqlite3.Row
        return [dict(row) for row in connection.execute(
            "SELECT path, kind, scene, property FROM bookmark WHERE game = ? ORDER BY path, property, kind, scene",
            (game,),
        )]

    @staticmethod
    def _initialize(connection):
        connection.execute("""
            CREATE TABLE IF NOT EXISTS bookmark (
                game TEXT NOT NULL, path TEXT NOT NULL, kind TEXT NOT NULL,
                scene TEXT NOT NULL, property TEXT NOT NULL,
                PRIMARY KEY (game, path, kind, scene, property)
            )
        """)

    def read(self, game):
        if not self.path.is_file():
            return []
        with closing(sqlite3.connect(self.path)) as connection:
            self._initialize(connection)
            return self._select(connection, game)

    def set(self, game, bookmark, pinned):
        if not isinstance(bookmark, dict) or not isinstance(pinned, bool):
            raise ValueError("ピン留めの内容を確認してください")
        keys = tuple(bookmark.get(name) for name in ("path", "kind", "scene", "property"))
        if any(not isinstance(value, str) or len(value) > 8192 for value in keys):
            raise ValueError("ピン留めの内容を確認してください")
        path, kind, _, _ = keys
        if not path.startswith("/") or not kind:
            raise ValueError("シーンツリー内のノードを選択してください")

        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as connection, connection:
            self._initialize(connection)
            if pinned:
                connection.execute("INSERT OR IGNORE INTO bookmark VALUES (?, ?, ?, ?, ?)", (game, *keys))
            else:
                connection.execute(
                    "DELETE FROM bookmark WHERE game = ? AND path = ? AND kind = ? AND scene = ? AND property = ?",
                    (game, *keys),
                )
            return self._select(connection, game)


def _capture_index(snapshot):
    nodes = snapshot.get("nodes", [])
    index = {node["id"]: node for node in nodes}
    if len(index) != len(nodes):
        raise ValueError("状態記録に重複したObject IDがあります")
    return index


def captured_number(value):
    raw = value.get("number")
    if isinstance(raw, dict) and raw.get("type") == "Int":
        return int(raw["value"])
    key = value.get("key", "")
    if value.get("numeric") and value.get("type") in (2, 3) and key.startswith("V") and len(key) <= 17:
        # Both Variant layouts use the same integer/float encoding.
        try:
            reader = VariantReader(b64decode(key[1:], validate=True))
            raw = reader.variant()
        except ValueError:
            return None
        kind = int if value["type"] == 2 else float
        if reader.offset != len(reader.data) or type(raw) is not kind:
            return None
    return raw if type(raw) in (int, float) and (type(raw) is int or math.isfinite(raw)) else None


def numeric_change(before, after):
    if before is None or after is None:
        return {}
    left, right = captured_number(before), captured_number(after)
    if left is None or right is None or left == right:
        return {}
    if type(left) is int and type(right) is int:
        delta = str(right - left)
    else:
        with localcontext() as context:
            context.prec = 1100
            delta = format(Decimal(right) - Decimal(left), ".17g")
    return {"direction": "increase" if right > left else "decrease", "delta": delta}


def compare_states(before, after):
    """Compare evidence captured inside one connection, without inferring from previews."""
    if before.get("scope") != after.get("scope"):
        raise ValueError("同じ記録範囲を比較してください")
    left, right = _capture_index(before), _capture_index(after)
    left_incomplete = before.get("nodes_truncated", before.get("truncated", False))
    right_incomplete = after.get("nodes_truncated", after.get("truncated", False))
    coverage_incomplete = bool(left_incomplete or right_incomplete)
    unknown = {"nodes": 0, "properties": 0, "values": 0}
    digest_equal = 0
    changes = []

    for key in sorted(left.keys() | right.keys()):
        a, b = left.get(key), right.get(key)
        path = (b or a)["path"]
        if a is None or b is None:
            missing_incomplete = left_incomplete if a is None else right_incomplete
            if missing_incomplete:
                unknown["nodes"] += 1
                continue
            changes.append({
                "id": key, "path": path, "field": "node", "property": "",
                "before": a["class"] if a else "", "after": b["class"] if b else "",
                "kind": "added" if a is None else "removed",
            })
            continue

        for field, label in (("path", "ノードパス"), ("class", "クラス")):
            if a[field] != b[field]:
                changes.append({
                    "id": key, "path": path, "field": field, "property": label,
                    "before": a[field], "after": b[field], "kind": "changed",
                })

        left_props, right_props = a["properties"], b["properties"]
        a_partial, b_partial = bool(a.get("properties_truncated")), bool(b.get("properties_truncated"))
        coverage_incomplete |= a_partial or b_partial
        for name in sorted(left_props.keys() | right_props.keys()):
            av, bv = left_props.get(name), right_props.get(name)
            if av is None or bv is None:
                missing_incomplete = a_partial if av is None else b_partial
                if missing_incomplete:
                    unknown["properties"] += 1
                    continue
            elif av["type"] == bv["type"]:
                a_evidence, b_evidence = av.get("evidence"), bv.get("evidence")
                a_key, b_key = av.get("key"), bv.get("key")
                if not a_key or not b_key or a_evidence not in ("exact", "sha256") or b_evidence not in ("exact", "sha256"):
                    unknown["values"] += 1
                    continue
                if a_evidence == b_evidence and a_key == b_key:
                    digest_equal += a_evidence == "sha256"
                    continue

            changes.append({
                "id": key, "path": path, "field": "property", "property": name,
                "before": {field: av[field] for field in ("type", "text") if field in av} if av is not None else None,
                "after": {field: bv[field] for field in ("type", "text") if field in bv} if bv is not None else None,
                "kind": "changed", **numeric_change(av, bv),
            })

    for change in changes:
        current = right.get(change["id"])
        if current is not None:
            change["node"] = current.get("node", True)
    return {
        "changes": changes, "unknown": unknown, "digest_equal": digest_equal,
        "coverage_incomplete": coverage_incomplete,
        "truncated": bool(before.get("truncated") or after.get("truncated")),
    }
