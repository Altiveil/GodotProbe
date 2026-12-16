package main

import (
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
)

func workerPython(root string) (string, error) {
	directory := filepath.Join(root, "python")
	if info, err := os.Stat(directory); err == nil {
		if !info.IsDir() {
			return "", fmt.Errorf("Python runtime path is not a directory: %s", directory)
		}
		python := filepath.Join(directory, "python.exe")
		runtime, err := os.Stat(python)
		if err != nil {
			return "", fmt.Errorf("Bundled Python executable: %w", err)
		}
		if !runtime.Mode().IsRegular() {
			return "", fmt.Errorf("Bundled Python is not a regular file: %s", python)
		}
		return python, nil
	} else if !errors.Is(err, os.ErrNotExist) {
		return "", err
	}
	return exec.LookPath("python")
}
