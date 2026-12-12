import json
import uuid

from openai import AsyncOpenAI

from llm.base import AssistantTurn, LLMProvider, ToolCall, ToolSpec


class AIServiceProvider(LLMProvider):
    """
    OpenAI Chat Completions 호환 API 공용 어댑터.
      - internal: LARS AI Service (Ollama 프록시)
      - cloud(openai_compatible): OpenAI, Google Gemini(OpenAI 호환 엔드포인트), DeepSeek, Groq,
        Mistral, OpenRouter, Upstage Solar, vLLM 등 base_url 만 바꾸면 동작하는 모든 서비스
    """

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "lars-internal",
        tier: str = "ai_service",
        native_tools: bool = True,
        embed_model: str | None = None,
        timeout: float = 120.0,
        extra_params: dict | None = None,
        pass_reasoning: bool = False,
    ):
        clean_url = base_url.rstrip("/")
        # LARS AI Service 는 /v1 접미사가 없는 루트 URL 로 설정되어 있으므로 보정한다.
        # 클라우드 서비스는 제공사마다 경로가 달라(/v1beta/openai 등) 설정값을 그대로 사용한다.
        if tier == "ai_service" and not clean_url.endswith("/v1"):
            clean_url = f"{clean_url}/v1"
        self._client = AsyncOpenAI(base_url=clean_url, api_key=api_key or "none", timeout=timeout)
        self._model = model
        self._tier = tier
        self._embed_model = embed_model or model
        self.supports_native_tools = native_tools
        # 제공사 전용 파라미터 (예: EXAONE reasoning_effort, temperature, top_p)
        self._extra = {k: v for k, v in (extra_params or {}).items() if v not in (None, "")}
        # reasoning_content 를 대화 이력에 되돌려 줄지 (EXAONE 권장, OpenAI 는 미지원 필드)
        self._pass_reasoning = pass_reasoning

    @property
    def tier(self) -> str:
        return self._tier

    @property
    def model_name(self) -> str:
        return self._model

    def _with_system(self, messages: list[dict], system: str) -> list[dict]:
        msgs = list(messages)
        if not self._pass_reasoning:
            msgs = [{k: v for k, v in m.items() if k != "reasoning_content"} for m in msgs]
        return ([{"role": "system", "content": system}] if system else []) + msgs

    def _split_extra(self) -> tuple[dict, dict]:
        """SDK 가 아는 인자와 extra_body 로 보낼 인자를 분리"""
        known = {"temperature", "top_p", "reasoning_effort"}
        kw = {k: v for k, v in self._extra.items() if k in known}
        body = {k: v for k, v in self._extra.items() if k not in known}
        return kw, body

    async def chat(self, messages: list[dict], system: str = "", tools: list[dict] | None = None, max_tokens: int = 2048) -> str:
        kw, body = self._split_extra()
        kwargs = {"model": self._model, "messages": self._with_system(messages, system), "max_tokens": max_tokens, **kw}
        if body:
            kwargs["extra_body"] = body
        if tools:
            kwargs["tools"] = tools
        resp = await self._client.chat.completions.create(**kwargs)
        return resp.choices[0].message.content or ""

    async def chat_with_tools(self, messages: list[dict], system: str, tools: list[ToolSpec], max_tokens: int = 2048) -> AssistantTurn:
        if not self.supports_native_tools:
            return await super().chat_with_tools(messages, system, tools, max_tokens)

        kw, body = self._split_extra()
        kwargs = {"model": self._model, "messages": self._with_system(messages, system), "max_tokens": max_tokens, **kw}
        if tools:
            kwargs["tools"] = [t.to_openai() for t in tools]
        if body:
            kwargs["extra_body"] = body
        resp = await self._client.chat.completions.create(**kwargs)
        msg = resp.choices[0].message
        calls: list[ToolCall] = []
        for tc in msg.tool_calls or []:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            calls.append(ToolCall(id=tc.id or f"call_{uuid.uuid4().hex[:12]}", name=tc.function.name, arguments=args or {}))
        reasoning = getattr(msg, "reasoning_content", None) or (msg.model_extra or {}).get("reasoning_content")
        return AssistantTurn(text=msg.content or "", tool_calls=calls, reasoning=reasoning)

    async def embed(self, text: str) -> list[float]:
        resp = await self._client.embeddings.create(model=self._embed_model, input=text)
        return resp.data[0].embedding

    async def transcribe(self, audio_bytes: bytes, filename: str = "audio.webm") -> str:
        """/audio/transcriptions (Whisper 호환) 호출"""
        resp = await self._client.audio.transcriptions.create(
            model="whisper-1",
            file=(filename, audio_bytes),
            language="ko",
        )
        return getattr(resp, "text", "") or ""

    async def synthesize(self, text: str, voice: str | None = None) -> bytes:
        """/audio/speech 호출"""
        resp = await self._client.audio.speech.create(
            model="tts-1",
            voice=voice or ("ko-KR-kss" if self._tier == "ai_service" else "alloy"),
            input=text,
        )
        return resp.content
