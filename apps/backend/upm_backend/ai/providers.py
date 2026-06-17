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
from dataclasses import dataclass, field

import httpx


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict


@dataclass
class LLMResult:
    text: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)


class AnthropicProvider:
    def __init__(self, *, api_key: str, model: str, base_url: str | None, max_tokens: int) -> None:
        self.api_key = api_key
        self.model = model
        self.base = (base_url or "https://api.anthropic.com").rstrip("/")
        self.max_tokens = max_tokens

    def chat(self, messages: list[dict], tools: list[dict]) -> LLMResult:
        system = " ".join(m["text"] for m in messages if m["role"] == "system")
        body = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": _to_anthropic(messages),
            "tools": [
                {"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
                for t in tools
            ],
        }
        r = httpx.post(
            f"{self.base}/v1/messages", json=body, timeout=120,
            headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01"},
        )
        r.raise_for_status()
        data = r.json()
        text_parts, calls = [], []
        for block in data.get("content", []):
            if block.get("type") == "text":
                text_parts.append(block["text"])
            elif block.get("type") == "tool_use":
                calls.append(ToolCall(id=block["id"], name=block["name"], args=block.get("input") or {}))
        return LLMResult(text="\n".join(text_parts) or None, tool_calls=calls)


class OpenAICompatProvider:
    """OpenAI-compatible chat-completions (on-prem Qwen via vLLM/SGLang, etc.)."""

    def __init__(self, *, api_key: str | None, model: str, base_url: str, max_tokens: int) -> None:
        self.api_key = api_key
        self.model = model
        self.base = base_url.rstrip("/")
        self.max_tokens = max_tokens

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
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        r = httpx.post(f"{self.base}/chat/completions", json=body, timeout=120, headers=headers)
        r.raise_for_status()
        msg = r.json()["choices"][0]["message"]
        calls = [
            ToolCall(id=tc["id"], name=tc["function"]["name"],
                     args=json.loads(tc["function"].get("arguments") or "{}"))
            for tc in (msg.get("tool_calls") or [])
        ]
        return LLMResult(text=msg.get("content"), tool_calls=calls)

    def stream(self, messages: list[dict], tools: list[dict]):
        """Yield ('text', chunk) as content streams, then ('final', LLMResult) with any
        accumulated tool calls. Real token streaming for Ollama/vLLM/etc."""
        body = {
            "model": self.model, "max_tokens": self.max_tokens, "stream": True,
            "messages": _to_openai(messages),
            "tools": [
                {"type": "function", "function": {
                    "name": t["name"], "description": t["description"], "parameters": t["parameters"]}}
                for t in tools
            ],
        }
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        text_parts: list[str] = []
        tool_acc: dict[int, dict] = {}
        with httpx.stream("POST", f"{self.base}/chat/completions", json=body, timeout=180,
                          headers=headers) as r:
            r.raise_for_status()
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
                    yield ("text", delta["content"])
                for tc in delta.get("tool_calls") or []:
                    acc = tool_acc.setdefault(tc.get("index", 0), {"id": "", "name": "", "args": ""})
                    if tc.get("id"):
                        acc["id"] = tc["id"]
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        acc["name"] = fn["name"]
                    if fn.get("arguments"):
                        acc["args"] += fn["arguments"]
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
        )
    if settings.llm_provider == "openai":
        if not settings.llm_base_url:
            raise RuntimeError("UPM_LLM_BASE_URL required for the openai-compatible provider")
        return OpenAICompatProvider(
            api_key=settings.llm_api_key, model=settings.llm_model,
            base_url=settings.llm_base_url, max_tokens=settings.llm_max_tokens,
        )
    raise RuntimeError("AI is not configured (set UPM_LLM_PROVIDER=anthropic|openai)")
