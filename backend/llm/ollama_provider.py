import json
import uuid

import httpx

from core.config import get_settings
from llm.base import AssistantTurn, LLMProvider, ToolCall, ToolSpec


class OllamaProvider(LLMProvider):
    def __init__(self):
        self._settings = get_settings()
        self._base_url = self._settings.OLLAMA_URL
        self._model = self._settings.LOCAL_LLM_MODEL
        self.supports_native_tools = self._settings.LLM_NATIVE_TOOLS

    @property
    def tier(self) -> str:
        return "local"

    @property
    def model_name(self) -> str:
        return self._model

    @staticmethod
    def _to_ollama(messages: list[dict]) -> list[dict]:
        out = []
        for m in messages:
            if m.get("role") == "assistant" and m.get("tool_calls"):
                out.append({
                    "role": "assistant",
                    "content": m.get("content") or "",
                    "tool_calls": [
                        {"function": {"name": tc["function"]["name"], "arguments": json.loads(tc["function"]["arguments"] or "{}")}}
                        for tc in m["tool_calls"]
                    ],
                })
            elif m.get("role") == "tool":
                out.append({"role": "tool", "content": m.get("content", "")})
            else:
                out.append({"role": m["role"], "content": m.get("content", "")})
        return out

    async def _post_chat(self, messages: list[dict], system: str, max_tokens: int, tools: list[dict] | None = None) -> dict:
        payload = {
            "model": self._model,
            "messages": ([{"role": "system", "content": system}] if system else []) + self._to_ollama(messages),
            "stream": False,
            "options": {"num_predict": max_tokens},
        }
        if tools:
            payload["tools"] = tools
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(f"{self._base_url}/api/chat", json=payload)
            resp.raise_for_status()
            return resp.json()["message"]

    async def chat(self, messages, system="", tools=None, max_tokens=2048) -> str:
        return (await self._post_chat(messages, system, max_tokens)).get("content", "")

    async def chat_with_tools(self, messages: list[dict], system: str, tools: list[ToolSpec], max_tokens: int = 2048) -> AssistantTurn:
        if not self.supports_native_tools:
            return await super().chat_with_tools(messages, system, tools, max_tokens)
        msg = await self._post_chat(messages, system, max_tokens, tools=[t.to_openai() for t in tools])
        calls = [
            ToolCall(id=f"call_{uuid.uuid4().hex[:12]}", name=tc["function"]["name"], arguments=tc["function"].get("arguments") or {})
            for tc in msg.get("tool_calls") or []
        ]
        return AssistantTurn(text=msg.get("content", ""), tool_calls=calls)

    async def embed(self, text: str) -> list[float]:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(f"{self._base_url}/api/embeddings", json={"model": self._model, "prompt": text})
            resp.raise_for_status()
            return resp.json()["embedding"]
