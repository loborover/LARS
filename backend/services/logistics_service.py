from typing import Optional
import httpx
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from models.logistics import PlantZone, PlantRoute, SupplierLocation
from models.vendor import Vendor
from core.config import get_settings


# ── Plant Zone ─────────────────────────────────────────────────────────────


async def get_plant_zones(session: AsyncSession) -> list[PlantZone]:
    res = await session.execute(select(PlantZone).order_by(PlantZone.id))
    return res.scalars().all()


async def upsert_plant_zone(session: AsyncSession, data: dict) -> PlantZone:
    zone_id = data.get("id")
    if zone_id:
        res = await session.execute(select(PlantZone).where(PlantZone.id == zone_id))
        zone = res.scalar_one_or_none()
        if zone:
            for k, v in data.items():
                if k != "id" and hasattr(zone, k):
                    setattr(zone, k, v)
            session.add(zone)
            await session.commit()
            await session.refresh(zone)
            return zone
    zone = PlantZone(**{k: v for k, v in data.items() if k != "id" and k != "created_at"})
    session.add(zone)
    await session.commit()
    await session.refresh(zone)
    return zone


async def delete_plant_zone(session: AsyncSession, zone_id: int) -> bool:
    res = await session.execute(
        select(PlantRoute).where(
            (PlantRoute.from_zone_id == zone_id) | (PlantRoute.to_zone_id == zone_id)
        )
    )
    for route in res.scalars().all():
        await session.delete(route)

    res = await session.execute(select(PlantZone).where(PlantZone.id == zone_id))
    zone = res.scalar_one_or_none()
    if not zone:
        return False
    await session.delete(zone)
    await session.commit()
    return True


# ── Plant Route ────────────────────────────────────────────────────────────


async def get_plant_routes(session: AsyncSession) -> list[PlantRoute]:
    res = await session.execute(select(PlantRoute).order_by(PlantRoute.id))
    return res.scalars().all()


async def upsert_plant_route(session: AsyncSession, data: dict) -> PlantRoute:
    route_id = data.get("id")
    if route_id:
        res = await session.execute(select(PlantRoute).where(PlantRoute.id == route_id))
        route = res.scalar_one_or_none()
        if route:
            for k, v in data.items():
                if k != "id" and hasattr(route, k):
                    setattr(route, k, v)
            session.add(route)
            await session.commit()
            await session.refresh(route)
            return route
    route = PlantRoute(**{k: v for k, v in data.items() if k != "id" and k != "created_at"})
    session.add(route)
    await session.commit()
    await session.refresh(route)
    return route


async def delete_plant_route(session: AsyncSession, route_id: int) -> bool:
    res = await session.execute(select(PlantRoute).where(PlantRoute.id == route_id))
    route = res.scalar_one_or_none()
    if not route:
        return False
    await session.delete(route)
    await session.commit()
    return True


# ── Supplier Location ──────────────────────────────────────────────────────


async def get_supplier_locations(session: AsyncSession) -> list[dict]:
    res = await session.execute(
        select(SupplierLocation).order_by(SupplierLocation.vendor_name)
    )
    locs = res.scalars().all()
    return [_loc_to_dict(l) for l in locs]


def _loc_to_dict(loc: SupplierLocation) -> dict:
    return {
        "id": loc.id,
        "vendor_id": loc.vendor_id,
        "vendor_name": loc.vendor_name,
        "address": loc.address,
        "lat": loc.lat,
        "lng": loc.lng,
        "lead_time_days": loc.lead_time_days,
        "contact": loc.contact,
        "note": loc.note,
    }


async def upsert_supplier_location(session: AsyncSession, data: dict) -> dict:
    loc_id = data.get("id")
    if loc_id:
        res = await session.execute(
            select(SupplierLocation).where(SupplierLocation.id == loc_id)
        )
        loc = res.scalar_one_or_none()
        if loc:
            for k, v in data.items():
                if k != "id" and hasattr(loc, k):
                    setattr(loc, k, v)
            session.add(loc)
            await session.commit()
            await session.refresh(loc)
            return _loc_to_dict(loc)
    loc = SupplierLocation(**{k: v for k, v in data.items() if k != "id" and k != "created_at"})
    session.add(loc)
    await session.commit()
    await session.refresh(loc)
    return _loc_to_dict(loc)


async def delete_supplier_location(session: AsyncSession, loc_id: int) -> bool:
    res = await session.execute(
        select(SupplierLocation).where(SupplierLocation.id == loc_id)
    )
    loc = res.scalar_one_or_none()
    if not loc:
        return False
    await session.delete(loc)
    await session.commit()
    return True


# ── Vendor 목록 (연결용) ───────────────────────────────────────────────────


async def get_vendors(session: AsyncSession) -> list[dict]:
    res = await session.execute(
        select(Vendor).where(Vendor.is_active == True).order_by(Vendor.name)
    )
    return [{"id": v.id, "code": v.code, "name": v.name} for v in res.scalars().all()]


# ── Naver API Proxy ────────────────────────────────────────────────────────

_NAVER_DIRECTION_URL = "https://naveropenapi.apigw.ntruss.com/map-direction-15/v1/driving"
_NAVER_GEOCODE_URL = "https://naveropenapi.apigw.ntruss.com/map-geocode/v2/geocode"


def _naver_headers() -> dict:
    s = get_settings()
    return {
        "X-NCP-APIGW-API-KEY-ID": s.NAVER_MAP_CLIENT_ID,
        "X-NCP-APIGW-API-KEY": s.NAVER_MAP_CLIENT_SECRET,
    }


async def proxy_directions(
    start_lng: float,
    start_lat: float,
    goal_lng: float,
    goal_lat: float,
    option: str = "trafast",
) -> dict:
    settings = get_settings()
    if not settings.NAVER_MAP_CLIENT_ID:
        return {"error": "NAVER_MAP_CLIENT_ID가 설정되지 않았습니다."}
    params = {
        "start": f"{start_lng},{start_lat}",
        "goal": f"{goal_lng},{goal_lat}",
        "option": option,
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(_NAVER_DIRECTION_URL, params=params, headers=_naver_headers())
        return resp.json()


async def proxy_geocode(query: str) -> dict:
    settings = get_settings()
    if not settings.NAVER_MAP_CLIENT_ID:
        return {"error": "NAVER_MAP_CLIENT_ID가 설정되지 않았습니다."}
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(
            _NAVER_GEOCODE_URL,
            params={"query": query},
            headers=_naver_headers(),
        )
        return resp.json()


async def get_map_config() -> dict:
    s = get_settings()
    return {
        "client_id": s.NAVER_MAP_CLIENT_ID,
        "plant_lat": s.PLANT_LAT,
        "plant_lng": s.PLANT_LNG,
        "configured": bool(s.NAVER_MAP_CLIENT_ID),
    }
