"""Tests the OpenAI-compatible provider against a tiny local fake server (no internet, no key)."""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

os.environ.setdefault("DATABASE_URL", "postgresql+pg8000://x:x@localhost/x")
os.environ.setdefault("REDIS_URL", "redis://localhost:6380/0")

from app.config import settings  # noqa: E402
from app.services import llm  # noqa: E402

calls = {"n": 0, "last": None}


class FakeAPI(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        calls["n"] += 1
        calls["last"] = body
        if self.headers.get("Authorization") != "Bearer good-key":
            self.send_response(401)
            self.end_headers()
            self.wfile.write(b'{"error": "bad key"}')
            return
        if body["messages"][1]["content"] == "rate-limit-once" and calls["n"] == 1:
            self.send_response(429)
            self.send_header("Retry-After", "0")
            self.end_headers()
            return
        if body.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for piece in ["Hello ", "world"]:
                self.wfile.write(f'data: {json.dumps({"choices": [{"delta": {"content": piece}}]})}\n\n'.encode())
            final = {"choices": [], "usage": {"prompt_tokens": 11, "completion_tokens": 2}}
            self.wfile.write(f"data: {json.dumps(final)}\n\ndata: [DONE]\n\n".encode())
        else:
            reply = {"choices": [{"message": {"content": "Hi there"}}], "usage": {"prompt_tokens": 7, "completion_tokens": 3}}
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(reply).encode())


@pytest.fixture(autouse=True)
def fake_server(monkeypatch):
    server = HTTPServer(("127.0.0.1", 0), FakeAPI)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(settings, "llm_provider", "openai")
    monkeypatch.setattr(settings, "llm_base_url", f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setattr(settings, "llm_api_key", "good-key")
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    calls["n"] = 0
    yield
    server.shutdown()


def test_complete_returns_text_and_usage():
    result = llm.complete("sys", "question")
    assert (result.text, result.input_tokens, result.output_tokens) == ("Hi there", 7, 3)


def test_stream_yields_tokens_then_usage():
    events = list(llm.stream("sys", "question"))
    assert [p for k, p in events if k == "token"] == ["Hello ", "world"]
    assert events[-1] == ("usage", (11, 2))


def test_rate_limit_is_retried():
    assert llm.complete("sys", "rate-limit-once").text == "Hi there"
    assert calls["n"] == 2


def test_bad_key_raises_clear_error(monkeypatch):
    monkeypatch.setattr(settings, "llm_api_key", "wrong")
    with pytest.raises(llm.LLMError) as err:
        llm.complete("sys", "question")
    assert err.value.status == 401


def test_reasoning_settings_are_sent(monkeypatch):
    monkeypatch.setattr(settings, "llm_reasoning_effort", "low")
    llm.complete("sys", "question", max_tokens=300)
    assert calls["last"]["reasoning_effort"] == "low"
    assert calls["last"]["max_tokens"] == 300 + settings.llm_extra_tokens
