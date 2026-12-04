"""LM Studio provider tests against an in-process fake OpenAI-compatible server (no real LM Studio needed)."""

from __future__ import annotations

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest
from n2b_shared import embeddings, llm, lmstudio
from n2b_shared.config import Settings


class _Fake(BaseHTTPRequestHandler):
    models: list[str] = []
    chat_replies: list[Any] = []  # str content, or int HTTP status to return
    embed_dim = 768
    requests: list[dict[str, Any]] = []

    def log_message(self, *args: Any) -> None:  # silence
        pass

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/v1/models":
            self._send(200, {"data": [{"id": m, "object": "model"} for m in _Fake.models]})
        else:
            self._send(404, {"error": "nope"})

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        _Fake.requests.append({"path": self.path, "body": body, "auth": self.headers.get("Authorization")})
        if self.path == "/v1/chat/completions":
            reply = _Fake.chat_replies.pop(0) if _Fake.chat_replies else "{}"
            if isinstance(reply, tuple):  # ("slow", seconds, content): a busy local model
                threading.Event().wait(reply[1])  # not time.sleep: the configure fixture silences it
                reply = reply[2]
            if isinstance(reply, int):
                self._send(reply, {"error": "boom"})
            else:
                self._send(200, {"choices": [{"message": {"role": "assistant", "content": reply}}]})
        elif self.path == "/v1/embeddings":
            inputs = body["input"]
            data = [{"index": i, "embedding": [float((i + j) % 5 + 1) for j in range(_Fake.embed_dim)]} for i, _ in enumerate(inputs)]
            self._send(200, {"data": list(reversed(data))})  # out of order on purpose
        else:
            self._send(404, {"error": "nope"})


@pytest.fixture
def server():
    _Fake.models = ["google/gemma-4-e2b", "text-embedding-nomic-embed-text-v1.5"]
    _Fake.chat_replies = []
    _Fake.requests = []
    _Fake.embed_dim = 768
    httpd = HTTPServer(("127.0.0.1", 0), _Fake)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}/v1"
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def configure(monkeypatch: pytest.MonkeyPatch):
    def _apply(**overrides: Any) -> Settings:
        hermetic = {  # explicit values so a developer's local .env cannot leak into the tests
            "LLM_PROVIDER": "lmstudio",
            "EMBED_PROVIDER": "local",
            "LMSTUDIO_TIMEOUT": 30,
            "LMSTUDIO_MODEL": "",
            "LMSTUDIO_FAST_MODEL": "",
            "LMSTUDIO_EMBED_MODEL": "",
            "LMSTUDIO_EMBED_QUERY_PREFIX": "",
            "LMSTUDIO_EMBED_DOC_PREFIX": "",
            "LMSTUDIO_API_KEY": "lm-studio",
        }
        s = Settings(**{**hermetic, **overrides})
        for mod in (lmstudio, llm, embeddings):
            monkeypatch.setattr(mod, "get_settings", lambda s=s: s)
        lmstudio.reset_state()
        return s

    monkeypatch.setattr(lmstudio.time, "sleep", lambda *_: None)
    yield _apply
    lmstudio.reset_state()


def _dead_url() -> str:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return f"http://127.0.0.1:{port}/v1"


def test_chat_text_sends_model_auth_and_strips_reasoning(server: str, configure) -> None:
    configure(LMSTUDIO_BASE_URL=server, LMSTUDIO_API_KEY="any-string", LMSTUDIO_MODEL="my-model")
    _Fake.chat_replies = ["<think>hmm</think>\nhello"]
    assert lmstudio.chat_text(system="sys", user="hi") == "hello"
    req = _Fake.requests[-1]
    assert req["body"]["model"] == "my-model"
    assert [m["role"] for m in req["body"]["messages"]] == ["system", "user"]
    assert req["auth"] == "Bearer any-string"


def test_chat_model_autodetect_skips_embedding_models(server: str, configure) -> None:
    configure(LMSTUDIO_BASE_URL=server)
    _Fake.models = ["text-embedding-nomic-embed-text-v1.5", "google/gemma-4-e2b"]
    assert lmstudio.chat_model() == "google/gemma-4-e2b"
    assert lmstudio.embed_model() == "text-embedding-nomic-embed-text-v1.5"


def test_fast_model_override(server: str, configure) -> None:
    configure(LMSTUDIO_BASE_URL=server, LMSTUDIO_MODEL="big", LMSTUDIO_FAST_MODEL="small")
    assert lmstudio.chat_model(fast=True) == "small"
    assert lmstudio.chat_model() == "big"


def test_llm_json_parses_fenced_json(server: str, configure) -> None:
    configure(LMSTUDIO_BASE_URL=server, LMSTUDIO_MODEL="m")
    _Fake.chat_replies = ['Sure!\n```json\n{"ok": true, "n": 2,}\n```']
    assert llm.llm_json("sys", "user") == {"ok": True, "n": 2}


def test_llm_json_retries_once_on_invalid_json(server: str, configure) -> None:
    configure(LMSTUDIO_BASE_URL=server, LMSTUDIO_MODEL="m")
    _Fake.chat_replies = ["I cannot do JSON, sorry", '{"fixed": 1}']
    assert llm.llm_json("sys", "user") == {"fixed": 1}
    assert len([r for r in _Fake.requests if r["path"].endswith("chat/completions")]) == 2


def test_llm_json_returns_none_when_model_never_returns_json(server: str, configure) -> None:
    configure(LMSTUDIO_BASE_URL=server, LMSTUDIO_MODEL="m")
    _Fake.chat_replies = ["nope", "still nope"]
    assert llm.llm_json("sys", "user") is None


def test_server_errors_are_retried_then_degrade_to_none(server: str, configure) -> None:
    configure(LMSTUDIO_BASE_URL=server, LMSTUDIO_MODEL="m")
    _Fake.chat_replies = [500, 500, 500]
    assert llm.llm_json("sys", "user") is None
    _Fake.chat_replies = [500, '{"a": 1}']
    assert llm.llm_json("sys", "user") == {"a": 1}


def test_extract_json_keeps_first_object_when_model_adds_more(server: str, configure) -> None:
    configure(LMSTUDIO_BASE_URL=server, LMSTUDIO_MODEL="m")
    _Fake.chat_replies = ['{"nodes": [1]}\n{"nodes": [2]}\nHope that helps!']
    assert llm.llm_json("sys", "user") == {"nodes": [1]}


def test_model_swap_400_is_retried(server: str, configure) -> None:
    configure(LMSTUDIO_BASE_URL=server, LMSTUDIO_MODEL="m")
    calls = {"n": 0}
    original = _Fake._send

    def flaky(self: _Fake, status: int, payload: dict[str, Any]) -> None:
        if self.path.endswith("chat/completions") and calls["n"] == 0:
            calls["n"] += 1
            return original(self, 400, {"error": 'Failed to load model "m". Error: Operation canceled.'})
        return original(self, status, payload)

    _Fake._send = flaky  # type: ignore[method-assign]
    try:
        _Fake.chat_replies = ["(consumed by the failing call)", '{"a": 1}']
        assert llm.llm_json("sys", "user") == {"a": 1}
        assert calls["n"] == 1
    finally:
        _Fake._send = original  # type: ignore[method-assign]


def test_client_error_is_not_retried(server: str, configure) -> None:
    configure(LMSTUDIO_BASE_URL=server, LMSTUDIO_MODEL="m")
    _Fake.chat_replies = [404, '{"a": 1}']
    assert llm.llm_json("sys", "user") is None
    assert len(_Fake.requests) == 1


def test_unreachable_server_degrades_and_trips_circuit_breaker(configure) -> None:
    configure(LMSTUDIO_BASE_URL=_dead_url(), LMSTUDIO_MODEL="m")
    assert llm.llm_json("sys", "user") is None
    with pytest.raises(lmstudio.LMStudioUnavailable, match="cooling down"):
        lmstudio.chat_text(system="", user="x")


def test_mock_provider_never_calls_the_network(configure) -> None:
    configure(LLM_PROVIDER="mock", LMSTUDIO_BASE_URL=_dead_url())
    assert llm.llm_enabled() is False
    assert llm.llm_json("sys", "user") is None


def test_embeddings_padded_to_db_dimension_with_prefixes(server: str, configure) -> None:
    configure(EMBED_PROVIDER="lmstudio", LMSTUDIO_BASE_URL=server)
    docs = embeddings.embed_texts(["alpha", "beta"])
    assert len(docs) == 2
    assert all(len(v) == embeddings.EMBED_DIM for v in docs)
    assert all(v[768:] == [0.0] * (embeddings.EMBED_DIM - 768) for v in docs)
    assert abs(sum(x * x for x in docs[0]) - 1.0) < 1e-3
    assert docs[0] != docs[1]  # response order restored by `index`
    assert _Fake.requests[-1]["body"]["input"][0] == "search_document: alpha"
    embeddings.embed_query("find me")
    assert _Fake.requests[-1]["body"]["input"][0] == "search_query: find me"


def test_embeddings_larger_than_column_fall_back_to_local(server: str, configure) -> None:
    configure(EMBED_PROVIDER="lmstudio", LMSTUDIO_BASE_URL=server)
    _Fake.embed_dim = embeddings.EMBED_DIM + 8
    out = embeddings.embed_texts(["alpha"])
    assert out == [embeddings._local_embed_one("alpha")]


def test_embeddings_fall_back_to_local_when_server_down(configure) -> None:
    configure(EMBED_PROVIDER="lmstudio", LMSTUDIO_BASE_URL=_dead_url())
    out = embeddings.embed_texts(["alpha", "beta"])
    assert [len(v) for v in out] == [embeddings.EMBED_DIM] * 2
    assert out[0] == embeddings._local_embed_one("alpha")


def test_status_reports_reachability_and_models(server: str, configure) -> None:
    configure(EMBED_PROVIDER="lmstudio", LMSTUDIO_BASE_URL=server, LMSTUDIO_API_KEY="secret-key")
    st = llm.llm_status()
    assert st["llm_provider"] == "lmstudio" and st["llm_active"] is True
    assert st["lmstudio"]["reachable"] is True
    assert st["lmstudio"]["chat_model"] == "google/gemma-4-e2b"
    assert st["lmstudio"]["embed_model"] == "text-embedding-nomic-embed-text-v1.5"
    assert "secret-key" not in json.dumps(st)


def test_status_when_unreachable_never_raises(configure) -> None:
    configure(LMSTUDIO_BASE_URL=_dead_url())
    st = llm.llm_status()
    assert st["lmstudio"]["reachable"] is False
    assert st["lmstudio"]["error"]


def test_graph_extraction_gate_accepts_lmstudio(monkeypatch: pytest.MonkeyPatch, configure) -> None:
    from n2b_worker import analyze_worker as aw

    configure(LLM_PROVIDER="mock")
    assert aw._extract_with_bedrock({"raw_id": "R-1"}) is None
    configure(LLM_PROVIDER="lmstudio")
    monkeypatch.setattr("n2b_shared.llm.llm_json", lambda *a, **k: None)  # model answered nothing usable
    rec = {"raw_id": "R-1", "title": "t", "type": "news", "bucket": "news", "text_normalized": "x"}
    assert aw._extract_with_bedrock(rec) is None  # -> caller falls back to the rule catalog


def test_interactive_budget_gives_up_fast_and_does_not_retry(server: str, configure) -> None:
    configure(LMSTUDIO_BASE_URL=server)
    _Fake.chat_replies = [("slow", 2.0, '{"a": 1}'), '{"a": 1}']
    started = time.monotonic()
    assert llm.llm_json("sys", "user", timeout_sec=0.5) is None
    assert time.monotonic() - started < 1.8
    threading.Event().wait(1.7)  # let the fake finish the abandoned request
    chats = [r for r in _Fake.requests if r["path"] == "/v1/chat/completions"]
    assert len(chats) == 1
    assert llm.llm_json("sys", "user") == {"a": 1}  # a slow answer must not switch the model off for others


def test_interactive_budget_skips_the_json_second_round(server: str, configure) -> None:
    configure(LMSTUDIO_BASE_URL=server)
    _Fake.chat_replies = ["not json at all", '{"late": 1}']
    assert llm.llm_json("sys", "user", timeout_sec=5) is None
    assert len([r for r in _Fake.requests if r["path"] == "/v1/chat/completions"]) == 1
