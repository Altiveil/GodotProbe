package main

import (
	"os"
	"path/filepath"
	"testing"
)

func TestWorkerPrefersBundledPythonWithAnEmptyPath(t *testing.T) {
	t.Setenv("PATH", "")
	root := t.TempDir()
	directory := filepath.Join(root, "python")
	if err := os.Mkdir(directory, 0700); err != nil {
		t.Fatal(err)
	}
	expected := filepath.Join(directory, "python.exe")
	if _, err := workerPython(root); err == nil {
		t.Fatal("Incomplete bundle was accepted")
	}
	if err := os.WriteFile(expected, []byte("fixture"), 0600); err != nil {
		t.Fatal(err)
	}
	if actual, err := workerPython(root); err != nil || actual != expected {
		t.Fatalf("workerPython = %q, %v", actual, err)
	}
}
