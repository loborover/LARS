#!/bin/sh
# 컨테이너 시작 시 DB 마이그레이션과 기본 Admin 계정 생성을 자동 수행합니다.
# 끄고 싶으면 환경변수 RUN_MIGRATIONS=false / CREATE_ADMIN=false 로 설정하세요.
set -e

if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
  echo "[LARS] DB 마이그레이션 (alembic upgrade head)"
  n=0
  until alembic upgrade head; do
    n=$((n+1))
    if [ "$n" -ge 10 ]; then
      echo "[LARS] 마이그레이션 실패: DB 연결을 확인하세요" >&2
      exit 1
    fi
    echo "[LARS] DB 대기 중... (${n}/10)"
    sleep 3
  done
fi

if [ "${CREATE_ADMIN:-true}" = "true" ]; then
  python create_admin.py || echo "[LARS] Admin 계정 생성 단계 건너뜀"
fi

exec "$@"
