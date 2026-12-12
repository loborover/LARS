"""
Anthropic Claude Messages API 어댑터 (httpx 직접 호출, 추가 SDK 의존성 없음).
문서: https://docs.anthropic.com/en/api/messages , https://docs.anthropic.com/en/docs/build-with-claude/tool-use
"""
import json

import httpx

from llm.base import AssistantTurn, LLMProvider, ToolCall, ToolSpec

ANTHROPIC_VERSION = "2023-06-01"


class AnthropicProvider(LLMProvider):
    supports_native_tools = True

    def __init__(self, api_key: str, model: str, base_url: str = "https://api.anthropic.com", timeout: float = 120.0):
        if not api_key:
            raise ValueError("CLOUD_LLM_API_KEY 가 설정되지 않았습니다.")
        self._api_key = api_key
        self._model = model
        base = base_url.rstrip("/")
        self._url = f"{base}/messages" if base.endswith("/v1") else f"{base}/v1/messages"
        self._timeout = timeout

    @property
    def tier(self) -> str:
        return "cloud"

    @property
    def model_name(self) -> str:
        return self._model

    # ── 메시지 변환 (OpenAI 형식 → Anthropic 형식) ─────────────────────────
    @staticmethod
    def _convert(messages: list[dict]) -> tuple[str, list[dict]]:
        system_parts: list[str] = []
        out: list[dict] = []

        def push(role: str, blocks: list[dict]):
            # Anthropic 은 user/assistant 가 번갈아 나와야 하므로 같은 역할이 연속되면 병합
            if out and out[-1]["role"] == role:
                out[-1]["content"].extend(blocks)
            else:
                out.append({"role": role, "content": list(blocks)})

        for m in messages:
            role = m.get("role")
            content = m.get("content") or ""
            if role == "system":
                system_parts.append(content)
            elif role == "tool":
                push("user", [{"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": str(content)}])
            elif role == "assistant":
                blocks: list[dict] = [{"type": "text", "text": content}] if content else []
                for tc in m.get("tool_calls") or []:
                    try:
                        args = json.loads(tc["function"]["arguments"] or "{}")
                    except json.JSONDecodeError:
                        args = {}
                    blocks.append({"type": "tool_use", "id": tc["id"], "name": tc["function"]["name"], "input": args})
                if blocks:
                    push("assistant", blocks)
            else:
                push("user", [{"type": "text", "text": content}])
        return "\n\n".join(system_parts), out

    async def _post(self, payload: dict) -> dict:
        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        }
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(self._url, headers=headers, json=payload)
            if resp.status_code >= 400:
                raise RuntimeError(f"Anthropic API 오류 {resp.status_code}: {resp.text[:500]}")
            return resp.json()

    async def _call(self, messages: list[dict], system: str, tools: list[ToolSpec] | None, max_tokens: int) -> AssistantTurn:
        extra_system, converted = self._convert(messages)
        payload: dict = {
            "model": self._model,
            "max_tokens": max_tokens,
            "messages": converted,
        }
        full_system = "\n\n".join(s for s in (system, extra_system) if s)
        if full_system:
            payload["system"] = full_system
        if tools:
            payload["tools"] = [t.to_anthropic() for t in tools]

        data = await self._post(payload)
        texts: list[str] = []
        calls: list[ToolCall] = []
        for block in data.get("content", []):
            if block.get("type") == "text":
                texts.append(block.get("text", ""))
            elif block.get("type") == "tool_use":
                calls.append(ToolCall(id=block["id"], name=block["name"], arguments=block.get("input") or {}))
        return AssistantTurn(text="".join(texts).strip(), tool_calls=calls)

    async def chat(self, messages: list[dict], system: str = "", tools: list[dict] | None = None, max_tokens: int = 2048) -> str:
        return (await self._call(messages, system, None, max_tokens)).text

    async def chat_with_tools(self, messages: list[dict], system: str, tools: list[ToolSpec], max_tokens: int = 2048) -> AssistantTurn:
        return await self._call(messages, system, tools, max_tokens)

    async def embed(self, text: str) -> list[float]:
        raise NotImplementedError("Anthropic API 는 임베딩을 제공하지 않습니다. 임베딩은 local/internal 모델을 사용하세요.")
