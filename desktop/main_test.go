package main

import (
	"os"
	"path/filepath"
	"testing"
)

func TestDroppedGameRequiresOneExistingExecutableFile(t *testing.T) {
	root := t.TempDir()
	exe := filepath.Join(root, "テスト.EXE")
	if err := os.WriteFile(exe, nil, 0600); err != nil {
		t.Fatal(err)
	}
	folder := filepath.Join(root, "folder.exe")
	if err := os.Mkdir(folder, 0700); err != nil {
		t.Fatal(err)
	}
	if got, err := droppedGame([]string{exe}); err != nil || got != exe {
		t.Fatalf("droppedGame() = %q, %v; want %q", got, err, exe)
	}
	for name, paths := range map[string][]string{
		"empty":     nil,
		"multiple":  {exe, exe},
		"relative":  {"game.exe"},
		"extension": {filepath.Join(root, "game.pck")},
		"missing":   {filepath.Join(root, "missing.exe")},
		"directory": {folder},
	} {
		t.Run(name, func(t *testing.T) {
			if got, err := droppedGame(paths); err == nil || got != "" {
				t.Fatalf("droppedGame(%v) = %q, %v; want an error", paths, got, err)
			}
		})
	}
}
