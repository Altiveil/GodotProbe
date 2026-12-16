package main

import (
	"encoding/json"
	"errors"
	"io"
	"net/http"
)

type propertyPatch struct {
	Format     string              `json:"format"`
	Version    int                 `json:"version"`
	Operations []map[string]string `json:"operations"`
}

func patchExport(choosePath func() (string, error)) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			http.Error(w, "POST required", http.StatusMethodNotAllowed)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		reply := func(path string, err error) {
			if err != nil {
				json.NewEncoder(w).Encode(map[string]any{"ok": false, "error": err.Error()})
				return
			}
			json.NewEncoder(w).Encode(map[string]any{"ok": true, "path": path})
		}

		var patch propertyPatch
		decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 512<<10))
		if err := decoder.Decode(&patch); err != nil || patch.Version != 1 ||
			(patch.Format != "godot-probe-patch" && patch.Format != "godot-explorer-patch") ||
			len(patch.Operations) < 1 ||
			len(patch.Operations) > 64 || decoder.Decode(new(any)) != io.EOF {
			reply("", errors.New("保存できる状態パッチがありません"))
			return
		}
		path, err := choosePath()
		if err != nil && err.Error() == "cancelled by user" {
			reply("", nil)
			return
		}
		if err == nil && path != "" {
			patch.Format = "godot-probe-patch"
			err = writeJSONReport(path, ".godotprobe-patch-*.json", patch)
		}
		reply(path, err)
	}
}
