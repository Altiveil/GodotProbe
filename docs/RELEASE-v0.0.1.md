## GodotProbe v0.0.1

AltiveilによるGodotProbeの初回リリースです。書き出したWindows向けGodotゲームを起動し、シーンやオブジェクトを実行中に調べられます

### 主な機能

- **SceneTreeとInspector**

  シーンの切替を追い、画面から選んだノードのプロパティを編集できます。値検索、ピン留め、参照先やシグナル接続の調査にも対応します

- **停止中のGDScript**

  **F8** でゲームを一時停止し、複数行のコードを実行できます。出力、戻り値、エラーはコンソール履歴から見返せます

- **条件停止・A/B差分・監視**

  条件が成立したときに止めたり、2時点の状態を比べたりできます。監視値はCSV、タイムラインや状態パッチはJSONに保存できます

- **GUI内表示と日英切替**

  GUI内では **F9** でゲームとInspectorの入力を切り替えられます。右上で表示言語を選び、**ⓘ** からGodotProbeのバージョンを確認できます

### ダウンロードと対応範囲

**Assets** の `GodotProbe.exe` を起動してください。Windows x64、WebView2 Runtime、Visual C++ Redistributable x64が必要です。PythonはEXEに同梱しています

| ファイル | 用途 |
| :--- | :--- |
| `GodotProbe.exe` | 単体アプリ |
| `SHA256SUMS.txt` | 配布EXEを照合するSHA-256 |
| `LICENSES.txt` | 本体と同梱コンポーネントのライセンス通知 |

対象はGodot 3.4以降の3系とGodot 4系のWindows向けエクスポートです。対応する非暗号化PCKを使うゲームをGodotProbeから起動できます。暗号化PCKと起動済みプロセスへの接続は対象外です

## English

The first release of GodotProbe lets you launch exported Windows Godot games and inspect their runtime state.

- **Inspect and edit the live scene.** Follow scene changes, pick nodes from the game view, search for properties, edit values, and inspect references and signal connections.
- **Run GDScript while paused.** Press **F8** to pause. Review console output, return values, and errors in the history.
- **Track what changed.** Set pause conditions, compare A/B snapshots, export watch samples as CSV or timeline events as JSON, and save state patches for later use.
- **Choose how to run the game.** Use an embedded view or a separate window. Press **F9** in embedded mode to switch input between the game and Inspector. The upper-right controls switch the UI language and show the application version.

Download `GodotProbe.exe` under **Assets**. The Windows x64 executable includes Python. Windows needs WebView2 Runtime and Visual C++ Redistributable x64. The same release includes `SHA256SUMS.txt` and `LICENSES.txt`.

GodotProbe launches Windows exports from Godot 3.4 or later in the 3.x series and Godot 4.x with supported unencrypted PCK formats. Encrypted PCKs and attaching to an already-running process are unsupported.
