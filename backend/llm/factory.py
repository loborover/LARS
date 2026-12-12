from core.config import get_settings
from llm.base import LLMProvider

_provider: LLMProvider | None = None


def build_provider(settings=None) -> LLMProvider | None:
    """설정값으로 Provider 인스턴스를 새로 만든다 (캐시 없음)."""
    settings = settings or get_settings()
    mode = settings.AI_MODE

    if mode == "local":
        from llm.ollama_provider import OllamaProvider
        return OllamaProvider()

    if mode == "internal":
        from llm.ai_service_provider import AIServiceProvider
        return AIServiceProvider(
            base_url=settings.AI_SERVICE_URL,
            model=settings.LOCAL_LLM_MODEL,
            tier="ai_service",
            native_tools=settings.LLM_NATIVE_TOOLS,
            timeout=settings.LLM_TIMEOUT_SECONDS,
        )

    if mode == "cloud":
        if settings.CLOUD_LLM_PROVIDER == "anthropic":
            from llm.anthropic_provider import AnthropicProvider
            base = settings.CLOUD_LLM_BASE_URL
            if "openai.com" in base:  # 기본값이 그대로 남아 있으면 Anthropic 기본 주소 사용
                base = "https://api.anthropic.com"
            return AnthropicProvider(
                api_key=settings.CLOUD_LLM_API_KEY,
                model=settings.CLOUD_LLM_MODEL,
                base_url=base,
                timeout=settings.LLM_TIMEOUT_SECONDS,
            )
        import json
        from llm.ai_service_provider import AIServiceProvider
        extra = json.loads(settings.CLOUD_LLM_EXTRA_BODY) if settings.CLOUD_LLM_EXTRA_BODY.strip() else {}
        extra.update({
            "reasoning_effort": settings.CLOUD_LLM_REASONING_EFFORT or None,
            "temperature": settings.CLOUD_LLM_TEMPERATURE,
            "top_p": settings.CLOUD_LLM_TOP_P,
        })
        return AIServiceProvider(
            base_url=settings.CLOUD_LLM_BASE_URL,
            model=settings.CLOUD_LLM_MODEL,
            api_key=settings.CLOUD_LLM_API_KEY,
            tier="cloud",
            native_tools=settings.LLM_NATIVE_TOOLS,
            embed_model=settings.CLOUD_EMBED_MODEL,
            timeout=settings.LLM_TIMEOUT_SECONDS,
            extra_params=extra,
            pass_reasoning=settings.CLOUD_LLM_PASS_REASONING,
        )

    return None


def get_llm_provider() -> LLMProvider | None:
    """
    AI_MODE 설정에 따라 적절한 LLM Provider 반환 (프로세스 내 캐시).
    disabled 모드이면 None 반환 → 호출부에서 None 체크 필수.
    """
    global _provider
    if _provider is None:
        _provider = build_provider()
    return _provider


def get_voice_provider():
    """
    STT/TTS 를 처리할 Provider 반환. transcribe/synthesize 메서드가 없으면 None.
    cloud 모드에서는 CLOUD_VOICE_BACKEND 에 따라 내부 AI Service 로 넘길 수 있다.
    """
    settings = get_settings()
    if settings.AI_MODE == "cloud":
        backend = settings.CLOUD_VOICE_BACKEND
        if backend == "disabled":
            return None
        llm = get_llm_provider()
        has_audio = llm is not None and hasattr(llm, "transcribe")
        # auto: 음성 API(/audio/*)가 확실한 OpenAI 일 때만 제공사 사용, 그 외(EXAONE 등)는 내부 Whisper/Piper
        if has_audio and (backend == "provider" or "api.openai.com" in settings.CLOUD_LLM_BASE_URL):
            return llm
        if backend == "provider":
            return None
        from llm.ai_service_provider import AIServiceProvider
        return AIServiceProvider(base_url=settings.AI_SERVICE_URL, model=settings.LOCAL_LLM_MODEL, tier="ai_service")

    llm = get_llm_provider()
    return llm if llm is not None and hasattr(llm, "transcribe") else None


def reset_provider():
    """Admin이 AI_MODE를 변경할 때 호출하여 캐시 초기화"""
    global _provider
    _provider = None
