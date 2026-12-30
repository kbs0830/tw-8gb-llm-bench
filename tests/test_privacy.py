"""公開倉庫：題庫、結果、文件不得出現本機路徑、使用者名稱、主機名稱。"""

import getpass
import platform
import re
import unittest
from pathlib import Path

from bench import report

ROOT = Path(__file__).resolve().parent.parent


class PrivacyTest(unittest.TestCase):
    def test_no_local_identifiers(self):
        words = {w.lower() for w in (platform.node(), getpass.getuser()) if len(w) >= 3} - {"user", "runner", "root"}
        pattern = re.compile(r"[A-Za-z]:\\{1,2}(Users|Dev)|/home/\w+|/Users/\w+|192\.168\.\d+")
        for folder in ("bench", "results", "docs"):
            for path in (ROOT / folder).rglob("*"):
                if path.suffix not in {".py", ".json", ".jsonl", ".md"} or "tmp" in path.parts:
                    continue
                text = path.read_text(encoding="utf-8")
                self.assertIsNone(pattern.search(text), path.name)
                for w in words:
                    self.assertNotIn(w, text.lower(), path.name)

    def test_committed_reports_checksum(self):
        for path in (ROOT / "results").glob("*/*.json"):
            self.assertTrue(report.verify(path), path.name)


if __name__ == "__main__":
    unittest.main()
