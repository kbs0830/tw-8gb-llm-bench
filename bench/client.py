"""推理介面：Ollama 原生 /api/chat，或 OpenAI 相容 /v1/chat/completions（llama.cpp server）。"""

from __future__ import annotations

import json
import socket
import threading
import time
import urllib.request

OPTIONS = {"temperature": 0, "seed": 42, "num_ctx": 4096, "num_predict": 768}
MAX_LINE = 1 << 20  # 串流單行上限 1 MiB
MAX_RESPONSE = 8 << 20  # 整個回應上限 8 MiB


def _lines(r, stop: threading.Event):
    """自己切行：不用等換行就能檢查大小與中止訊號。"""
    buf, total = b"", 0
    while not stop.is_set():
        piece = r.read1(65536)
        if not piece:
            if buf:
                yield buf
            return
        total += len(piece)
        if total > MAX_RESPONSE:
            raise RuntimeError("回應超過大小上限")
        *done, buf = (buf + piece).split(b"\n")
        if len(buf) > MAX_LINE or any(len(x) > MAX_LINE for x in done):
            raise RuntimeError("單行超過大小上限")
        yield from done


class Client:
    def __init__(self, url: str, backend: str = "ollama", read_timeout: float = 120, wall_timeout: float = 300):
        self.url = url.rstrip("/")
        self.backend = backend
        self.read_timeout = read_timeout
        self.wall_timeout = wall_timeout

    def _open(self, path: str, body: dict | None = None, timeout: float | None = None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, headers={"Content-Type": "application/json"})
        return urllib.request.urlopen(req, timeout=timeout or self.read_timeout)

    def _json(self, path: str, body: dict | None = None):
        with self._open(path, body, timeout=60) as r:
            return json.load(r)

    def version(self) -> str:
        return self._json("/api/version")["version"] if self.backend == "ollama" else "openai-compatible"

    def models(self) -> list[dict]:
        if self.backend != "ollama":
            return [{"name": m["id"], "digest": None, "details": {}} for m in self._json("/v1/models")["data"]]
        return self._json("/api/tags")["models"]

    def capabilities(self, model: str) -> list[str]:
        if self.backend != "ollama":
            return ["completion"]
        return self._json("/api/show", {"model": model}).get("capabilities", ["completion"])

    def loaded(self) -> list[dict]:
        return self._json("/api/ps")["models"] if self.backend == "ollama" else []

    def unload(self, model: str) -> None:
        if self.backend == "ollama":
            self._json("/api/generate", {"model": model, "keep_alive": 0})

    def chat(self, model: str, system: str, user: str) -> dict:
        """串流呼叫；回傳 reply、ttft_s、t0、t1、eval_count、eval_s、done_reason。逾時丟 TimeoutError。"""
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        if self.backend == "ollama":
            path = "/api/chat"
            body = {"model": model, "messages": messages, "stream": True, "keep_alive": "10m", "options": OPTIONS}
        else:
            path = "/v1/chat/completions"
            body = {"model": model, "messages": messages, "stream": True, "temperature": 0,
                    "seed": OPTIONS["seed"], "max_tokens": OPTIONS["num_predict"],
                    "stream_options": {"include_usage": True}}
        out = {"reply": "", "ttft_s": None, "eval_count": None, "eval_s": None, "done_reason": None}
        t0 = time.monotonic()
        stop, box = threading.Event(), {}

        def work():
            try:
                self._stream(path, body, out, t0, stop, box)
            except BaseException as e:  # noqa: BLE001 交回主執行緒再丟
                box["error"] = e

        worker = threading.Thread(target=work, daemon=True)
        worker.start()
        worker.join(self.wall_timeout)
        if worker.is_alive():  # 不管卡在連線、表頭還是沒換行的資料，時間到就放棄
            stop.set()
            try:
                box["response"].fp.raw._sock.shutdown(socket.SHUT_RDWR)
            except (KeyError, AttributeError, OSError):
                pass
            raise TimeoutError("超過單題時間上限")
        if "error" in box:
            raise box["error"]
        if out["done_reason"] is None:
            raise RuntimeError("串流中斷，沒有收到結束訊號")
        out["t0"], out["t1"] = t0, time.monotonic()
        if out["eval_s"] is None and out["eval_count"] and out["ttft_s"] is not None:
            out["eval_s"] = (out["t1"] - t0 - out["ttft_s"]) or None
        return out

    def _stream(self, path, body, out, t0, stop, box) -> None:
        with self._open(path, body) as r:
            box["response"] = r
            for raw in _lines(r, stop):
                now = time.monotonic()
                line = raw.decode("utf-8").strip().removeprefix("data: ")
                if not line or line == "[DONE]":
                    continue
                chunk = json.loads(line)
                if "error" in chunk:
                    raise RuntimeError(str(chunk["error"])[:200])
                if self.backend == "ollama":
                    piece = chunk.get("message", {}).get("content", "")
                    if chunk.get("done"):
                        out["eval_count"] = chunk.get("eval_count")
                        out["eval_s"] = (chunk.get("eval_duration") or 0) / 1e9 or None
                        out["done_reason"] = chunk.get("done_reason")
                else:
                    choice = (chunk.get("choices") or [{}])[0]
                    piece = choice.get("delta", {}).get("content") or ""
                    out["done_reason"] = choice.get("finish_reason") or out["done_reason"]
                    if chunk.get("usage"):
                        out["eval_count"] = chunk["usage"].get("completion_tokens")
                if piece:
                    out["ttft_s"] = out["ttft_s"] if out["ttft_s"] is not None else now - t0
                    out["reply"] += piece
