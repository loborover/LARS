"""물류 이동이력 추적 서비스.

- 용기 종류(ContainerType)는 사용처마다 다른 규칙을 데이터로 가집니다(rules JSON).
  시스템이 직접 해석하는 규칙 키는 KNOWN_RULES 뿐이고, 나머지 키는 저장·표시만 합니다.
- 이동(MovementEvent)은 출발 시각(departed_at)과 도착 시각(arrived_at)을 가집니다.
  소요시간 = 도착 - 출발, 체류시간 = 다음 출발 - 이번 도착.
- 용기의 현재 위치·상태는 이동 기록에서 다시 계산합니다(recompute_unit_state).
"""
from __future__ import annotations

import time
from datetime import datetime
from statistics import median
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from models.tracking import ContainerType, HandlingUnit, MovementEvent
from models.wip import FactoryLocation

KNOWN_RULES: Dict[str, str] = {
    "max_transit_minutes": "이동 중 허용 시간(분). 넘으면 '주의'로 표시합니다.",
    "max_dwell_minutes": "한 위치에 머무는 허용 시간(분). 넘으면 '주의'로 표시합니다.",
    "allowed_location_codes": "이 종류의 용기가 갈 수 있는 위치 코드 목록. 비우면 제한이 없습니다.",
}


class TrackingError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _now() -> datetime:
    return datetime.utcnow()


def _secs(a: Optional[datetime], b: Optional[datetime]) -> Optional[float]:
    if a is None or b is None:
        return None
    return (b - a).total_seconds()


def _rule_number(rules: Dict[str, Any], key: str) -> Optional[float]:
    v = (rules or {}).get(key)
    try:
        return float(v) if v is not None and v != "" else None
    except (TypeError, ValueError):
        return None


async def _get(session: AsyncSession, model, obj_id: Optional[int], label: str):
    if obj_id is None:
        return None
    obj = await session.get(model, obj_id)
    if obj is None:
        raise TrackingError(404, f"{label}(id={obj_id})를 찾을 수 없습니다.")
    return obj


async def _code_taken(session: AsyncSession, model, code: str) -> bool:
    res = await session.execute(select(model).where(model.code == code))
    return res.scalar_one_or_none() is not None


def _apply(obj, data: Dict[str, Any]) -> None:
    for k, v in data.items():
        setattr(obj, k, v)
    if hasattr(obj, "updated_at"):
        obj.updated_at = _now()


# ── 직렬화 ─────────────────────────────────────────────────────


def type_dict(t: ContainerType) -> dict:
    return {
        "id": t.id, "code": t.code, "name": t.name, "category": t.category,
        "capacity": t.capacity, "capacity_unit": t.capacity_unit, "rules": t.rules or {},
        "description": t.description, "is_active": t.is_active,
    }


def location_dict(l: FactoryLocation) -> dict:
    return {
        "id": l.id, "code": l.code, "name": l.name, "zone": l.zone, "floor": l.floor,
        "x_coord": l.x_coord, "y_coord": l.y_coord, "layout_ref": l.layout_ref, "is_active": l.is_active,
    }


async def _maps(session: AsyncSession):
    locs = {l.id: l for l in (await session.execute(select(FactoryLocation))).scalars().all()}
    types = {t.id: t for t in (await session.execute(select(ContainerType))).scalars().all()}
    return locs, types


def unit_dict(u: HandlingUnit, locs: Dict[int, FactoryLocation], types: Dict[int, ContainerType]) -> dict:
    t = types.get(u.container_type_id)
    loc = locs.get(u.current_location_id) if u.current_location_id else None
    return {
        "id": u.id, "code": u.code, "status": u.status, "is_active": u.is_active,
        "container_type_id": u.container_type_id,
        "container_type_code": t.code if t else None,
        "container_type_name": t.name if t else None,
        "category": t.category if t else None,
        "current_location_id": u.current_location_id,
        "current_location_code": loc.code if loc else None,
        "current_location_name": loc.name if loc else None,
        "contents": u.contents or [], "attributes": u.attributes or {}, "note": u.note,
        "updated_at": u.updated_at,
    }


def movement_dict(m: MovementEvent, locs: Dict[int, FactoryLocation], units: Dict[int, HandlingUnit]) -> dict:
    f = locs.get(m.from_location_id) if m.from_location_id else None
    t = locs.get(m.to_location_id)
    u = units.get(m.handling_unit_id)
    return {
        "id": m.id, "handling_unit_id": m.handling_unit_id, "handling_unit_code": u.code if u else None,
        "from_location_id": m.from_location_id, "from_location_code": f.code if f else None,
        "from_location_name": f.name if f else None,
        "to_location_id": m.to_location_id, "to_location_code": t.code if t else None,
        "to_location_name": t.name if t else None,
        "departed_at": m.departed_at, "arrived_at": m.arrived_at, "status": m.status,
        "transit_sec": _secs(m.departed_at, m.arrived_at),
        "carrier": m.carrier, "worker": m.worker, "contents": m.contents or [],
        "source": m.source, "note": m.note, "recorded_by": m.recorded_by,
    }


# ── 용기 종류 ──────────────────────────────────────────────────


async def list_container_types(session: AsyncSession, include_inactive: bool = False) -> List[dict]:
    stmt = select(ContainerType).order_by(ContainerType.category, ContainerType.code)
    if not include_inactive:
        stmt = stmt.where(ContainerType.is_active == True)  # noqa: E712
    return [type_dict(t) for t in (await session.execute(stmt)).scalars().all()]


async def create_container_type(session: AsyncSession, data: Dict[str, Any]) -> dict:
    if await _code_taken(session, ContainerType, data["code"]):
        raise TrackingError(409, f"용기 종류 코드 '{data['code']}'가 이미 있습니다.")
    t = ContainerType(**data)
    session.add(t)
    await session.commit()
    await session.refresh(t)
    return type_dict(t)


async def update_container_type(session: AsyncSession, type_id: int, data: Dict[str, Any]) -> dict:
    t = await _get(session, ContainerType, type_id, "용기 종류")
    _apply(t, data)
    session.add(t)
    await session.commit()
    await session.refresh(t)
    return type_dict(t)


# ── 위치 ──────────────────────────────────────────────────────


async def list_locations(session: AsyncSession, floor: Optional[str] = None, include_inactive: bool = False) -> List[dict]:
    stmt = select(FactoryLocation).order_by(FactoryLocation.floor, FactoryLocation.code)
    if floor:
        stmt = stmt.where(FactoryLocation.floor == floor)
    if not include_inactive:
        stmt = stmt.where(FactoryLocation.is_active == True)  # noqa: E712
    return [location_dict(l) for l in (await session.execute(stmt)).scalars().all()]


async def create_location(session: AsyncSession, data: Dict[str, Any]) -> dict:
    if await _code_taken(session, FactoryLocation, data["code"]):
        raise TrackingError(409, f"위치 코드 '{data['code']}'가 이미 있습니다.")
    l = FactoryLocation(**data)
    session.add(l)
    await session.commit()
    await session.refresh(l)
    return location_dict(l)


async def update_location(session: AsyncSession, loc_id: int, data: Dict[str, Any]) -> dict:
    l = await _get(session, FactoryLocation, loc_id, "위치")
    for k, v in data.items():
        setattr(l, k, v)
    session.add(l)
    await session.commit()
    await session.refresh(l)
    return location_dict(l)


# ── 용기 ──────────────────────────────────────────────────────


async def list_units(
    session: AsyncSession,
    container_type_id: Optional[int] = None,
    location_id: Optional[int] = None,
    status: Optional[str] = None,
    q: Optional[str] = None,
    include_inactive: bool = False,
) -> List[dict]:
    stmt = select(HandlingUnit).order_by(HandlingUnit.code)
    if container_type_id:
        stmt = stmt.where(HandlingUnit.container_type_id == container_type_id)
    if location_id:
        stmt = stmt.where(HandlingUnit.current_location_id == location_id)
    if status:
        stmt = stmt.where(HandlingUnit.status == status)
    if q:
        stmt = stmt.where(HandlingUnit.code.ilike(f"%{q}%"))
    if not include_inactive:
        stmt = stmt.where(HandlingUnit.is_active == True)  # noqa: E712
    units = (await session.execute(stmt)).scalars().all()
    locs, types = await _maps(session)
    return [unit_dict(u, locs, types) for u in units]


async def get_unit(session: AsyncSession, unit_id: int) -> dict:
    u = await _get(session, HandlingUnit, unit_id, "용기")
    locs, types = await _maps(session)
    return unit_dict(u, locs, types)


async def create_unit(session: AsyncSession, data: Dict[str, Any]) -> dict:
    if await _code_taken(session, HandlingUnit, data["code"]):
        raise TrackingError(409, f"용기 코드 '{data['code']}'가 이미 있습니다.")
    await _get(session, ContainerType, data["container_type_id"], "용기 종류")
    await _get(session, FactoryLocation, data.get("current_location_id"), "위치")
    u = HandlingUnit(**data, status="stored")
    session.add(u)
    await session.commit()
    await session.refresh(u)
    return await get_unit(session, u.id)


async def update_unit(session: AsyncSession, unit_id: int, data: Dict[str, Any]) -> dict:
    u = await _get(session, HandlingUnit, unit_id, "용기")
    if "container_type_id" in data:
        await _get(session, ContainerType, data["container_type_id"], "용기 종류")
    if "current_location_id" in data:
        if u.status == "in_transit":
            raise TrackingError(409, "이동 중인 용기의 위치는 직접 바꿀 수 없습니다. 도착 처리하거나 이동을 취소해 주십시오.")
        await _get(session, FactoryLocation, data["current_location_id"], "위치")
    if data.get("is_active") is False:
        data["status"] = "retired"
    elif data.get("is_active") is True and u.status == "retired":
        data["status"] = "stored"
    _apply(u, data)
    session.add(u)
    await session.commit()
    if data.get("is_active") is True:
        await recompute_unit_state(session, u.id)
    return await get_unit(session, u.id)


# ── 이동 ──────────────────────────────────────────────────────


async def _unit_movements(session: AsyncSession, unit_id: int, include_cancelled: bool = False) -> List[MovementEvent]:
    stmt = (
        select(MovementEvent)
        .where(MovementEvent.handling_unit_id == unit_id)
        .order_by(MovementEvent.departed_at, MovementEvent.id)
    )
    if not include_cancelled:
        stmt = stmt.where(MovementEvent.status != "cancelled")
    return list((await session.execute(stmt)).scalars().all())


async def recompute_unit_state(session: AsyncSession, unit_id: int) -> None:
    """가장 최근 이동 기록으로 용기의 현재 위치와 상태를 다시 맞춥니다."""
    u = await session.get(HandlingUnit, unit_id)
    if u is None:
        return
    moves = await _unit_movements(session, unit_id)
    if moves:
        last = moves[-1]
        if last.status == "in_transit":
            u.status = "in_transit"
            u.current_location_id = last.from_location_id
        else:
            u.status = "stored"
            u.current_location_id = last.to_location_id
    elif u.status == "in_transit":
        u.status = "stored"
    if not u.is_active:
        u.status = "retired"
    u.updated_at = _now()
    session.add(u)
    await session.commit()


def _check_allowed(t: Optional[ContainerType], loc: FactoryLocation) -> None:
    allowed = (t.rules or {}).get("allowed_location_codes") if t else None
    if allowed and loc.code not in allowed:
        raise TrackingError(422, f"용기 종류 '{t.code}'는 위치 '{loc.code}'로 갈 수 없습니다(규칙 allowed_location_codes).")


async def _check_overlap(
    session: AsyncSession, unit_id: int, departed: datetime, arrived: Optional[datetime], exclude_id: Optional[int] = None
) -> None:
    """같은 용기의 다른 이동과 시간이 겹치면 거부합니다(한 용기는 한 번에 한 이동만)."""
    end = arrived or datetime.max
    for o in await _unit_movements(session, unit_id):
        if o.id == exclude_id:
            continue
        o_end = o.arrived_at or datetime.max
        if departed < o_end and o.departed_at < end:
            raise TrackingError(
                409,
                f"같은 용기의 다른 이동(id={o.id}, 출발 {o.departed_at:%Y-%m-%d %H:%M})과 시간이 겹칩니다.",
            )


async def create_movement(session: AsyncSession, data: Dict[str, Any], user_id: Optional[int] = None) -> dict:
    u = await _get(session, HandlingUnit, data["handling_unit_id"], "용기")
    if not u.is_active:
        raise TrackingError(409, f"용기 '{u.code}'는 사용 중지 상태입니다.")
    moves = await _unit_movements(session, u.id)
    if any(m.status == "in_transit" for m in moves):
        raise TrackingError(409, f"용기 '{u.code}'는 이미 이동 중입니다. 먼저 도착 처리하거나 취소해 주십시오.")

    from_id = data.get("from_location_id") or u.current_location_id
    to_loc = await _get(session, FactoryLocation, data["to_location_id"], "도착 위치")
    await _get(session, FactoryLocation, from_id, "출발 위치")
    if from_id == to_loc.id:
        raise TrackingError(422, "출발 위치와 도착 위치가 같습니다.")
    t = await session.get(ContainerType, u.container_type_id)
    _check_allowed(t, to_loc)

    departed = data.get("departed_at") or _now()
    arrived = data.get("arrived_at")
    if arrived is not None and arrived < departed:
        raise TrackingError(422, "도착 시각이 출발 시각보다 빠릅니다.")
    await _check_overlap(session, u.id, departed, arrived)

    m = MovementEvent(
        handling_unit_id=u.id,
        from_location_id=from_id,
        to_location_id=to_loc.id,
        departed_at=departed,
        arrived_at=arrived,
        status="completed" if arrived else "in_transit",
        carrier=data.get("carrier"),
        worker=data.get("worker"),
        contents=data["contents"] if data.get("contents") is not None else list(u.contents or []),
        source=data.get("source") or "manual",
        note=data.get("note"),
        recorded_by=user_id,
    )
    session.add(m)
    await session.commit()
    await recompute_unit_state(session, u.id)
    return await get_movement(session, m.id)


async def get_movement(session: AsyncSession, movement_id: int) -> dict:
    m = await _get(session, MovementEvent, movement_id, "이동 기록")
    locs, _ = await _maps(session)
    u = await session.get(HandlingUnit, m.handling_unit_id)
    return movement_dict(m, locs, {u.id: u} if u else {})


async def arrive_movement(session: AsyncSession, movement_id: int, arrived_at: Optional[datetime], note: Optional[str]) -> dict:
    m = await _get(session, MovementEvent, movement_id, "이동 기록")
    if m.status != "in_transit":
        raise TrackingError(409, "이동 중인 기록만 도착 처리할 수 있습니다.")
    arrived = arrived_at or _now()
    if arrived < m.departed_at:
        raise TrackingError(422, "도착 시각이 출발 시각보다 빠릅니다.")
    await _check_overlap(session, m.handling_unit_id, m.departed_at, arrived, exclude_id=m.id)
    m.arrived_at = arrived
    m.status = "completed"
    if note:
        m.note = f"{m.note}\n{note}" if m.note else note
    m.updated_at = _now()
    session.add(m)
    await session.commit()
    await recompute_unit_state(session, m.handling_unit_id)
    return await get_movement(session, m.id)


async def cancel_movement(session: AsyncSession, movement_id: int) -> dict:
    m = await _get(session, MovementEvent, movement_id, "이동 기록")
    m.status = "cancelled"
    m.updated_at = _now()
    session.add(m)
    await session.commit()
    await recompute_unit_state(session, m.handling_unit_id)
    return await get_movement(session, m.id)


async def update_movement(session: AsyncSession, movement_id: int, data: Dict[str, Any]) -> dict:
    """잘못 입력한 기록을 고칩니다(시각, 위치, 운반 수단, 작업자, 메모)."""
    m = await _get(session, MovementEvent, movement_id, "이동 기록")
    if m.status == "cancelled":
        raise TrackingError(409, "취소된 기록은 고칠 수 없습니다.")
    for key in ("from_location_id", "to_location_id"):
        if key in data:
            await _get(session, FactoryLocation, data[key], "위치")
    if "to_location_id" in data:
        u = await session.get(HandlingUnit, m.handling_unit_id)
        t = await session.get(ContainerType, u.container_type_id) if u else None
        _check_allowed(t, await session.get(FactoryLocation, data["to_location_id"]))
    _apply(m, data)
    if m.from_location_id == m.to_location_id:
        raise TrackingError(422, "출발 위치와 도착 위치가 같습니다.")
    if m.arrived_at is not None and m.arrived_at < m.departed_at:
        raise TrackingError(422, "도착 시각이 출발 시각보다 빠릅니다.")
    await _check_overlap(session, m.handling_unit_id, m.departed_at, m.arrived_at, exclude_id=m.id)
    m.status = "completed" if m.arrived_at else "in_transit"
    session.add(m)
    await session.commit()
    await recompute_unit_state(session, m.handling_unit_id)
    return await get_movement(session, m.id)


async def delete_movement(session: AsyncSession, movement_id: int) -> None:
    m = await _get(session, MovementEvent, movement_id, "이동 기록")
    unit_id = m.handling_unit_id
    await session.delete(m)
    await session.commit()
    await recompute_unit_state(session, unit_id)


async def list_movements(
    session: AsyncSession,
    handling_unit_id: Optional[int] = None,
    location_id: Optional[int] = None,
    status: Optional[str] = None,
    since: Optional[datetime] = None,
    until: Optional[datetime] = None,
    limit: int = 200,
    offset: int = 0,
) -> List[dict]:
    stmt = select(MovementEvent).order_by(MovementEvent.departed_at.desc(), MovementEvent.id.desc())
    if handling_unit_id:
        stmt = stmt.where(MovementEvent.handling_unit_id == handling_unit_id)
    if location_id:
        stmt = stmt.where(
            (MovementEvent.from_location_id == location_id) | (MovementEvent.to_location_id == location_id)
        )
    if status:
        stmt = stmt.where(MovementEvent.status == status)
    if since:
        stmt = stmt.where(MovementEvent.departed_at >= since)
    if until:
        stmt = stmt.where(MovementEvent.departed_at < until)
    stmt = stmt.offset(offset).limit(min(max(limit, 1), 1000))
    moves = (await session.execute(stmt)).scalars().all()
    locs, _ = await _maps(session)
    unit_ids = {m.handling_unit_id for m in moves}
    units = {}
    if unit_ids:
        res = await session.execute(select(HandlingUnit).where(HandlingUnit.id.in_(unit_ids)))
        units = {u.id: u for u in res.scalars().all()}
    return [movement_dict(m, locs, units) for m in moves]


async def unit_history(session: AsyncSession, unit_id: int) -> dict:
    """용기 한 개의 이동 이력. 이동마다 소요시간(transit_sec)과 도착 후 체류시간(dwell_sec)을 붙입니다."""
    unit = await get_unit(session, unit_id)
    moves = await _unit_movements(session, unit_id)
    locs, _ = await _maps(session)
    u = await session.get(HandlingUnit, unit_id)
    rows = []
    now = _now()
    for i, m in enumerate(moves):
        d = movement_dict(m, locs, {u.id: u})
        nxt = moves[i + 1] if i + 1 < len(moves) else None
        if m.arrived_at is None:
            d["dwell_sec"] = None
            d["dwell_ongoing"] = False
        elif nxt is not None:
            d["dwell_sec"] = _secs(m.arrived_at, nxt.departed_at)
            d["dwell_ongoing"] = False
        else:
            d["dwell_sec"] = _secs(m.arrived_at, now)
            d["dwell_ongoing"] = True
        rows.append(d)
    return {"unit": unit, "movements": rows}


# ── 통계 ──────────────────────────────────────────────────────


def _percentile(values: List[float], p: float) -> float:
    s = sorted(values)
    if len(s) == 1:
        return s[0]
    k = (len(s) - 1) * p
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


async def lead_time_stats(
    session: AsyncSession,
    from_location_id: Optional[int] = None,
    to_location_id: Optional[int] = None,
    container_type_id: Optional[int] = None,
    since: Optional[datetime] = None,
    until: Optional[datetime] = None,
) -> List[dict]:
    """출발→도착 구간별 소요시간 통계(완료된 이동만)."""
    stmt = select(MovementEvent, HandlingUnit).join(HandlingUnit, HandlingUnit.id == MovementEvent.handling_unit_id)
    stmt = stmt.where(MovementEvent.status == "completed")
    if from_location_id:
        stmt = stmt.where(MovementEvent.from_location_id == from_location_id)
    if to_location_id:
        stmt = stmt.where(MovementEvent.to_location_id == to_location_id)
    if container_type_id:
        stmt = stmt.where(HandlingUnit.container_type_id == container_type_id)
    if since:
        stmt = stmt.where(MovementEvent.departed_at >= since)
    if until:
        stmt = stmt.where(MovementEvent.departed_at < until)
    groups: Dict[tuple, List[float]] = {}
    for m, _u in (await session.execute(stmt)).all():
        secs = _secs(m.departed_at, m.arrived_at)
        if secs is not None:
            groups.setdefault((m.from_location_id, m.to_location_id), []).append(secs)
    locs, _ = await _maps(session)
    out = []
    for (f, t), vals in groups.items():
        fl, tl = locs.get(f), locs.get(t)
        out.append({
            "from_location_id": f, "from_location_code": fl.code if fl else None,
            "from_location_name": fl.name if fl else None,
            "to_location_id": t, "to_location_code": tl.code if tl else None,
            "to_location_name": tl.name if tl else None,
            "count": len(vals),
            "avg_sec": sum(vals) / len(vals),
            "median_sec": median(vals),
            "p90_sec": _percentile(vals, 0.9),
            "min_sec": min(vals),
            "max_sec": max(vals),
        })
    out.sort(key=lambda r: -r["count"])
    return out


# ── Layout Liner 모니터링 값 ────────────────────────────────────


async def layout_values(session: AsyncSession) -> dict:
    """Layout Liner 모니터링 앱(viewer.html)이 읽는 형식({"values": {...}})으로 현재 상태를 냅니다.

    키 규칙(도면 객체의 '모니터링 키'에 그대로 씁니다):
      loc.<위치코드>.units    그 위치에 있는 용기 수 (체류 시간 초과 용기가 있으면 warn)
      loc.<위치코드>.inbound  그 위치로 이동 중인 용기 수 (이동 시간 초과가 있으면 warn)
      unit.<용기코드>         용기의 현재 위치 코드 또는 '이동 중'
    """
    locs, types = await _maps(session)
    units = (await session.execute(select(HandlingUnit).where(HandlingUnit.is_active == True))).scalars().all()  # noqa: E712
    open_moves = (await session.execute(select(MovementEvent).where(MovementEvent.status == "in_transit"))).scalars().all()
    open_by_unit = {m.handling_unit_id: m for m in open_moves}
    now = _now()
    at_ms = int(time.time() * 1000)  # utcnow()는 시간대가 없어 timestamp()가 서버 시간대에 따라 틀어집니다

    # 각 용기가 현재 위치에 도착한 시각(체류 시간 계산용)
    last_arrival: Dict[int, datetime] = {}
    completed = (await session.execute(
        select(MovementEvent).where(MovementEvent.status == "completed").order_by(MovementEvent.departed_at)
    )).scalars().all()
    for m in completed:
        last_arrival[m.handling_unit_id] = m.arrived_at

    values: Dict[str, Any] = {}
    stored_count: Dict[int, int] = {}
    stored_warn: Dict[int, bool] = {}
    inbound_count: Dict[int, int] = {}
    inbound_warn: Dict[int, bool] = {}

    for u in units:
        rules = (types.get(u.container_type_id).rules if types.get(u.container_type_id) else {}) or {}
        m = open_by_unit.get(u.id)
        if m is not None:
            limit = _rule_number(rules, "max_transit_minutes")
            late = limit is not None and (now - m.departed_at).total_seconds() > limit * 60
            inbound_count[m.to_location_id] = inbound_count.get(m.to_location_id, 0) + 1
            inbound_warn[m.to_location_id] = inbound_warn.get(m.to_location_id, False) or late
            values[f"unit.{u.code}"] = {"value": "이동 중", "status": "warn" if late else "ok", "at": at_ms}
            continue
        if u.current_location_id is None:
            continue
        limit = _rule_number(rules, "max_dwell_minutes")
        since = last_arrival.get(u.id)
        late = limit is not None and since is not None and (now - since).total_seconds() > limit * 60
        stored_count[u.current_location_id] = stored_count.get(u.current_location_id, 0) + 1
        stored_warn[u.current_location_id] = stored_warn.get(u.current_location_id, False) or late
        loc = locs.get(u.current_location_id)
        values[f"unit.{u.code}"] = {"value": loc.code if loc else "", "status": "warn" if late else "ok", "at": at_ms}

    for loc in locs.values():
        if not loc.is_active:
            continue
        values[f"loc.{loc.code}.units"] = {
            "value": stored_count.get(loc.id, 0), "unit": "개",
            "status": "warn" if stored_warn.get(loc.id) else "ok", "at": at_ms,
        }
        values[f"loc.{loc.code}.inbound"] = {
            "value": inbound_count.get(loc.id, 0), "unit": "개",
            "status": "warn" if inbound_warn.get(loc.id) else "ok", "at": at_ms,
        }
    return {"values": values}
