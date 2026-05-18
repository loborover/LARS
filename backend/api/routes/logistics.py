from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional
from core.database import get_session
from services import logistics_service

router = APIRouter()


# ── 설정 & Naver ──────────────────────────────────────────────────────────


@router.get("/config")
async def get_map_config():
    """Naver Maps client_id + 공장 좌표 반환 (secret은 서버 보관)"""
    return await logistics_service.get_map_config()


@router.get("/directions")
async def get_directions(
    start_lng: float = Query(...),
    start_lat: float = Query(...),
    goal_lng: float = Query(...),
    goal_lat: float = Query(...),
    option: str = Query(default="trafast"),
):
    """Naver Directions 5 API 프록시 (자동차 경로)"""
    return await logistics_service.proxy_directions(start_lng, start_lat, goal_lng, goal_lat, option)


@router.get("/geocode")
async def geocode(query: str = Query(...)):
    """Naver Geocoding API 프록시 (주소 → 좌표)"""
    return await logistics_service.proxy_geocode(query)


# ── Vendors 목록 ──────────────────────────────────────────────────────────


@router.get("/vendors")
async def list_vendors(session: AsyncSession = Depends(get_session)):
    return await logistics_service.get_vendors(session)


# ── Plant Zone ────────────────────────────────────────────────────────────


@router.get("/plant/zones")
async def list_zones(session: AsyncSession = Depends(get_session)):
    zones = await logistics_service.get_plant_zones(session)
    return [z.model_dump() for z in zones]


@router.post("/plant/zones")
async def create_or_update_zone(data: dict, session: AsyncSession = Depends(get_session)):
    zone = await logistics_service.upsert_plant_zone(session, data)
    return zone.model_dump()


@router.delete("/plant/zones/{zone_id}")
async def delete_zone(zone_id: int, session: AsyncSession = Depends(get_session)):
    ok = await logistics_service.delete_plant_zone(session, zone_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Zone not found")
    return {"deleted": zone_id}


# ── Plant Route ───────────────────────────────────────────────────────────


@router.get("/plant/routes")
async def list_routes(session: AsyncSession = Depends(get_session)):
    routes = await logistics_service.get_plant_routes(session)
    return [r.model_dump() for r in routes]


@router.post("/plant/routes")
async def create_or_update_route(data: dict, session: AsyncSession = Depends(get_session)):
    route = await logistics_service.upsert_plant_route(session, data)
    return route.model_dump()


@router.delete("/plant/routes/{route_id}")
async def delete_route(route_id: int, session: AsyncSession = Depends(get_session)):
    ok = await logistics_service.delete_plant_route(session, route_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Route not found")
    return {"deleted": route_id}


# ── Supplier Location ─────────────────────────────────────────────────────


@router.get("/suppliers")
async def list_suppliers(session: AsyncSession = Depends(get_session)):
    return await logistics_service.get_supplier_locations(session)


@router.post("/suppliers")
async def create_or_update_supplier(data: dict, session: AsyncSession = Depends(get_session)):
    return await logistics_service.upsert_supplier_location(session, data)


@router.delete("/suppliers/{loc_id}")
async def delete_supplier(loc_id: int, session: AsyncSession = Depends(get_session)):
    ok = await logistics_service.delete_supplier_location(session, loc_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Supplier location not found")
    return {"deleted": loc_id}
