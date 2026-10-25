"""Pins down what may go inside the repository's `packages/`.

Houdini reads **every `.json`** in a package directory. It does not care what the name is.
So even a file left as an example like `houdini_mcp_jev_judge.example.json` was read as a real package, and
its placeholder key overwrote the real key, so the judge tool got a 401 (measured). Examples are left as `.json.example`, dodging the extension.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PACKAGES = REPO / "packages"


class PackagesDirTest(unittest.TestCase):
    def test_no_example_json_is_loadable(self) -> None:
        """If an example file ends with `.json`, Houdini reads it as a real package."""
        loadable = [p.name for p in PACKAGES.glob("*.json")]
        offenders = [name for name in loadable if "." in Path(name).stem]
        self.assertEqual(
            offenders,
            [],
            "Every .json in packages/ must be a real package. Examples are left as .json.example.",
        )

    def test_every_package_has_its_pack_directory(self) -> None:
        for path in sorted(PACKAGES.glob("*.json")):
            with self.subTest(package=path.name):
                self.assertTrue(
                    (REPO / path.stem).is_dir(),
                    f"No pack directory matches {path.name}: {path.stem}",
                )

    def test_every_package_is_valid_json_with_hpath(self) -> None:
        for path in sorted(PACKAGES.glob("*.json")) + sorted(PACKAGES.glob("*.json.example")):
            with self.subTest(package=path.name):
                data = json.loads(path.read_text(encoding="utf-8"))
                self.assertIn("hpath", data, f"{path.name} has no hpath")


if __name__ == "__main__":
    unittest.main(verbosity=2)
