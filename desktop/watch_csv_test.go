package main

import (
	"bytes"
	"encoding/csv"
	"encoding/json"
	"errors"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestWatchExportSavesQuotedValuesAndLeavesNumbersNumeric(t *testing.T) {
	path := filepath.Join(t.TempDir(), "計測.csv")
	handler := watchExport(func() (string, error) { return path, nil })
	records := []watchRecord{
		{Timestamp: "2026-12-12T01:23:00.000Z", ObjectID: "18446744073709551600", Object: "プレイヤー", Property: "速度", Value: "-2.5", Numeric: true},
		{Property: "text", Value: "1,\n\"a\"", Truncated: true},
		{Property: "formula", Value: "  =1+1"},
	}
	body, err := json.Marshal(records)
	if err != nil {
		t.Fatal(err)
	}
	response := httptest.NewRecorder()
	handler(response, httptest.NewRequest("POST", "/watch-export", bytes.NewReader(body)))
	if !strings.Contains(response.Body.String(), `"ok":true`) {
		t.Fatal(response.Body.String())
	}
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.HasPrefix(data, []byte("\ufeff")) {
		t.Fatal("UTF-8 BOM is missing")
	}
	rows, err := csv.NewReader(bytes.NewReader(bytes.TrimPrefix(data, []byte("\ufeff")))).ReadAll()
	if err != nil {
		t.Fatal(err)
	}
	if len(rows) != 4 || rows[1][1] != "#18446744073709551600" || rows[1][2] != "プレイヤー" || rows[1][4] != "-2.5" ||
		rows[2][4] != "1,\n\"a\"" || rows[2][5] != "true" || rows[3][4] != "'  =1+1" {
		t.Fatalf("unexpected CSV: %q", rows)
	}
}

func TestWatchExportCancel(t *testing.T) {
	handler := watchExport(func() (string, error) { return "", errors.New("cancelled by user") })
	response := httptest.NewRecorder()
	handler(response, httptest.NewRequest("POST", "/watch-export", strings.NewReader(`[{"value":"1"}]`)))
	if got := strings.TrimSpace(response.Body.String()); got != `{"ok":true,"path":""}` {
		t.Fatalf("unexpected response: %s", got)
	}
}
