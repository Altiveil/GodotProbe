"""Run with an official Godot 4.3 Windows executable; builds tiny V2 test games."""
import hashlib
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_compatibility import settings, v2_pack
from verify_games import verify
from desktop_worker import DesktopWorker, json_value
from protocol import TypedValue


def verify_capture_evidence(executable):
    worker = DesktopWorker()
    try:
        worker.execute("launch", {"path": str(executable), "extra_args": ["--headless"]})
        root = worker.execute("snapshot", {})[0][0]
        target = worker.execute("create", {"id": root, "class": "Node", "name": "EvidenceFixture"})

        def run(code):
            result = json_value(worker.execute("exec", {"id": target, "code": code}))
            assert result["success"], result

        run("""target.set_meta("order", {"alpha": 1, "beta": 2})
target.set_meta("long", "a".repeat(4000) + "left")
target.set_meta("float", 1.000000000000001)
var cycle = []
cycle.append(cycle)
target.set_meta("cycle", cycle)
return true""")
        worker.execute("capture", {"slot": "A"})
        run("""target.set_meta("order", {"beta": 2, "alpha": 1})
target.set_meta("long", "a".repeat(4000) + "right")
target.set_meta("float", 1.000000000000002)
return true""")
        worker.execute("capture", {"slot": "B"})
        a, b = (next(node["properties"] for node in worker.captures[slot]["nodes"] if node["id"] == target)
                for slot in ("A", "B"))
        assert a["metadata/order"]["key"] == b["metadata/order"]["key"]
        assert a["metadata/long"]["text"] == b["metadata/long"]["text"]
        assert a["metadata/long"]["evidence"] == b["metadata/long"]["evidence"] == "sha256"
        assert a["metadata/cycle"]["evidence"] == b["metadata/cycle"]["evidence"] == "unknown"
        assert a["metadata/float"]["key"] != b["metadata/float"]["key"]
        diff = worker.execute("capture_diff", {})
        changes = {change["property"] for change in diff["changes"] if change["id"] == target}
        assert changes == {"metadata/long", "metadata/float"}, diff
        assert diff["unknown"]["values"] >= 1
        run('target.get_meta("cycle").clear()\nreturn true')
        print("PASS snapshot evidence: dictionary order, long text, small float differences, cyclic values", flush=True)

        def command(operation, **args):
            return json_value(worker.execute(operation, {"id": target, **args}))

        command("edit", name="name", text="ExplorerEdit")
        edit = command("undo_info")
        command("call", method="set_name", arguments=["GameEdit"])
        try:
            command("undo", revision=edit["revision"])
        except ValueError as error:
            assert getattr(error, "code", None) == "undo_conflict", error
        else:
            raise AssertionError("Undo overwrote a game-side change")
        current_name = command("get", name="name")
        if isinstance(current_name, dict):
            current_name = current_name["value"]
        assert current_name == "GameEdit"
        command("undo_drop", revision=edit["revision"])

        hold = command("stop_add", kind="expression", scope="target", code='target.get_meta("steady", false) == true', hold_ms=800)
        run('target.set_meta("steady", true)\nreturn true')
        assert not command("stop_status")["events"], "Hold condition stopped immediately"
        run('target.set_meta("steady", false)\nreturn true')
        time.sleep(.9)
        assert not command("stop_status")["events"], "A transient condition activated the hold rule"
        run('target.set_meta("steady", true)\nreturn true')
        deadline = time.monotonic() + 5
        events = []
        while time.monotonic() < deadline and not events:
            events = command("stop_status")["events"]
        assert events and events[-1]["rule"] == hold
        assert command("runtime_metrics")["requests"] > 0
        print("PASS guarded undo, elapsed-time condition and runtime timing", flush=True)
    finally:
        worker.close()


def verify_persisted_save(executable, directory):
    from runtime_session import RuntimeSession

    profile = directory / "profile"
    source = directory / "original-save"
    source.mkdir()
    (source / "check.txt").write_bytes(b"original")
    for first in (True, False):
        session = RuntimeSession(executable, ["--headless"], profile_dir=profile, save_import=source if first else None)
        try:
            data = Path(session.request("user_data_dir", []))
            assert data.is_relative_to(profile)
            assert (data / "check.txt").read_bytes() == (b"original" if first else b"progress")
            (data / "check.txt").write_bytes(b"progress")
        finally:
            session.close()
    assert (source / "check.txt").read_bytes() == b"original"
    print("PASS imported save survives restart and leaves the source untouched", flush=True)


def verify_linked_start(executable):
    from pack_loader import source_pack_for
    from runtime_session import RuntimeSession

    pack = source_pack_for(executable)
    with pack.open("rb") as file:
        before = hashlib.sha256(file.read()).digest()
    session = RuntimeSession(executable, ["--headless"], session_dir=executable.parent, launch_method="linked")
    directory = session.copy_directory
    prepared = directory / "game" / executable.name
    alias = prepared if pack == executable else prepared.with_suffix(".pck")
    try:
        assert os.path.samefile(prepared, executable) and os.path.samefile(alias, pack)
        assert {path.name for path in alias.parent.iterdir()} == {prepared.name, alias.name, "override.cfg", "runtime.gd"}
        assert not (executable.parent / "override.cfg").exists()
        assert session.version.startswith("4.3.")
        assert Path(session.request("user_data_dir", [])).resolve() == session.linked_user_dir
        try:
            with pack.open("r+b"):
                raise AssertionError("The linked archive was writable during launch")
        except PermissionError:
            pass
        rows = json_value(session.request("snapshot", []))
        fixture = next(row for row in rows if row[2] == "Fixture")
        session.set_value(int(fixture[0]), "position", TypedValue(9, (1, 2, 3)))
        assert session.get_value(int(fixture[0]), "position").value == (1, 2, 3)
    finally:
        session.close()
    assert not directory.exists()
    with pack.open("rb") as file:
        assert hashlib.sha256(file.read()).digest() == before
    print(f"PASS linked start {executable.name}: same file, write denied, isolated save, edit, cleanup", flush=True)


def main(engine):
    files = {
        "res://project.binary": settings({
            "application/config/name": "GodotProbe V2 fixture",
            "application/run/main_scene": "res://main.tscn",
            "rendering/renderer/rendering_method": "gl_compatibility",
        }),
        "res://main.tscn": b'[gd_scene format=3]\n[node name="Fixture" type="Node3D"]\n',
    }
    for embedded in (False, True):
        with tempfile.TemporaryDirectory(prefix="fixture43-", dir=Path(__file__).parent) as directory:
            exe = Path(directory) / ("embedded.exe" if embedded else "external.exe")
            if embedded:
                exe.write_bytes(v2_pack(files, prefix=engine.read_bytes(), relative=False))
            else:
                shutil.copy2(engine, exe)
                exe.with_suffix(".pck").write_bytes(v2_pack(files, relative=False))
            verify(exe)
            verify_linked_start(exe)
            if not embedded:
                verify_capture_evidence(exe)
                verify_persisted_save(exe, Path(directory))


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
