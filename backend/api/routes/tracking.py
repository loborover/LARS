"""물류 이동이력 추적 API (/api/v1/tracking).

용기 종류·위치·용기를 등록하고, 이동(출발·도착)을 수동으로 기록·수정하며,
구간별 소요시간 통계와 Layout Liner 모니터링 값을 제공합니다.
"""
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_session
from core.deps import require_role
from models.user import User
from schemas.tracking import (
    ContainerTypeCreate, ContainerTypeUpdate, HandlingUnitCreate, HandlingUnitUpdate,
    LocationCreate, LocationUpdate, MovementArrive, MovementCreate, MovementUpdate, to_utc_naive,
)
from services import tracking_service as svc

READ_ROLES = ("viewer", "internal", "manager", "admin")
WRITE_ROLES = ("internal", "manager", "admin")
ADMIN_ROLES = ("manager", "admin")

router = APIRouter()


async def _run(coro):
    try:
        return await coro
    except svc.TrackingError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)


def _payload(model) -> dict:
    return model.model_dump(exclude_unset=True)


# ── 규칙 안내 ──────────────────────────────────────────────────


@router.get("/rules", dependencies=[Depends(require_role(*READ_ROLES))])
async def known_rules():
    """용기 종류 rules 에서 시스템이 해석하는 키. 그 밖의 키는 저장·표시만 합니다."""
    return svc.KNOWN_RULES


# ── 용기 종류 ──────────────────────────────────────────────────


@router.get("/container-types", dependencies=[Depends(require_role(*READ_ROLES))])
async def list_container_types(include_inactive: bool = False, session: AsyncSession = Depends(get_session)):
    return await svc.list_container_types(session, include_inactive)


@router.post("/container-types", status_code=201, dependencies=[Depends(require_role(*ADMIN_ROLES))])
async def create_container_type(body: ContainerTypeCreate, session: AsyncSession = Depends(get_session)):
    return await _run(svc.create_container_type(session, body.model_dump()))


@router.patch("/container-types/{type_id}", dependencies=[Depends(require_role(*ADMIN_ROLES))])
async def update_container_type(type_id: int, body: ContainerTypeUpdate, session: AsyncSession = Depends(get_session)):
    return await _run(svc.update_container_type(session, type_id, _payload(body)))


# ── 위치 ──────────────────────────────────────────────────────


@router.get("/locations", dependencies=[Depends(require_role(*READ_ROLES))])
async def list_locations(floor: Optional[str] = None, include_inactive: bool = False, session: AsyncSession = Depends(get_session)):
    return await svc.list_locations(session, floor, include_inactive)


@router.post("/locations", status_code=201, dependencies=[Depends(require_role(*ADMIN_ROLES))])
async def create_location(body: LocationCreate, session: AsyncSession = Depends(get_session)):
    return await _run(svc.create_location(session, body.model_dump()))


@router.patch("/locations/{loc_id}", dependencies=[Depends(require_role(*ADMIN_ROLES))])
async def update_location(loc_id: int, body: LocationUpdate, session: AsyncSession = Depends(get_session)):
    return await _run(svc.update_location(session, loc_id, _payload(body)))


# ── 용기 ──────────────────────────────────────────────────────


@router.get("/units", dependencies=[Depends(require_role(*READ_ROLES))])
async def list_units(
    container_type_id: Optional[int] = None,
    location_id: Optional[int] = None,
    status: Optional[str] = None,
    q: Optional[str] = None,
    include_inactive: bool = False,
    session: AsyncSession = Depends(get_session),
):
    return await svc.list_units(session, container_type_id, location_id, status, q, include_inactive)


@router.post("/units", status_code=201, dependencies=[Depends(require_role(*WRITE_ROLES))])
async def create_unit(body: HandlingUnitCreate, session: AsyncSession = Depends(get_session)):
    return await _run(svc.create_unit(session, body.model_dump()))


@router.get("/units/{unit_id}", dependencies=[Depends(require_role(*READ_ROLES))])
async def get_unit(unit_id: int, session: AsyncSession = Depends(get_session)):
    return await _run(svc.get_unit(session, unit_id))


@router.patch("/units/{unit_id}", dependencies=[Depends(require_role(*WRITE_ROLES))])
async def update_unit(unit_id: int, body: HandlingUnitUpdate, session: AsyncSession = Depends(get_session)):
    return await _run(svc.update_unit(session, unit_id, _payload(body)))


@router.get("/units/{unit_id}/history", dependencies=[Depends(require_role(*READ_ROLES))])
async def unit_history(unit_id: int, session: AsyncSession = Depends(get_session)):
    return await _run(svc.unit_history(session, unit_id))


# ── 이동 ──────────────────────────────────────────────────────


@router.get("/movements", dependencies=[Depends(require_role(*READ_ROLES))])
async def list_movements(
    handling_unit_id: Optional[int] = None,
    location_id: Optional[int] = None,
    status: Optional[str] = None,
    since: Optional[datetime] = None,
    until: Optional[datetime] = None,
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
):
    return await svc.list_movements(
        session, handling_unit_id, location_id, status, to_utc_naive(since), to_utc_naive(until), limit, offset
    )


@router.post("/movements", status_code=201)
async def create_movement(
    body: MovementCreate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_role(*WRITE_ROLES)),
):
    """이동 기록. arrived_at 을 비우면 '이동 중'으로 남고, 나중에 /arrive 로 도착 처리합니다."""
    return await _run(svc.create_movement(session, body.model_dump(), user.id))


@router.post("/movements/{movement_id}/arrive", dependencies=[Depends(require_role(*WRITE_ROLES))])
async def arrive_movement(movement_id: int, body: MovementArrive, session: AsyncSession = Depends(get_session)):
    return await _run(svc.arrive_movement(session, movement_id, body.arrived_at, body.note))


@router.post("/movements/{movement_id}/cancel", dependencies=[Depends(require_role(*WRITE_ROLES))])
async def cancel_movement(movement_id: int, session: AsyncSession = Depends(get_session)):
    return await _run(svc.cancel_movement(session, movement_id))


@router.patch("/movements/{movement_id}", dependencies=[Depends(require_role(*WRITE_ROLES))])
async def update_movement(movement_id: int, body: MovementUpdate, session: AsyncSession = Depends(get_session)):
    return await _run(svc.update_movement(session, movement_id, _payload(body)))


@router.delete("/movements/{movement_id}", status_code=204, dependencies=[Depends(require_role(*ADMIN_ROLES))])
async def delete_movement(movement_id: int, session: AsyncSession = Depends(get_session)):
    await _run(svc.delete_movement(session, movement_id))
    return Response(status_code=204)


# ── 통계·관제 ──────────────────────────────────────────────────


@router.get("/lead-times", dependencies=[Depends(require_role(*READ_ROLES))])
async def lead_times(
    from_location_id: Optional[int] = None,
    to_location_id: Optional[int] = None,
    container_type_id: Optional[int] = None,
    since: Optional[datetime] = None,
    until: Optional[datetime] = None,
    session: AsyncSession = Depends(get_session),
):
    return await svc.lead_time_stats(
        session, from_location_id, to_location_id, container_type_id, to_utc_naive(since), to_utc_naive(until)
    )


@router.get("/layout-values", dependencies=[Depends(require_role(*READ_ROLES))])
async def layout_values(session: AsyncSession = Depends(get_session)):
    """Layout Liner 모니터링 앱(viewer.html)의 REST 폴링 형식."""
    return await svc.layout_values(session)
