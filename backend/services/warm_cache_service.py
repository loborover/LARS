"""
Warm Cache Service — PSI & PartList 사전 계산 캐시
L1: Python in-memory dict (서브밀리초 응답)
L2: Redis (재시작 후 복구용, TTL 600초)
스케줄러: 5분마다 자동 갱신
"""

import json
import time
import asyncio
from datetime import date, timedelta
from typing import Any

from core.database import get_session_context
from core.redis_client import get_redis

# ── L1 인메모리 캐시 ────────────────────────────────────────────
# { key: (data, expire_at_epoch) }
_mem: dict[str, tuple[Any, float]] = {}

MEM_TTL = 600      # 10분 (스케줄러 주기 5분보다 여유있게)
REDIS_TTL = 600

_warm_lock = asyncio.Lock()   # 동시 warm 방지


# ── 기본 캐시 I/O ───────────────────────────────────────────────

def _mem_get(key: str) -> Any | None:
    entry = _mem.get(key)
    if entry is None:
        return None
    data, expire_at = entry
    if time.time() > expire_at:
        del _mem[key]
        return None
    return data


def _mem_set(key: str, data: Any, ttl: int = MEM_TTL):
    _mem[key] = (data, time.time() + ttl)


async def get_cache(key: str) -> Any | None:
    """L1 → L2 순서로 캐시 조회"""
    hit = _mem_get(key)
    if hit is not None:
        return hit
    try:
        redis = await get_redis()
        raw = await redis.get(key)
        if raw:
            data = json.loads(raw)
            _mem_set(key, data)   # L2 → L1 승격
            return data
    except Exception:
        pass
    return None


async def set_cache(key: str, data: Any, ttl: int = REDIS_TTL):
    """L1 + L2 동시 저장"""
    _mem_set(key, data, ttl)
    try:
        redis = await get_redis()
        await redis.setex(key, ttl, json.dumps(data, default=str))
    except Exception:
        pass


async def invalidate(pattern: str):
    """패턴에 매칭되는 캐시 키 전체 삭제"""
    # L1
    keys_to_delete = [k for k in list(_mem.keys()) if pattern.rstrip('*') in k]
    for k in keys_to_delete:
        del _mem[k]
    # L2
    try:
        redis = await get_redis()
        cursor = 0
        while True:
            cursor, keys = await redis.scan(cursor, match=f"*{pattern.rstrip('*')}*", count=100)
            if keys:
                await redis.delete(*keys)
            if cursor == 0:
                break
    except Exception:
        pass


# ── 캐시 키 ────────────────────────────────────────────────────

def psi_key(date_from: str, days: int) -> str:
    return f"warm:psi:v2:{date_from}:{days}"


def pl_lot_key(batch_id: int) -> str:
    return f"warm:pl:lot:{batch_id}"


def pl_psi_key(batch_id: int) -> str:
    return f"warm:pl:psi:{batch_id}"


# ── 사전 계산 함수 ───────────────────────────────────────────────

async def _warm_psi(session):
    """PSI Matrix V2 — 필터 없는 기본 뷰 7/14/30일 사전 계산"""
    from services.psi_service import build_psi_matrix_v2

    today = date.today().isoformat()
    for days in (7, 14, 30):
        key = psi_key(today, days)
        try:
            data = await build_psi_matrix_v2(
                session,
                date_from=date.today(),
                days=days,
                _skip_cache=True,   # 캐시 우회 플래그
            )
            await set_cache(key, data)
            print(f"[WarmCache] PSI {days}일 캐시 완료 ({len(data.get('rows', []))}행)")
        except Exception as e:
            print(f"[WarmCache] PSI {days}일 캐시 실패: {e}")


async def _warm_pl(session):
    """PartList Lot View + PSI Matrix — 필터 없는 기본 뷰 사전 계산"""
    from services.part_list_service import (
        get_target_dp_batch_id, get_lot_view, get_psi_matrix
    )

    batch_id = await get_target_dp_batch_id()
    if not batch_id:
        print("[WarmCache] Target Batch 없음, PartList 캐시 스킵")
        return

    # Lot View
    try:
        lot_key = pl_lot_key(batch_id)
        data = await get_lot_view(session, batch_id, _skip_cache=True)
        await set_cache(lot_key, data)
        print(f"[WarmCache] PartList LotView 캐시 완료 (batch={batch_id})")
    except Exception as e:
        print(f"[WarmCache] PartList LotView 캐시 실패: {e}")

    # PSI Matrix
    try:
        psi_key_ = pl_psi_key(batch_id)
        data = await get_psi_matrix(session, batch_id, _skip_cache=True)
        await set_cache(psi_key_, data)
        print(f"[WarmCache] PartList PSIMatrix 캐시 완료 (batch={batch_id})")
    except Exception as e:
        print(f"[WarmCache] PartList PSIMatrix 캐시 실패: {e}")


async def warm_all():
    """전체 사전 계산 실행 — 스케줄러 및 트리거 공용 진입점"""
    async with _warm_lock:
        print("[WarmCache] 사전 계산 시작...")
        t0 = time.time()
        # PSI와 PartList는 각자 별도 세션 사용 (동일 세션 동시 접근 금지)
        async with get_session_context() as session:
            await _warm_psi(session)
        async with get_session_context() as session:
            await _warm_pl(session)
        print(f"[WarmCache] 사전 계산 완료 ({time.time() - t0:.1f}초)")


async def invalidate_and_rewarm():
    """데이터 변경 시 캐시 무효화 후 즉시 재계산"""
    await invalidate("warm:")
    asyncio.create_task(warm_all())   # non-blocking 재계산
