package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"syscall"

	"golang.org/x/sys/windows"
)

var embeddedRuntime []byte

type runtimeAsset struct {
	entry  *zip.File
	digest [sha256.Size]byte
}

func workerDirectories(executable string) (root, home string, err error) {
	if len(embeddedRuntime) == 0 {
		root = filepath.Dir(executable)
		if _, err := os.Stat(filepath.Join(root, "desktop_worker.py")); err == nil {
			return root, "", nil
		}
		root, err = filepath.Abs("..")
		return root, "", err
	}

	if err := windows.NewLazySystemDLL("vcruntime140.dll").Load(); err != nil {
		return "", "", fmt.Errorf("Microsoft Visual C++ Redistributable (x64) が必要です: %w", err)
	}

	local, err := os.UserCacheDir()
	if err != nil {
		return "", "", err
	}
	home, err = applicationHome(local)
	if err != nil {
		return "", "", err
	}
	root, err = installRuntime(filepath.Join(home, "runtime"), embeddedRuntime)
	return root, home, err
}

func applicationHome(local string) (string, error) {
	parent := filepath.Join(local, "Altiveil")
	current := filepath.Join(parent, "GodotProbe")
	for _, directory := range []string{current, filepath.Join(parent, "GodotExplorer")} {
		info, err := os.Stat(directory)
		if errors.Is(err, os.ErrNotExist) {
			continue
		}
		if err != nil {
			return "", err
		}
		if !info.IsDir() {
			return "", fmt.Errorf("application data path is not a directory: %s", directory)
		}
		return directory, nil
	}
	return current, nil
}

func runtimeAssets(bundle []byte) (map[string]runtimeAsset, map[string]bool, error) {
	reader, err := zip.NewReader(bytes.NewReader(bundle), int64(len(bundle)))
	if err != nil {
		return nil, nil, err
	}
	files := make(map[string]runtimeAsset)
	directories := map[string]bool{".": true}
	names := make(map[string]bool)
	const maxSize = 128 << 20
	var size uint64
	for _, entry := range reader.File {
		name := strings.TrimSuffix(entry.Name, "/")
		if !fs.ValidPath(name) || name == "." || strings.ContainsAny(name, "\\:") ||
			!filepath.IsLocal(filepath.FromSlash(name)) {
			return nil, nil, fmt.Errorf("invalid runtime asset path %q", entry.Name)
		}
		for _, part := range strings.Split(name, "/") {
			if strings.TrimRight(part, " .") != part {
				return nil, nil, fmt.Errorf("invalid runtime asset path %q", entry.Name)
			}
		}
		if entry.FileInfo().IsDir() {
			continue
		}
		key := strings.ToLower(name)
		if names[key] || !entry.Mode().IsRegular() || entry.UncompressedSize64 > maxSize-size {
			return nil, nil, fmt.Errorf("invalid runtime asset %q", name)
		}
		names[key] = true
		size += entry.UncompressedSize64
		content, err := entry.Open()
		if err != nil {
			return nil, nil, err
		}
		digest, err := runtimeDigest(content)
		content.Close()
		if err != nil {
			return nil, nil, err
		}
		files[name] = runtimeAsset{entry, digest}
		for parent := filepath.Dir(filepath.FromSlash(name)); parent != "."; parent = filepath.Dir(parent) {
			directories[filepath.ToSlash(parent)] = true
		}
	}
	for _, required := range []string{"python/python.exe", "desktop_worker.py", "runtime.gd", "runtime3.gd"} {
		if _, exists := files[required]; !exists {
			return nil, nil, fmt.Errorf("runtime asset missing: %s", required)
		}
	}
	return files, directories, nil
}

func runtimeDigest(file io.Reader) ([sha256.Size]byte, error) {
	hash := sha256.New()
	_, err := io.Copy(hash, file)
	var digest [sha256.Size]byte
	copy(digest[:], hash.Sum(nil))
	return digest, err
}

func runtimeReparse(info fs.FileInfo) bool {
	windows, ok := info.Sys().(*syscall.Win32FileAttributeData)
	return info.Mode()&fs.ModeSymlink != 0 ||
		(ok && windows.FileAttributes&syscall.FILE_ATTRIBUTE_REPARSE_POINT != 0)
}

func validRuntime(root string, files map[string]runtimeAsset, directories map[string]bool) bool {
	count := 0
	err := filepath.WalkDir(root, func(path string, entry fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		info, err := entry.Info()
		if err != nil {
			return err
		}
		if runtimeReparse(info) {
			return fmt.Errorf("unexpected runtime link %s", path)
		}
		relative, err := filepath.Rel(root, path)
		if err != nil {
			return err
		}
		key := filepath.ToSlash(relative)
		if info.IsDir() && directories[key] {
			return nil
		}
		expected, ok := files[key]
		if !ok || !info.Mode().IsRegular() || uint64(info.Size()) != expected.entry.UncompressedSize64 {
			return fmt.Errorf("unexpected runtime file %s", path)
		}
		check, err := os.Open(path)
		if err != nil {
			return err
		}
		digest, err := runtimeDigest(check)
		check.Close()
		if err != nil {
			return err
		}
		if digest != expected.digest {
			return fmt.Errorf("runtime checksum did not match: %s", key)
		}
		count++
		return nil
	})
	return err == nil && count == len(files)
}

func extractRuntime(root string, files map[string]runtimeAsset) error {
	for name, asset := range files {
		path := filepath.Join(root, filepath.FromSlash(name))
		if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
			return err
		}
		in, err := asset.entry.Open()
		if err != nil {
			return err
		}
		out, err := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
		if err != nil {
			in.Close()
			return err
		}
		_, copyErr := io.Copy(out, in)
		closeErr := out.Close()
		in.Close()
		if err := errors.Join(copyErr, closeErr); err != nil {
			return err
		}
	}
	return nil
}

func installRuntime(parent string, bundle []byte) (string, error) {
	files, directories, err := runtimeAssets(bundle)
	if err != nil {
		return "", err
	}
	if err := os.MkdirAll(parent, 0700); err != nil {
		return "", err
	}
	info, err := os.Lstat(parent)
	if err != nil {
		return "", err
	}
	if !info.IsDir() || runtimeReparse(info) {
		return "", fmt.Errorf("invalid runtime cache directory: %s", parent)
	}
	sum := sha256.Sum256(bundle)
	base := hex.EncodeToString(sum[:16])
	var temporary string
	for attempt := 0; attempt < 8; attempt++ {
		name := base
		if attempt > 0 {
			name = fmt.Sprintf("%s-%d", base, attempt)
		}
		destination := filepath.Join(parent, name)
		_, err := os.Lstat(destination)
		if err == nil {
			if validRuntime(destination, files, directories) {
				return destination, nil
			}
			continue
		}
		if !errors.Is(err, os.ErrNotExist) {
			return "", err
		}
		if temporary == "" {
			temporary, err = os.MkdirTemp(parent, ".extract-")
			if err != nil {
				return "", err
			}
			defer os.RemoveAll(temporary)
			if err := extractRuntime(temporary, files); err != nil {
				return "", err
			}
		}
		if err := os.Rename(temporary, destination); err == nil {
			return destination, nil
		} else if _, found := os.Lstat(destination); found != nil {
			return "", err
		}
		// Another launch published the same bundle while this one was extracting.
		if validRuntime(destination, files, directories) {
			return destination, nil
		}
	}
	return "", fmt.Errorf("runtime cache could not be recovered: %s", parent)
}
