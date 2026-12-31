"""天梯產生器：數字要等於原始 JSON、前緣算對、英文頁沒有漢字、沒有可執行的行內腳本。"""

import csv
import hashlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

from bench import report, site

HAN = re.compile("[\u3000-\u303f\u3400-\u9fff\uf900-\ufaff\uff00-\uffef]")


def model(name, correct, energy):
    return {"name": name, "correct": correct, "energy": energy}


class FrontierTest(unittest.TestCase):
    def test_dominated_tie_and_unmeasured(self):
        models = [model("cheap", 10, 1.0), model("good", 50, 8.0), model("worse", 30, 8.0),
                  model("costly", 40, 20.0), model("twin", 50, 8.0), model("unknown", 99, None)]
        self.assertEqual(site.frontier(models, "correct"), {"cheap", "good", "twin"})


class BuildTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.out = Path(tmp.name)
        cls.boards = site.build(cls.out, cls.out / "pareto.svg")

    def read(self, name):
        return (self.out / name).read_text(encoding="utf-8")

    def test_numbers_come_from_reports(self):
        rows = list(csv.DictReader(io.StringIO(self.read("leaderboard.csv"))))
        self.assertEqual(len(rows), sum(len(b["models"]) for b in self.boards))
        for row in rows:
            folder = site.ROOT / "results" / row["hardware"]
            docs = [json.loads(p.read_text(encoding="utf-8")) for p in folder.glob("*.json")]
            mine = [d for d in docs if d["digest"] == row["digest"]]
            first = next(d for d in mine if "method" not in d and "run" not in d and "correct" in d.get("summary", {}))
            v3 = next(d for d in mine if d.get("method") == "v3")
            self.assertEqual(int(row["correct"]), first["summary"]["correct"])
            self.assertEqual(float(row["gpu_energy_mwh_per_query"]), v3["summary"]["mean_query_mwh"])
            self.assertEqual(float(row["energy_cv"]), v3["summary"]["cv"])

    def test_english_has_no_han(self):
        for name in ("en/index.html", "llms.txt", "leaderboard.csv", "croissant.json"):
            self.assertIsNone(HAN.search(self.read(name)), name)

    def test_limits_are_on_both_pages(self):
        expected = (("index.html", ("只算顯卡", "固定 10 題", "CPU", "同一張卡", "題以內不能排高下")),
                    ("en/index.html", ("GPU board power only", "fixed set of 10", "CPU", "one card", "cannot be ranked")))
        for name, words in expected:
            text = self.read(name)
            for word in words:
                self.assertIn(word, text, name)

    def test_no_inline_code_and_no_external_assets(self):
        for name in ("index.html", "en/index.html"):
            text = self.read(name)
            self.assertIn("default-src 'none'", text)
            for tag in re.findall(r"<script[^>]*>", text):
                self.assertTrue("src=" in tag or 'type="application/json"' in tag, tag)
            self.assertIsNone(re.search(r"<[^>]*\s(on\w+|style)=", text), name)
            # 會被瀏覽器載入的資源不能指到外站，也不能用根路徑（網站在子路徑下）
            self.assertIsNone(re.search(r'(src=|<link rel="(stylesheet|icon)" href=)"(https?:|/)', text), name)
            self.assertIsNone(re.search(r'href="/', text), name)

    def test_public_urls_use_the_project_subpath(self):
        for name, own in (("index.html", site.SITE), ("en/index.html", site.SITE + "en/")):
            text = self.read(name)
            self.assertIn(f'<link rel="canonical" href="{own}">', text)
            for lang, url in (("zh-TW", site.SITE), ("en", site.SITE + "en/"), ("x-default", site.SITE)):
                self.assertIn(f'<link rel="alternate" hreflang="{lang}" href="{url}">', text)
        self.assertIn(f"]({site.SITE}leaderboard.csv)", self.read("llms.txt"))
        doc = json.loads(self.read("croissant.json"))
        self.assertEqual(doc["url"], site.SITE)
        self.assertEqual(doc["distribution"][0]["contentUrl"], site.SITE + "leaderboard.csv")

    def test_croissant_matches_csv(self):
        doc = json.loads(self.read("croissant.json"))
        csv_bytes = (self.out / "leaderboard.csv").read_bytes()
        self.assertEqual(doc["distribution"][0]["sha256"], hashlib.sha256(csv_bytes).hexdigest())
        header = csv_bytes.decode().splitlines()[0].split(",")
        self.assertEqual([f["name"] for f in doc["recordSet"][0]["field"]], header)

    def test_committed_svg_is_current(self):
        committed = (site.ROOT / "docs" / "pareto.svg").read_text(encoding="utf-8")
        self.assertEqual(committed, self.read("pareto.svg"), "請重跑 python -m bench.site")


class LoadTest(unittest.TestCase):
    def test_tampered_and_incomplete_reports(self):
        source = site.ROOT / "results" / "rtx3070-8gb" / "gemma3-1b@Q4_K_M.json"
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            doc = json.loads(source.read_text(encoding="utf-8"))
            doc["complete"] = False
            report.write(folder / source.name, doc)
            self.assertEqual(site.load_board(folder)["models"], [])
            doc["complete"] = True
            report.write(folder / source.name, doc)
            self.assertIsNone(site.load_board(folder)["models"][0]["energy"])
            doc["summary"]["correct"] = 100
            (folder / source.name).write_text(json.dumps(doc), encoding="utf-8")
            with self.assertRaises(ValueError):
                site.load_board(folder)


if __name__ == "__main__":
    unittest.main()
