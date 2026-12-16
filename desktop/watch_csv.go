package main

import (
	"encoding/csv"
	"encoding/json"
	"errors"
	"io"
	"math"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"unicode"
	"unicode/utf8"
)

type watchRecord struct {
	Timestamp string `json:"timestamp"`
	ObjectID  string `json:"objectId"`
	Object    string `json:"object"`
	Property  string `json:"property"`
	Value     string `json:"value"`
	Numeric   bool   `json:"numeric"`
	Truncated bool   `json:"truncated"`
}

func watchExport(choosePath func() (string, error)) http.HandlerFunc {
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

		var records []watchRecord
		decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 64<<20))
		if err := decoder.Decode(&records); err != nil || len(records) == 0 || len(records) > 16*300 {
			reply("", errors.New("書き出せる監視サンプルがありません"))
			return
		}
		if err := decoder.Decode(new(any)); err != io.EOF {
			reply("", errors.New("監視サンプルの形式が不正です"))
			return
		}
		path, err := choosePath()
		// Wails returns this error when the Windows save dialog is dismissed.
		if err != nil && err.Error() == "cancelled by user" {
			reply("", nil)
			return
		}
		if err == nil && path != "" {
			err = writeWatchCSV(path, records)
		}
		reply(path, err)
	}
}

func writeWatchCSV(path string, records []watchRecord) error {
	file, err := os.CreateTemp(filepath.Dir(path), ".godotprobe-watch-*.csv")
	if err != nil {
		return err
	}
	defer os.Remove(file.Name())
	defer file.Close()

	// Emit a UTF-8 BOM so Excel detects Japanese text when opening the file.
	if _, err := file.WriteString("\ufeff"); err != nil {
		return err
	}
	writer := csv.NewWriter(file)
	if err := writer.Write([]string{"timestamp_utc", "object_id", "object", "property", "value", "truncated"}); err != nil {
		return err
	}
	for _, record := range records {
		value := record.Value
		number, numberErr := strconv.ParseFloat(value, 64)
		if !record.Numeric || numberErr != nil || math.IsNaN(number) || math.IsInf(number, 0) {
			value = spreadsheetText(value)
		}
		if err := writer.Write([]string{
			spreadsheetText(record.Timestamp), "#" + record.ObjectID,
			spreadsheetText(record.Object), spreadsheetText(record.Property), value, strconv.FormatBool(record.Truncated),
		}); err != nil {
			return err
		}
	}
	writer.Flush()
	if err := writer.Error(); err != nil {
		return err
	}
	if err := file.Close(); err != nil {
		return err
	}
	return os.Rename(file.Name(), path)
}

func spreadsheetText(value string) string {
	trimmed := strings.TrimLeftFunc(value, func(r rune) bool { return unicode.IsSpace(r) || r == '\ufeff' })
	first, _ := utf8.DecodeRuneInString(trimmed)
	if strings.HasPrefix(value, "\t") || strings.HasPrefix(value, "\r") || strings.HasPrefix(value, "\n") ||
		strings.ContainsRune("=+-@＝＋－＠", first) {
		return "'" + value
	}
	return value
}
