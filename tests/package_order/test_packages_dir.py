"""저장소의 `packages/` 안에 무엇이 들어가도 되는지 고정한다.

Houdini 는 패키지 디렉토리의 **모든 `.json`** 을 읽는다. 이름이 무엇이든
상관하지 않는다. 그래서 `houdini_mcp_jev_judge.example.json` 처럼 예시로 둔
파일도 진짜 패키지로 읽혔고, 거기 든 플레이스홀더 키가 실제 키를 덮어 판정
툴이 401 을 받았다(실측). 예시는 `.json.example` 로 두어 확장자를 비켜 둔다.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PACKAGES = REPO / "packages"


class PackagesDirTest(unittest.TestCase):
    def test_no_example_json_is_loadable(self) -> None:
        """예시 파일이 `.json` 으로 끝나면 Houdini 가 진짜 패키지로 읽는다."""
        loadable = [p.name for p in PACKAGES.glob("*.json")]
        offenders = [name for name in loadable if "." in Path(name).stem]
        self.assertEqual(
            offenders,
            [],
            "packages/ 의 .json 은 전부 진짜 패키지여야 한다. 예시는 .json.example 로 둔다.",
        )

    def test_every_package_has_its_pack_directory(self) -> None:
        for path in sorted(PACKAGES.glob("*.json")):
            with self.subTest(package=path.name):
                self.assertTrue(
                    (REPO / path.stem).is_dir(),
                    f"{path.name} 에 맞는 팩 디렉토리가 없다: {path.stem}",
                )

    def test_every_package_is_valid_json_with_hpath(self) -> None:
        for path in sorted(PACKAGES.glob("*.json")) + sorted(PACKAGES.glob("*.json.example")):
            with self.subTest(package=path.name):
                data = json.loads(path.read_text(encoding="utf-8"))
                self.assertIn("hpath", data, f"{path.name} 에 hpath 가 없다")


if __name__ == "__main__":
    unittest.main(verbosity=2)
