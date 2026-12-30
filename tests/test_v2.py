import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from bench import power, runner, v2
from bench.client import Client
from tests.test_runner_mock import STATE, FakeSampler, Handler


class Fast(v2.Plan):
    baseline_s = tail_s = 0.01
    segment_s = 0.02
    stable_timeout_s = stable_temp_s = 0.01


class V2Test(unittest.TestCase):
    def test_segment_and_resume_keeps_reps(self):
        STATE.update(delay=0.0, size_vram=100, calls=0, mode="")
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        client = Client(f"http://127.0.0.1:{server.server_address[1]}")
        with tempfile.TemporaryDirectory() as d, mock.patch.object(power, "free_ram_gb", return_value=32.0), \
                mock.patch.object(power, "driver_version", return_value="mock"):
            out = v2.energy(client, FakeSampler(), None, ["m:1"], Path(d), "mock", None, Fast, rounds=2)
            rows = v2.read_jsonl(Path(d) / "tmp" / "v2-m-1.jsonl")
            self.assertEqual(len(rows), 20)
            for q in runner.REPEAT_IDS:
                self.assertEqual(len({r["reps"] for r in rows if r["id"] == q}), 1, q)
            self.assertIn("cv", out["m:1"])
            calls = STATE["calls"]
            v2.energy(client, FakeSampler(), None, ["m:1"], Path(d), "mock", None, Fast, rounds=2)
            self.assertEqual(STATE["calls"], calls)

    def test_gate(self):
        def rows(values):
            return [{"round": k, "id": q, "net_mwh_per_query": v}
                    for k, v in enumerate(values, 1) for q in runner.REPEAT_IDS]

        self.assertTrue(v2.summarize(rows([10, 10.2, 9.8, 10, 10]), 5)["pass"])
        self.assertFalse(v2.summarize(rows([10, 12, 8, 10, 10]), 5)["pass"])
        self.assertIsNone(v2.summarize(rows([10, 10]), 5))

    def test_unstable_start_times_out(self):
        class Noisy(FakeSampler):
            def window(self, t0, t1, pad=0.5):
                return [power.Sample(time.monotonic(), w, 40, 0, 0) for w in (40, 60)]

        self.assertEqual(v2.wait_stable(Noisy(), Fast), ["unstable_start"])


if __name__ == "__main__":
    unittest.main()
