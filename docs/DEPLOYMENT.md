# LARS 배포 가이드 (Docker 이미지 자동 배포)

`main` 브랜치에 코드가 올라가면 GitHub Actions가 자동으로 Docker 이미지를 만들어
GitHub Container Registry(`ghcr.io`)에 올립니다. 서버에서는 아래 한 줄로 최신 버전이 됩니다.

```bash
docker compose pull && docker compose up -d
```

---

## 전체 흐름

```
[개발 PC] git push (main)
      │
      ▼
[GitHub Actions] .github/workflows/docker-publish.yml
      │  backend / WebUI / AI Service 이미지 빌드
      ▼
[ghcr.io/loborover/...]   ← 이미지 저장소
      │  docker compose pull
      ▼
[운영 서버]  postgres · redis · backend · web(nginx)
[AI PC]     lars-ai-service (docker-compose.ai.yml)
```

| 이미지 | 내용 | 사용하는 compose 파일 |
|---|---|---|
| `ghcr.io/loborover/lars-backend` | FastAPI 백엔드 (`backend/`) | `docker-compose.yml` |
| `ghcr.io/loborover/lars-web` | WebUI 빌드 결과 + nginx (`.WebUI` 서브모듈) | `docker-compose.yml` |
| `ghcr.io/loborover/lars-ai-service` | STT/TTS/LLM 중계 AI 서비스 | `docker-compose.ai.yml` |

태그 규칙
- `latest` : main 브랜치 최신
- `sha-1a2b3c4` : 커밋별 고정 버전 (문제 발생 시 되돌리기용)
- `1.2.3`, `1.2` : `v1.2.3` 형식의 Git 태그를 올렸을 때

---

## 1. GitHub에서 한 번만 해 둘 일

### 1-1. WebUI 서브모듈용 토큰 등록 (필수)
`LARS.web` 저장소가 **비공개**라서 GitHub Actions가 기본 권한으로는 받아올 수 없습니다.
토큰을 등록하기 전까지는 `lars-web` 이미지만 건너뛰고 나머지는 정상 배포됩니다.

1. https://github.com/settings/personal-access-tokens/new 에서 **Fine-grained token** 생성
   - Repository access: `loborover/LARS.web` 만 선택
   - Permissions → Repository permissions → **Contents: Read-only**
2. https://github.com/loborover/LARS/settings/secrets/actions 에서 **New repository secret**
   - Name: `SUBMODULE_TOKEN`
   - Secret: 위에서 만든 토큰 값

### 1-2. 이미지 공개 범위 정하기 (택1)
처음 빌드가 끝나면 https://github.com/loborover?tab=packages 에 3개의 패키지가 생깁니다.
GitHub는 새 패키지를 기본적으로 **비공개(Private)** 로 만듭니다.

- **A. 공개로 전환 (간편)** — 각 패키지 → *Package settings* → *Change visibility* → Public.
  서버에서 로그인 없이 `pull` 됩니다. 단, WebUI 화면 코드가 이미지 안에 포함되므로 누구나 받을 수 있게 됩니다.
- **B. 비공개 유지 (권장: 사내 시스템인 경우)** — 서버에서 한 번 로그인이 필요합니다 (아래 2-1 참고).

---

## 2. 서버에서 처음 설치

필요 조건: Docker Engine + Docker Compose v2.24 이상 (`docker compose version` 으로 확인)

```bash
mkdir -p /opt/lars && cd /opt/lars
# 필요한 파일 2개만 받으면 됩니다 (저장소 전체 clone 도 가능)
curl -O https://raw.githubusercontent.com/loborover/LARS/main/docker-compose.yml
curl -o .env https://raw.githubusercontent.com/loborover/LARS/main/.env.example
nano .env          # 비밀번호, JWT_SECRET_KEY, AI 설정 등 수정
mkdir -p data/BOMDB data/DPDB   # ERP 원본 파일 폴더
```

### 2-1. (이미지를 비공개로 둔 경우만) GHCR 로그인
1. https://github.com/settings/tokens/new 에서 **classic token** 생성, 권한은 `read:packages` 만 체크
2. 서버에서:
```bash
echo "<토큰>" | docker login ghcr.io -u loborover --password-stdin
```
한 번 로그인하면 이후 `pull` 은 자동으로 인증됩니다.

### 2-2. 기동
```bash
docker compose pull
docker compose up -d
docker compose ps          # 모두 Up 인지 확인
```
- 브라우저: `http://<서버IP>:3000`
- 첫 기동 시 DB 마이그레이션과 기본 관리자 계정(`admin@lars.local` / `admin1234`) 생성이 **자동으로** 실행됩니다.
  로그인 후 비밀번호를 꼭 바꿔 주세요.

---

## 3. 업데이트 (평소)

```bash
cd /opt/lars
docker compose pull && docker compose up -d
docker image prune -f      # (선택) 예전 이미지 정리
```
DB 데이터는 `postgres_data` 볼륨에 남아 있으므로 업데이트해도 지워지지 않습니다.
새 버전에 DB 구조 변경이 있으면 백엔드 시작 시 자동으로 마이그레이션됩니다.

### 이전 버전으로 되돌리기
`.env` 의 `LARS_TAG` 를 원하는 커밋 태그로 바꾼 뒤 다시 실행합니다.
```bash
# 예: LARS_TAG=sha-1a2b3c4
docker compose pull && docker compose up -d
```
태그 목록: https://github.com/loborover?tab=packages → 각 패키지

---

## 4. AI PC (192.168.0.100)

```bash
curl -O https://raw.githubusercontent.com/loborover/LARS/main/docker-compose.ai.yml
docker compose -f docker-compose.ai.yml pull
docker compose -f docker-compose.ai.yml up -d
```
업데이트도 같은 두 줄(`pull`, `up -d`)입니다.

---

## 5. 개발자용: 내 PC 소스로 직접 빌드

```bash
git submodule update --init .WebUI
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
```

---

## 기존 방식과 달라진 점
- 예전에는 `docker compose up -d` 로 DB/Redis만 띄우고 백엔드(uvicorn)와 프론트(`npm run dev`)를 직접 실행했습니다.
  이제는 **백엔드와 WebUI도 컨테이너로** 함께 뜹니다. (예전 방식은 `LARS_Project/Server_Startup_Guide.md` 참고)
- WebUI는 개발 서버(Vite) 대신 nginx가 빌드된 파일을 제공하고, `/api`, `/ws` 요청을 백엔드로 전달합니다.
- 보안을 위해 PostgreSQL(5433)과 Redis(6379)는 서버 자신(127.0.0.1)에서만 접속됩니다. 다른 PC에서 DB에 접속해야 하면 `.env` 에 `DB_BIND=0.0.0.0` 을 넣으세요.
- 컨테이너 안의 백엔드는 `.env` 의 `DATABASE_URL`/`REDIS_URL` 대신 내부 주소(`postgres`, `redis`)를 자동으로 사용합니다.
