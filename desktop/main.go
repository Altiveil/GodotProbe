package main

import (
	"bufio"
	"embed"
	"encoding/json"
	"fmt"
	"io"
	"io/fs"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"unsafe"

	"github.com/wailsapp/wails/v3/pkg/application"
	"github.com/wailsapp/wails/v3/pkg/events"

	"godotprobe.local/desktop/internal/probeicon"
)

//go:embed frontend/*
var assets embed.FS

//go:embed version.txt
var versionText string

const altiveilGitHub = "https://github.com/Altiveil"

type bridge struct {
	mu     sync.Mutex
	cmd    *exec.Cmd
	input  io.WriteCloser
	output *bufio.Reader
}

func startBridge(root, home string) (*bridge, error) {
	python, err := workerPython(root)
	if err != nil {
		return nil, err
	}
	cmd := exec.Command(python, "-X", "utf8", "-B", "-u", filepath.Join(root, "desktop_worker.py"))
	if home != "" {
		cmd.Env = append(os.Environ(), "GODOTPROBE_HOME="+home)
	} else {
		cmd.Dir = root
	}
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true}
	cmd.Stderr = os.Stderr
	input, err := cmd.StdinPipe()
	if err != nil {
		return nil, err
	}
	output, err := cmd.StdoutPipe()
	if err != nil {
		return nil, err
	}
	if err = cmd.Start(); err != nil {
		return nil, err
	}
	return &bridge{cmd: cmd, input: input, output: bufio.NewReader(output)}, nil
}

func (b *bridge) call(data []byte) ([]byte, error) {
	b.mu.Lock()
	defer b.mu.Unlock()
	if _, err := b.input.Write(append(data, '\n')); err != nil {
		return nil, err
	}
	return b.output.ReadBytes('\n')
}

func droppedGame(files []string) (string, error) {
	if len(files) != 1 {
		return "", fmt.Errorf("ゲームのEXEを1つだけドロップしてください")
	}
	path := files[0]
	if !filepath.IsAbs(path) || !strings.EqualFold(filepath.Ext(path), ".exe") {
		return "", fmt.Errorf("ゲームのEXEをドロップしてください")
	}
	info, err := os.Stat(path)
	if err != nil || !info.Mode().IsRegular() {
		return "", fmt.Errorf("ドロップされたEXEを開けません")
	}
	return path, nil
}

func focusEmbeddedWindow(window *application.WebviewWindow, game uintptr, pid uint32) {
	user32 := syscall.NewLazyDLL("user32.dll")
	getParent := user32.NewProc("GetParent")
	getOwner := user32.NewProc("GetWindowThreadProcessId")
	foreground := user32.NewProc("GetForegroundWindow")
	enabled := user32.NewProc("IsWindowEnabled")
	ping := user32.NewProc("SendMessageTimeoutW")
	setFocus := user32.NewProc("SetFocus")
	host := uintptr(window.NativeWindow())
	targetIsValid := func() bool {
		parent, _, _ := getParent.Call(game)
		active, _, _ := foreground.Call()
		acceptsInput, _, _ := enabled.Call(game)
		var owner uint32
		getOwner.Call(game, uintptr(unsafe.Pointer(&owner)))
		return host != 0 && game != 0 && pid != 0 && parent == host && active == host && owner == pid && acceptsInput != 0
	}
	if !targetIsValid() {
		return
	}
	// Check the game window is responsive before switching focus on the host UI thread.
	var reply uintptr
	if ok, _, _ := ping.Call(game, 0, 0, 0, 0x2, 100, uintptr(unsafe.Pointer(&reply))); ok == 0 {
		return
	}
	application.InvokeAsync(func() {
		if targetIsValid() {
			setFocus.Call(game)
		}
	})
}

func main() {
	if len(os.Args) == 2 && os.Args[1] == "--version" {
		fmt.Println(strings.TrimSpace(versionText))
		return
	}
	verify := len(os.Args) == 2 && os.Args[1] == "--verify-bundle"
	if err := run(verify); err != nil {
		fmt.Fprintln(os.Stderr, err)
		if !verify {
			title, _ := syscall.UTF16PtrFromString("GodotProbe")
			message, _ := syscall.UTF16PtrFromString("GodotProbeを起動できません\n" + err.Error())
			dialog := syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW")
			dialog.Call(0, uintptr(unsafe.Pointer(message)), uintptr(unsafe.Pointer(title)), 0x10)
		}
		os.Exit(1)
	}
}

func run(verify bool) error {
	executable, err := os.Executable()
	if err != nil {
		return err
	}
	if verify && len(embeddedRuntime) == 0 {
		return fmt.Errorf("this executable has no bundled runtime")
	}
	root, home, err := workerDirectories(executable)
	if err != nil {
		return err
	}
	client, err := startBridge(root, home)
	if err != nil {
		return err
	}
	defer func() { client.input.Close(); client.cmd.Wait() }()
	if verify {
		response, err := client.call([]byte(`{"command":"snippets"}`))
		if err != nil {
			return err
		}
		var result struct {
			OK bool `json:"ok"`
		}
		if err := json.Unmarshal(response, &result); err != nil || !result.OK {
			return fmt.Errorf("bundled worker verification failed: %s", response)
		}
		fmt.Println("Bundled worker verified")
		return nil
	}
	frontend, _ := fs.Sub(assets, "frontend")
	icon, err := probeicon.PNG()
	if err != nil {
		return fmt.Errorf("encode GodotProbe icon: %w", err)
	}
	mux := http.NewServeMux()
	mux.Handle("/", application.BundledAssetFileServer(frontend))
	app := application.New(application.Options{
		Name:   "Altiveil GodotProbe",
		Icon:   icon,
		Assets: application.AssetOptions{Handler: mux},
	})
	window := app.Window.NewWithOptions(application.WebviewWindowOptions{
		Title: "Altiveil · GodotProbe", Width: 1280, Height: 840, MinWidth: 960, MinHeight: 620,
		URL: "/", BackgroundColour: application.NewRGB(25, 29, 28),
		Windows:        application.WindowsWindow{Theme: application.Dark},
		EnableFileDrop: true,
	})
	mux.HandleFunc("GET /app-info", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(map[string]string{
			"version": strings.TrimSpace(versionText),
			"github":  altiveilGitHub,
		})
	})
	mux.HandleFunc("POST /open-altiveil", func(w http.ResponseWriter, r *http.Request) {
		if err := app.Browser.OpenURL(altiveilGitHub); err != nil {
			http.Error(w, "Could not open Altiveil GitHub", http.StatusInternalServerError)
			return
		}
		w.WriteHeader(http.StatusNoContent)
	})
	window.OnWindowEvent(events.Common.WindowFilesDropped, func(event *application.WindowEvent) {
		path, err := droppedGame(event.Context().DroppedFiles())
		if err != nil {
			window.EmitEvent("godotprobe:file-drop", map[string]string{"error": err.Error()})
			return
		}
		window.EmitEvent("godotprobe:file-drop", map[string]string{"path": path})
	})
	mux.HandleFunc("/api", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		if r.Method != http.MethodPost {
			http.Error(w, "POST required", 405)
			return
		}
		data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1024*1024))
		if err == nil && !json.Valid(data) {
			err = fmt.Errorf("Invalid JSON")
		}
		if err == nil {
			var response []byte
			response, err = client.call(data)
			if err == nil {
				w.Write(response)
				return
			}
		}
		json.NewEncoder(w).Encode(map[string]any{"ok": false, "error": err.Error()})
	})
	mux.HandleFunc("/choose", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			http.Error(w, "POST required", 405)
			return
		}
		path, err := app.Dialog.OpenFile().AttachToWindow(window).CanChooseFiles(true).
			AddFilter("Godot game", "*.exe").PromptForSingleSelection()
		if err != nil {
			http.Error(w, err.Error(), 500)
			return
		}
		json.NewEncoder(w).Encode(path)
	})
	mux.HandleFunc("/focus-embedded-game", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			http.Error(w, "POST required", http.StatusMethodNotAllowed)
			return
		}
		var target struct {
			HWND uintptr `json:"hwnd"`
			PID  uint32  `json:"pid"`
		}
		if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 256)).Decode(&target); err != nil {
			http.Error(w, "Invalid embedded window", http.StatusBadRequest)
			return
		}
		focusEmbeddedWindow(window, target.HWND, target.PID)
		w.WriteHeader(http.StatusNoContent)
	})
	mux.HandleFunc("/choose-session", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			http.Error(w, "POST required", http.StatusMethodNotAllowed)
			return
		}
		path, err := app.Dialog.OpenFile().AttachToWindow(window).CanChooseFiles(false).
			CanChooseDirectories(true).PromptForSingleSelection()
		w.Header().Set("Content-Type", "application/json")
		if err != nil && err.Error() != "cancelled by user" {
			json.NewEncoder(w).Encode(map[string]any{"ok": false, "error": err.Error()})
			return
		}
		json.NewEncoder(w).Encode(map[string]any{"ok": true, "path": path})
	})
	mux.HandleFunc("/watch-export", watchExport(func() (string, error) {
		return app.Dialog.SaveFile().AttachToWindow(window).CanCreateDirectories(true).
			SetFilename("GodotProbe-watch.csv").AddFilter("CSV", "*.csv").PromptForSingleSelection()
	}))
	mux.HandleFunc("/timeline-export", timelineExport(func() (string, error) {
		return app.Dialog.SaveFile().AttachToWindow(window).CanCreateDirectories(true).
			SetFilename("GodotProbe-timeline.json").AddFilter("JSON", "*.json").PromptForSingleSelection()
	}))
	mux.HandleFunc("/patch-export", patchExport(func() (string, error) {
		return app.Dialog.SaveFile().AttachToWindow(window).CanCreateDirectories(true).
			SetFilename("GodotProbe-patch.json").AddFilter("JSON", "*.json").PromptForSingleSelection()
	}))
	return app.Run()
}
