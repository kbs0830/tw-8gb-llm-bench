import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from bench import power, runner, v3
from bench.client import Client
from tests.test_runner_mock import STATE, FakeSampler, Handler


class Fast(v3.Rules):
    baseline_s = tail_s = 0.01
    segment_s = 0.02
    wait_cap_s = 0.02
    idle_sd_w = 10.0  # 假取樣器固定回傳 50／60／50 W
    retry_s = after_void_s = 0.01


class V3Test(unittest.TestCase):
    def setUp(self):
        STATE.update(delay=0.0, size_vram=100, calls=0, mode="")
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.client = Client(f"http://127.0.0.1:{server.server_address[1]}")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        for target, name, value in ((power, "free_ram_gb", 32.0), (power, "driver_version", "mock"),
                                    (v3.v2, "cpu_percent", 10.0)):
            patcher = mock.patch.object(target, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def campaign(self):
        log = v3.Log(self.out / "log.jsonl")
        return v3.campaign(self.client, FakeSampler(), None, ["m:1"], log, self.out, "mock", None, Fast, rounds=2)

    def test_clean_environment(self):
        out = self.campaign()["m:1"]
        self.assertEqual((out["valid_rounds"], out["void_rounds"], out["void_segments"]), (2, 0, 0))
        calls = STATE["calls"]
        self.campaign()
        self.assertEqual(STATE["calls"], calls)  # 續跑不重量

    def test_bad_environment_voids_and_gives_up(self):
        with mock.patch.object(power, "free_ram_gb", return_value=1.0):
            out = self.campaign()["m:1"]
        self.assertEqual(out["void_rounds"], Fast.round_voids + 1)
        self.assertTrue(out["failed_by_voids"])
        self.assertIn("low_ram", out["void_reasons"])
        self.assertIsNone(out["summary"])

    def test_other_context_length_is_detected(self):
        client = mock.Mock()
        client.loaded.return_value = [{"name": "m:1", "context_length": 6144}]
        self.assertEqual(v3.foreign(client, "m:1"), ["context_changed"])

    def test_tasks_present(self):
        self.assertEqual(len(runner.REPEAT_IDS), 10)


if __name__ == "__main__":
    unittest.main()
