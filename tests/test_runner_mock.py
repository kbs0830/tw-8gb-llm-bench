"""不需要顯卡：假的 Ollama 伺服器＋假的功率取樣器。"""

import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from bench import power, report, runner
from bench.client import Client

STATE = {"delay": 0.0, "size_vram": 100, "calls": 0}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, *objs):
        self.send_response(200)
        self.end_headers()
        for o in objs:
            self.wfile.write((json.dumps(o) + "\n").encode())

    def do_GET(self):
        if self.path == "/api/version":
            self._send({"version": "mock"})
        elif self.path == "/api/tags":
            self._send({"models": [{"name": "m:1", "digest": "abc", "details": {"quantization_level": "Q4"}}]})
        else:
            self._send({"models": [{"name": "m:1", "size": 100 * 2**20,
                                    "size_vram": STATE["size_vram"] * 2**20}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/generate":
            return self._send({"done": True})
        STATE["calls"] += 1
        time.sleep(STATE["delay"])
        try:
            self._send({"message": {"content": "答案：資料不足"}, "done": False},
                       {"done": True, "done_reason": "stop", "eval_count": 5, "eval_duration": 100_000_000})
        except ConnectionError:
            pass
        del body


class FakeSampler:
    def latest(self):
        return power.Sample(time.monotonic(), 50, 40, 1000, 0)

    def window(self, t0, t1, pad=0.5):
        return [power.Sample(t0, 50, 40, 1000, 0), power.Sample((t0 + t1) / 2, 60, 41, 1100, 0),
                power.Sample(t1, 50, 40, 1000, 0)]

    def trim(self):
        pass


class FastGuard(runner.Guard):
    baseline_s = tail_s = 0.01
    poll_s = 0.01


class RunnerMockTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        STATE.update(delay=0.0, size_vram=100, calls=0)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.partial = Path(self.tmp.name) / "p.jsonl"
        self.tasks = [{**t, "key": t["id"]} for t in runner.load_tasks() if t["id"] in ("abstain-01", "transit-01")]
        patcher = mock.patch.object(power, "free_ram_gb", return_value=32.0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_rows(self, **client_args):
        return runner.run_rows(Client(self.url, **client_args), FakeSampler(), "m:1", self.tasks, self.partial,
                               FastGuard(), None)

    def test_scoring_energy_and_resume(self):
        rows, complete = self.run_rows()
        self.assertTrue(complete)
        self.assertEqual([r["passed"] for r in sorted(rows, key=lambda r: r["id"])], [True, False])
        self.assertGreater(rows[0]["net_mwh"], 0)
        self.assertFalse(rows[0]["offloaded"])
        calls = STATE["calls"]
        self.run_rows()
        self.assertEqual(STATE["calls"], calls)  # 續跑不重做

    def test_offload_flag(self):
        STATE["size_vram"] = 40
        rows, _ = self.run_rows()
        self.assertTrue(rows[0]["offloaded"])

    def test_timeout_does_not_hang(self):
        STATE["delay"] = 0.5
        with mock.patch.object(runner, "warm_up"):
            started = time.monotonic()
            rows, complete = self.run_rows(read_timeout=0.1)
        self.assertTrue(complete)
        self.assertTrue(all(r["error"].startswith("TimeoutError") for r in rows))
        self.assertLess(time.monotonic() - started, 5)

    def test_report_checksum_detects_edit(self):
        rows, _ = self.run_rows()
        path = Path(self.tmp.name) / "r.json"
        report.write(path, {"summary": report.summarize(rows), "results": rows})
        self.assertTrue(report.verify(path))
        path.write_text(path.read_text(encoding="utf-8").replace('"passed": false', '"passed": true'), encoding="utf-8")
        self.assertFalse(report.verify(path))


class PowerTest(unittest.TestCase):
    def test_integrate_interpolates_edges(self):
        samples = [power.Sample(t, w, 0, 0, 0) for t, w in ((0, 100), (1, 100), (2, 200))]
        self.assertAlmostEqual(power.integrate_joules(samples, 0.5, 1.5), 50 + 62.5)

    def test_repeat_summary(self):
        rows = [{"key": f"r{k}:a", "id": "a", "net_mwh": v, "reply": "x"} for k, v in ((1, 10), (2, 10.2), (3, 9.8))]
        out = runner.repeat_summary(rows, 3)
        self.assertTrue(out["pass"])
        self.assertAlmostEqual(out["round_total_cv"], 0.02, places=4)


if __name__ == "__main__":
    unittest.main()
