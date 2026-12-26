Ver 0.0.2 Soon （2027

<h1 align="center">Altiveil · GodotProbe</h1>

<p align="center">
  A runtime inspector for exported Godot games<br>
  Windows x64 · SceneTree / Inspector / GDScript Console
</p>

<p align="center">
  <a href="README.md">日本語版はこちら</a>
</p>

<p align="center">
  <a href="https://github.com/Altiveil/GodotProbe/releases/latest"><img src="https://img.shields.io/github/v/release/Altiveil/GodotProbe?style=flat-square&amp;label=release&amp;color=477A62" alt="Latest release"></a>
  <a href="#requirements-and-compatibility"><img src="https://img.shields.io/badge/platform-Windows%20x64-3876AB?style=flat-square" alt="Windows x64"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-477A62?style=flat-square" alt="MIT License"></a>
</p>

<p align="center">
  <a href="#features">Features</a> ·
  <a href="#download">Download</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#launch-options-and-save-data">Launch and saves</a> ·
  <a href="#requirements-and-compatibility">Compatibility</a> ·
  <a href="#walkthroughs">Walkthroughs</a> ·
  <a href="#troubleshooting">Troubleshooting</a> ·
  <a href="https://github.com/Altiveil/GodotProbe/issues">Issues</a>
</p>

GodotProbe is an unofficial tool from Altiveil that launches exported Godot games on Windows. Inspect nodes, change properties, and run GDScript while the game is paused.

You can inspect a build without its source code, the Godot editor, or a preinstalled add-on.

<p align="center">
  <img src="docs/screenshots/godotprobe.png" width="1100" alt="GodotProbe showing a Player position edit, with the English language button outlined in the upper-right corner">
  <br><sub>Use the outlined <strong>English</strong> button in the upper-right corner to switch the interface language</sub>
</p>

## Features

### Find and control nodes

- **Live scene tree**

  Follow scene changes while retaining the selection and expanded branches for nodes that remain in the tree

- **Search and pin nodes**

  Find nodes by name or class and save frequently inspected nodes and properties for each game

- **Pick from the game view**

  Click a visible element to find candidate nodes, then highlight your selection in the game

- **Toggle nodes and edit the hierarchy**

  Toggle processing and visibility from the tree, or create, reparent, and delete nodes from the Actions tab

### Read and edit values

- **Edit, copy, and undo properties**

  Change values such as positions and colors, paste into compatible properties, and undo edits

- **Inspect collections and resources**

  Browse and edit array or dictionary entries, preview textures, and listen to audio streams

- **Search scene properties by value**

  Find candidates from a value you can already see in the game, such as the current HP

- **Call methods and follow object references**

  Call methods with arguments and inspect object references, instance IDs, and engine singletons

- **Trace signal connections**

  Follow incoming and outgoing connections to see which objects and methods are wired together

- **Save state patches**

  Save a group of edits as JSON and check targets and current values before applying it again

### Pause and track changes

- **Pause and control game speed**

  Press **F8** in the game window to pause or resume, and adjust the game speed from the scene tree panel

- **Run GDScript**

  Run multiline GDScript or a short expression while paused, with output, return values, and errors in the console history

- **Pause on a condition**

  Pause when a condition becomes true or when a tracked node disappears

- **Compare two snapshots**

  Filter state changes by values that increased or decreased and by nodes that appeared or disappeared

- **Watch properties and record a timeline**

  Track values in graphs and CSV files, and export node events, edits, and pauses as JSON

## Download

Use GodotProbe on your own games or builds you have permission to inspect and modify. Console code runs inside the game and can affect its state or save data.

Open **Assets** on the latest release, download **`GodotProbe.exe`**, and run it from a folder of your choice. [Latest release](https://github.com/Altiveil/GodotProbe/releases/latest)

The **standalone Windows x64 executable** includes Python. Windows also needs the WebView2 Runtime and Visual C++ Redistributable x64. [WebView2 Runtime](https://developer.microsoft.com/en-us/microsoft-edge/webview2/) · [Visual C++ Redistributable x64](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist/)

| File | What it contains |
| :--- | :--- |
| **`GodotProbe.exe`** | The standalone application |
| `SHA256SUMS.txt` | The published SHA-256 checksum for the executable |
| `LICENSES.txt` | Notices for GodotProbe and bundled components |

<details>
<summary>Check the download source and checksum if Windows shows a warning</summary>

The executable is unsigned. If SmartScreen shows a warning, confirm that the file came from Altiveil's release. [Microsoft's SmartScreen documentation](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation)

Run this command in the download folder.

```powershell
Get-FileHash -LiteralPath '.\GodotProbe.exe' -Algorithm SHA256
```

Compare the result with the `GodotProbe.exe` entry in `SHA256SUMS.txt` from the same release. If the hashes differ, leave the file unopened and check the download source.

If Windows reports a malware detection and you suspect a false positive, Microsoft provides a file submission portal. [Microsoft Security Intelligence](https://www.microsoft.com/en-us/wdsi/filesubmission)

</details>

## Quick start

Select **English** in the upper-right corner to switch the interface. Hover over an icon to see what it does.

> [!NOTE]
> By default, progress made during a GodotProbe session is discarded when you close the game. Turn on **Keep saves** before dropping the EXE if you want to continue later.

1. **Choose where the game appears**

   Select **Embedded** (「GUI内」) to see the game and Inspector side by side. **Separate window** (「別ウィンドウ」) opens the game in its own window.

2. **Launch the game**

   Use the folder button to choose the game's EXE and press the launch button, or drop the EXE onto the controls. A Godot version appears in the upper-right corner and the scene tree fills in when the game connects.

3. **Select a node**

   Search the tree on the left or use the crosshair to **Pick from game view** (「画面から選択」), then click the element inside the game.

4. **Change a property**

   In the Inspector on the right, select a property such as `position`, enter a new value, and press **Apply** (「適用」).

### Change the interface language

Click **English** in the upper-right corner to use the English interface. Click **日本語** in the same place to switch back. GodotProbe remembers your choice when you reopen it.

Game node names, property identifiers, and game logs retain their original text.

### Check the GodotProbe version

Click **ⓘ** in the upper-right corner to see the version of GodotProbe you are running. The same panel opens Altiveil's GitHub profile in your default browser. [Altiveil on GitHub](https://github.com/Altiveil)

### Games that capture the mouse

In embedded mode, **F9** releases the cursor while keeping the game visible. Press **F9** again and click the game view to return control to the game.

| Key | Action |
| :--- | :--- |
| **F9** | Switch between game and Inspector input in embedded mode |
| **F8** | Pause or resume while the game window has focus |
| **Ctrl+Enter** | Run the current console code or expression |
| **Ctrl+Alt+F9** | Temporarily hide the embedded game and release the cursor |

To inspect the state at the moment a problem appears, press **F8** in the game and then **F9** to move to the Inspector.

## Launch options and save data

| Option | When to use it |
| :--- | :--- |
| **Embedded / Separate window** (「GUI内」/「別ウィンドウ」) | Choose whether the game shares a window with the Inspector |
| **Standard launch** | Run a session copy of the game. Use the storage button to choose a drive |
| **Use original PCK** (「元PCK起動」) | On compatible games, reuse the original EXE and PCK from a session on the same drive |
| **Keep saves** (「セーブ保持」) | Keep a separate profile to continue from the same save on the next launch |
| **Import saves** (「セーブ取り込み」) | Copy an existing save folder into a new profile the first time you use it |

Launching with the original PCK still requires free space for supporting files and saves. If the game fails to connect in that mode, turn the option off and try a standard launch.

### Will this affect my existing saves?

GodotProbe gives the game a separate folder for Godot's standard save location (`user://`).

With **Keep saves** enabled, launch the same EXE from the same path to continue. To start from an existing save, import a copy of its folder the first time you launch the game.

> [!IMPORTANT]
> Games that use custom paths or cloud sync may still update your original saves. Back up any saves you need before launching.

<details>
<summary>Back up saves or uninstall GodotProbe</summary>

1. Close the game and GodotProbe.
2. Paste `%LOCALAPPDATA%\Altiveil\GodotProbe` into the File Explorer address bar.
3. Copy the `data` folder elsewhere to keep saves, pins, saved scripts and state patches.
4. Delete `GodotProbe.exe` to remove the app. If you no longer need its data, check your backup before deleting the folder from step 2.

This leaves any custom session folder and exported CSV or JSON files in place.

</details>

<details>
<summary>How GodotProbe connects to the game</summary>

GodotProbe communicates with the game on the same PC over `127.0.0.1`. It checks the session token, process ID and save directory when connecting.

</details>

## Requirements and compatibility

| Item | Supported configuration |
| :--- | :--- |
| Windows | x64 with WebView2 Runtime and Visual C++ Redistributable x64 |
| Games | Windows exports from Godot 3.4 or later in the 3.x series, and Godot 4.x |
| Game data | Unencrypted PCK v1 for Godot 3, v2–v4 for Godot 4, embedded in the EXE or in a separate `.pck` with the same base name |
| Connection | Games launched through GodotProbe |
| Embedded mode | Game windows that can be embedded on Windows |

Encrypted PCKs, proprietary packaging, and attaching to an already-running process are unsupported.

Undo restores recorded property values. In 3D, picking relies on collision geometry, so look up objects without a collider in the scene tree.

Further reading in Japanese — [Feature matrix](docs/FEATURES.md) · [Reading snapshot differences](docs/SNAPSHOT_SEMANTICS.md) · [How GodotProbe works](shiyou.md)

## Walkthroughs

| Goal | Guide |
| :--- | :--- |
| Continue from a save or reclaim a captured cursor | [Launch a game for inspection](#launch-a-game-for-inspection) |
| Move the player or find what a button calls | [Find a node and edit its properties](#find-a-node-and-edit-its-properties) |
| Find an unknown HP property or pause when a bug appears | [Inspect the state when a bug appears](#inspect-the-state-when-a-bug-appears) |
| Trace a value that reverts or repeat edits on the next launch | [Record changes and reuse edits](#record-changes-and-reuse-edits) |

### Launch a game for inspection

<details>
<summary><strong>Launch a large game or import an existing save</strong></summary>

1. **Choose the game executable**

   Use the folder button to select the game's EXE. Keep any accompanying `.pck` and DLL files in their original locations.

2. **Choose where to create the session**

   For a standard launch, use the storage icon in the top bar (「セッション保存先を選択」) to pick a drive with room for a copy. If you use **Use original PCK** (「元PCK起動」), select a location on the same drive as the game.

3. **Prepare the save you want to inspect**

   Turn on **Keep saves** (「セーブ保持」). To start a new profile from an existing save, use the folder icon labeled 「初回起動時にセーブをコピー」 and select the folder containing the save files.

4. **Launch and check the connection**

   Select a display mode and press the launch button. The Godot version appears in the upper-right corner and the scene tree on the left lists the game's nodes.

On subsequent launches, use the same EXE path and enable **Keep saves** to use the same profile. Importing a save creates a profile without overwriting an existing one. Dropping an EXE onto the app uses the launch options currently selected.

</details>

<details>
<summary><strong>Use the Inspector in a mouse-capture game, then return to playing</strong></summary>

1. Choose **Embedded** (「GUI内」) before launching, then click the game view to play.
2. To inspect the current state, press **F8** to pause and **F9** to release the cursor.
3. Use the scene tree and Inspector around the game view.
4. Press **F9** again, click the game view, and press **F8** if you paused it.

Use **F9** by itself to inspect a game that is still running. If a game stops responding and you cannot recover the cursor, **Ctrl+Alt+F9** temporarily hides its window. Press **F9** or choose **Return to game view** (「ゲーム画面に戻る」) to bring it back.

</details>

### Find a node and edit its properties

<details>
<summary><strong>Pick a node from the game view and pin it for next time</strong></summary>

1. Click the crosshair above the scene tree (「画面から選択」).
2. With game input enabled, left-click the button, character, or other object you want to inspect.
3. Choose a candidate above the tree and click the eye icon in the Inspector to highlight it.
4. Pin the node if you will need it again. To save a specific property, select it and use the property pin button.

When candidates overlap, check their names and classes before selecting one. For a 3D object without collision geometry, use the scene tree search. The game can also receive the click, so find a button in the tree first if clicking it changes the scene you want to inspect.

Pins are saved per game. If a pinned node is absent after a scene change, return to the scene where it exists and open it from the saved pin.

</details>

<details>
<summary><strong>Move Player, read back the new position, and undo the edit</strong></summary>

This follows the screenshot at the top of the page. Edit `position` to move a 2D node or `visible` to change whether that node is drawn.

1. **Find the property**

   Select `Player` in the tree. In **Properties** (「プロパティ」), search for `position` and open the `Vector2` row.

2. **Enter a value**

   Type `88, -62` and press **Apply** (「適用」). The `position` property is relative to the parent. Check `global_position` for the node's position in the 2D scene.

3. **Read back the result**

   Check the Inspector and the status at the bottom of the window. If the game's movement logic sets the value back immediately, try the change while paused or use the watch and timeline controls to see when it changed.

4. **Restore the previous value**

   Use the Inspector's undo arrow (「最後のプロパティの値を戻す」). If the game has already changed the value, GodotProbe reports a conflict. Read the current value before deciding what to do next.

| Property type | Example input |
| :--- | :--- |
| Bool | `false` |
| Int | `100` |
| Float | `1.25` |
| String | `Ready` |
| Vector2 | `88, -62` |
| Vector3 | `0, 1.5, -3` |

The power button on a tree row controls processing and visibility. To change visibility alone, edit `visible` and check the parent hierarchy if the outcome differs from what you expect.

</details>

<details>
<summary><strong>Inspect collections, resources, and signal connections</strong></summary>

| What to inspect | Where to look |
| :--- | :--- |
| Array, Dictionary, or PackedArray property | Select the property and open the collection viewer (「配列・辞書」) |
| Texture or AudioStream resource | Open the property reference (「参照を開く」) and use **Media** (「メディア」) |
| Methods connected to a button's `pressed` signal | Select the button and look for `pressed` in **Signals** (「シグナル」) → **Outgoing** (「送信先」) |
| An object by its instance ID | In **Objects** (「オブジェクト」), enter the ID and press **Open** (「開く」) |

Collection entries use Godot Variant syntax. To replace an entry with another value of the same type, enter a string like `"Ready"` or a vector like `Vector2(88, -62)`. Use the collection viewer's undo button for an entry you edited.

In **Signals**, open the connected object's Inspector to see its methods and current properties. Switch to **Incoming** (「受信元」) to trace a connection in the other direction. The back arrow returns you to the previous object.

To call a method that takes no arguments, open **Actions** (「操作」), load the method list (「メソッド取得」), choose `get_path`, leave the arguments as `[]`, and press **Call** (「呼び出し」). This returns the selected node's path.

</details>

### Inspect the state when a bug appears

<details>
<summary><strong>Find an unknown HP property by value and compare it before and after damage</strong></summary>

Suppose the game displays `100` HP and drops to `75` after a hit. Substitute the values you see in your own game.

1. **Find candidate properties**

   Open the magnifying-glass tab for **Value search** (「値検索」), choose **Exact value** (「値と一致」), and search for `100`. Click a result to open the property's current value in the Inspector.

2. **Capture the state before and after one hit**

   If there are many candidates, open **Diagnostics** (「診断」) and press **A**. Wait for the capture to finish, take one hit, and then press **B**.

3. **Keep the values that decreased**

   Press **A → B**, select 「数値が減った」, and search for the player's name or `75`. Open any matching node that is still in the tree, then watch a candidate property while taking another hit.

Exact search compares displayed text. Search for `100.0` if that is how the property is displayed, or choose **Contains** (「値に含む」) to broaden the search.

The same workflow works across scene changes. Filter for added nodes (「追加されたノード」) or removed nodes (「消えたノード」). Check the result summary for any values the snapshot could not collect. [Snapshot semantics (Japanese)](docs/SNAPSHOT_SEMANTICS.md)

</details>

<details>
<summary><strong>Pause when a UI element disappears</strong></summary>

1. **Choose what to record**

   Select the UI node and open **Diagnostics** (「診断」). Start with **Selected target** (「対象のみ」). Choose **Whole scene** (「シーン全体」) if you also need the parent and neighboring nodes.

2. **Set the condition**

   In **Condition expression** (「条件式」), enter `target.visible == false` and press **Add condition** (「条件を追加」). Leave the duration blank to pause as soon as the condition is observed, or enter `200` in 「継続 ms」 to ignore brief changes.

3. **Reproduce the issue and inspect the difference**

   Play until the game pauses. Choose the event in **Pause history** (「停止履歴」) and open **Pause diff** (「停止差分」) to see what has changed since you registered the condition.

4. **Repeat if needed**

   A condition is disabled after it fires, so register it again for another run. To watch for the node itself disappearing, choose **Target disappearance** (「対象の消滅」).

The `visible` property belongs to the selected node. If a parent is hiding the element, set the condition on that parent.

</details>

<details>
<summary><strong>Run multiline GDScript while the game is paused</strong></summary>

Reproduce the issue and press **F8** to pause. For an embedded game that captures the mouse, press **F9** next. Select a node, open the **Console** (「コンソール」) in **GDScript** mode, and press **Ctrl+Enter** to run the following block.

```gdscript
var children = []
for child in target.get_children():
    if child is CanvasItem:
        children.append({
            "name": str(child.name),
            "visible": child.visible
        })
context["last_child_count"] = children.size()
print("CanvasItem children: ", children.size())
return children
```

The script returns the names and visibility flags of the selected node's immediate 2D or UI children. If there are none, the console prints `0` and returns an empty array.

| Console input or control | What to use it for |
| :--- | :--- |
| `target` | Read properties or call methods on the selected object |
| `root` | Look up nodes from the scene tree's root window |
| `context` | Pass values to later runs in the same connection, such as `context["last_child_count"]` |
| Expression | Run one line such as `target.get_path()` |
| Saved scripts (「保存コード」) | Save code and its mode by name, then open it manually when needed |

The console history records code, output, return values, errors, and elapsed time. Choose 「履歴から入力」 to bring an earlier entry back into the editor.

The Inspector cannot undo side effects from scripts or method calls. Console code runs synchronously inside the game, so keep loops bounded.

</details>

### Record changes and reuse edits

<details>
<summary><strong>Find out when a property reverted after an edit</strong></summary>

Suppose you change movement speed from `150` to `200` and the game resets it as soon as you move.

1. **Watch the original value**

   Open the speed property in the Inspector and select **Watch** (「監視」). Wait until the watch shows the current value. If automatic refresh is off, use **Sample now** (「今すぐ取得」).

2. **Start recording and make the edit**

   Open **Timeline** (「タイムライン」) and select **Start recording** (「記録開始」). Return to the Inspector, apply `200`, check the reported value immediately after the write, and reproduce the problem.

3. **Check the first later sample**

   Filter the timeline for **Changes after edit** (「編集後の変化」) or **Watched values** (「監視値」). Use **History** (「履歴」) on the watch to see the graph and sample times.

4. **Export what you need**

   Use **Save CSV** (「CSV保存」) from the watch panel to export retained samples. **Save JSON** (「JSON保存」) in the timeline exports events that match the current filter.

A change after an edit shows when a different value was observed. To identify the code that wrote it, compare the time with your game's logs. Watches follow the automatic refresh setting of `0.5s`, `1s`, or `2s` and retain the latest 300 samples per property. For short-lived changes between samples, use a manual capture, conditional pause, or an A/B comparison when appropriate.

</details>

<details>
<summary><strong>Save a group of edits and apply them on the next launch</strong></summary>

For example, you can tune movement speed and the camera's field of view together in your own build.

1. **Add each edit to a draft**

   Select the speed property, enter a new value, and choose **Add to patch** (「パッチに追加」). Select the camera and do the same for `fov`.

2. **Save the patch**

   Open **State patches** (「状態パッチ」) and review each target, property, and before-and-after value. Give the patch a name and choose **Save** (「保存」) to keep it for the game, or use **Export** (「持ち出し」) to write JSON.

3. **Verify targets next time**

   Start the game and return to the same scene. Open the patch from **Saved patches** (「保存済みパッチ」) or import the JSON (「読み込み」). Run **Check before applying** (「適用前チェック」) to compare the node path and class, property type, and current value.

4. **Apply the changes and check each row**

   Press **Apply all** (「一括適用」). If a conflict occurs during application, subsequent writes stop. **Undo batch** (「一括Undo」) can restore the applied values in reverse order when that batch is still the latest entry in the undo history.

| Status | What to check next |
| :--- | :--- |
| **Ready** (「適用可」) | Review the current and proposed values before applying |
| **Already changed** (「変更済み」) | The property already has the proposed value, so the write is skipped |
| **Target missing** (「対象なし」) | Return to the scene where the patch was created and check again |
| **Type or property mismatch** (「型・プロパティが一致しない」) | Check whether the property still exists and has the expected type |
| **Current value changed** (「現在値が変化」) | Compare the current value with the recorded starting value before making a new draft |

If the values change as you play, check them in the same scene or pause the game to make the cause of a mismatch easier to identify.

</details>

## Troubleshooting

| Symptom | What to check |
| :--- | :--- |
| GodotProbe does not open | Check that WebView2 Runtime and Visual C++ Redistributable x64 are installed |
| The game does not start or connect | Check the location of the game EXE and PCK, then retry with the original-PCK option off |
| There is too little space for a game copy | Use the storage icon to select a drive with more space |
| The embedded game has captured the cursor | Press **F9** to switch to the Inspector, or **Ctrl+Alt+F9** if the game stops responding |
| Undo reports a conflict | Read the current value in the Inspector to see whether the game has changed it since the edit |

When reporting a bug, include the GodotProbe release, your Windows version, the game's Godot version if known, the launch mode, steps to reproduce, and what you expected versus what you observed. Remove account names, local paths, and save contents from any logs or screenshots before sharing them. [GitHub Issues](https://github.com/Altiveil/GodotProbe/issues)

## Build from source

On Windows, install Go 1.26 or later and PowerShell 7, then run this command from the repository root.

```powershell
pwsh -File scripts/build-release.ps1
```

The build writes the standalone executable, license notices and checksum to `dist/`.

[Go module](desktop/go.mod) · [Release manifest](scripts/release-manifest.json) · [Version number](desktop/version.txt)

## License and credits

Altiveil develops GodotProbe as an unofficial tool. The source code is MIT-licensed. For licenses of bundled libraries and runtimes, see `LICENSES.txt` in the release assets. [MIT License](LICENSE)

| Project | Credits |
| :--- | :--- |
| GodotProbe | **Altiveil** |
| Godot Engine | [Godot contributors](https://godotengine.org/) |
| Wails | [Wails contributors](https://github.com/wailsapp/wails) |
| CPython | [Python Software Foundation](https://www.python.org/psf/) |
