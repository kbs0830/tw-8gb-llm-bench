"""推理介面：Ollama 原生 /api/chat，或 OpenAI 相容 /v1/chat/completions（llama.cpp server）。"""

from __future__ import annotations

import json
import time
import urllib.request

OPTIONS = {"temperature": 0, "seed": 42, "num_ctx": 4096, "num_predict": 768}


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
        with self._open(path, body) as r:
            for raw in r:
                now = time.monotonic()
                if now - t0 > self.wall_timeout:
                    raise TimeoutError("超過單題時間上限")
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
        if out["done_reason"] is None:
            raise RuntimeError("串流中斷，沒有收到結束訊號")
        out["t0"], out["t1"] = t0, time.monotonic()
        if out["eval_s"] is None and out["eval_count"] and out["ttft_s"] is not None:
            out["eval_s"] = (out["t1"] - t0 - out["ttft_s"]) or None
        return out
