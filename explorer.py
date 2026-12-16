"""GodotProbe desktop prototype for browsing running Godot games."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import struct
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from protocol import Godot47Session, TYPE_NAMES, TypedValue
from runtime_session import RuntimeSession


class Explorer:
    def __init__(self, window):
        self.window = window
        self.session = None
        self.working = False
        self.pending_selection = False
        self.nodes = []
        self.properties = []
        self.inspected_id = None
        self.inspection_history = []
        self.undo_history = []
        self.watch_target = None
        self.watch_value = tk.StringVar(value="監視するプロパティを選択")
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.path = tk.StringVar()
        self.status = tk.StringVar(value="Godot 4 の実行ファイルを選択してください")
        self.backend = tk.StringVar(value="自動")
        self.selection = tk.StringVar(value="プロパティ")
        self.query = tk.StringVar()
        self.value = tk.StringVar()
        self.method = tk.StringVar()
        self.arguments = tk.StringVar(value="[]")
        self.node_class = tk.StringVar(value="Node")
        self.node_name = tk.StringVar(value="ExplorerNode")
        window.title("GodotProbe")
        window.geometry("1100x690")
        window.minsize(770, 450)
        window.protocol("WM_DELETE_WINDOW", self.close)
        self.build_ui()
        self.watch_after = self.window.after(1000, self.watch_tick)

    def build_ui(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(".", font=("Yu Gothic UI", 10), background="#171f2a", foreground="#e5edf6")
        style.configure("Title.TLabel", font=("Segoe UI", 21, "bold"))
        style.configure("Muted.TLabel", foreground="#a4b4c9")
        style.configure("TButton", background="#26384d", bordercolor="#364d64", padding=(10, 5))
        style.map("TButton", background=[("active", "#34536e")], foreground=[("disabled", "#8899af")])
        style.configure("TEntry", fieldbackground="#101722", foreground="#edf4fc", insertcolor="#ffffff")
        style.configure("Treeview", background="#101722", fieldbackground="#101722", foreground="#dde8f5",
                        rowheight=26, bordercolor="#26384d")
        style.configure("Treeview.Heading", background="#26384d", foreground="#edf4fc")
        style.map("Treeview", background=[("selected", "#305c80")], foreground=[("selected", "#ffffff")])

        content = ttk.Frame(self.window, padding=16)
        content.pack(fill="both", expand=True)
        ttk.Label(content, text="GodotProbe", style="Title.TLabel").pack(anchor="w", pady=(0, 12))
        launch = ttk.Frame(content)
        launch.pack(fill="x", pady=(0, 12))
        ttk.Entry(launch, textvariable=self.path).pack(side="left", fill="x", expand=True)
        ttk.Button(launch, text="参照", command=self.browse).pack(side="left", padx=(8, 0))
        ttk.Combobox(launch, textvariable=self.backend, values=("自動", "ランタイム", "公式デバッガ"),
                     state="readonly", width=14).pack(side="left", padx=(8, 0))
        self.connect_button = ttk.Button(launch, text="起動", command=self.connect)
        self.connect_button.pack(side="left", padx=(8, 0))
        self.refresh_button = ttk.Button(launch, text="ツリー更新", command=self.refresh, state="disabled")
        self.refresh_button.pack(side="left", padx=(8, 0))

        panes = ttk.Panedwindow(content, orient="horizontal")
        panes.pack(fill="both", expand=True)
        scene = ttk.Frame(panes, padding=(0, 0, 8, 0), width=380)
        inspector = ttk.Frame(panes, padding=(8, 0, 0, 0))
        panes.add(scene, weight=1)
        panes.add(inspector, weight=2)
        search = ttk.Frame(scene)
        search.pack(fill="x", pady=(0, 8))
        ttk.Label(search, text="ノード検索").pack(side="left", padx=(0, 8))
        ttk.Entry(search, textvariable=self.query, width=15).pack(side="left", fill="x", expand=True)
        self.query.trace_add("write", lambda *_: self.render_tree())

        self.tree = self.table(scene, ("type",), [("type", "クラス", 100)], heading="シーンツリー")
        self.tree.bind("<<TreeviewSelect>>", self.select_node)
        ttk.Label(inspector, textvariable=self.selection).pack(anchor="w", pady=(3, 10))
        self.table_view = self.table(
            inspector, ("name", "type", "value"),
            [("name", "名前", 180), ("type", "型", 90), ("value", "現在値", 250)],
        )
        self.table_view.bind("<<TreeviewSelect>>", self.select_property)
        editor = ttk.Frame(inspector)
        editor.pack(fill="x", pady=(8, 0))
        ttk.Label(editor, text="新しい値").pack(side="left", padx=(0, 8))
        entry = ttk.Entry(editor, textvariable=self.value)
        entry.pack(side="left", fill="x", expand=True)
        entry.bind("<Return>", lambda _: self.apply())
        self.apply_button = ttk.Button(editor, text="適用", command=self.apply, state="disabled")
        self.apply_button.pack(side="left", padx=(8, 0))
        navigation = ttk.Frame(inspector)
        navigation.pack(fill="x", pady=(8, 0))
        self.reference_button = ttk.Button(navigation, text="参照を開く", command=self.open_reference)
        self.reference_button.pack(side="left")
        self.back_button = ttk.Button(navigation, text="戻る", command=self.inspect_back)
        self.back_button.pack(side="left", padx=6)
        self.undo_button = ttk.Button(navigation, text="編集を戻す", command=self.undo)
        self.undo_button.pack(side="left")
        self.watch_button = ttk.Button(navigation, text="値を監視", command=self.watch_selected)
        self.watch_button.pack(side="left", padx=6)
        ttk.Button(navigation, text="監視停止", command=self.stop_watch).pack(side="left")
        ttk.Label(inspector, textvariable=self.watch_value, style="Muted.TLabel",
                  wraplength=550).pack(anchor="w", pady=(4, 0))
        methods = ttk.Frame(inspector)
        methods.pack(fill="x", pady=(8, 0))
        self.methods_button = ttk.Button(methods, text="メソッド取得", command=self.load_methods)
        self.methods_button.pack(side="left")
        self.method_box = ttk.Combobox(methods, textvariable=self.method, width=22)
        self.method_box.pack(side="left", padx=6)
        ttk.Entry(methods, textvariable=self.arguments, width=18).pack(side="left", fill="x", expand=True)
        self.call_button = ttk.Button(methods, text="呼び出し", command=self.call_method)
        self.call_button.pack(side="left", padx=(6, 0))
        ttk.Label(inspector, text="引数はJSON配列で入力 例 [\"hello\", 10]", style="Muted.TLabel").pack(anchor="w")
        creation = ttk.Frame(inspector)
        creation.pack(fill="x", pady=(8, 0))
        ttk.Label(creation, text="クラス").pack(side="left")
        ttk.Entry(creation, textvariable=self.node_class, width=12).pack(side="left", padx=6)
        ttk.Label(creation, text="名前").pack(side="left")
        ttk.Entry(creation, textvariable=self.node_name, width=16).pack(side="left", padx=6)
        self.create_button = ttk.Button(creation, text="子ノード作成", command=self.create_node)
        self.create_button.pack(side="left")
        self.delete_button = ttk.Button(creation, text="選択ノード削除", command=self.delete_node)
        self.delete_button.pack(side="left", padx=6)
        ttk.Label(content, textvariable=self.status, style="Muted.TLabel").pack(anchor="w", pady=(10, 0))
        self.update_buttons()

    @staticmethod
    def table(parent, columns, definitions, heading=None):
        area = ttk.Frame(parent)
        area.pack(fill="both", expand=True)
        tree = ttk.Treeview(area, columns=columns, show="tree headings" if heading else "headings",
                            selectmode="browse")
        if heading:
            tree.heading("#0", text=heading)
            tree.column("#0", minwidth=140, width=230)
        for column, label, width in definitions:
            tree.heading(column, text=label)
            tree.column(column, width=width)
        scrollbar = ttk.Scrollbar(area, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        return tree

    def browse(self):
        path = filedialog.askopenfilename(title="Godotゲームを選択", filetypes=[("Windows EXE", "*.exe")])
        if path:
            self.path.set(path)

    def submit(self, job, completed, failed=None):
        self.working = True
        self.update_buttons()
        future = self.worker.submit(job)

        def poll():
            if not future.done():
                self.window.after(50, poll)
                return
            self.working = False
            try:
                completed(future.result())
            except (OSError, ValueError, TypeError, IndexError, KeyError, struct.error, OverflowError) as error:
                self.status.set(f"処理できませんでした · {error}")
                if failed:
                    failed(error)
            self.update_buttons()
            if self.pending_selection and not self.working:
                self.pending_selection = False
                self.select_node()

        self.window.after(50, poll)

    def update_buttons(self):
        self.connect_button.configure(state="disabled" if self.working else "normal")
        self.refresh_button.configure(state="normal" if self.session and not self.working else "disabled")
        selected = self.table_view.selection()
        editable = selected and self.properties[int(selected[0])].editable
        self.apply_button.configure(state="normal" if editable and self.session and not self.working else "disabled")
        can_operate = isinstance(self.session, RuntimeSession) and self.inspected_id is not None and not self.working
        for button in (self.methods_button, self.call_button, self.create_button, self.delete_button):
            button.configure(state="normal" if can_operate else "disabled")
        prop = self.properties[int(selected[0])] if selected else None
        reference = prop and isinstance(prop.value, TypedValue) and prop.value.kind == 24 and prop.value.value
        self.reference_button.configure(state="normal" if can_operate and reference else "disabled")
        self.back_button.configure(state="normal" if can_operate and self.inspection_history else "disabled")
        self.undo_button.configure(state="normal" if can_operate and self.undo_history else "disabled")
        self.watch_button.configure(state="normal" if can_operate and prop else "disabled")

    def connect(self, extra_args=()):
        if self.working:
            return
        path = Path(self.path.get().strip().strip('"')).resolve()
        if self.session:
            self.session.close()
            self.session = None
        self.inspected_id = None
        self.inspection_history.clear()
        self.undo_history.clear()
        self.stop_watch()
        self.nodes = []
        self.render_tree()
        self.render_properties([])
        self.selection.set("プロパティ")
        self.status.set("バージョンを検出し、ゲームの接続を待っています…")

        def launch():
            selected = backend
            if selected == "自動":
                selected = "ランタイム"
            session_class = RuntimeSession if selected == "ランタイム" else Godot47Session
            session = session_class(path, extra_args)
            try:
                return session, session.starting_scene()
            except (OSError, ValueError, TypeError, IndexError, struct.error):
                session.close()
                raise

        def connected(result):
            self.session, nodes = result
            self.show_scene(nodes)

        backend = self.backend.get()
        self.submit(launch, connected)

    def refresh(self):
        if self.session and not self.working:
            self.submit(self.session.scene, self.show_scene)

    def show_scene(self, nodes):
        self.nodes = nodes
        self.render_tree()
        self.status.set(f"Godot {self.session.version}  ·  {len(nodes)} ノード")

    def render_tree(self):
        chosen = self.tree.selection()
        opened = {node.object_id for node in self.nodes
                  if self.tree.exists(str(node.object_id)) and self.tree.item(str(node.object_id), "open")}
        self.tree.delete(*self.tree.get_children())
        query = self.query.get().strip().casefold()
        included = {node.object_id for node in self.nodes if query in f"{node.name} {node.kind}".casefold()}
        for node in reversed(self.nodes):
            if node.object_id in included:
                included.add(node.parent_id)
        for node in self.nodes:
            if node.object_id in included:
                parent = "" if node.parent_id is None else str(node.parent_id)
                self.tree.insert(parent, "end", iid=str(node.object_id), text=node.name, values=(node.kind,),
                                 open=bool(query) or node.parent_id is None or node.object_id in opened)
        if chosen and self.tree.exists(chosen[0]):
            self.tree.selection_set(chosen[0])
        elif chosen:
            self.inspected_id = None
            self.selection.set("プロパティ")
            self.render_properties([])
            self.update_buttons()

    def select_node(self, _event=None):
        ids = self.tree.selection()
        if self.working:
            self.pending_selection = True
            return
        if not ids or not self.session:
            return
        object_id = int(ids[0])
        self.inspection_history.clear()
        self.inspected_id = object_id
        self.selection.set(self.tree.item(ids[0], "text"))
        self.method.set("")
        self.method_box.configure(values=())
        self.render_properties([])

        def display(properties):
            if self.tree.selection() == ids:
                self.render_properties(properties)
            else:
                self.select_node()

        self.submit(lambda: self.session.inspect(object_id), display)

    def render_properties(self, properties):
        self.properties = properties
        self.table_view.delete(*self.table_view.get_children())
        self.value.set("")
        for index, prop in enumerate(properties):
            kind = TYPE_NAMES[prop.kind] if 0 <= prop.kind < len(TYPE_NAMES) else str(prop.kind)
            value = str(prop.value).replace("\n", " ↵ ")
            self.table_view.insert("", "end", iid=str(index), values=(prop.name, kind, value[:240]))

    def select_property(self, _event=None):
        ids = self.table_view.selection()
        if ids:
            value = self.properties[int(ids[0])].value
            if isinstance(value, TypedValue):
                value = value.value
            if isinstance(value, tuple):
                value = ", ".join(map(str, value))
            self.value.set(str(value))
        self.update_buttons()

    def apply(self):
        rows = self.table_view.selection()
        if self.working or not self.session or self.inspected_id is None or not rows:
            return
        object_id = self.inspected_id
        prop = self.properties[int(rows[0])]
        if not prop.editable:
            return
        value = self.value.get()

        def edit():
            if isinstance(self.session, RuntimeSession):
                before = self.session.get_value(object_id, prop.name)
                properties = self.session.edit(object_id, prop, value)
                after = next(p.value for p in properties if p.name == prop.name)
                return properties, (object_id, prop.name, before, after)
            return self.session.edit(object_id, prop, value), None

        def show_readback(result):
            properties, undo_record = result
            if undo_record:
                self.undo_history.append(undo_record)
            if self.inspected_id == object_id:
                self.render_properties(properties)
                updated = next((item for item in properties if item.name == prop.name), None)
                self.status.set(f"{prop.name} · ゲームから再取得した値: {updated.value if updated else '取得不可'}")
            else:
                self.select_node()

        self.submit(edit, show_readback)

    def inspect_object(self, object_id, title, completed=None):
        def display(properties):
            self.inspected_id = object_id
            self.selection.set(title)
            self.method.set("")
            self.method_box.configure(values=())
            self.render_properties(properties)
            if completed:
                completed()

        self.submit(lambda: self.session.inspect(object_id), display)

    def open_reference(self):
        rows = self.table_view.selection()
        if self.operation_target() is None or not rows:
            return
        prop = self.properties[int(rows[0])]
        reference = prop.value
        if not isinstance(reference, TypedValue) or reference.kind != 24 or not reference.value:
            return
        previous = self.inspected_id, self.selection.get()
        self.inspect_object(reference.value, f"{prop.name} · Object {reference.value}",
                            lambda: self.inspection_history.append(previous))

    def inspect_back(self):
        if self.operation_target() is None or not self.inspection_history:
            return
        object_id, title = self.inspection_history[-1]
        self.inspect_object(object_id, title, self.inspection_history.pop)

    def undo(self):
        if self.operation_target() is None or not self.undo_history:
            return
        object_id, name, before, after = self.undo_history[-1]

        def restore():
            current = self.session.get_value(object_id, name)
            if current != after:
                raise ValueError("ゲーム側で値が変化しています · Undoの対象値と一致しません")
            actual = self.session.set_value(object_id, name, before)
            if actual != before:
                raise ValueError("ゲーム側が元の値を受け入れませんでした")
            return self.session.inspect(object_id)

        def restored(properties):
            self.undo_history.pop()
            if self.inspected_id == object_id:
                self.render_properties(properties)
            self.status.set(f"{name} を元の値に戻しました")

        self.submit(restore, restored)

    def watch_selected(self):
        rows = self.table_view.selection()
        target = self.operation_target()
        if target is None or not rows:
            return
        name = self.properties[int(rows[0])].name
        self.watch_target = target, name
        self.watch_value.set(f"{name} · 監視開始")

    def stop_watch(self):
        self.watch_target = None
        self.watch_value.set("監視停止")

    def watch_tick(self):
        target = self.watch_target
        if target and self.session and not self.working:
            object_id, name = target

            def display(value):
                if self.watch_target == target:
                    self.watch_value.set(f"{name} · {str(value)[:200]}")

            def failed(error):
                if self.watch_target == target:
                    self.watch_target = None
                    self.watch_value.set(f"監視終了 · {error}")

            self.submit(lambda: self.session.get_value(object_id, name), display, failed)
        self.watch_after = self.window.after(1000, self.watch_tick)

    def operation_target(self):
        if self.working or not isinstance(self.session, RuntimeSession):
            return None
        return self.inspected_id

    def load_methods(self):
        target = self.operation_target()
        if target is None:
            return

        def display(methods):
            if self.inspected_id != target:
                return
            names = sorted(str(dict(item.value)["name"]) for item in methods)
            self.method_box.configure(values=names)
            self.status.set(f"{len(names)} メソッドを取得")

        self.submit(lambda: self.session.methods(target), display)

    def call_method(self):
        target = self.operation_target()
        if target is None:
            return
        try:
            args = json.loads(self.arguments.get())
            if not isinstance(args, list):
                raise ValueError("引数にはJSON配列を入力してください")
        except ValueError as error:
            self.status.set(str(error))
            return
        method = self.method.get().strip()
        self.submit(lambda: self.session.call(target, method, args),
                    lambda result: self.status.set(f"{method} の戻り値 · {result}"))

    def create_node(self):
        target = self.operation_target()
        if target is None:
            return
        kind, name = self.node_class.get().strip(), self.node_name.get().strip()

        def create():
            object_id = self.session.create_node(target, kind, name)
            return object_id, self.session.scene()

        def display(result):
            object_id, nodes = result
            self.show_scene(nodes)
            self.query.set("")
            self.tree.selection_set(str(object_id))
            self.tree.see(str(object_id))

        self.submit(create, display)

    def delete_node(self):
        target = self.operation_target()
        if target is None:
            return
        name = self.selection.get()
        if not messagebox.askyesno("ノード削除", f"{name} と子ノードを削除しますか？", parent=self.window):
            return

        def remove():
            self.session.delete_node(target)
            return self.session.scene()

        self.submit(remove, self.show_scene)

    def close(self):
        if self.working:
            self.window.after(100, self.close)
            return
        if self.session:
            self.session.close()
        self.window.after_cancel(self.watch_after)
        self.worker.shutdown(wait=False)
        self.window.destroy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path, nargs="?")
    args = parser.parse_args()
    window = tk.Tk()
    explorer = Explorer(window)
    if args.executable:
        explorer.path.set(str(args.executable.resolve()))
        window.after(0, explorer.connect)
    window.mainloop()


if __name__ == "__main__":
    main()
