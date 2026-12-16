"""Regression tests for the public source inventory."""

from pathlib import Path
import runpy
import unittest


check_inventory = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "scripts" / "check-publication.py")
)["check_inventory"]


class PublicationTests(unittest.TestCase):
    manifest = {
        "runtime_sources": ["runtime.gd"],
        "go_sources": ["main.go"],
        "frontend_sources": ["app.js"],
    }
    core = {
        ".gitignore", "LICENSE", "explorer.py", "scripts/release-manifest.json",
        "scripts/build-release.ps1", "scripts/check-publication.py",
        "runtime.gd", "desktop/main.go", "desktop/frontend/app.js",
    }

    def test_documentation_is_independent_of_build_inputs(self):
        docs = {
            "README.md", "README.en.md", "CHANGELOG.md", "shiyou.md",
            "docs/FEATURES.md", "docs/screenshots/godotprobe.png",
        }
        check_inventory(self.core, self.manifest)
        check_inventory(self.core | docs, self.manifest)
        for path in docs:
            with self.subTest(omitted=path):
                check_inventory(self.core | (docs - {path}), self.manifest)

    def test_missing_sources_and_license_still_fail(self):
        for path in ("runtime.gd", "desktop/main.go", "desktop/frontend/app.js", "LICENSE"):
            with self.subTest(omitted=path), self.assertRaisesRegex(ValueError, "missing from Git"):
                check_inventory(self.core - {path}, self.manifest)

    def test_docs_cannot_hide_unexpected_artifacts(self):
        for path in ("docs/game.pck", "docs/screenshots/other.png", "docs/save.sqlite3", "game.log"):
            with self.subTest(extra=path), self.assertRaisesRegex(ValueError, "outside the source allowlist"):
                check_inventory(self.core | {path}, self.manifest)
