package main

import (
	"encoding/json"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestTimelineExportSavesFilteredObservations(t *testing.T) {
	path := filepath.Join(t.TempDir(), "記録.json")
	handler := timelineExport(func() (string, error) { return path, nil })
	body := `{"version":1,"dropped":3,"interrupted":true,"events":[{"seq":4,"ms":10,"kind":"watch","id":"18446744073709551600","title":"速度","before":"9","after":"3"}]}`
	response := httptest.NewRecorder()
	handler(response, httptest.NewRequest("POST", "/timeline-export", strings.NewReader(body)))
	if !strings.Contains(response.Body.String(), `"ok":true`) {
		t.Fatal(response.Body.String())
	}
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var report timelineReport
	if err := json.Unmarshal(data, &report); err != nil {
		t.Fatal(err)
	}
	if len(report.Events) != 1 || report.Events[0].ObjectID != "18446744073709551600" ||
		report.Events[0].Title != "速度" || report.Events[0].After != "3" || !report.Interrupted || report.Dropped != 3 {
		t.Fatalf("unexpected report: %+v", report)
	}
}

func TestTimelineExportRejectsAnUnorderedReportBeforeOpeningDialog(t *testing.T) {
	handler := timelineExport(func() (string, error) {
		t.Fatal("Unexpected save dialog")
		return "", nil
	})
	response := httptest.NewRecorder()
	body := `{"version":1,"events":[{"seq":2},{"seq":1}]}`
	handler(response, httptest.NewRequest("POST", "/timeline-export", strings.NewReader(body)))
	if !strings.Contains(response.Body.String(), `"ok":false`) {
		t.Fatal(response.Body.String())
	}
}
