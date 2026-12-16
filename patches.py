"""Validation, portable values and per-game storage for property patches."""

from contextlib import closing
import json
import math
from pathlib import Path
import sqlite3
import struct

from protocol import EDITABLE_TYPES, TYPE_NAMES, Property, TypedValue, encode_variant
from protocol3 import TO3, encode_variant3


PATCH_FORMAT = "godot-probe-patch"
LEGACY_PATCH_FORMAT = "godot-explorer-patch"
PATCH_MAX_ROWS = 64
PATCH_MAX_BYTES = 384 * 1024
PATCH_FIELDS = frozenset(("path", "class", "scene", "property", "type", "before", "after"))
IDENTITY_FIELDS = frozenset(("name", "filename", "scene_file_path", "owner", "unique_name_in_owner"))
PATCH_KINDS = {TYPE_NAMES[kind]: kind for kind in EDITABLE_TYPES}


def portable_text(value):
    if isinstance(value, TypedValue):
        if isinstance(value.value, tuple):
            return ", ".join(repr(item) for item in value.value)
        value = value.value
    if isinstance(value, str):
        return value
    if type(value) is bool:
        return "true" if value else "false"
    if type(value) is int or (type(value) is float and math.isfinite(value)):
        return repr(value)
    raise ValueError("この値をパッチに保存できません")


def parse_value(kind, text):
    try:
        value = Property("patch", kind, 0, None).parse(text)
        parts = value.value if isinstance(value, TypedValue) else value
        for part in parts if isinstance(parts, tuple) else (parts,):
            if type(part) is float and not math.isfinite(part):
                raise ValueError("Nonfinite component")
        encode_variant(value)
        return value
    except (KeyError, ValueError, OverflowError, struct.error) as error:
        raise ValueError(f"{TYPE_NAMES[kind]} の入力値が無効です") from error


def validate_patch(document):
    if not isinstance(document, dict) or document.keys() != {"format", "version", "operations"}:
        raise ValueError("状態パッチの形式を確認してください")
    if document["format"] not in (PATCH_FORMAT, LEGACY_PATCH_FORMAT) or type(document["version"]) is not int or document["version"] != 1:
        raise ValueError("未対応の状態パッチ形式です")
    operations = document["operations"]
    if not isinstance(operations, list) or not 1 <= len(operations) <= PATCH_MAX_ROWS:
        raise ValueError("状態パッチは1〜64件")
    seen = set()
    for index, row in enumerate(operations, 1):
        if not isinstance(row, dict) or row.keys() != PATCH_FIELDS or any(type(value) is not str for value in row.values()):
            raise ValueError(f"{index} 行目の形式が無効です")
        if any(len(value.encode("utf-8")) > 1024 for value in row.values()):
            raise ValueError(f"{index} 行目の項目は各1 KiBまで")
        path_parts = row["path"].split("/")
        if (path_parts[:2] != ["", "root"] or len(path_parts) < 3 or
                any(part in ("", ".", "..") or ":" in part or "\0" in part for part in path_parts[2:]) or
                not row["class"] or not row["property"] or row["property"] in IDENTITY_FIELDS):
            raise ValueError(f"{index} 行目の対象やプロパティが無効です")
        key = (row["path"], row["property"])
        if key in seen:
            raise ValueError(f"{index} 行目の対象とプロパティが重複しています")
        seen.add(key)
        kind = PATCH_KINDS.get(row["type"])
        if kind is None:
            raise ValueError(f"{index} 行目の型は状態パッチで使用できません")
        for field in ("before", "after"):
            try:
                parse_value(kind, row[field])
            except ValueError as error:
                raise ValueError(f"{index} 行目 · {error}") from error
    if len(json.dumps(document, ensure_ascii=True).encode()) > PATCH_MAX_BYTES:
        raise ValueError("パッチの合計サイズが上限を超えました")
    return {**document, "format": PATCH_FORMAT}


def make_wire(document, legacy):
    validate_patch(document)
    rows = []
    for index, row in enumerate(document["operations"], 1):
        kind = PATCH_KINDS[row["type"]]
        if legacy and kind not in TO3:
            raise ValueError(f"{index} 行目の型はGodot 3にありません")
        before = parse_value(kind, row["before"])
        after = parse_value(kind, row["after"])
        if legacy:
            try:
                encode_variant3(before)
                encode_variant3(after)
            except (ValueError, OverflowError, struct.error) as error:
                raise ValueError(f"{index} 行目の値はGodot 3の表現範囲外です") from error
        rows.append({**row, "kind": TO3[kind] if legacy else kind, "before": before, "after": after, "id": ""})
    return rows


class PatchLibrary:
    def __init__(self, path):
        self.path = Path(path)

    def list(self, game):
        if not self.path.exists():
            return []
        with closing(sqlite3.connect(self.path)) as connection:
            self.initialize(connection)
            return [name for name, in connection.execute(
                "SELECT name FROM patch WHERE game = ? ORDER BY name", (game,)
            )]

    @staticmethod
    def initialize(connection):
        connection.execute("""CREATE TABLE IF NOT EXISTS patch (
            game TEXT NOT NULL, name TEXT NOT NULL, document TEXT NOT NULL,
            PRIMARY KEY (game, name)
        )""")

    def access(self, game, name, command, document=None, overwrite=False):
        if not isinstance(name, str) or not name.strip() or len(name) > 100:
            raise ValueError("パッチ名は1〜100文字")
        name = name.strip()
        if command == "patch_save":
            document = validate_patch(document)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as connection, connection:
            self.initialize(connection)
            if command == "patch_load":
                saved = connection.execute("SELECT document FROM patch WHERE game = ? AND name = ?", (game, name)).fetchone()
                if saved is None:
                    raise ValueError("保存済みパッチが見つかりません")
                return validate_patch(json.loads(saved[0]))
            if command == "patch_remove":
                connection.execute("DELETE FROM patch WHERE game = ? AND name = ?", (game, name))
            else:
                connection.execute("BEGIN IMMEDIATE")
                counter = connection.execute(
                    "SELECT COUNT(*), COUNT(CASE WHEN name = ? THEN 1 END) FROM patch WHERE game = ?",
                    (name, game)
                ).fetchone()
                if counter[1] and not overwrite:
                    raise ValueError("同名のパッチが既にあります")
                if counter[0] >= 32 and not counter[1]:
                    raise ValueError("保存済みパッチはゲームごとに32件まで")
                connection.execute("INSERT OR REPLACE INTO patch VALUES (?, ?, ?)",
                                   (game, name, json.dumps(document, ensure_ascii=True)))
            return [saved for saved, in connection.execute("SELECT name FROM patch WHERE game = ? ORDER BY name", (game,))]
