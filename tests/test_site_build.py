"""Tests for hummbl-physical-ai Cloudflare Pages static site generation."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PUBLIC_DIR = REPO_ROOT / "public"


class TestSiteBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build_script = REPO_ROOT / "tools" / "build_site.py"
        res = subprocess.run([sys.executable, str(build_script)], cwd=str(REPO_ROOT), capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"Build script failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")

    def test_public_directory_structure(self):
        self.assertTrue(PUBLIC_DIR.is_dir(), "public/ directory must exist")
        self.assertTrue((PUBLIC_DIR / "index.html").is_file(), "public/index.html must exist")
        self.assertTrue((PUBLIC_DIR / "_headers").is_file(), "public/_headers must exist")
        self.assertTrue((PUBLIC_DIR / "manifest.json").is_file(), "public/manifest.json must exist")
        self.assertTrue((PUBLIC_DIR / "api" / "data.json").is_file(), "public/api/data.json must exist")
        self.assertTrue((PUBLIC_DIR / "api" / "drivers.json").is_file(), "public/api/drivers.json must exist")

    def test_index_html_zero_external_dependencies(self):
        html = (PUBLIC_DIR / "index.html").read_text(encoding="utf-8")
        self.assertIn("<!DOCTYPE html>", html)
        self.assertIn("HUMMBL Physical AI", html)
        self.assertIn("LeRobot SO-101 Kinematics", html)

        # Zero marginal cost compute floor: no external script tags or CDNs
        self.assertNotIn("cdn.jsdelivr.net", html)
        self.assertNotIn("unpkg.com", html)
        self.assertNotIn("cdnjs.cloudflare.com", html)
        self.assertNotIn("<script src=\"http", html)

    def test_json_endpoints_valid(self):
        for path in [
            PUBLIC_DIR / "api" / "data.json",
            PUBLIC_DIR / "api" / "drivers.json",
            PUBLIC_DIR / "manifest.json"
        ]:
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIsInstance(data, (dict, list))
            if path.name == "data.json":
                self.assertIn("name", data)
                self.assertIn("standard", data)
                self.assertIn("drivers", data)


if __name__ == "__main__":
    unittest.main()
