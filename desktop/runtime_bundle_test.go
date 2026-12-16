package main

import (
	"archive/zip"
	"bytes"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
)

func TestApplicationHomePreservesLegacyData(t *testing.T) {
	local := t.TempDir()
	legacy := filepath.Join(local, "Altiveil", "GodotExplorer")
	current := filepath.Join(local, "Altiveil", "GodotProbe")
	check := func(want string) {
		t.Helper()
		got, err := applicationHome(local)
		if err != nil || got != want {
			t.Fatalf("applicationHome() = %q, %v; want %q", got, err, want)
		}
	}
	check(current)
	if err := os.MkdirAll(legacy, 0700); err != nil {
		t.Fatal(err)
	}
	check(legacy)
	if err := os.Mkdir(current, 0700); err != nil {
		t.Fatal(err)
	}
	check(current)
}

func demoRuntime(t *testing.T, extra string) []byte {
	t.Helper()
	var bundle bytes.Buffer
	archive := zip.NewWriter(&bundle)
	files := []string{"python/python.exe", "desktop_worker.py", "runtime.gd", "runtime3.gd"}
	if extra != "" {
		files = append(files, extra)
	}
	for _, file := range files {
		entry, err := archive.Create(file)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := entry.Write([]byte("fixture: " + file)); err != nil {
			t.Fatal(err)
		}
	}
	if err := archive.Close(); err != nil {
		t.Fatal(err)
	}
	return bundle.Bytes()
}

func TestInstallRuntimeReusesVerifiedContentsAndRepairsCorruption(t *testing.T) {
	cache := t.TempDir()
	bundle := demoRuntime(t, "")
	first, err := installRuntime(cache, bundle)
	if err != nil {
		t.Fatal(err)
	}
	second, err := installRuntime(cache, bundle)
	if err != nil || first != second {
		t.Fatalf("cache reuse = %q, %v", second, err)
	}

	script := filepath.Join(first, "desktop_worker.py")
	if err := os.WriteFile(script, []byte("changed: desktop_worker.py"), 0600); err != nil {
		t.Fatal(err)
	}
	repaired, err := installRuntime(cache, bundle)
	if err != nil || repaired == first {
		t.Fatalf("cache repair = %q, %v", repaired, err)
	}
	expected, err := os.ReadFile(filepath.Join(repaired, "desktop_worker.py"))
	if err != nil || string(expected) != "fixture: desktop_worker.py" {
		t.Fatalf("unexpected repaired file %q, %v", expected, err)
	}
	reused, err := installRuntime(cache, bundle)
	if err != nil || reused != repaired {
		t.Fatalf("repaired cache reuse = %q, %v", reused, err)
	}
}

func TestInstallRuntimeConcurrentLaunchesShareOneBundle(t *testing.T) {
	cache := t.TempDir()
	bundle := demoRuntime(t, "")
	const launches = 5
	type result struct {
		path string
		err  error
	}
	results := make(chan result, launches)
	var workers sync.WaitGroup
	for range launches {
		workers.Go(func() {
			path, err := installRuntime(cache, bundle)
			results <- result{path, err}
		})
	}
	workers.Wait()
	close(results)
	var first string
	for result := range results {
		if result.err != nil {
			t.Fatal(result.err)
		}
		if first != "" && first != result.path {
			t.Fatal("Concurrent workers used different runtime directories")
		}
		first = result.path
	}
	items, err := os.ReadDir(cache)
	if err != nil || len(items) != 1 {
		t.Fatalf("runtime cache contains unexpected items: %v, %v", items, err)
	}
}

func TestInstallRuntimeRejectsPathsOutsideBundle(t *testing.T) {
	for _, path := range []string{"../outside", "python\\redirect.dll", "python/worker.exe:shadow", "python/file. "} {
		t.Run(path, func(t *testing.T) {
			cache := t.TempDir()
			_, err := installRuntime(cache, demoRuntime(t, path))
			if err == nil || !strings.Contains(err.Error(), "invalid runtime asset path") {
				t.Fatalf("invalid path accepted: %q (%v)", path, err)
			}
		})
	}
}
