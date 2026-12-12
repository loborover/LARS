# LARS 외부 AI API 연동 가이드 (EXAONE 기준)

LARS 백엔드의 AI 에이전트(`POST /api/ai/chat`)를 외부 AI API로 구동하는 방법입니다.
기본 예시는 **LG AI Research EXAONE(K-EXAONE)** 이며, 같은 방식으로 OpenAI·Gemini·Claude 등도 설정값만 바꿔 사용할 수 있습니다.

## 1. 구조

```
사용자(웹/음성) ─▶ /api/ai/chat ─▶ LARS 에이전트 ──(Function Calling)──▶ 외부 LLM (EXAONE)
                                    │  ▲
                                    ▼  │ 도구 결과(JSON)
                       LARS 도구: PSI 부족·전망 / BOM·역전개 / 생산계획 / 재공 /
                                  협력사 리드타임 / 공장 내 물류 경로 / 티켓 조회·생성
```

- 에이전트는 한 질문에서 최대 `AGENT_MAX_STEPS`회까지 도구를 연속 호출합니다.
  예: "이번 주 부족 자재와 영향 모델, 납기 위험을 알려줘" → `shortage_outlook` → `bom_where_used` → `list_supplier_locations` → 답변.
- 모든 수치는 DB를 조회한 결과로만 답하도록 지시되어 있습니다.
- 응답에는 사용한 도구 목록(`tool_trace`)과 모델명(`model`)이 함께 반환됩니다.
- 음성(STT/TTS)은 EXAONE이 제공하지 않으므로 기본값(`CLOUD_VOICE_BACKEND=auto`)에서 내부 AI PC의 Whisper/Piper(`AI_SERVICE_URL`)를 그대로 사용합니다.

## 2. API 키 설정 (서버 관리자)

API 키는 **채팅·코드·Git에 절대 올리지 말고** 서버의 `backend/.env` 파일에만 입력합니다. (`.env`는 `.gitignore` 대상)

```dotenv
AI_MODE=cloud

CLOUD_LLM_PROVIDER=openai_compatible
CLOUD_LLM_BASE_URL=https://api.exaone.ai/v1
CLOUD_LLM_MODEL=k-exaone
CLOUD_LLM_API_KEY=여기에_발급받은_EXAONE_API_키
CLOUD_LLM_REASONING_EFFORT=high      # low | high | max (기본 max, 느림)
CLOUD_LLM_TEMPERATURE=1.0
CLOUD_LLM_TOP_P=0.95
CLOUD_LLM_PASS_REASONING=true        # 도구 루프 중 추론 내용을 이력에 되돌려 줌
CLOUD_VOICE_BACKEND=auto

AGENT_MAX_STEPS=6
AGENT_MAX_TOKENS=8192                # EXAONE은 추론 토큰이 포함되므로 넉넉히
AGENT_ALLOW_WRITE=true               # false 이면 조회 전용(티켓 생성 불가)
```

설정 후 백엔드를 재시작하고, 관리자 화면의 **AI 연결 테스트**(`POST /api/admin/ai-config/test`)를 실행하면
실제로 짧은 요청을 보내 키·주소·모델명을 한 번에 확인합니다.

## 3. 다른 제공사로 바꾸기

| 제공사 | CLOUD_LLM_PROVIDER | CLOUD_LLM_BASE_URL | CLOUD_LLM_MODEL 예시 |
|---|---|---|---|
| LG EXAONE | openai_compatible | https://api.exaone.ai/v1 | k-exaone |
| OpenAI | openai_compatible | https://api.openai.com/v1 | gpt-4o |
| Google Gemini | openai_compatible | https://generativelanguage.googleapis.com/v1beta/openai | gemini-2.5-flash |
| Anthropic Claude | anthropic | https://api.anthropic.com | claude-sonnet-5-5 |
| 사내 Ollama/vLLM | openai_compatible | http://서버:포트/v1 | 모델명 |

제공사 전용 옵션은 `CLOUD_LLM_EXTRA_BODY`에 JSON으로 넣습니다.
예: `CLOUD_LLM_EXTRA_BODY={"chat_template_kwargs": {"preserve_thinking": true}}`

도구 호출(Function Calling)을 지원하지 않는 모델이면 `LLM_NATIVE_TOOLS=false`로 두면
`<tool_call>{...}</tool_call>` 텍스트 태그 방식으로 자동 전환됩니다.

## 4. 호출 예시

```bash
curl -X POST http://서버:8000/api/ai/chat \
  -H "Authorization: Bearer <로그인 토큰>" -H "Content-Type: application/json" \
  -d '{"message": "이번 주 부족 예상 자재와 해당 부품을 쓰는 모델을 알려줘"}'
```

```json
{
  "text": "이번 주 부족 예상 품목은 3건입니다 ...",
  "tool_trace": [
    {"name": "shortage_outlook", "arguments": {"days": 7}, "ok": true},
    {"name": "bom_where_used", "arguments": {"part_number": "P-1234"}, "ok": true}
  ],
  "model": "k-exaone"
}
```

## 5. 도구 추가 방법

`backend/agent/tools.py`의 `TOOLS` 목록에 `AgentTool(ToolSpec(이름, 설명, JSON 스키마), 핸들러, write=False)`를 추가하면
모든 제공사에서 바로 사용됩니다. 데이터를 변경하는 도구는 `write=True`로 지정하세요(`AGENT_ALLOW_WRITE=false`이면 숨김).
향후 Layout_Liner_Management(물류 시각화) 병합 시 물류 이동이력·소요시간 조회 도구도 이 방식으로 추가합니다.

## 6. 참고 문서

- K-EXAONE API (Base URL, 인증, `reasoning_effort`, `reasoning_content`): https://docs.exaone.ai/en/docs/k-exaone-2.5
- EXAONE 에이전트 연동 (모델 ID `k-exaone`, 도구 루프, `reasoning_content` 재전달): https://docs.exaone.ai/en/docs/agent-start
- Anthropic Messages API / Tool use: https://docs.anthropic.com/en/api/messages

## 7. 테스트

```bash
cd backend && pip install -r requirements.txt && python -m pytest
```
네트워크·DB 없이 에이전트 루프, EXAONE 요청 형식, Anthropic 변환, 텍스트 폴백을 검증합니다.
