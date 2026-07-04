"""Provider-agnostic LLM client. One neutral message/tool shape; each provider converts.

Neutral messages:
  {"role": "system"|"user", "text": str}
  {"role": "assistant", "text": str|None, "tool_calls": [ToolCall, ...]}
  {"role": "tool", "tool_call_id": str, "name": str, "content": str}

Neutral tool: {"name", "description", "parameters": <json schema>}.
Providers: AnthropicProvider, OpenAICompatProvider (Qwen/vLLM/SGLang), MockProvider (tests).
"""

from __future__ import annotations

import json
import logging
import random
import time
from dataclasses import dataclass, field

import httpx

log = logging.getLogger("upm.ai.providers")

# Transient failures worth retrying: connection issues + rate limits/overload/5xx.
# 529 is Anthropic's "overloaded" status.
RETRYABLE_STATUS = {429, 500, 502, 503, 529}
RETRYABLE_EXC = (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout,
                 httpx.RemoteProtocolError)


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict


@dataclass
class LLMResult:
    text: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)


def _check(r: httpx.Response) -> httpx.Response:
    """raise_for_status, but keep a slice of the body — provider error messages matter."""
    if r.status_code >= 400:
        raise httpx.HTTPStatusError(
            f"HTTP {r.status_code}: {r.text[:300]}", request=r.request, response=r
        )
    return r


def _backoff_s(attempt: int, response: httpx.Response | None) -> float:
    if response is not None:
        retry_after = response.headers.get("retry-after")
        if retry_after and retry_after.isdigit():
            return min(float(retry_after), 30.0)
    return 0.5 * (2 ** attempt) + random.uniform(0, 0.25)


def _is_retryable(exc: Exception) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in RETRYABLE_STATUS
    return isinstance(exc, RETRYABLE_EXC)


def _post_with_retry(url: str, *, json_body: dict, headers: dict, timeout: float,
                     max_retries: int) -> httpx.Response:
    attempt = 0
    while True:
        try:
            return _check(httpx.post(url, json=json_body, timeout=timeout, headers=headers))
        except Exception as e:  # noqa: BLE001 - classified right below
            if attempt >= max_retries or not _is_retryable(e):
                raise
            wait = _backoff_s(attempt, getattr(e, "response", None))
            log.warning("LLM call failed (%s); retry %d/%d in %.1fs",
                        e, attempt + 1, max_retries, wait)
            time.sleep(wait)
            attempt += 1


class AnthropicProvider:
    def __init__(self, *, api_key: str, model: str, base_url: str | None, max_tokens: int,
                 max_retries: int = 2, prompt_cache: bool = True) -> None:
        self.api_key = api_key
        self.model = model
        self.base = (base_url or "https://api.anthropic.com").rstrip("/")
        self.max_tokens = max_tokens
        self.max_retries = max_retries
        self.prompt_cache = prompt_cache

    def chat(self, messages: list[dict], tools: list[dict]) -> LLMResult:
        system = " ".join(m["text"] for m in messages if m["role"] == "system")
        # cache_control on the system block caches tools + system together (render order is
        # tools -> system -> messages). Below the model's minimum cacheable prefix this
        # silently no-ops, which is harmless.
        system_payload: str | list[dict] = system
        if self.prompt_cache and system:
            system_payload = [
                {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
            ]
        body = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": system_payload,
            "messages": _to_anthropic(messages),
            "tools": [
                {"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
                for t in tools
            ],
        }
        r = _post_with_retry(
            f"{self.base}/v1/messages", json_body=body, timeout=120,
            headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01"},
            max_retries=self.max_retries,
        )
        data = r.json()
        usage = data.get("usage") or {}
        log.debug("anthropic usage: input=%s cache_read=%s cache_write=%s output=%s",
                  usage.get("input_tokens"), usage.get("cache_read_input_tokens"),
                  usage.get("cache_creation_input_tokens"), usage.get("output_tokens"))
        text_parts, calls = [], []
        for block in data.get("content", []):
            if block.get("type") == "text":
                text_parts.append(block["text"])
            elif block.get("type") == "tool_use":
                calls.append(ToolCall(id=block["id"], name=block["name"], args=block.get("input") or {}))
        return LLMResult(text="\n".join(text_parts) or None, tool_calls=calls)


class OpenAICompatProvider:
    """OpenAI-compatible chat-completions (on-prem Qwen via vLLM/SGLang, etc.)."""

    def __init__(self, *, api_key: str | None, model: str, base_url: str, max_tokens: int,
                 max_retries: int = 2, temperature: float | None = None) -> None:
        self.api_key = api_key
        self.model = model
        self.base = base_url.rstrip("/")
        self.max_tokens = max_tokens
        self.max_retries = max_retries
        self.temperature = temperature

    def chat(self, messages: list[dict], tools: list[dict]) -> LLMResult:
        body = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": _to_openai(messages),
            "tools": [
                {"type": "function", "function": {
                    "name": t["name"], "description": t["description"], "parameters": t["parameters"]}}
                for t in tools
            ],
        }
        if self.temperature is not None:
            body["temperature"] = self.temperature
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        r = _post_with_retry(f"{self.base}/chat/completions", json_body=body, timeout=120,
                             headers=headers, max_retries=self.max_retries)
        msg = r.json()["choices"][0]["message"]
        calls = [
            ToolCall(id=tc["id"], name=tc["function"]["name"],
                     args=json.loads(tc["function"].get("arguments") or "{}"))
            for tc in (msg.get("tool_calls") or [])
        ]
        return LLMResult(text=msg.get("content"), tool_calls=calls)

    def stream(self, messages: list[dict], tools: list[dict]):
        """Yield ('text', chunk) as content streams, then ('final', LLMResult) with any
        accumulated tool calls. Real token streaming for Ollama/vLLM/etc.

        Transient failures are retried only until the first chunk is yielded — retrying
        mid-stream would send duplicate tokens to the client."""
        body = {
            "model": self.model, "max_tokens": self.max_tokens, "stream": True,
            "messages": _to_openai(messages),
            "tools": [
                {"type": "function", "function": {
                    "name": t["name"], "description": t["description"], "parameters": t["parameters"]}}
                for t in tools
            ],
        }
        if self.temperature is not None:
            body["temperature"] = self.temperature
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        attempt = 0
        while True:
            text_parts: list[str] = []
            tool_acc: dict[int, dict] = {}
            started = False
            try:
                with httpx.stream("POST", f"{self.base}/chat/completions", json=body,
                                  timeout=180, headers=headers) as r:
                    if r.status_code >= 400:
                        r.read()  # body must be read inside the stream context
                        _check(r)
                    for line in r.iter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        payload = line[5:].strip()
                        if payload == "[DONE]":
                            break
                        try:
                            delta = json.loads(payload)["choices"][0]["delta"]
                        except (json.JSONDecodeError, KeyError, IndexError):
                            continue
                        if delta.get("content"):
                            text_parts.append(delta["content"])
                            started = True
                            yield ("text", delta["content"])
                        for tc in delta.get("tool_calls") or []:
                            acc = tool_acc.setdefault(
                                tc.get("index", 0), {"id": "", "name": "", "args": ""})
                            if tc.get("id"):
                                acc["id"] = tc["id"]
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                acc["name"] = fn["name"]
                            if fn.get("arguments"):
                                acc["args"] += fn["arguments"]
                break
            except Exception as e:  # noqa: BLE001 - classified right below
                if started or attempt >= self.max_retries or not _is_retryable(e):
                    raise
                wait = _backoff_s(attempt, getattr(e, "response", None))
                log.warning("LLM stream failed pre-token (%s); retry %d/%d in %.1fs",
                            e, attempt + 1, self.max_retries, wait)
                time.sleep(wait)
                attempt += 1
        calls = [
            ToolCall(id=a["id"] or f"c{i}", name=a["name"], args=json.loads(a["args"] or "{}"))
            for i, a in sorted(tool_acc.items()) if a["name"]
        ]
        yield ("final", LLMResult(text="".join(text_parts) or None, tool_calls=calls))


class MockProvider:
    """Replays a scripted list of LLMResults — for tests and offline demos."""

    def __init__(self, script: list[LLMResult]) -> None:
        self._script = list(script)

    def chat(self, messages: list[dict], tools: list[dict]) -> LLMResult:
        return self._script.pop(0) if self._script else LLMResult(text="(done)")


def _to_anthropic(messages: list[dict]) -> list[dict]:
    out: list[dict] = []
    for m in messages:
        if m["role"] == "system":
            continue
        if m["role"] == "user":
            out.append({"role": "user", "content": [{"type": "text", "text": m["text"]}]})
        elif m["role"] == "assistant":
            content: list[dict] = []
            if m.get("text"):
                content.append({"type": "text", "text": m["text"]})
            for tc in m.get("tool_calls", []):
                content.append({"type": "tool_use", "id": tc.id, "name": tc.name, "input": tc.args})
            out.append({"role": "assistant", "content": content})
        elif m["role"] == "tool":
            out.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"]}
            ]})
    return out


def _to_openai(messages: list[dict]) -> list[dict]:
    out: list[dict] = []
    for m in messages:
        if m["role"] in ("system", "user"):
            out.append({"role": m["role"], "content": m["text"]})
        elif m["role"] == "assistant":
            entry: dict = {"role": "assistant", "content": m.get("text")}
            if m.get("tool_calls"):
                entry["tool_calls"] = [
                    {"id": tc.id, "type": "function",
                     "function": {"name": tc.name, "arguments": json.dumps(tc.args)}}
                    for tc in m["tool_calls"]
                ]
            out.append(entry)
        elif m["role"] == "tool":
            out.append({"role": "tool", "tool_call_id": m["tool_call_id"], "content": m["content"]})
    return out


# Test/offline hook: set a scripted reply sequence and use UPM_LLM_PROVIDER=mock.
_MOCK_SCRIPT: list[LLMResult] = []


def set_mock_script(script: list[LLMResult]) -> None:
    global _MOCK_SCRIPT
    _MOCK_SCRIPT = list(script)


def get_provider(settings):
    if settings.llm_provider == "mock":
        return MockProvider(_MOCK_SCRIPT)
    if settings.llm_provider == "anthropic":
        if not settings.llm_api_key:
            raise RuntimeError("UPM_LLM_API_KEY required for the anthropic provider")
        return AnthropicProvider(
            api_key=settings.llm_api_key, model=settings.llm_model,
            base_url=settings.llm_base_url, max_tokens=settings.llm_max_tokens,
            max_retries=settings.llm_max_retries, prompt_cache=settings.llm_prompt_cache,
        )
    if settings.llm_provider == "openai":
        if not settings.llm_base_url:
            raise RuntimeError("UPM_LLM_BASE_URL required for the openai-compatible provider")
        return OpenAICompatProvider(
            api_key=settings.llm_api_key, model=settings.llm_model,
            base_url=settings.llm_base_url, max_tokens=settings.llm_max_tokens,
            max_retries=settings.llm_max_retries, temperature=settings.llm_temperature,
        )
    raise RuntimeError("AI is not configured (set UPM_LLM_PROVIDER=anthropic|openai)")
