# Changelog

## v0.0.1 — Initial release

### Runtime inspection

- Launch Windows exports from Godot 3.4 and later in the 3.x series, or Godot 4.x, using supported unencrypted PCK formats
- Follow scene changes in the live SceneTree, search by node name, class, or property value, pick objects from the game view, and pin frequently inspected targets
- Edit properties and collection entries, toggle nodes, inspect resources and signal connections, call methods, and undo supported value edits

### Debugging and state tracking

- Pause and resume from the game with **F8**, run multiline GDScript while paused, and revisit console output, return values, and errors
- Pause when a condition is met, compare A/B snapshots, watch properties, and export watch samples as CSV or timeline events as JSON
- Save state patches, check the target and current value before applying, and reuse edits across launches

### Launch options and distribution

- Run games in an embedded view or a separate window. In embedded mode, **F9** switches between game input and Inspector input
- Launch a session copy or reuse the original PCK where supported, with options to keep or import saves into a separate profile
- Switch between Japanese and English in the GUI, and check the application's version from the **ⓘ** button or `--version`
- Distribute a standalone Windows x64 EXE with a dedicated app icon, bundled Python, license notices, and a SHA-256 checksum

[GitHub release notes](docs/RELEASE-v0.0.1.md)
