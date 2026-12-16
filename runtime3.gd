extends Node
# Godot 3 adapter: use the engine-native API and Variant layout

var stream = StreamPeerTCP.new()
var packets = PacketPeerStream.new()
var disabled_nodes = {}
var pick_armed = false
var pick_pending = false
var pick_position = Vector2.ZERO
var pick_result = {"armed": false, "ready": false, "hits": []}
var pause_key = KEY_F8
var pause_key_down = false
var console_context = {}
var console_last_result
var stop_rules = {}
var stop_serial = 0
var stop_events = []
var stop_records = {}
var latest_capture = {}
var bridge_ready = false
var runtime_port: int = 0
var runtime_token: String = ""
var runtime_retry_at: int = 0
var last_sequence = 0
var request_count = 0
var last_request_us = 0
var max_request_us = 0
var audio_preview: AudioStreamPlayer
var collection_keys = {}
var collection_serial = 0
var collection_undo = []
var highlight_id = 0
var highlight_layer: CanvasLayer
var highlight_lines: Line2D

const TRACE_CAPACITY = 512
# Godot 3.4 predates the GDScript global for the method table's vararg bit.
const METHOD_VARARG_BIT = 128
var trace_active: bool = false
var trace_origin: int = 0
var trace_sequence: int = 0
var trace_paused: bool = false
var trace_events: Array = []
var trace_watches: Dictionary = {}
var trace_edits: Dictionary = {}


func _trace_event(kind: String, id: String, title: String, before: String = "", after: String = ""):
	if not trace_active: return
	trace_sequence += 1
	trace_events[(trace_sequence - 1) % TRACE_CAPACITY] = {
		"seq": trace_sequence, "ms": OS.get_ticks_msec() - trace_origin, "kind": kind, "id": id,
		"title": title.left(256), "before": before.left(256), "after": after.left(256)}

func _trace_pause():
	if trace_active and trace_paused != get_tree().paused:
		trace_paused = get_tree().paused
		_trace_event("pause", "", "停止" if trace_paused else "再開")

func _trace_node(node: Node, kind: String):
	if node == self: return
	var label: String = str(node.get_path()) if node.is_inside_tree() else str(node.name)
	_trace_event(kind, str(node.get_instance_id()), label, "", node.get_class())

func _trace_track_edit(target: Object, field: String, value):
	var id: String = str(target.get_instance_id())
	var key: String = id + ":" + field
	if not trace_watches.has(key): return
	var previous: Array = trace_watches[key]
	var current: String = _capture_key(value, {"items": 256, "bytes": 4096})
	var preview: String = _capture_text(value).left(256)
	if current != "" and previous[0] != "" and current != previous[0]:
		trace_edits[key] = {"last_observed": previous[0], "applied": current, "until": OS.get_ticks_msec() + 2000}
		_trace_event("watch", id, _capture_path(target) + " · " + field, previous[1], preview)
	else:
		trace_edits.erase(key)
	trace_watches[key] = [current, preview]

func _trace_watch(target: Object, field: String, value):
	var id: String = str(target.get_instance_id())
	var key: String = id + ":" + field
	var evidence: String = _capture_key(value, {"items": 256, "bytes": 4096})
	var label: String = _capture_path(target) + " · " + field
	var preview: String = _capture_text(value).left(256)
	if not trace_watches.has(key):
		if trace_watches.size() >= 256:
			var expired: String = trace_watches.keys()[0]
			trace_watches.erase(expired)
			trace_edits.erase(expired)
		_trace_event("watch", id, label, "", preview)
	else:
		var previous: Array = trace_watches[key]
		var edit: Dictionary = trace_edits.get(key, {})
		var changed: bool = (evidence != "" and previous[0] != "" and evidence != previous[0]) or preview != previous[1]
		if changed and not edit.empty() and edit.until >= OS.get_ticks_msec() and evidence != "" and evidence != edit.applied:
			label += " · 編集前の観測値に復帰" if evidence == edit.last_observed else " · 編集後に別の値を観測"
			_trace_event("overwrite", id, label, previous[1], preview)
		elif changed:
			_trace_event("watch", id, label, previous[1], preview)
		if changed or (not edit.empty() and edit.until < OS.get_ticks_msec()): trace_edits.erase(key)
	trace_watches[key] = [evidence, preview]

func _trace_page(cursor: int) -> Dictionary:
	var events: Array = []
	var first: int = max(1, trace_sequence - TRACE_CAPACITY + 1)
	for seq in range(max(first, cursor + 1), trace_sequence + 1):
		events.append(trace_events[(seq - 1) % TRACE_CAPACITY])
	return {"events": events, "cursor": trace_sequence, "dropped": max(0, first - cursor - 1)}

func _trace_enter(node: Node):
	_trace_node(node, "enter")

func _trace_exit(node: Node):
	_trace_node(node, "exit")

func _trace_rename(node: Node):
	_trace_node(node, "rename")

func _pause_shortcut(down: bool):
	if down and not pause_key_down:
		get_tree().paused = not get_tree().paused
	pause_key_down = down

func _input(event):
	if pause_key != 0 and event is InputEventKey and (event.scancode == pause_key or event.physical_scancode == pause_key):
		if not event.echo:
			_pause_shortcut(event.pressed)
		get_viewport().set_input_as_handled()
		return
	if not pick_armed:
		return
	if event is InputEventKey and event.pressed and event.scancode == KEY_ESCAPE:
		pick_armed = false
		pick_result = {"armed": false, "ready": true, "hits": []}
	elif event is InputEventMouseButton and event.pressed and event.button_index == BUTTON_LEFT:
		_queue_pick(event.position)
		# Observe only: game input is intentionally not consumed

func _queue_pick(point: Vector2):
	if pick_armed:
		pick_position = point
		pick_pending = true
		pick_armed = false

func _physics_process(_delta):
	if not pick_pending:
		return
	pick_pending = false
	var hits = []
	var viewport = get_viewport()
	_pick_canvas(get_tree().root, pick_position, hits)
	var point = viewport.get_canvas_transform().affine_inverse().xform(pick_position)
	for hit in viewport.get_world_2d().direct_space_state.intersect_point(point, 32, [], 2147483647, true, true):
		_pick_add(hit.collider, "2D collision", hits)
	var camera = viewport.get_camera()
	if is_instance_valid(camera):
		var origin = camera.project_ray_origin(pick_position)
		var hit = viewport.get_world().direct_space_state.intersect_ray(origin, origin + camera.project_ray_normal(pick_position) * camera.far, [], 2147483647, true, true)
		if not hit.empty(): _pick_add(hit.collider, "3D collision", hits)
	pick_result = {"armed": false, "ready": true, "hits": hits}

func _pick_add(node, kind: String, hits: Array):
	if not is_instance_valid(node) or not node is Node or hits.size() >= 64:
		return
	var id = str(node.get_instance_id())
	for hit in hits:
		if hit.id == id:
			return
	hits.append({"id": id, "name": str(node.name), "path": str(node.get_path()), "kind": kind})

func _pick_canvas(node: Node, point: Vector2, hits: Array):
	if node is Viewport and node != get_viewport():
		return
	if node is CanvasItem and node.is_visible_in_tree():
		var transform: Transform2D = node.get_global_transform_with_canvas()
		if not is_zero_approx(transform.x.cross(transform.y)):
			var local = transform.affine_inverse().xform(point)
			if node is Control and Rect2(Vector2.ZERO, node.rect_size).has_point(local):
				_pick_add(node, "UI bounds", hits)
			elif node is Sprite and node.get_rect().has_point(local):
				_pick_add(node, "Sprite bounds", hits)
	for child in node.get_children():
		_pick_canvas(child, point, hits)

func _ready():
	pause_mode = Node.PAUSE_MODE_PROCESS
	runtime_port = int(OS.get_environment("GODOTPROBE_PORT"))
	runtime_token = OS.get_environment("GODOTPROBE_TOKEN")
	if runtime_port <= 0 or runtime_port > 65535 or runtime_token.length() != 32:
		runtime_port = 0
		set_process(false)
		set_physics_process(false)
		set_process_input(false)

func _connect_runtime():
	bridge_ready = false
	stream.disconnect_from_host()
	stream = StreamPeerTCP.new()
	packets = PacketPeerStream.new()
	packets.stream_peer = stream
	packets.output_buffer_max_size = 8388608
	packets.input_buffer_max_size = 8388608
	stream.connect_to_host("127.0.0.1", runtime_port)

func _runtime_version() -> String:
	var info: Dictionary = Engine.get_version_info()
	return "%d.%d.%d.%s.%s.%s" % [info.major, info.minor, info.patch, info.status, info.get("build", ""), str(info.get("hash", "")).left(9)]

func _send_runtime(value) -> bool:
	if packets.put_var(value, false) == OK:
		return true
	bridge_ready = false
	stream.disconnect_from_host()
	return false

func _runtime_link_ready() -> bool:
	stream.get_available_bytes()
	var connection: int = stream.get_status()
	if connection != StreamPeerTCP.STATUS_CONNECTED:
		bridge_ready = false
		var now: int = OS.get_ticks_msec()
		if now >= runtime_retry_at:
			runtime_retry_at = now + 500
			_connect_runtime()
		return false
	if not bridge_ready:
		bridge_ready = _send_runtime([runtime_token, OS.get_user_data_dir(), 4, OS.get_process_id()])
	return bridge_ready

func _process(_delta):
	if runtime_port == 0: return false
	_tick_rules()
	_trace_pause()
	_update_highlight()
	if pause_key != 0:
		_pause_shortcut(OS.is_window_focused() and Input.is_physical_key_pressed(pause_key))
	if not _runtime_link_ready(): return false
	var deadline = OS.get_ticks_usec() + 2000
	for _index in range(min(packets.get_available_packet_count(), 16)):
		var request = packets.get_var(false)
		if not request is Array or request.size() != 3: continue
		var sequence: int = int(request[0])
		if sequence <= last_sequence:
			if not _send_runtime([sequence, {"error": "Duplicate or outdated request", "code": "stale_request"}]): break
			continue
		last_sequence = sequence
		var start = OS.get_ticks_usec()
		var result = _request(request[1], request[2])
		if trace_active:
			_trace_pause()
			if request[1] in ["edit_value", "undo_value", "call", "exec", "evaluate", "toggle", "reparent", "collection_edit", "collection_undo", "time_scale"]:
				var command: String = request[1]
				var arguments: Array = request[2]
				var target_id: String = str(arguments[0]) if command != "time_scale" else ""
				var label: String = command
				if command in ["edit_value", "undo_value", "call"] and arguments.size() > 1:
					label += " · " + str(arguments[1])
				var outcome: String = "応答あり"
				if result is Dictionary and (result.has("error") or result.get("success", true) == false):
					outcome = "エラー"
				elif command in ["edit_value", "undo_value"] and result is Array:
					outcome = _capture_text(result[0])
				_trace_event("operation", target_id, label, "", outcome)
		if not _send_runtime([sequence, result]): break
		if request[1] != "runtime_metrics":
			last_request_us = OS.get_ticks_usec() - start
			request_count += 1
			if last_request_us > max_request_us: max_request_us = last_request_us
		if OS.get_ticks_usec() >= deadline: break
	return false

func _request(command: String, args: Array):
	if command == "pane_mouse_refocus":
		var mode := Input.get_mouse_mode()
		if mode >= Input.MOUSE_MODE_CAPTURED:
			Input.set_mouse_mode(Input.MOUSE_MODE_VISIBLE)
			Input.set_mouse_mode(mode)
		return true
	if command == "trace_start":
		trace_events.resize(TRACE_CAPACITY)
		trace_sequence = 0
		trace_watches.clear()
		trace_edits.clear()
		trace_origin = OS.get_ticks_msec()
		trace_paused = get_tree().paused
		if not trace_active:
			get_tree().connect("node_added", self, "_trace_enter")
			get_tree().connect("node_removed", self, "_trace_exit")
			get_tree().connect("node_renamed", self, "_trace_rename")
		trace_active = true
		_trace_event("pause", "", "開始時は停止中" if trace_paused else "開始時は実行中")
		return true
	if command == "trace_stop":
		if trace_active:
			trace_active = false
			get_tree().disconnect("node_added", self, "_trace_enter")
			get_tree().disconnect("node_removed", self, "_trace_exit")
			get_tree().disconnect("node_renamed", self, "_trace_rename")
		return _trace_page(int(args[0]))
	if command == "trace_read":
		return _trace_page(int(args[0]))
	if command == "user_data_dir":
		return OS.get_user_data_dir()
	if command == "runtime_metrics":
		return {"requests": request_count, "last_us": last_request_us, "max_us": max_request_us,
			"fps": Engine.get_frames_per_second(), "frame": Engine.get_idle_frames()}
	if command == "inspect_batch":
		return _inspect_batch(args[0], args[1] if args.size() > 1 else false)
	if command == "capture_state":
		latest_capture = _capture_state()
		return _capture_info(latest_capture)
	if command == "capture_page":
		return _capture_page(latest_capture, int(args[0]))
	if command == "capture_release":
		latest_capture = {}
		return true
	if command == "stop_capture":
		if stop_events.empty(): return {}
		var key: int = int(args[1]) if args.size() > 1 else stop_events[-1].rule
		var capture: Dictionary = stop_records.get(key, {}).get(args[0], {})
		if args.size() > 2: return _capture_page(capture, int(args[2]))
		return _capture_info(capture, key)
	if command == "preview_stop":
		if is_instance_valid(audio_preview):
			audio_preview.stop()
			audio_preview.stream = null
		return true
	if command == "stop_status":
		var rules = []
		for key in stop_rules:
			var rule: Dictionary = stop_rules[key]
			rules.append({"key": key, "id": str(rule.id), "code": rule.code, "active": rule.active, "error": rule.error, "path": rule.path, "scope": rule.scope})
		return {"rules": rules, "events": stop_events}
	if command == "stop_remove":
		stop_rules.erase(int(args[0]))
		return true
	if command == "stop_add":
		if stop_rules.size() >= 16:
			return {"error": "Maximum 16 stop conditions"}
		var expression = Expression.new()
		if args[1] != "missing" and expression.parse(args[2], PoolStringArray(["target", "root"])) != OK:
			return {"error": expression.get_error_text()}
		var target = instance_from_id(int(args[0]))
		if not is_instance_valid(target): return {"error": "Target no longer exists"}
		var scope: String = args[3] if args.size() > 3 else "scene"
		stop_serial += 1
		stop_rules[stop_serial] = {"id": int(args[0]), "kind": args[1], "code": args[2], "expression": expression, "active": true, "error": "", "hold_ms": int(args[4]) if args.size() > 4 else 0, "matched_since": -1, "scope": scope, "path": _capture_path(target), "before": _capture_state(scope, target)}
		return stop_serial
	if command == "highlight":
		var requested_id = int(args[0])
		if requested_id == 0:
			highlight_id = 0
			if is_instance_valid(highlight_layer): highlight_lines.hide()
			return true
		var highlighted = instance_from_id(requested_id)
		if not is_instance_valid(highlighted) or not (highlighted is CanvasItem or highlighted is Spatial):
			return {"error": "Highlight requires CanvasItem or Spatial"}
		if highlighted.get_viewport() != get_viewport():
			return {"error": "SubViewport highlight is not supported"}
		highlight_id = requested_id
		return true
	if command == "pause_key":
		if not str(args[0]) in ["OFF", "F6", "F8", "F10"]:
			return {"error": "Unsupported pause key"}
		pause_key = 0 if args[0] == "OFF" else OS.find_scancode_from_string(args[0])
		pause_key_down = false
		return str(args[0])
	if command == "pick_arm":
		pick_armed = bool(args[0])
		pick_pending = false
		pick_result = {"armed": pick_armed, "ready": false, "hits": []}
		return pick_result
	if command == "pick_status":
		return pick_result
	if command == "singletons":
		var result = []
		for item in [["Engine", Engine], ["OS", OS], ["Input", Input], ["ProjectSettings", ProjectSettings], ["ResourceLoader", ResourceLoader], ["ResourceSaver", ResourceSaver]]:
			result.append([item[0], str(item[1].get_instance_id()), item[1].get_class()])
		for singleton_name in ["Steam", "AudioServer", "VisualServer", "Physics2DServer", "PhysicsServer", "Performance", "NavigationServer", "Navigation2DServer"]:
			if not Engine.has_singleton(singleton_name): continue
			var singleton = Engine.get_singleton(singleton_name)
			if is_instance_valid(singleton):
				result.append([str(singleton_name), str(singleton.get_instance_id()), singleton.get_class()])
		return result
	if command == "state" or command == "pause" or command == "time_scale":
		if command == "pause":
			get_tree().paused = bool(args[0])
		if command == "time_scale":
			var speed = float(args[0])
			if is_nan(speed) or is_inf(speed) or speed < 0.01 or speed > 10.0:
				return {"error": "Time scale must be between 0.01 and 10"}
			Engine.time_scale = speed
		return {"paused": get_tree().paused, "time_scale": Engine.time_scale,
			"version": _runtime_version(), "pause_key": "OFF" if pause_key == 0 else OS.get_scancode_string(pause_key)}
	if command == "snapshot":
		var result = []
		_snapshot(get_tree().root, 0, result)
		for object_id in disabled_nodes.keys():
			if not is_instance_valid(instance_from_id(object_id)):
				disabled_nodes.erase(object_id)
		return result
	if command == "patch_preview" or command == "patch_apply":
		return _patch_run(args[0], command == "patch_apply")
	if command == "tree":
		var result = []
		_walk(get_tree().root, 0, result)
		return result
	var target = instance_from_id(int(args[0])) if not args.empty() else null
	if not is_instance_valid(target):
		return {"error": "Object no longer exists"}
	if command == "resource_preview":
		return _preview_resource(target)
	if command == "collection" or command == "collection_edit":
		return _collection(target, args, command == "collection_edit")
	if command == "collection_undo":
		if collection_undo.empty(): return {"error": "No collection edits to undo"}
		var record: Dictionary = collection_undo.back()
		if not _collection_safe(target.get(record.name), [0]): return {"error": "Collection is no longer safely editable"}
		if record.id != target.get_instance_id() or var2str(target.get(record.name)) != record.after:
			return {"error": "Collection changed since edit or target differs"}
		target.set(record.name, record.before)
		if var2str(target.get(record.name)) != var2str(record.before): return {"error": "Restore rejected"}
		collection_undo.pop_back()
		return true
	if command == "exec":
		var token: String = args[2]
		var previous_errors = Engine.print_error_messages
		Engine.print_error_messages = true
		print("\n__GE_BEGIN_" + token)
		var script = GDScript.new()
		var source = "extends Reference\nvar __ge_completed = false\nfunc __ge_finish(value):\n    __ge_completed = true\n    return value\nfunc run(target, root, context):\n"
		for line in str(args[1]).replace("\r\n", "\n").split("\n"):
			var leading = 0
			while leading < line.length() and (line[leading] == " " or line[leading] == "\t"):
				leading += 1
			source += "    " + line.substr(0, leading).replace("\t", "    ") + line.substr(leading) + "\n"
		source += "    return __ge_finish(null)\n"
		source += "var __ge_lines = []\nvar __ge_truncated = false\nfunc __ge_print(values):\n    var text = \"\"\n    for value in values:\n        text += str(value)\n    if __ge_lines.size() < 200:\n        __ge_lines.append(text.left(2048))\n    else:\n        __ge_truncated = true\n    if text.length() > 2048:\n        __ge_truncated = true\n    print(text)\n"
		script.source_code = source
		var compile_error = script.reload()
		var result = {"success": false, "value": null, "message": "", "source_offset": 6}
		if compile_error != OK:
			result.message = "GDScript compile error " + str(compile_error) + " · generated line = editor line + 6"
		else:
			var instance = script.new()
			if is_instance_valid(instance):
				console_last_result = instance.run(target, get_tree().root, console_context)
				result.value = console_last_result
				result.console_output = instance.__ge_lines
				result.console_truncated = instance.__ge_truncated
				result.success = instance.__ge_completed
				if not result.success:
					result.message = "GDScript execution aborted · detailed errors may be unavailable in this build"
				elif console_last_result == null:
					result.success = false
					result["uncertain"] = true
					result.message = "null result · this build may suppress runtime errors · return a non-null value to confirm the result"
			else:
				result.message = "GDScript instance creation failed"
		print("\n__GE_END_" + token)
		Engine.print_error_messages = previous_errors
		return result
	if command == "evaluate":
		var expression = Expression.new()
		if expression.parse(args[1], PoolStringArray(["target", "root"])) != OK:
			return {"error": expression.get_error_text()}
		var result = expression.execute([target, get_tree().root], target, false)
		if expression.has_execute_failed():
			return {"error": expression.get_error_text()}
		# Wrap user dictionaries so a legitimate 'error' key isn't a protocol error
		return {"value": result}
	if command == "reparent":
		if not target is Node or target == self or target == get_tree().root:
			return {"error": "Cannot reparent this object"}
		if not str(args[1]).begins_with("/root"):
			return {"error": "Enter an absolute node path beginning with /root"}
		var parent = get_node_or_null(NodePath(args[1]))
		if not is_instance_valid(parent) or parent == self or parent == target or target.is_a_parent_of(parent):
			return {"error": "Invalid parent or cyclic hierarchy"}
		var saved_transform = target.global_transform if target is Node2D or target is Spatial else null
		target.get_parent().remove_child(target)
		parent.add_child(target)
		if saved_transform != null: target.global_transform = saved_transform
		return str(target.get_path())
	if command == "toggle":
		if not target is Node or target == self or target == get_tree().root:
			return {"error": "Cannot toggle this object"}
		var id = target.get_instance_id()
		if disabled_nodes.has(id):
			var records = disabled_nodes[id]
			for record in records:
				var member = instance_from_id(record.id)
				if not is_instance_valid(member): continue
				if member.is_processing() or member.is_physics_processing() or member.is_processing_input() or member.is_processing_unhandled_input() or member.is_processing_unhandled_key_input() or (record.has("visible") and member.visible):
					return {"error": "OFF中にゲーム側で設定が変化したため復元を停止しました"}
			for record in records:
				var node = instance_from_id(record.id)
				if not is_instance_valid(node): continue
				node.set_process(record.process)
				node.set_physics_process(record.physics)
				node.set_process_input(record.input)
				node.set_process_unhandled_input(record.unhandled)
				node.set_process_unhandled_key_input(record.key)
				if record.has("visible"): node.visible = record.visible
			disabled_nodes.erase(id)
		elif _has_visibility(target) and not target.visible:
			target.visible = true
		else:
			var records = []
			_disable_branch(target, records)
			disabled_nodes[id] = records
		return _enabled(target)
	if command == "patch_pick":
		return _patch_pick(target, args[1])
	if command == "inspect":
		return _inspect_properties(target)
	if command == "edit_value" or command == "undo_value":
		for property in target.get_property_list():
			if property.name != args[1]: continue
			if property.usage & (1 << 28):
				return {"error": "Property is read-only"}
			var original = target.get(args[1])
			var before: String = _undo_token(original)
			if command == "undo_value" and before != args[3]:
				return {"error": "ゲーム側で値が変化しているためUndoを停止しました", "code": "undo_conflict"}
			var value = _undo_value(args[2]) if command == "undo_value" else args[2]
			target.set(args[1], value)
			if not is_instance_valid(target):
				return {"error": "編集後に対象が消失しました", "code": "edit_target_lost"}
			var after = target.get(args[1])
			var readback: String = _undo_token(after)
			if command == "undo_value" and readback != args[2]:
				return {"error": "復元後の値が一致しません · 現在値を確認してください", "code": "undo_rejected"}
			if trace_active: _trace_track_edit(target, args[1], after)
			return [after, before, readback]
		return {"error": "Property no longer exists"}
	if command == "get" or command == "set":
		for property in target.get_property_list():
			if property.name == args[1]:
				if command == "set":
					if property.usage & (1 << 28):
						return {"error": "Property is read-only"}
					target.set(args[1], args[2])
				var value = target.get(args[1])
				if trace_active and command == "get" and args.size() > 2 and args[2] == true and is_instance_valid(target):
					_trace_watch(target, args[1], value)
				return _capture_text(value) if value is Array or value is Dictionary else value
		return {"error": "Property no longer exists"}
	if command == "signals":
		return _signal_snapshot(target)
	if command == "methods":
		return target.get_method_list()
	if command == "call":
		if not target.has_method(args[1]):
			return {"error": "Method does not exist"}
		for method in target.get_method_list():
			if method.name == args[1]:
				# Some 3.4 release exports advertise native methods without their signatures.
				if Engine.get_version_info().minor == 4 and method.args.empty() and ClassDB.class_has_method(target.get_class(), method.name):
					break
				var minimum: int = method.args.size() - method.default_args.size()
				if args[2].size() < minimum or (not (method.flags & METHOD_VARARG_BIT) and args[2].size() > method.args.size()):
					return {"error": "Argument count does not match the method"}
				break
		return target.callv(args[1], args[2])
	if command == "create":
		if not target is Node or not ClassDB.can_instance(args[1]):
			return {"error": "Invalid parent or class"}
		var child = ClassDB.instance(args[1])
		if not child is Node:
			if child is Object and not child is Reference:
				child.free()
			return {"error": "Class must inherit Node"}
		child.name = args[2]
		target.add_child(child)
		return child.get_instance_id()
	if command == "delete":
		if not target is Node or target == self or target == get_tree().root:
			return {"error": "Cannot remove this object"}
		target.queue_free()
		return true
	return {"error": "Unknown command"}

func _walk(node: Node, parent_id: int, result: Array):
	result.append([node.get_instance_id(), parent_id, node.name, node.get_class(), node.filename])
	for child in node.get_children():
		_walk(child, node.get_instance_id(), result)

func _has_visibility(node: Node) -> bool:
	return node is CanvasItem or node is Spatial

func _enabled(node: Node) -> bool:
	return not disabled_nodes.has(node.get_instance_id()) and (not _has_visibility(node) or node.get("visible"))

func _snapshot(node: Node, parent_id: int, result: Array):
	if node == highlight_layer or node == audio_preview:
		return
	result.append([str(node.get_instance_id()), str(parent_id), str(node.name), node.get_class(),
		node.filename, _enabled(node), node != self and node != get_tree().root,
		node.can_process(), node.is_visible_in_tree() if node is CanvasItem or node is Spatial else null])
	for child in node.get_children():
		_snapshot(child, node.get_instance_id(), result)

func _patch_scene(target: Node) -> String:
	var node := target
	while is_instance_valid(node):
		if not str(node.filename).empty(): return str(node.filename)
		node = node.get_parent()
	return ""

func _patch_property(target: Object, name: String) -> Dictionary:
	for property in target.get_property_list():
		if property.name == name and not (int(property.usage) & 896):
			return property
	return {}

func _patch_pick(target: Object, name: String):
	if not target is Node or target == self or target == get_tree().root or not target.is_inside_tree():
		return {"error": "ツリー内のノードを選択してください"}
	var field := _patch_property(target, name)
	if field.empty(): return {"error": "編集可能なプロパティがありません"}
	var actual = target.get(name)
	if typeof(actual) != int(field.type):
		return {"error": "現在値と宣言されたプロパティ型が一致しません"}
	return [str(target.get_path()), target.get_class(), _patch_scene(target), field.type, field.usage, actual]

func _patch_check(row: Dictionary, keep_value: bool = false) -> Dictionary:
	var target := get_tree().root.get_node_or_null(NodePath(row.path))
	if not is_instance_valid(target) or str(target.get_path()) != row.path:
		return {"state": "missing"}
	var id := str(target.get_instance_id())
	if (not row.id.empty() and row.id != id) or target == self or target.get_class() != row["class"] or _patch_scene(target) != row.scene:
		return {"id": id, "state": "identity"}
	var field := _patch_property(target, row.property)
	if field.empty() or int(field.type) != int(row.kind):
		return {"id": id, "state": "type"}
	var original = target.get(row.property)
	if not is_instance_valid(target) or not target.is_inside_tree() or str(target.get_path()) != row.path or _patch_scene(target) != row.scene:
		return {"id": id, "state": "identity"}
	if typeof(original) != int(row.kind):
		return {"id": id, "state": "type"}
	var state := "same" if original == row.after else ("ready" if original == row.before else "conflict")
	var report := {"id": id, "state": state, "current": _capture_text(original).left(256)}
	if keep_value and state == "ready": report.original = original
	return report

func _patch_apply_row(row: Dictionary, checked: Dictionary) -> Dictionary:
	var target = instance_from_id(int(checked.id))
	if not is_instance_valid(target) or not target.is_inside_tree() or str(target.get_path()) != row.path:
		return {"id": checked.id, "state": "identity"}
	var before: String = _undo_token(checked.original)
	target.set(row.property, row.after)
	if not is_instance_valid(target):
		return {"id": checked.id, "state": "target_lost"}
	var actual = target.get(row.property)
	if not is_instance_valid(target):
		return {"id": checked.id, "state": "target_lost"}
	var result := {"id": checked.id, "state": "applied" if typeof(actual) == int(row.kind) and actual == row.after else "adjusted",
		"current": _capture_text(actual).left(256)}
	if typeof(actual) == int(row.kind):
		var readback: String = _undo_token(actual)
		if before != readback:
			result.undo = [before, readback]
			if trace_active: _trace_track_edit(target, row.property, actual)
	_trace_event("operation", checked.id, "patch · " + str(row.property), checked.current, result.current)
	return result

func _patch_run(rows: Array, apply: bool) -> Array:
	var reports := []
	var ready := true
	for row in rows:
		var checked := _patch_check(row)
		ready = ready and checked.state in ["ready", "same"]
		reports.append(checked)
	if not apply:
		return reports
	if not ready:
		for checked in reports:
			if checked.state == "ready": checked.state = "skipped"
		return reports
	for index in range(rows.size()):
		var row: Dictionary = rows[index]
		var checked := _patch_check(row, true)
		if checked.state == "ready":
			checked = _patch_apply_row(row, checked)
		reports[index] = checked
		if not checked.state in ["applied", "same"]:
			for remaining in range(index + 1, rows.size()):
				reports[remaining] = {"state": "skipped"}
			break
	return reports

func _undo_token(value) -> String:
	# Normalize NodePath from its public form before comparing serialized values.
	if typeof(value) == TYPE_NODE_PATH:
		return "path:" + str(value)
	return Marshalls.raw_to_base64(var2bytes(value))


func _undo_value(token: String):
	if token.begins_with("path:"):
		return NodePath(token.substr(5))
	return bytes2var(Marshalls.base64_to_raw(token))


func _inspect_properties(target: Object, names_only: bool = false) -> Array:
	var result = []
	for property in target.get_property_list():
		var value = null if names_only else target.get(property.name)
		result.append([property.name, property.type, property.usage, _capture_text(value) if value is Array or value is Dictionary else value])
	return result

func _inspect_batch(ids: Array, names_only: bool) -> Array:
	var result = []
	var size = 0
	for id in ids:
		var target = instance_from_id(int(id))
		if not is_instance_valid(target):
			result.append(null)
			continue
		var properties = _inspect_properties(target, names_only)
		var bytes = var2bytes(properties).size()
		if bytes > 2097152:
			result.append(null)
		elif size + bytes > 2097152:
			break
		else:
			result.append(properties)
			size += bytes
	return result

func _capture_text(value, result = null, depth = 0) -> String:
	if value is Object:
		return "Object#" + str(value.get_instance_id()) if is_instance_valid(value) else "null"
	if result == null and typeof(value) >= TYPE_RAW_ARRAY: return "PackedArray[" + str(value.size()) + "]"
	if value is Array or value is Dictionary or typeof(value) >= TYPE_RAW_ARRAY:
		if depth >= 2:
			if result != null: result.truncated = true
			return "[…]"
		var parts = []
		if value is Dictionary:
			for key in value:
				if parts.size() == 8: break
				parts.append(_capture_text(key, result, depth + 1) + ": " + _capture_text(value[key], result, depth + 1))
		else:
			for index in range(min(value.size(), 8)):
				parts.append(_capture_text(value[index], result, depth + 1))
		var limited: bool = value.size() > parts.size()
		if limited and result != null: result.truncated = true
		return ("{" if value is Dictionary else "[") + PoolStringArray(parts).join(", ") + (" …" if limited else "") + ("}" if value is Dictionary else "]")
	return var2str(value).left(257)

func _preview_resource(target: Object) -> Dictionary:
	if target is AudioStream:
		if not is_instance_valid(audio_preview):
			audio_preview = AudioStreamPlayer.new()
			audio_preview.pause_mode = Node.PAUSE_MODE_PROCESS
			add_child(audio_preview)
		audio_preview.stop()
		audio_preview.stream = target
		audio_preview.play()
		return {"kind": "audio"}
	if target is Texture:
		var image: Image = target.get_data()
		if image == null or image.empty(): return {"error": "Texture has no available image"}
		image = image.duplicate() as Image
		if image.is_compressed() and image.decompress() != OK: return {"error": "Texture format cannot be decoded"}
		var width = image.get_width()
		var height = image.get_height()
		var scale: float = min(1.0, 512.0 / max(width, height))
		if scale < 1.0:
			image.resize(max(1, int(width * scale)), max(1, int(height * scale)))
		var png = image.save_png_to_buffer()
		if png.empty(): return {"error": "Texture could not be encoded"}
		return {"kind": "texture", "width": width, "height": height, "png": Marshalls.raw_to_base64(png)}
	return {"error": "このオブジェクトはTextureまたはAudioStreamではありません"}

const SIGNAL_SCAN_LIMIT = 512

func _signal_peer(object: Object):
	if not is_instance_valid(object): return null
	return {"id": str(object.get_instance_id()), "label": _capture_path(object).left(512), "node": object is Node and object.is_inside_tree()}

func _signal_link(name: String, method: String, peer: Object, flags, arguments) -> Dictionary:
	return {"name": name.left(256), "method": method.left(256), "peer": _signal_peer(peer),
		"flags": flags, "bound": arguments, "custom": false}

func _signal_snapshot(target: Object) -> Dictionary:
	var result := {"definitions": [], "outgoing": [], "incoming": [], "partial": [], "blocked": target.is_blocking_signals()}
	var visited := {}
	var signal_list: Array = target.get_signal_list()
	if signal_list.size() > SIGNAL_SCAN_LIMIT: result.partial.append("definitions")
	for info_index in range(min(signal_list.size(), SIGNAL_SCAN_LIMIT)):
		var info: Dictionary = signal_list[info_index]
		var name: String = str(info.name)
		if visited.has(name): continue
		visited[name] = true
		var argument_names: Array = []
		var arguments: Array = info.get("args", [])
		for index in range(min(arguments.size(), 16)):
			argument_names.append(str(arguments[index].get("name", "")).left(80))
		result.definitions.append({"name": name.left(256), "arguments": argument_names, "argument_count": arguments.size()})
		if result.partial.has("outgoing"): continue
		for connection in target.get_signal_connection_list(name):
			if result.outgoing.size() >= SIGNAL_SCAN_LIMIT:
				result.partial.append("outgoing")
				break
			result.outgoing.append(_signal_link(name, connection.method, connection.target, int(connection.flags), connection.binds.size()))
	if result.partial.has("definitions") and not result.partial.has("outgoing"):
		result.partial.append("outgoing")
	var incoming: Array = target.get_incoming_connections()
	if incoming.size() > SIGNAL_SCAN_LIMIT: result.partial.append("incoming")
	for index in range(min(incoming.size(), SIGNAL_SCAN_LIMIT)):
		var connection: Dictionary = incoming[index]
		result.incoming.append(_signal_link(connection.signal_name, connection.method_name, connection.source, null, null))
	return result

func _capture_path(target: Object) -> String:
	if target is Node and target.is_inside_tree(): return str(target.get_path())
	return target.get_class() + " #" + str(target.get_instance_id())

func _capture_state(scope: String = "scene", target: Object = null) -> Dictionary:
	var started = OS.get_ticks_usec()
	var result = {"time": OS.get_ticks_msec(), "count": 0, "truncated": false, "scope": scope, "pages": [], "rows": [], "bytes": 0}
	result.frame = Engine.get_idle_frames()
	result.paused = get_tree().paused
	if scope == "scene":
		_capture_walk(get_tree().root, result)
	elif is_instance_valid(target):
		_capture_object(target, result)
	_finish_capture_page(result)
	result.elapsed_us = OS.get_ticks_usec() - started
	result.frame_end = Engine.get_idle_frames()
	return result

func _capture_info(capture: Dictionary, event: int = 0) -> Dictionary:
	if capture.empty(): return {}
	return {"count": capture.count, "pages": capture.pages.size(), "nodes_truncated": false, "truncated": capture.truncated, "time": capture.time, "scope": capture.scope, "event": event, "frame": capture.frame,
		"frame_end": capture.frame_end, "paused": capture.paused, "elapsed_us": capture.elapsed_us}

func _capture_page(capture: Dictionary, page: int):
	var pages: Array = capture.get("pages", [])
	if page < 0 or page >= pages.size(): return {"error": "Snapshot page is unavailable"}
	return pages[page]

func _finish_capture_page(result: Dictionary):
	if result.rows.empty(): return
	var data = ("[" + PoolStringArray(result.rows).join(",") + "]").to_utf8()
	result.pages.append({"data": Marshalls.raw_to_base64(data.compress(File.COMPRESSION_DEFLATE)), "size": data.size()})
	result.rows = []
	result.bytes = 0

func _append_capture_record(record: Dictionary, result: Dictionary):
	var row = JSON.print(record)
	var size = row.to_utf8().size() + 1
	if result.bytes + size + 1 > 1048576:
		_finish_capture_page(result)
	result.rows.append(row)
	result.bytes += size

func _capture_walk(node: Node, result: Dictionary):
	if node == self or node == highlight_layer: return
	_capture_object(node, result)
	for child in node.get_children(): _capture_walk(child, result)

func _capture_key(value, budget: Dictionary, depth: int = 0) -> String:
	# The empty string denotes an unsupported value or exhausted comparison budget.
	if depth > 8 or budget.items == 0: return ""
	budget.items -= 1
	var kind = typeof(value)
	if value is Object:
		return "O" + str(value.get_instance_id()) if is_instance_valid(value) else "O0"
	if kind == TYPE_RID: return ""
	if value is Array or value is Dictionary or kind == TYPE_STRING_ARRAY:
		if value.size() > budget.items: return ""
		var parts = []
		if value is Dictionary:
			for key in value:
				var a: String = _capture_key(key, budget, depth + 1)
				var b: String = _capture_key(value[key], budget, depth + 1)
				if a.empty() or b.empty(): return ""
				parts.append(str(a.length()) + ":" + a + str(b.length()) + ":" + b)
			parts.sort()
		else:
			for item in value:
				var token: String = _capture_key(item, budget, depth + 1)
				if token.empty(): return ""
				parts.append(str(token.length()) + ":" + token)
		return "C" + str(kind) + ":" + PoolStringArray(parts).join("")
	if kind >= TYPE_RAW_ARRAY and value.size() > 8192: return ""
	if (value is String or value is NodePath) and str(value).length() > 32768: return ""
	var bytes = var2bytes(value)
	if bytes.size() == 0 or bytes.size() > budget.bytes: return ""
	budget.bytes -= bytes.size()
	return "V" + Marshalls.raw_to_base64(bytes)

func _capture_object(node: Object, result: Dictionary):
	var record = {"id": str(node.get_instance_id()), "path": _capture_path(node), "class": node.get_class(), "properties": {}, "node": node is Node}
	var captured_names = {}
	result.count += 1
	for prop in node.get_property_list():
		if prop.usage & (PROPERTY_USAGE_CATEGORY | PROPERTY_USAGE_GROUP | 512): continue
		var name = str(prop.name)
		if captured_names.has(name): continue
		captured_names[name] = true
		if record.properties.size() >= 128:
			_append_capture_record(record, result)
			record = record.duplicate(false)
			record.properties = {}
		var value = node.get(prop.name)
		var preview = {"truncated": false}
		var text: String = _capture_text(value, preview)
		var comparison: String = _capture_key(value, {"items": 1024, "bytes": 131072})
		var item = {"type": typeof(value), "text": text.left(256)}
		if value is int or (value is float and not is_nan(value) and not is_inf(value)):
			item.numeric = true
		if comparison.length() > 2048:
			item.key = comparison.sha256_text()
			item.evidence = "sha256"
		elif comparison.length() > 0:
			item.key = comparison
			item.evidence = "exact"
		else:
			item.evidence = "unknown"
		if preview.truncated or text.length() > 256:
			item.preview = true
			result.truncated = true
		record.properties[name] = item
	_append_capture_record(record, result)

func _tick_rules():
	for key in stop_rules:
		var rule: Dictionary = stop_rules[key]
		if not rule.active: continue
		var target = instance_from_id(rule.id)
		var matched = not is_instance_valid(target)
		if rule.kind != "missing":
			if not is_instance_valid(target):
				rule.active = false
				rule.error = "Target no longer exists"
				rule.erase("before")
				continue
			var evaluated = rule.expression.execute([target, get_tree().root], target, false)
			if rule.expression.has_execute_failed() or not evaluated is bool:
				rule.active = false
				rule.error = "Condition must return bool"
				rule.erase("before")
				continue
			matched = evaluated
		if not matched:
			rule.matched_since = -1
			continue
		if rule.hold_ms > 0:
			var now = OS.get_ticks_msec()
			if rule.matched_since < 0: rule.matched_since = now
			if now - rule.matched_since < rule.hold_ms: continue
		if matched:
			rule.active = false
			get_tree().paused = true
			var after = _capture_state(rule.scope, target)
			stop_records[key] = {"before": rule.before, "after": after}
			rule.erase("before")
			var path: String = _capture_path(target) if is_instance_valid(target) else rule.path
			_trace_event("condition", str(rule.id), path, "", "#" + str(key))
			stop_events.append({"rule": key, "id": str(rule.id), "code": rule.code, "path": path, "scope": rule.scope, "time": after.time})
			if stop_events.size() > 8:
				var expired = stop_events.pop_front()
				stop_records.erase(expired.rule)

func _update_highlight():
	if highlight_id == 0: return
	var target = instance_from_id(highlight_id)
	if not is_instance_valid(target) or not target.is_inside_tree():
		highlight_id = 0
		if is_instance_valid(highlight_layer): highlight_lines.hide()
		return
	if not is_instance_valid(highlight_layer):
		highlight_layer = CanvasLayer.new()
		highlight_layer.layer = 128
		add_child(highlight_layer)
		highlight_lines = Line2D.new()
		highlight_lines.width = 2.0
		highlight_lines.default_color = Color(0.4, 1.0, 0.6)
		highlight_layer.add_child(highlight_lines)
	var points = PoolVector2Array()
	if target is CanvasItem:
		if not target.is_visible_in_tree():
			highlight_lines.hide()
			return
		var rect = Rect2(Vector2(-8, -8), Vector2(16, 16))
		if target is Control: rect = Rect2(Vector2.ZERO, target.rect_size)
		elif target is Sprite: rect = target.get_rect()
		var transform: Transform2D = target.get_global_transform_with_canvas()
		for point in [rect.position, Vector2(rect.end.x, rect.position.y), rect.end, Vector2(rect.position.x, rect.end.y), rect.position]:
			points.append(transform.xform(point))
	elif target is Spatial:
		var camera = get_viewport().get_camera()
		if not is_instance_valid(camera) or camera.is_position_behind(target.global_transform.origin):
			highlight_lines.hide()
			return
		var center: Vector2 = camera.unproject_position(target.global_transform.origin)
		var bounds = Rect2(center - Vector2(8, 8), Vector2(16, 16))
		if target is VisualInstance:
			var aabb: AABB = target.get_aabb()
			var initialized = false
			for index in range(8):
				var world: Vector3 = target.global_transform.xform(aabb.get_endpoint(index))
				if camera.is_position_behind(world): continue
				var screen: Vector2 = camera.unproject_position(world)
				if not initialized:
					bounds = Rect2(screen, Vector2.ZERO)
					initialized = true
				else: bounds = bounds.expand(screen)
		points = PoolVector2Array([bounds.position, Vector2(bounds.end.x, bounds.position.y), bounds.end, Vector2(bounds.position.x, bounds.end.y), bounds.position])
	highlight_lines.points = points
	highlight_lines.show()

func _collection_step(value, step):
	if value is Dictionary:
		var token = int(step)
		if not collection_keys.has(token) or not value.has(collection_keys[token]): return {"error": "Dictionary key expired"}
		return {"value": value[collection_keys[token]], "key": collection_keys[token]}
	if value is Array or typeof(value) >= TYPE_RAW_ARRAY:
		var index = int(step)
		if index < 0 or index >= value.size(): return {"error": "Array index no longer exists"}
		return {"value": value[index], "key": index}
	return {"error": "Not a collection"}

func _collection(target: Object, args: Array, edit: bool):
	var property_info = {}
	for prop in target.get_property_list():
		if prop.name == args[1]: property_info = prop
	if property_info.empty(): return {"error": "Property no longer exists"}
	var original = target.get(args[1])
	var container = original
	for step in args[2]:
		var selected = _collection_step(container, step)
		if selected.has("error"): return selected
		container = selected.value
	if edit:
		if not _collection_safe(original, [0]): return {"error": "Collection exceeds editable depth/size or contains Object references"}
		if property_info.usage & 0: return {"error": "Read-only property"}
		if args[2].empty(): return {"error": "Select a collection entry"}
		if var2str(container) != args[3]: return {"error": "Value changed since inspection"}
		var parsed = str2var(args[4])
		if typeof(parsed) != typeof(container) or parsed is Object or parsed is Array or parsed is Dictionary: return {"error": "Use the same scalar Variant type"}
		var replaced = _collection_replace(original, args[2], parsed)
		if replaced.has("error"): return replaced
		var copy = replaced.value
		target.set(args[1], copy)
		var actual = target.get(args[1])
		if var2str(actual) != var2str(copy): return {"error": "Game rejected or transformed the collection"}
		collection_undo.append({"id": target.get_instance_id(), "name": args[1], "before": original.duplicate(true) if original is Array or original is Dictionary else original, "after": var2str(actual)})
		if collection_undo.size() > 30: collection_undo.pop_front()
		return true
	if not (container is Array or container is Dictionary or typeof(container) >= TYPE_RAW_ARRAY): return {"error": "Not a collection"}
	var result = []
	var keys = container.keys() if container is Dictionary else range(container.size())
	var offset = max(0, int(args[3])) if args.size() > 3 else 0
	for index in range(offset, min(keys.size(), offset + 200)):
		var key = keys[index]
		var value = container[key]
		var token = key
		if container is Dictionary:
			token = null
			for candidate in collection_keys:
				if typeof(collection_keys[candidate]) == typeof(key) and collection_keys[candidate] == key:
					token = candidate
					break
			if token == null:
				if collection_keys.size() >= 10000: return {"error": "Key cache full · reconnect"}
				collection_serial += 1
				collection_keys[collection_serial] = key
				token = collection_serial
		var kind = typeof(value)
		result.append({"token": token, "key": _capture_text(key), "text": _capture_text(value) if value is Array or value is Dictionary or value is Object or typeof(value) >= TYPE_RAW_ARRAY else var2str(value).left(4096), "type": kind, "collection": value is Array or value is Dictionary or kind >= TYPE_RAW_ARRAY, "object": str(value.get_instance_id()) if value is Object and is_instance_valid(value) else "0", "editable": kind > 0 and kind < TYPE_OBJECT and kind != TYPE_RID and not bool(property_info.usage & 0)})
	return {"entries": result, "total": container.size(), "offset": offset, "truncated": container.size() > offset + 200}

func _collection_safe(value, budget: Array, depth = 0) -> bool:
	budget[0] += 1
	if depth > 16 or budget[0] > 4096 or value is Object: return false
	if value is Dictionary:
		if value.size() > 4096: return false
		for key in value:
			if not _collection_safe(key, budget, depth + 1) or not _collection_safe(value[key], budget, depth + 1): return false
	elif value is Array:
		if value.size() > 4096: return false
		for item in value:
			if not _collection_safe(item, budget, depth + 1): return false
	elif typeof(value) >= TYPE_RAW_ARRAY:
		budget[0] += value.size()
	return budget[0] <= 4096

func _collection_replace(container, path: Array, value):
	if path.empty(): return {"value": value}
	
	var selected = _collection_step(container, path[0])
	if selected.has("error"): return selected
	var replaced = _collection_replace(selected.value, path.slice(1, path.size() - 1) if path.size() > 1 else [], value)
	if replaced.has("error"): return replaced
	var copy = container.duplicate(true) if container is Array or container is Dictionary else container
	copy[selected.key] = replaced.value
	if var2str(copy[selected.key]) != var2str(replaced.value): return {"error": "Collection rejected value"}
	return {"value": copy}


func _disable_branch(node: Node, records: Array):
	if node == self: return
	var record = {"id": node.get_instance_id(), "process": node.is_processing(), "physics": node.is_physics_processing(), "input": node.is_processing_input(), "unhandled": node.is_processing_unhandled_input(), "key": node.is_processing_unhandled_key_input()}
	if _has_visibility(node):
		record.visible = node.visible
		node.visible = false
	records.append(record)
	node.set_process(false)
	node.set_physics_process(false)
	node.set_process_input(false)
	node.set_process_unhandled_input(false)
	node.set_process_unhandled_key_input(false)
	for child in node.get_children(): _disable_branch(child, records)
