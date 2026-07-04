"""LLM provider retry behavior: transient failures retry with backoff; 4xx do not;
streams retry only before the first yielded token."""

from __future__ import annotations

from contextlib import contextmanager

import httpx
import pytest
from upm_backend.ai import providers as P


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(P.time, "sleep", lambda s: None)


def _resp(status: int, payload: dict | None = None, headers: dict | None = None) -> httpx.Response:
    return httpx.Response(
        status, json=payload or {}, headers=headers or {},
        request=httpx.Request("POST", "http://llm.test"),
    )


ANTHROPIC_OK = {
    "content": [{"type": "text", "text": "hello"}],
    "usage": {"input_tokens": 10, "output_tokens": 2},
}


def test_anthropic_retries_connect_error_then_succeeds(monkeypatch):
    calls = []

    def fake_post(url, **kw):
        calls.append(kw)
        if len(calls) == 1:
            raise httpx.ConnectError("refused", request=httpx.Request("POST", url))
        return _resp(200, ANTHROPIC_OK)

    monkeypatch.setattr(P.httpx, "post", fake_post)
    p = P.AnthropicProvider(api_key="k", model="m", base_url=None, max_tokens=100, max_retries=2)
    out = p.chat([{"role": "user", "text": "hi"}], [])
    assert out.text == "hello"
    assert len(calls) == 2


def test_anthropic_retries_429_and_honors_retry_after(monkeypatch):
    calls = []

    def fake_post(url, **kw):
        calls.append(kw)
        if len(calls) == 1:
            return _resp(429, {}, {"retry-after": "0"})
        return _resp(200, ANTHROPIC_OK)

    monkeypatch.setattr(P.httpx, "post", fake_post)
    p = P.AnthropicProvider(api_key="k", model="m", base_url=None, max_tokens=100, max_retries=2)
    assert p.chat([{"role": "user", "text": "hi"}], []).text == "hello"
    assert len(calls) == 2


def test_400_is_not_retried_and_carries_body(monkeypatch):
    calls = []

    def fake_post(url, **kw):
        calls.append(kw)
        return httpx.Response(400, text="bad tool schema",
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(P.httpx, "post", fake_post)
    p = P.AnthropicProvider(api_key="k", model="m", base_url=None, max_tokens=100, max_retries=2)
    with pytest.raises(httpx.HTTPStatusError, match="bad tool schema"):
        p.chat([{"role": "user", "text": "hi"}], [])
    assert len(calls) == 1


def test_retries_exhaust_and_raise(monkeypatch):
    calls = []

    def fake_post(url, **kw):
        calls.append(kw)
        raise httpx.ConnectError("refused", request=httpx.Request("POST", url))

    monkeypatch.setattr(P.httpx, "post", fake_post)
    p = P.OpenAICompatProvider(api_key=None, model="m", base_url="http://llm.test/v1",
                               max_tokens=100, max_retries=1)
    with pytest.raises(httpx.ConnectError):
        p.chat([{"role": "user", "text": "hi"}], [])
    assert len(calls) == 2  # initial + 1 retry


def test_anthropic_prompt_cache_shapes_system_block(monkeypatch):
    seen = {}

    def fake_post(url, **kw):
        seen["body"] = kw["json"]
        return _resp(200, ANTHROPIC_OK)

    monkeypatch.setattr(P.httpx, "post", fake_post)
    p = P.AnthropicProvider(api_key="k", model="m", base_url=None, max_tokens=100,
                            prompt_cache=True)
    p.chat([{"role": "system", "text": "be brief"}, {"role": "user", "text": "hi"}], [])
    assert seen["body"]["system"] == [
        {"type": "text", "text": "be brief", "cache_control": {"type": "ephemeral"}}
    ]

    p2 = P.AnthropicProvider(api_key="k", model="m", base_url=None, max_tokens=100,
                             prompt_cache=False)
    p2.chat([{"role": "system", "text": "be brief"}, {"role": "user", "text": "hi"}], [])
    assert seen["body"]["system"] == "be brief"


def test_temperature_sent_only_when_set(monkeypatch):
    seen = {}

    def fake_post(url, **kw):
        seen["body"] = kw["json"]
        return _resp(200, {"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(P.httpx, "post", fake_post)
    P.OpenAICompatProvider(api_key=None, model="m", base_url="http://llm.test/v1",
                           max_tokens=10).chat([{"role": "user", "text": "hi"}], [])
    assert "temperature" not in seen["body"]
    P.OpenAICompatProvider(api_key=None, model="m", base_url="http://llm.test/v1",
                           max_tokens=10, temperature=0.2).chat(
        [{"role": "user", "text": "hi"}], [])
    assert seen["body"]["temperature"] == 0.2


# ----- streaming: retry only before the first yielded token ---------------------

class _FakeStream:
    def __init__(self, lines: list[str], *, fail_at_open=False, fail_after_lines=False):
        self.status_code = 200
        self._lines = lines
        self._fail_at_open = fail_at_open
        self._fail_after = fail_after_lines

    def read(self):
        pass

    def iter_lines(self):
        yield from self._lines
        if self._fail_after:
            raise httpx.ReadTimeout("mid-stream drop")


def _stream_factory(responses: list[_FakeStream], attempts: list[int]):
    @contextmanager
    def fake_stream(method, url, **kw):
        attempts.append(1)
        r = responses[len(attempts) - 1]
        if r._fail_at_open:
            raise httpx.ConnectError("refused", request=httpx.Request(method, url))
        yield r

    return fake_stream


TOKEN_LINE = 'data: {"choices": [{"delta": {"content": "hi"}}]}'


def test_stream_retries_before_first_token(monkeypatch):
    attempts: list[int] = []
    monkeypatch.setattr(P.httpx, "stream", _stream_factory(
        [_FakeStream([], fail_at_open=True), _FakeStream([TOKEN_LINE, "data: [DONE]"])],
        attempts,
    ))
    p = P.OpenAICompatProvider(api_key=None, model="m", base_url="http://llm.test/v1",
                               max_tokens=10, max_retries=2)
    events = list(p.stream([{"role": "user", "text": "hi"}], []))
    assert len(attempts) == 2
    assert ("text", "hi") in events
    final = events[-1]
    assert final[0] == "final" and final[1].text == "hi"


def test_stream_does_not_retry_after_first_token(monkeypatch):
    attempts: list[int] = []
    monkeypatch.setattr(P.httpx, "stream", _stream_factory(
        [_FakeStream([TOKEN_LINE], fail_after_lines=True),
         _FakeStream([TOKEN_LINE, "data: [DONE]"])],
        attempts,
    ))
    p = P.OpenAICompatProvider(api_key=None, model="m", base_url="http://llm.test/v1",
                               max_tokens=10, max_retries=2)
    with pytest.raises(httpx.ReadTimeout):
        list(p.stream([{"role": "user", "text": "hi"}], []))
    assert len(attempts) == 1
