package main

import (
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"path/filepath"
)

type timelineEvent struct {
	Sequence int64  `json:"seq"`
	Millis   int64  `json:"ms"`
	Kind     string `json:"kind"`
	ObjectID string `json:"id"`
	Title    string `json:"title"`
	Before   string `json:"before"`
	After    string `json:"after"`
}

type timelineReport struct {
	Version     int             `json:"version"`
	Interrupted bool            `json:"interrupted"`
	Dropped     int64           `json:"dropped"`
	Events      []timelineEvent `json:"events"`
}

func timelineExport(choosePath func() (string, error)) http.HandlerFunc {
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

		var report timelineReport
		decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 8<<20))
		if err := decoder.Decode(&report); err != nil || report.Version != 1 ||
			report.Dropped < 0 || len(report.Events) == 0 || len(report.Events) > 1500 ||
			decoder.Decode(new(any)) != io.EOF {
			reply("", errors.New("保存できるタイムラインがありません"))
			return
		}
		var sequence int64
		for _, event := range report.Events {
			if event.Sequence <= sequence || event.Millis < 0 {
				reply("", errors.New("タイムラインの順序が無効です"))
				return
			}
			sequence = event.Sequence
		}
		path, err := choosePath()
		if err != nil && err.Error() == "cancelled by user" {
			reply("", nil)
			return
		}
		if err == nil && path != "" {
			err = writeJSONReport(path, ".godotprobe-timeline-*.json", report)
		}
		reply(path, err)
	}
}

func writeJSONReport(path, pattern string, report any) error {
	file, err := os.CreateTemp(filepath.Dir(path), pattern)
	if err != nil {
		return err
	}
	defer os.Remove(file.Name())
	defer file.Close()
	encoder := json.NewEncoder(file)
	encoder.SetIndent("", "  ")
	if err := encoder.Encode(report); err != nil {
		return err
	}
	if err := file.Close(); err != nil {
		return err
	}
	return os.Rename(file.Name(), path)
}
