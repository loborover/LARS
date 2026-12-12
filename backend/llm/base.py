"""
LLM 공급자 공통 인터페이스.

내부 메시지 포맷은 OpenAI Chat Completions 형식을 표준으로 사용한다.
  - {"role": "user" | "assistant" | "system", "content": "..."}
  - assistant 의 도구 호출: {"role": "assistant", "content": "...", "tool_calls": [ToolCall.to_message()...]}
  - 도구 결과:            {"role": "tool", "tool_call_id": "...", "name": "...", "content": "..."}
제공사별 어댑터(Anthropic 등)는 이 형식을 자체 API 형식으로 변환한다.
"""
from __future__ import annotations

import json
import re
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class ToolSpec:
    """제공사 중립 도구 명세 (JSON Schema 기반)"""
    name: str
    description: str
    parameters: dict

    def to_openai(self) -> dict:
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.parameters},
        }

    def to_anthropic(self) -> dict:
        return {"name": self.name, "description": self.description, "input_schema": self.parameters}


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict

    def to_message(self) -> dict:
        return {
            "id": self.id,
            "type": "function",
            "function": {"name": self.name, "arguments": json.dumps(self.arguments, ensure_ascii=False)},
        }


@dataclass
class AssistantTurn:
    """LLM 1회 응답: 텍스트와 (있다면) 도구 호출 목록"""
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    #: 추론 모델(EXAONE 등)의 사고 내용. 제공사가 요구하면 다음 요청 이력에 그대로 되돌려 준다.
    reasoning: str | None = None

    def to_message(self) -> dict:
        msg: dict = {"role": "assistant", "content": self.text or ""}
        if self.reasoning:
            msg["reasoning_content"] = self.reasoning
        if self.tool_calls:
            msg["tool_calls"] = [tc.to_message() for tc in self.tool_calls]
        return msg


_TAG_PATTERN = re.compile(r"<tool_call>(.*?)</tool_call>", re.DOTALL)


class LLMProvider(ABC):
    """LLM 공급자 추상 클래스. 모든 LLM 호출은 이 인터페이스를 통한다."""

    #: 네이티브 Function Calling 지원 여부. False 이면 텍스트 태그 방식으로 폴백한다.
    supports_native_tools: bool = False

    @property
    @abstractmethod
    def tier(self) -> str:
        """'local' | 'ai_service' | 'cloud'"""

    @property
    @abstractmethod
    def model_name(self) -> str:
        ...

    @abstractmethod
    async def chat(
        self,
        messages: list[dict],
        system: str = "",
        tools: list[dict] | None = None,
        max_tokens: int = 2048,
    ) -> str:
        """단순 텍스트 응답. messages 형식: [{"role": "user", "content": "..."}]"""

    @abstractmethod
    async def embed(self, text: str) -> list[float]:
        """텍스트를 벡터로 변환"""

    async def chat_with_tools(
        self,
        messages: list[dict],
        system: str,
        tools: list[ToolSpec],
        max_tokens: int = 2048,
    ) -> AssistantTurn:
        """
        도구 사용이 가능한 대화 1스텝.
        기본 구현은 네이티브 도구 호출을 지원하지 않는 모델(소형 로컬 모델 등)을 위한
        텍스트 태그(<tool_call>{...}</tool_call>) 폴백이다.
        """
        if not tools:
            return AssistantTurn(text=await self.chat(_flatten_tool_messages(messages), system=system, max_tokens=max_tokens))
        tool_desc = "\n".join(
            f"- {t.name}: {t.description}\n  인자 스키마: {json.dumps(t.parameters, ensure_ascii=False)}"
            for t in tools
        )
        fallback_system = (
            f"{system}\n\n사용 가능한 도구:\n{tool_desc}\n\n"
            "도구가 필요하면 다른 말 없이 다음 형식으로만 응답하세요:\n"
            '<tool_call>{"name": "도구명", "arguments": {...}}</tool_call>\n'
            "도구가 필요 없으면 바로 한국어로 답변하세요."
        )
        text = await self.chat(_flatten_tool_messages(messages), system=fallback_system, max_tokens=max_tokens)
        calls: list[ToolCall] = []
        for m in _TAG_PATTERN.finditer(text or ""):
            try:
                data = json.loads(m.group(1).strip())
                calls.append(ToolCall(id=f"call_{uuid.uuid4().hex[:12]}", name=data["name"], arguments=data.get("arguments") or {}))
            except (json.JSONDecodeError, KeyError, TypeError):
                continue
        return AssistantTurn(text=_TAG_PATTERN.sub("", text or "").strip(), tool_calls=calls)


def _flatten_tool_messages(messages: list[dict]) -> list[dict]:
    """tool_calls / tool 역할 메시지를 일반 user/assistant 텍스트로 변환 (폴백용)"""
    out: list[dict] = []
    for m in messages:
        role = m.get("role")
        if role == "tool":
            out.append({"role": "user", "content": f"[도구 '{m.get('name')}' 실행 결과]\n{m.get('content')}"})
        elif role == "assistant" and m.get("tool_calls"):
            tags = "".join(
                f'<tool_call>{{"name": "{tc["function"]["name"]}", "arguments": {tc["function"]["arguments"]}}}</tool_call>'
                for tc in m["tool_calls"]
            )
            out.append({"role": "assistant", "content": f"{m.get('content') or ''}{tags}"})
        else:
            out.append({"role": role, "content": m.get("content", "")})
    return out
