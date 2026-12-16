"""Integration checks on isolated copies. Pass one or more game EXE paths."""
from pathlib import Path
import json
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from desktop_worker import DesktopWorker, json_value
from runtime_session import UnknownOperationResult


def verify_reconnect(worker, root):
    session = worker.session
    pid, identifier = session.process.pid, session.session_id
    node = worker.execute("create", {"id": root, "class": "Node2D", "name": "ReconnectFixture"})
    worker.execute("edit", {"id": node, "name": "position", "text": "7,8"})
    worker.execute("call", {"id": node, "method": "set_meta", "arguments": ["attempts", 0]})
    receive = session.receive

    def dropped_response(deadline):
        receive(deadline)  # The game responded after executing the command.
        raise ConnectionError("simulated response loss")

    session.receive = dropped_response
    try:
        worker.execute("evaluate", {"id": node,
            "expression": 'target.set_meta("attempts", target.get_meta("attempts") + 1)'})
    except UnknownOperationResult as error:
        assert error.recoverable
    else:
        raise AssertionError("A lost update response was treated as confirmed")
    finally:
        session.receive = receive

    assert session.process.poll() is None and session.peer is None
    for _ in range(6):
        if worker.execute("reconnect", {})["state"] == "connected":
            break
    else:
        raise AssertionError("The runtime did not reconnect")
    assert worker.session.session_id == identifier and session.process.pid == pid
    assert worker.execute("call", {"id": node, "method": "get_meta", "arguments": ["attempts"]}) == 1
    worker.execute("undo", {"id": node})
    assert worker.execute("get", {"id": node, "name": "position"}).value == (0, 0)
    worker.execute("delete", {"id": node})
    print("PASS reconnect: same process and session, no mutation replay, retained undo", flush=True)


def verify_patches(worker, root, legacy):
    def command(operation, **args):
        return json_value(worker.execute(operation, args))

    def create(name):
        return command("create", id=root, **{"class": "Node2D", "name": name})

    def position(node):
        return command("get", id=node, name="position")["value"]

    first, second = create("PatchFirst"), create("PatchSecond")
    rows = [command("patch_pick", id=node, name="position", after=after)
            for node, after in ((first, "3,4"), (second, "5,6"))]
    document = {"format": "godot-probe-patch", "version": 1, "operations": rows}
    initial = command("patch_preview", patch=document)
    assert [item["state"] for item in initial["reports"]] == ["ready", "ready"], initial
    assert position(first) == position(second) == [0, 0]
    command("call", id=second, method="set_name", arguments=["PatchOld"])
    replacement = create("PatchSecond")
    blocked = command("patch_apply", token=initial["token"])
    assert [item["state"] for item in blocked["reports"]] == ["skipped", "identity"], blocked
    assert position(first) == position(replacement) == [0, 0]

    checked = command("patch_preview", patch=document)
    command("edit", id=replacement, name="position", text="9,9")
    blocked = command("patch_apply", token=checked["token"])
    assert [item["state"] for item in blocked["reports"]] == ["skipped", "conflict"], blocked
    assert position(first) == [0, 0] and position(replacement) == [9, 9]
    command("undo")
    checked = command("patch_preview", patch=document)
    applied = command("patch_apply", token=checked["token"])
    assert applied["undoable"] == 2 and [item["state"] for item in applied["reports"]] == ["applied", "applied"], applied
    assert position(first) == [3, 4] and position(replacement) == [5, 6]
    same = command("patch_preview", patch=document)
    assert same["token"] is None and [item["state"] for item in same["reports"]] == ["same", "same"]

    command("edit", id=first, name="position", text="8,8")
    try:
        command("patch_undo")
    except ValueError:
        pass
    else:
        raise AssertionError("Grouped Undo skipped a newer edit")
    command("undo")
    restored = command("patch_undo")
    assert restored["restored"] == 2 and position(first) == position(replacement) == [0, 0], restored
    side_effect, next_row = create("PatchSetterEffect"), create("PatchEffectTarget")
    last = create("PatchLast")
    # Touch the second target from the first row's setter, after a successful preflight.
    source = (
        'extends Node2D\nvar counter: int = 0 setget set_counter\n'
        'func set_counter(value):\n	counter = value\n'
        '	if value != 0: get_parent().get_node("PatchEffectTarget").position = Vector2(9, 9)\n'
        if legacy else
        'extends Node2D\nvar counter: int = 0:\n'
        '	set(value):\n		counter = value\n'
        '		if value != 0: get_parent().get_node("PatchEffectTarget").position = Vector2(9, 9)\n'
    )
    install = (
        'var script = GDScript.new()\nscript.source_code = ' + json.dumps(source) +
        '\nvar result = script.reload()\nif result == OK: target.set_script(script)\nreturn result'
    )
    result = command("exec", id=side_effect, code=install)
    assert result["success"] and result["value"] == 0, result
    document["operations"] = [
        command("patch_pick", id=side_effect, name="counter", after="1"),
        command("patch_pick", id=next_row, name="position", after="10,11"),
        command("patch_pick", id=last, name="position", after="12,13"),
    ]
    preflight = command("patch_preview", patch=document)
    assert preflight["token"], preflight
    partial = command("patch_apply", token=preflight["token"])
    assert [row["state"] for row in partial["reports"]] == ["applied", "conflict", "skipped"], partial
    assert position(next_row) == [9, 9] and position(last) == [0, 0]
    assert command("patch_undo")["restored"] == 1
    assert command("get", id=side_effect, name="counter") == 0 and position(next_row) == [9, 9]
    for node in (first, second, replacement, side_effect, next_row, last):
        command("delete", id=node)
    print("PASS property patches: dry run, replaced target, late conflict, partial commit, batch apply, grouped undo", flush=True)


def verify_signals(worker, root, legacy):
    def command(operation, **args):
        return json_value(worker.execute(operation, args))

    source = command("create", id=root, **{"class": "Node", "name": "SignalSource"})
    sink = command("create", id=root, **{"class": "Node", "name": "SignalSink"})
    connect_node = (
        'target.connect("probe", sink, "set_meta", ["handled", 42], 4)'
        if legacy else 'target.connect("probe", Callable(sink, "set_meta").bind("handled", 42), 4)'
    )
    connect_object = (
        'target.connect("probe_object", helper, "set_meta", ["handled", 1])'
        if legacy else 'target.connect("probe_object", Callable(helper, "set_meta").bind("handled", 1))'
    )
    helper_type = "Reference" if legacy else "RefCounted"
    code = (
        'var sink = root.get_node("SignalSink")\n'
        'target.add_user_signal("probe")\n'
        'target.add_user_signal("probe_object")\n'
        'target.add_user_signal("typed_probe", [{"name": "value", "type": TYPE_INT}])\n'
        f'var helper = {helper_type}.new()\n'
        'target.set_meta("helper", helper)\n'
        f'{connect_object}\nreturn {connect_node}'
    )
    result = command("exec", id=source, code=code)
    assert result["success"] and result["value"] == 0, result

    outbound = command("signals", id=source)
    node_link = next(edge for edge in outbound["outgoing"] if edge["name"] == "probe")
    assert node_link["peer"] == {"id": sink, "label": "/root/SignalSink", "node": True}, node_link
    assert node_link["method"] == "set_meta" and node_link["flags"] == 4 and node_link["bound"] == 2
    signature = next(entry for entry in outbound["definitions"] if entry["name"] == "typed_probe")
    assert signature["arguments"] == ["value"] and signature["argument_count"] == 1
    object_link = next(edge for edge in outbound["outgoing"] if edge["name"] == "probe_object")
    object_id = object_link["peer"]["id"]
    assert object_id and not object_link["peer"]["node"]
    assert command("signals", id=object_id)["incoming"][0]["peer"]["id"] == source

    inbound = command("signals", id=sink)
    node_link = next(edge for edge in inbound["incoming"] if edge["name"] == "probe")
    assert node_link["peer"]["id"] == source and node_link["method"] == "set_meta"
    assert node_link["flags"] == (None if legacy else 4)
    assert command("call", id=sink, method="has_meta", arguments=["handled"]) is False
    command("call", id=source, method="set_block_signals", arguments=[True])
    assert command("signals", id=source)["blocked"] is True
    command("call", id=source, method="set_block_signals", arguments=[False])
    fired = command("exec", id=source, code='target.emit_signal("probe")\nreturn true')
    assert fired["success"] and command("call", id=sink, method="get_meta", arguments=["handled"]) == 42
    assert all(edge["name"] != "probe" for edge in command("signals", id=sink)["incoming"])
    command("delete", id=source)
    command("delete", id=sink)
    print(f"PASS signal inspector ({'Godot 3' if legacy else 'Godot 4'}): connections, signatures, flags, one-shot, and Object references", flush=True)


def verify_timeline(worker, root, legacy):
    def command(operation, **args):
        return json_value(worker.execute(operation, args))

    assert command("trace_start")
    transient = command("exec", id=root, code=(
        'var n = Node.new()\nn.name = "Transient"\nroot.add_child(n)\n'
        'n.name = "RenamedTransient"\nn.free()\nreturn true'
    ))
    assert transient["success"], transient
    node = command("create", id=root, **{"class": "Node2D", "name": "TimelineProbe"})
    field = {"id": node, "name": "position", "watch": True}
    command("get", **field)
    command("get", **field)
    command("edit", id=node, name="position", text="3,4")
    command("get", **field)
    restored = command("exec", id=node, code="target.position = Vector2.ZERO\nreturn true")
    assert restored["success"], restored
    command("get", **field)
    command("pause", paused=True)
    command("pause", paused=False)

    page = command("trace_read", cursor=0)
    assert page["dropped"] == 0
    assert [event["seq"] for event in page["events"]] == list(range(1, page["cursor"] + 1))
    brief = [event for event in page["events"] if "Transient" in event["title"]]
    assert [event["kind"] for event in brief] == ["enter", "rename", "exit"], brief
    assert len({event["id"] for event in brief}) == 1
    watches = [event for event in page["events"] if event["kind"] == "watch"]
    assert len(watches) == 2 and watches[0]["after"] == watches[1]["before"], watches
    overwrite = next(event for event in page["events"] if event["kind"] == "overwrite")
    assert "復帰" in overwrite["title"] and overwrite["after"] == watches[0]["after"], overwrite
    assert any(event["kind"] == "operation" and "position" in event["title"] for event in page["events"])
    assert {"停止", "再開"} <= {event["title"] for event in page["events"] if event["kind"] == "pause"}

    transient = command("create", id=root, **{"class": "Node", "name": "StopProbe"})
    rule = command("stop_add", id=transient, kind="missing", code="", scope="target", hold_ms=0)
    command("delete", id=transient)
    cursor = page["cursor"]
    deadline = time.monotonic() + 5
    conditions = []
    while time.monotonic() < deadline and not conditions:
        page = command("trace_read", cursor=cursor)
        conditions = [event for event in page["events"] if event["kind"] == "condition"]
    assert conditions and conditions[0]["after"] == "#" + str(rule), page
    assert "StopProbe" in conditions[0]["title"]
    command("pause", paused=False)

    burst = command("exec", id=root, code=(
        'for i in range(300):\n    var n = Node.new()\n    root.add_child(n)\n    n.free()\nreturn true'
    ))
    assert burst["success"], burst
    stopped = command("trace_stop", cursor=page["cursor"])
    assert len(stopped["events"]) == 512 and stopped["dropped"] > 0
    assert stopped["events"][0]["seq"] == page["cursor"] + stopped["dropped"] + 1
    command("delete", id=node)
    assert not command("trace_read", cursor=stopped["cursor"])["events"]
    print(f"PASS timeline ({'Godot 3' if legacy else 'Godot 4'}): transient lifecycle, watch transitions, edit, overwrite, condition, pause, overflow, stop", flush=True)


def verify(game):
    worker = DesktopWorker()
    try:
        launch = worker.execute("launch", {"path": str(game), "extra_args": ["--headless"]})
        user_directory = Path(worker.session.request("user_data_dir", []))
        assert user_directory.resolve().is_relative_to(worker.session.copy_directory), "user:// escaped the session"
        legacy = launch["version"].startswith("3.")
        spatial_class = "Node2D" if legacy else "Node3D"
        rows = worker.execute("snapshot", {})
        assert all(isinstance(row[2], str) for row in json_value(rows)), "Tree names must be JSON strings"
        entries = worker.execute("inspect_batch", {"ids": [row[0] for row in rows[:8]]})
        assert entries and entries[0] == worker.execute("inspect", {"id": rows[0][0]}), "Batched inspection mismatch"
        parent = next(row[0] for row in rows if row[6])
        state = json_value(worker.execute("state", {}))
        worker.execute("pause", {"paused": True})
        assert json_value(worker.execute("state", {}))["paused"] is True
        worker.execute("time_scale", {"value": 0.5})
        assert json_value(worker.execute("state", {}))["time_scale"] == 0.5
        node = worker.execute("create", {"id": parent, "class": spatial_class, "name": "CompatibilityTest"})
        worker.execute("edit", {"id": node, "name": "name", "text": "名前変更済み"})
        assert str(worker.execute("get", {"id": node, "name": "name"})) == "名前変更済み"
        worker.execute("call", {"id": node, "method": "set_meta", "arguments": ["method_test", 123]})
        assert worker.execute("call", {"id": node, "method": "get_meta", "arguments": ["method_test"]}) == 123
        original = worker.execute("get", {"id": node, "name": "transform"})
        worker.execute("edit", {"id": node, "name": "transform", "text": "1,0,0,1,3,4" if legacy else "1,0,0,0,1,0,0,0,1,3,4,5"})
        assert worker.execute("get", {"id": node, "name": "transform"}).value[-(2 if legacy else 3):] == ((3, 4) if legacy else (3, 4, 5))
        worker.execute("undo", {"id": node})
        assert worker.execute("get", {"id": node, "name": "transform"}) == original
        other = worker.execute("create", {"id": node, "class": spatial_class, "name": "ClipboardTarget"})
        field = {"id": other, "name": "transform"}
        worker.execute("clipboard_copy", {"id": node, "name": "transform"})
        worker.execute("edit", {**field, "text": "1,0,0,1,7,8" if legacy else "1,0,0,0,1,0,0,0,1,7,8,9"})
        changed = worker.execute("get", field)
        worker.execute("clipboard_paste", field)
        assert worker.execute("get", field) == original
        worker.execute("undo", {"id": other})
        assert worker.execute("get", field) == changed
        for invalid in ({"id": other, "name": "visible"}, field):
            if invalid is field:
                worker.execute("clipboard_clear", {})
            try:
                worker.execute("clipboard_paste", invalid)
            except ValueError:
                pass
            else:
                raise AssertionError("Clipboard accepted an incompatible or missing value")
        animation = worker.execute("create", {"id": node, "class": "AnimationPlayer", "name": "PathTest"})
        path_before = worker.execute("get", {"id": animation, "name": "root_node"})
        worker.execute("edit", {"id": animation, "name": "root_node", "text": "."})
        assert str(worker.execute("get", {"id": animation, "name": "root_node"})) == "."
        worker.execute("undo", {"id": animation})
        assert worker.execute("get", {"id": animation, "name": "root_node"}) == path_before
        result = json_value(worker.execute("evaluate", {"id": node, "expression": "target.get_class()"}))
        assert result["value"] == spatial_class
        executed = json_value(worker.execute("exec", {"id": node, "code": 'var total = 0\nfor i in range(5):\n    if i % 2 == 0:\n        total += i\ncontext["total"] = total\ntarget.set_meta("exec_total", total)\nprint("EXEC_TEST ", total)\nreturn total'}))
        assert executed["success"] and executed["value"] == 6, executed
        assert executed["output_complete"] and any("EXEC_TEST 6" in line for line in executed["output"]), executed
        assert json_value(worker.execute("exec", {"id": node, "code": 'return context["total"]'}))["value"] == 6
        assert json_value(worker.execute("state", {}))["paused"] is True
        invalid = json_value(worker.execute("exec", {"id": node, "code": "var broken =\nreturn broken"}))
        assert not invalid["success"] and invalid["message"], invalid
        failed = json_value(worker.execute("exec", {"id": node, "code": 'var values = []\nreturn values[5]'}))
        assert not failed["success"] and failed["message"], failed
        assert json_value(worker.execute("exec", {"id": node, "code": "return 7"}))["value"] == 7
        # Collections exercise non-string keys, nested packed arrays, conflict rejection and undo.
        fixture_code = 'target.set_meta("collection_fixture", {42: {"nested": PackedInt32Array([3, 4])}, "array": [1, "two"]})\nreturn true'
        created = json_value(worker.execute("exec", {"id": node, "code": fixture_code.replace("PackedInt32Array", "PoolIntArray") if legacy else fixture_code}))
        assert created["success"], created
        collection_args = {"id": node, "name": "metadata/collection_fixture", "path": []}
        if legacy:
            collection_args["name"] = "__meta__"
            metadata = json_value(worker.execute("collection", collection_args))
            collection_args["path"] = [next(entry["token"] for entry in metadata["entries"] if entry["key"] == '"collection_fixture"')]
        top = json_value(worker.execute("collection", collection_args))
        key = next(entry["token"] for entry in top["entries"] if entry["key"] == "42")
        prefix = collection_args["path"]
        nested = json_value(worker.execute("collection", {**collection_args, "path": prefix + [key]}))
        inner = nested["entries"][0]["token"]
        packed = json_value(worker.execute("collection", {**collection_args, "path": prefix + [key, inner]}))
        assert packed["entries"][0]["text"] == "3", packed
        edit_args = {**collection_args, "path": prefix + [key, inner, 0], "before": "3", "text": "9"}
        assert worker.execute("collection_edit", edit_args) is True
        assert json_value(worker.execute("evaluate", {"id": node, "expression": 'target.get_meta("collection_fixture")[42]["nested"][0]'}))["value"] == 9
        try:
            worker.execute("collection_edit", edit_args)
            raise AssertionError("Stale collection edit was accepted")
        except ValueError:
            pass
        assert worker.execute("collection_undo", {"id": node}) is True
        assert json_value(worker.execute("evaluate", {"id": node, "expression": 'target.get_meta("collection_fixture")[42]["nested"][0]'}))["value"] == 3
        cycle = json_value(worker.execute("exec", {"id": node, "code": 'var cycle = []\ncycle.append(cycle)\ntarget.set_meta("cycle_fixture", cycle)\nreturn true'}))
        assert cycle["success"], cycle
        assert worker.execute("inspect", {"id": node})
        cycle_name = "__meta__" if legacy else "metadata/cycle_fixture"
        assert isinstance(worker.execute("get", {"id": node, "name": cycle_name}), str)
        worker.execute("capture", {"slot": "A"})
        worker.execute("exec", {"id": node, "code": 'target.get_meta("cycle_fixture").clear()\ntarget.remove_meta("cycle_fixture")\nreturn true'})
        worker.execute("capture", {"slot": "A"})
        worker.execute("edit", {"id": node, "name": "visible", "text": "false"})
        captured = worker.execute("capture", {"slot": "B"})
        assert captured["nodes"] == len(worker.captures["B"]["nodes"])
        if len(rows) > 512:
            assert captured["nodes"] > 512, "Scene capture skipped nodes beyond the former cap"
        diff = worker.execute("capture_diff", {})
        assert any(change["id"] == node and change["property"] == "visible" for change in diff["changes"]), diff
        worker.execute("edit", {"id": node, "name": "visible", "text": "true"})
        rule = worker.execute("stop_add", {"id": node, "kind": "expression", "code": 'target.get("visible") == false'})
        worker.execute("pause", {"paused": False})
        worker.execute("edit", {"id": node, "name": "visible", "text": "false"})
        for _ in range(60):
            stop = json_value(worker.execute("stop_status", {}))
            if stop["events"]: break
            time.sleep(0.02)
        assert stop["events"][-1]["rule"] == rule, stop
        assert json_value(worker.execute("state", {}))["paused"] is True
        assert any(change["id"] == node and change["property"] == "visible" for change in worker.execute("capture_diff", {"stop": True})["changes"])
        worker.execute("stop_remove", {"key": rule})
        worker.execute("edit", {"id": node, "name": "visible", "text": "true"})
        assert worker.execute("highlight", {"id": node}) is True
        assert worker.execute("highlight", {"id": "0"}) is True
        assert worker.execute("pause_key", {"key": "F6"}) == "F6"
        assert json_value(worker.execute("state", {}))["pause_key"] == "F6"
        worker.execute("pause_key", {"key": "F8"})
        shortcut_code = 'var bridge = root.get_node("GodotProbeRuntime")\nvar event = InputEventKey.new()\nevent.keycode = KEY_F8\nevent.pressed = true\nbridge._input(event)\nvar first = root.get_tree().paused\nevent.echo = true\nbridge._input(event)\nvar repeated = root.get_tree().paused\nevent.echo = false\nevent.pressed = false\nbridge._input(event)\nevent.pressed = true\nbridge._input(event)\nreturn [first, repeated, root.get_tree().paused]'
        shortcut = json_value(worker.execute("exec", {"id": node, "code": shortcut_code.replace("keycode", "scancode") if legacy else shortcut_code}))
        assert shortcut["success"] and shortcut["value"] == [False, False, True], shortcut
        result = json_value(worker.execute("evaluate", {"id": node, "expression": 'target.set_meta("explorer_test", 42)'}))
        assert json_value(worker.execute("evaluate", {"id": node, "expression": 'target.get_meta("explorer_test")'}))["value"] == 42
        assert json_value(worker.execute("evaluate", {"id": node, "expression": '{"error": "legitimate value"}'}))["value"]["error"] == "legitimate value"
        try:
            worker.execute("evaluate", {"id": node, "expression": "target.("})
            raise AssertionError("Invalid expression was accepted")
        except ValueError:
            pass
        assert worker.execute("snapshot", {}), "Parse errors must not break the connection"
        singletons = json_value(worker.execute("singletons", {}))
        engine = next(item for item in singletons if item[0] == "Engine")
        assert worker.execute("inspect", {"id": engine[1]})
        assert isinstance(worker.execute("logs", {}), list)
        # Verify the click candidate pipeline without delivering real input
        # to game UI in the headless integration test.
        runtime = next(row[0] for row in rows if row[2] == "GodotProbeRuntime")
        root = rows[0][0]
        control = worker.execute("create", {"id": root, "class": "Control", "name": "ExplorerPickFixture"})
        worker.execute("evaluate", {"id": control, "expression": "target.set_size(Vector2(100, 100))"})
        worker.execute("pick_arm", {"armed": True})
        worker.execute("evaluate", {"id": runtime, "expression": 'target._queue_pick(Vector2(20, 20))'})
        for _ in range(100):
            picked = json_value(worker.execute("pick_status", {}))
            if picked["ready"]:
                break
            time.sleep(0.02)
        assert picked["ready"], "Click selection did not finish"
        assert any(hit["id"] == str(control) for hit in picked["hits"]), picked
        assert worker.execute("highlight", {"id": control}) is True
        # Give the frame-driven overlay time to create its geometry.
        for _ in range(3): worker.execute("state", {})
        overlay = json_value(worker.execute("evaluate", {"id": runtime, "expression": 'target.highlight_lines.points.size()'}))
        assert overlay["value"] == 5, overlay
        try:
            worker.execute("highlight", {"id": root})
            raise AssertionError("Unsupported highlight target was accepted")
        except ValueError:
            pass
        assert json_value(worker.execute("evaluate", {"id": runtime, "expression": 'str(target.highlight_id)'}))["value"] == control
        assert worker.execute("highlight", {"id": "0"}) is True
        worker.execute("pick_arm", {"armed": False})
        assert not json_value(worker.execute("pick_status", {}))["armed"]
        worker.execute("delete", {"id": control})
        parent_path = json_value(worker.execute("evaluate", {"id": parent, "expression": "str(target.get_path())"}))["value"]
        destination = json_value(worker.execute("evaluate", {"id": node, "expression": "str(target.get_path())"}))["value"]
        worker.execute("reparent", {"id": animation, "path": parent_path})
        assert json_value(worker.execute("evaluate", {"id": animation, "expression": "str(target.get_parent().get_path())"}))["value"] == parent_path
        worker.execute("reparent", {"id": animation, "path": destination})
        try:
            worker.execute("reparent", {"id": node, "path": destination + "/PathTest"})
            raise AssertionError("Cyclic reparent was accepted")
        except ValueError:
            pass
        before = worker.execute("get", {"id": node, "name": "visible" if legacy else "process_mode"})
        worker.execute("toggle", {"id": node})
        assert worker.execute("get", {"id": node, "name": "visible" if legacy else "process_mode"}) == (False if legacy else 4)
        worker.execute("toggle", {"id": node})
        assert worker.execute("get", {"id": node, "name": "visible" if legacy else "process_mode"}) == before
        worker.execute("time_scale", {"value": state["time_scale"]})
        worker.execute("pause", {"paused": state["paused"]})
        verify_reconnect(worker, root)
        verify_patches(worker, root, legacy)
        verify_signals(worker, root, legacy)
        verify_timeline(worker, root, legacy)
        print(f"PASS {game.name}: {launch['version']}, {len(rows)} nodes, editing/Undo/toggle/pause/speed/console/singletons/reparent/logs/collections/conflict/snapshot/conditional-pause/highlight", flush=True)
    except Exception:
        if worker.session:
            print("ENGINE LOG:", "\n".join(worker.session.output), flush=True)
        raise
    finally:
        if worker.session:
            session = worker.session
            directory = session.copy_directory
            worker.close()
            assert session.process.poll() is not None, "Isolated game is still running"
            assert directory is None or not directory.exists(), "Session copy was not removed"


if __name__ == "__main__":
    for argument in sys.argv[1:]:
        verify(Path(argument).resolve())
