# LARS WebUI 이미지 — 저장소 루트에서 빌드합니다 (.WebUI 서브모듈 필요).
#   docker build -f docker/web/Dockerfile .
# 1단계: Vite로 정적 파일 빌드
FROM node:22-alpine AS build
WORKDIR /src
COPY .WebUI/package.json .WebUI/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY .WebUI/ ./
RUN npx vite build

# 2단계: nginx로 정적 파일 제공 + /api, /ws 를 백엔드로 중계
FROM nginx:1.27-alpine
ENV BACKEND_URL=http://backend:8000
COPY docker/web/nginx.conf /etc/nginx/templates/default.conf.template
COPY --from=build /src/dist /usr/share/nginx/html
EXPOSE 80
