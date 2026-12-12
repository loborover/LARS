FROM python:3.11-slim

# Piper TTS 버전 (rhasspy/piper 릴리스 태그). 릴리스 파일은 바이너리 단독이 아닌 tar.gz 묶음입니다.
ARG PIPER_VERSION=2023.11.14-2

# ffmpeg / curl 설치 + piper 바이너리(전용 라이브러리 포함) 설치
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg curl ca-certificates && \
    rm -rf /var/lib/apt/lists/* && \
    curl -fsSL "https://github.com/rhasspy/piper/releases/download/${PIPER_VERSION}/piper_linux_x86_64.tar.gz" \
      | tar -xz -C /opt && \
    ln -s /opt/piper/piper /usr/local/bin/piper && \
    piper --help > /dev/null

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8088

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8088"]
