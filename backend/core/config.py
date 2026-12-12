from functools import lru_cache
from pydantic_settings import BaseSettings
from typing import Literal

class Settings(BaseSettings):
    # DB
    DATABASE_URL: str
    REDIS_URL: str

    # Auth
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30

    # AI 모드 설정 (Admin이 선택)
    # disabled: AI 기능 전체 비활성화
    # local: 동일 머신의 Ollama 직접 호출 (개발/테스트용)
    # internal: 내부망 LARS AI Service 호출 (운영 권장)
    # cloud: 외부 클라우드 API 호출
    AI_MODE: Literal["disabled", "local", "internal", "cloud"] = "disabled"

    # local 모드용 (기존 OLLAMA_URL 유지)
    OLLAMA_URL: str = "http://localhost:11434"
    LOCAL_LLM_MODEL: str = "qwen2.5:32b"

    # internal 모드용 (LARS AI Service)
    AI_SERVICE_URL: str = "http://192.168.0.100:8088"

    # cloud 모드용 (외부 AI API)
    # openai_compatible: OpenAI, Gemini(OpenAI 호환), DeepSeek, Groq, Mistral, OpenRouter, Upstage 등
    # anthropic: Anthropic Claude Messages API
    CLOUD_LLM_PROVIDER: Literal["openai_compatible", "anthropic"] = "openai_compatible"
    CLOUD_LLM_BASE_URL: str = "https://api.openai.com/v1"
    CLOUD_LLM_MODEL: str = "gpt-4o"
    CLOUD_LLM_API_KEY: str = ""
    CLOUD_EMBED_MODEL: str = "text-embedding-3-small"
    # 제공사 전용 생성 옵션 (빈 값이면 보내지 않음)
    CLOUD_LLM_REASONING_EFFORT: str = ""      # EXAONE: low | high | max
    CLOUD_LLM_TEMPERATURE: float | None = None
    CLOUD_LLM_TOP_P: float | None = None
    CLOUD_LLM_EXTRA_BODY: str = ""            # 그 외 파라미터 JSON 문자열, 예: {"chat_template_kwargs": {"preserve_thinking": true}}
    CLOUD_LLM_PASS_REASONING: bool = False    # 추론 내용(reasoning_content)을 이력에 되돌려 줌 (EXAONE: true 권장)
    # cloud 모드에서 음성(STT/TTS)을 처리할 곳
    # auto: 제공사가 음성을 지원하면 사용, 아니면 내부 AI Service(Whisper/Piper) 사용
    # internal: 항상 내부 AI Service / provider: 항상 클라우드 제공사 / disabled: 음성 끔
    CLOUD_VOICE_BACKEND: Literal["auto", "internal", "provider", "disabled"] = "auto"

    # AI 에이전트 공통
    LLM_NATIVE_TOOLS: bool = True        # 네이티브 Function Calling 사용 (미지원 모델이면 False → 텍스트 태그 폴백)
    LLM_TIMEOUT_SECONDS: float = 120.0
    AGENT_MAX_STEPS: int = 6             # 한 질문에서 허용하는 최대 도구 호출 라운드
    AGENT_ALLOW_WRITE: bool = True       # 티켓 생성 등 데이터 변경 도구 허용 여부
    AGENT_MAX_TOKENS: int = 8192         # 1회 응답 최대 토큰 (추론 모델은 사고 토큰 포함이므로 넉넉히)

    # Whisper (local 모드에서만 사용)
    WHISPER_MODEL_SIZE: str = "medium"

    # 스케줄러
    SCHEDULER_TIMEZONE: str = "Asia/Seoul"
    PSI_MONITOR_INTERVAL_MINUTES: int = 15

    # 폴더 기반 Import 경로 설정
    BOMDB_PATH: str = "/test/AutoReport/BOMDB"
    DPDB_PATH: str = "/test/AutoReport/DPDB"

    # 네이버 지도 API (Naver Cloud Platform)
    NAVER_MAP_CLIENT_ID: str = ""
    NAVER_MAP_CLIENT_SECRET: str = ""

    # 공장 기준 좌표 (협력사 지도 기본 중심점)
    PLANT_LAT: float = 37.3595704
    PLANT_LNG: float = 127.1052133

    class Config:
        env_file = ".env"

@lru_cache()
def get_settings() -> Settings:
    return Settings()
