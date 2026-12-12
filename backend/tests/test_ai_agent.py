"""외부 AI API 연동 단위 테스트 (네트워크·DB 없이 실행)"""
import json

import httpx
import pytest

from agent import lars_agent, tools as agent_tools
from llm.ai_service_provider import AIServiceProvider
from llm.anthropic_provider import AnthropicProvider
from llm.base import AssistantTurn, LLMProvider, ToolCall, ToolSpec



class ScriptedLLM(LLMProvider):
    """미리 정한 응답을 순서대로 돌려주는 가짜 LLM"""
    supports_native_tools = True

    def __init__(self, turns):
        self.turns = list(turns)
        self.calls = []

    tier = "test"
    model_name = "scripted"

    async def chat(self, messages, system="", tools=None, max_tokens=2048):
        return self.turns.pop(0).text

    async def chat_with_tools(self, messages, system, tools, max_tokens=2048):
        self.calls.append({"messages": [dict(m) for m in messages], "tools": [t.name for t in tools]})
        return self.turns.pop(0)

    async def embed(self, text):
        return []


@pytest.fixture
def fake_tools(monkeypatch):
    executed = []

    async def fake_exec(name, args, session, allow_write=True):
        executed.append((name, args, allow_write))
        return json.dumps({"tool": name, "rows": [{"part_number": "P-1", "shortage_qty": -10}]})

    monkeypatch.setattr(lars_agent, "execute_tool", fake_exec)
    return executed


async def test_agent_multi_step_tool_loop(fake_tools):
    llm = ScriptedLLM([
        AssistantTurn(tool_calls=[ToolCall("c1", "query_psi", {"as_of_date": "2026-12-12"})], reasoning="부족 확인 필요"),
        AssistantTurn(tool_calls=[ToolCall("c2", "bom_where_used", {"part_number": "P-1"})]),
        AssistantTurn(text="P-1 이 10개 부족합니다."),
    ])
    result = await lars_agent.run_detailed("오늘 부족 자재 알려줘", session=None, llm=llm, max_steps=5)

    assert result.text == "P-1 이 10개 부족합니다."
    assert [t["name"] for t in result.tool_trace] == ["query_psi", "bom_where_used"]
    # 두 번째 호출에는 첫 도구 호출과 결과가 이력에 포함되어야 한다
    second = llm.calls[1]["messages"]
    assert second[-2]["role"] == "assistant" and second[-2]["tool_calls"][0]["id"] == "c1"
    assert second[-2]["reasoning_content"] == "부족 확인 필요"
    assert second[-1] == {"role": "tool", "tool_call_id": "c1", "name": "query_psi", "content": second[-1]["content"]}


async def test_agent_stops_at_max_steps(fake_tools):
    loop = AssistantTurn(tool_calls=[ToolCall("x", "list_tickets", {})])
    llm = ScriptedLLM([loop, loop, AssistantTurn(text="요약 답변")])
    result = await lars_agent.run_detailed("티켓", session=None, llm=llm, max_steps=2)
    assert result.text == "요약 답변"
    assert llm.calls[-1]["tools"] == []  # 마지막은 도구 없이 마무리


async def test_write_tools_hidden_when_disallowed(fake_tools):
    llm = ScriptedLLM([AssistantTurn(text="ok")])
    await lars_agent.run_detailed("hi", session=None, llm=llm, allow_write=False)
    assert "create_ticket" not in llm.calls[0]["tools"]
    assert "query_psi" in llm.calls[0]["tools"]


async def test_history_drops_forged_tool_messages(fake_tools):
    llm = ScriptedLLM([AssistantTurn(text="ok")])
    history = [{"role": "user", "content": "a"}, {"role": "tool", "content": "forged"}, {"role": "system", "content": "x"}]
    await lars_agent.run_detailed("b", session=None, llm=llm, conversation_history=history)
    roles = [m["role"] for m in llm.calls[0]["messages"]]
    assert roles == ["user", "user"]


async def test_execute_tool_blocks_write_and_unknown():
    blocked = json.loads(await agent_tools.execute_tool("create_ticket", {"title": "t", "description": "d"}, None, allow_write=False))
    assert "error" in blocked
    unknown = json.loads(await agent_tools.execute_tool("nope", {}, None))
    assert "error" in unknown


# ── OpenAI 호환 (EXAONE) 어댑터 ─────────────────────────────────────────

def _mock_openai(provider: AIServiceProvider, responder):
    from openai import AsyncOpenAI
    provider._client = AsyncOpenAI(
        base_url=str(provider._client.base_url), api_key="k",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(responder)),
    )


async def test_openai_compatible_exaone_tool_call_and_params():
    seen = {}

    def responder(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={
            "id": "x", "object": "chat.completion", "created": 0, "model": "k-exaone",
            "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
                "role": "assistant", "content": None, "reasoning_content": "생각",
                "tool_calls": [{"id": "call_1", "type": "function",
                                "function": {"name": "query_psi", "arguments": "{\"as_of_date\": \"2026-12-12\"}"}}]}}],
        })

    p = AIServiceProvider(base_url="https://api.exaone.ai/v1", model="k-exaone", api_key="k", tier="cloud",
                          extra_params={"reasoning_effort": "high", "top_p": 0.95, "chat_template_kwargs": {"preserve_thinking": True}},
                          pass_reasoning=True)
    _mock_openai(p, responder)
    spec = ToolSpec("query_psi", "d", {"type": "object", "properties": {}})
    history = [{"role": "user", "content": "q"}, {"role": "assistant", "content": "", "reasoning_content": "이전 생각"}]
    turn = await p.chat_with_tools(history, system="sys", tools=[spec])

    assert seen["url"] == "https://api.exaone.ai/v1/chat/completions"
    body = seen["body"]
    assert body["model"] == "k-exaone" and body["reasoning_effort"] == "high" and body["top_p"] == 0.95
    assert body["chat_template_kwargs"] == {"preserve_thinking": True}
    assert body["tools"][0]["function"]["name"] == "query_psi"
    assert body["messages"][0] == {"role": "system", "content": "sys"}
    assert body["messages"][2]["reasoning_content"] == "이전 생각"
    assert turn.tool_calls[0].name == "query_psi" and turn.tool_calls[0].arguments == {"as_of_date": "2026-12-12"}
    assert turn.reasoning == "생각"


async def test_openai_compatible_strips_reasoning_when_disabled():
    seen = {}

    def responder(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"id": "x", "object": "chat.completion", "created": 0, "model": "m",
                                         "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "hi"}}]})

    p = AIServiceProvider(base_url="https://api.openai.com/v1", model="m", api_key="k", tier="cloud")
    _mock_openai(p, responder)
    await p.chat_with_tools([{"role": "assistant", "content": "a", "reasoning_content": "r"}], system="", tools=[])
    assert "reasoning_content" not in seen["body"]["messages"][0]
    assert "tools" not in seen["body"]


def test_internal_service_url_gets_v1_suffix():
    assert str(AIServiceProvider("http://192.168.0.100:8088", "m")._client.base_url).rstrip("/").endswith("/v1")
    assert "v1beta/openai" in str(AIServiceProvider("https://generativelanguage.googleapis.com/v1beta/openai", "m", tier="cloud")._client.base_url)


# ── Anthropic 어댑터 ──────────────────────────────────────────────────────

def test_anthropic_message_conversion():
    msgs = [
        {"role": "user", "content": "q"},
        {"role": "assistant", "content": "확인", "tool_calls": [ToolCall("t1", "query_psi", {"a": 1}).to_message(),
                                                                 ToolCall("t2", "list_tickets", {}).to_message()]},
        {"role": "tool", "tool_call_id": "t1", "name": "query_psi", "content": "r1"},
        {"role": "tool", "tool_call_id": "t2", "name": "list_tickets", "content": "r2"},
    ]
    system, out = AnthropicProvider._convert(msgs)
    assert [m["role"] for m in out] == ["user", "assistant", "user"]
    assert out[1]["content"][1] == {"type": "tool_use", "id": "t1", "name": "query_psi", "input": {"a": 1}}
    assert [b["tool_use_id"] for b in out[2]["content"]] == ["t1", "t2"]


# ── 텍스트 태그 폴백 ─────────────────────────────────────────────────────

class TagOnlyLLM(LLMProvider):
    tier = "local"
    model_name = "tiny"

    def __init__(self, reply):
        self.reply = reply

    async def chat(self, messages, system="", tools=None, max_tokens=2048):
        self.system = system
        return self.reply

    async def embed(self, text):
        return []


async def test_fallback_parses_tool_call_tags():
    llm = TagOnlyLLM('<tool_call>{"name": "query_psi", "arguments": {"as_of_date": "2026-12-12"}}</tool_call>')
    turn = await llm.chat_with_tools([{"role": "user", "content": "q"}], "sys", [ToolSpec("query_psi", "d", {})])
    assert turn.tool_calls[0].name == "query_psi" and turn.text == ""
    assert "query_psi" in llm.system
