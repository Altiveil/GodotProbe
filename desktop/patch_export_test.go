package main

import (
	"encoding/json"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestPatchExportKeepsExactValuesAndStructuralIdentity(t *testing.T) {
	path := filepath.Join(t.TempDir(), "状態パッチ.json")
	handler := patchExport(func() (string, error) { return path, nil })
	report := `{"format":"godot-explorer-patch","version":1,"operations":[{"path":"/root/音声","class":"Node","scene":"res://音声.tscn","property":"samples","type":"Int","before":"9223372036854775806","after":"9223372036854775807"}]}`
	response := httptest.NewRecorder()
	handler(response, httptest.NewRequest("POST", "/patch-export", strings.NewReader(report)))
	if !strings.Contains(response.Body.String(), `"ok":true`) {
		t.Fatal(response.Body.String())
	}
	body, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var exported propertyPatch
	if err := json.Unmarshal(body, &exported); err != nil {
		t.Fatal(err)
	}
	if exported.Format != "godot-probe-patch" {
		t.Fatalf("unexpected exported format: %s", exported.Format)
	}
	row := exported.Operations[0]
	if row["path"] != "/root/音声" || row["before"] != "9223372036854775806" || row["after"] != "9223372036854775807" {
		t.Fatalf("unexpected exported row: %v", row)
	}
}
