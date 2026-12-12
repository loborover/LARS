"""
LARS AI 에이전트: 자연어 질의 → (도구 호출 ↔ 결과) 반복 → 한국어 답변.
제공사 중립 LLMProvider.chat_with_tools 를 사용하므로 EXAONE/OpenAI/Claude/Ollama 모두 동일하게 동작한다.
"""
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from agent.tools import available_tools, execute_tool
from core.config import get_settings
from llm.base import LLMProvider

LARS_SYSTEM_PROMPT = """당신은 LARS(Logistics Automation & Reporting System)의 물류·자재 관제 AI 어시스턴트입니다.
오늘 날짜: {today}

역할
- 물류 현황 모니터링, 자재 수급(PSI) 관리, BOM, 생산계획(DP), 재공(WIP), 협력사 리드타임, 공장 내 물류 경로 관련 질문에 답합니다.
- 숫자나 현황을 말할 때는 반드시 도구로 실제 데이터를 조회한 뒤 답하고, 추측하지 마세요.
- 필요한 경우 여러 도구를 연속으로 사용하세요. 예: 부족 품목 조회 → 해당 부품의 사용 모델 역전개 → 협력사 리드타임 확인.
- 데이터가 없거나 도구 오류가 나면 그 사실을 그대로 알리세요.
- 티켓 생성 같은 데이터 변경은 사용자가 요청했거나 명백히 필요한 경우에만 하고, 수행한 내용을 답변에 밝히세요.

답변 형식
- 항상 한국어, 전문적이고 간결하게. 핵심 결론을 먼저, 근거 수치는 표나 목록으로."""


@dataclass
class AgentResult:
    text: str
    tool_trace: list[dict] = field(default_factory=list)
    steps: int = 0


async def run_detailed(
    user_message: str,
    session: AsyncSession,
    llm: LLMProvider,
    conversation_history: list[dict] | None = None,
    max_steps: int | None = None,
    allow_write: bool | None = None,
) -> AgentResult:
    settings = get_settings()
    max_steps = max_steps or settings.AGENT_MAX_STEPS
    allow_write = settings.AGENT_ALLOW_WRITE if allow_write is None else allow_write

    tools = available_tools(allow_write)
    specs = [t.spec for t in tools]
    system = LARS_SYSTEM_PROMPT.format(today=date.today().isoformat())

    # 클라이언트가 보낸 이력은 user/assistant 텍스트만 허용 (도구 메시지 위조 방지)
    messages: list[dict] = [
        {"role": m["role"], "content": str(m.get("content", ""))}
        for m in (conversation_history or [])
        if m.get("role") in ("user", "assistant") and m.get("content")
    ]
    messages.append({"role": "user", "content": user_message})

    trace: list[dict] = []
    for step in range(1, max_steps + 1):
        turn = await llm.chat_with_tools(messages, system=system, tools=specs, max_tokens=settings.AGENT_MAX_TOKENS)
        if not turn.tool_calls:
            return AgentResult(text=turn.text.strip(), tool_trace=trace, steps=step)

        messages.append(turn.to_message())
        for call in turn.tool_calls:
            result = await execute_tool(call.name, call.arguments, session, allow_write=allow_write)
            trace.append({"name": call.name, "arguments": call.arguments, "ok": '"error"' not in result[:200]})
            messages.append({"role": "tool", "tool_call_id": call.id, "name": call.name, "content": result})

    # 최대 스텝 도달: 도구 없이 지금까지의 결과로 마무리 답변 요청
    messages.append({"role": "user", "content": "도구 호출 한도에 도달했습니다. 지금까지 조회한 결과만으로 한국어로 최종 답변해 주세요."})
    final = await llm.chat_with_tools(messages, system=system, tools=[], max_tokens=settings.AGENT_MAX_TOKENS)
    return AgentResult(text=final.text.strip(), tool_trace=trace, steps=max_steps + 1)


async def run(
    user_message: str,
    session: AsyncSession,
    llm: LLMProvider,
    conversation_history: list[dict] | None = None,
) -> str:
    """하위 호환용: 최종 텍스트만 반환"""
    return (await run_detailed(user_message, session, llm, conversation_history)).text
