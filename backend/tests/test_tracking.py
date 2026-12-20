import os
from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel

from core.database import get_session
from core.deps import get_current_user
from models.tracking import ContainerType, HandlingUnit, MovementEvent
from models.user import User
from models.wip import FactoryLocation
from api.routes import tracking

TABLES = [User.__table__, FactoryLocation.__table__, ContainerType.__table__,
          HandlingUnit.__table__, MovementEvent.__table__]


# LARS_TEST_DATABASE_URL 을 주면 그 PostgreSQL(alembic upgrade head 를 마친 빈 DB)에서 실행합니다.
PG_URL = os.environ.get("LARS_TEST_DATABASE_URL")


@pytest_asyncio.fixture
async def client():
    if PG_URL:
        from sqlalchemy import text
        engine = create_async_engine(PG_URL)
        async with engine.begin() as conn:
            await conn.execute(text(
                "TRUNCATE movement_events, handling_units, container_types, factory_locations, users "
                "RESTART IDENTITY CASCADE"))
    else:
        engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool,
                                     connect_args={"check_same_thread": False})
        async with engine.begin() as conn:
            await conn.run_sync(lambda c: SQLModel.metadata.create_all(c, tables=TABLES))
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as s:
        s.add(User(id=1, email="op@test", display_name="op", role="manager", hashed_pw="x"))
        await s.commit()

    app = FastAPI()
    app.include_router(tracking.router, prefix="/api/v1/tracking")

    async def _session():
        async with maker() as s:
            yield s

    async def _user():
        return User(id=1, email="op@test", display_name="op", role=app.state.role, hashed_pw="x")

    app.state.role = "manager"
    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_current_user] = _user
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t/api/v1/tracking") as c:
        c.app = app
        yield c
    await engine.dispose()


async def _setup(c, rules=None):
    t = (await c.post("/container-types", json={
        "code": "PLT", "name": "팔레트", "category": "Pallet", "rules": rules or {}})).json()
    a = (await c.post("/locations", json={"code": "IN", "name": "입고장", "floor": "1F", "x_coord": 0, "y_coord": 0})).json()
    b = (await c.post("/locations", json={"code": "L3", "name": "3라인", "floor": "1F", "x_coord": 5000, "y_coord": 2000})).json()
    u = (await c.post("/units", json={"code": "PLT-0001", "container_type_id": t["id"],
                                       "current_location_id": a["id"],
                                       "contents": [{"part_number": "P-1", "qty": 10}]})).json()
    return t, a, b, u


@pytest.mark.asyncio
async def test_depart_then_arrive_updates_unit_and_lead_time(client):
    t, a, b, u = await _setup(client)
    t0 = datetime(2026, 12, 12, 9, 0, 0)
    r = await client.post("/movements", json={"handling_unit_id": u["id"], "to_location_id": b["id"],
                                               "departed_at": t0.isoformat(), "carrier": "지게차"})
    assert r.status_code == 201, r.text
    m = r.json()
    assert m["status"] == "in_transit" and m["from_location_code"] == "IN"
    assert m["contents"] == [{"part_number": "P-1", "qty": 10}]
    assert (await client.get(f"/units/{u['id']}")).json()["status"] == "in_transit"

    # 이동 중에는 다른 이동을 시작할 수 없음
    r2 = await client.post("/movements", json={"handling_unit_id": u["id"], "to_location_id": a["id"]})
    assert r2.status_code == 409

    r = await client.post(f"/movements/{m['id']}/arrive", json={"arrived_at": (t0 + timedelta(minutes=12)).isoformat()})
    assert r.status_code == 200, r.text
    assert r.json()["transit_sec"] == 720
    unit = (await client.get(f"/units/{u['id']}")).json()
    assert unit["status"] == "stored" and unit["current_location_code"] == "L3"

    stats = (await client.get("/lead-times")).json()
    assert len(stats) == 1 and stats[0]["count"] == 1 and stats[0]["avg_sec"] == 720
    assert stats[0]["from_location_code"] == "IN" and stats[0]["to_location_code"] == "L3"


@pytest.mark.asyncio
async def test_completed_record_history_and_dwell(client):
    t, a, b, u = await _setup(client)
    t0 = datetime(2026, 12, 12, 8, 0, 0)
    await client.post("/movements", json={"handling_unit_id": u["id"], "to_location_id": b["id"],
                                           "departed_at": t0.isoformat(),
                                           "arrived_at": (t0 + timedelta(minutes=10)).isoformat()})
    await client.post("/movements", json={"handling_unit_id": u["id"], "to_location_id": a["id"],
                                           "departed_at": (t0 + timedelta(minutes=40)).isoformat(),
                                           "arrived_at": (t0 + timedelta(minutes=45)).isoformat()})
    h = (await client.get(f"/units/{u['id']}/history")).json()
    assert [m["to_location_code"] for m in h["movements"]] == ["L3", "IN"]
    assert h["movements"][0]["dwell_sec"] == 30 * 60 and not h["movements"][0]["dwell_ongoing"]
    assert h["movements"][1]["dwell_ongoing"]
    assert h["unit"]["current_location_code"] == "IN"


@pytest.mark.asyncio
async def test_validation_and_timezone(client):
    t, a, b, u = await _setup(client)
    # 같은 위치
    r = await client.post("/movements", json={"handling_unit_id": u["id"], "to_location_id": a["id"]})
    assert r.status_code == 422
    # 도착이 출발보다 빠름
    r = await client.post("/movements", json={"handling_unit_id": u["id"], "to_location_id": b["id"],
                                              "departed_at": "2026-12-12T10:00:00", "arrived_at": "2026-12-12T09:00:00"})
    assert r.status_code == 422
    # 시간대가 붙은 시각은 UTC로 저장
    r = await client.post("/movements", json={"handling_unit_id": u["id"], "to_location_id": b["id"],
                                              "departed_at": "2026-12-12T18:00:00+09:00"})
    assert r.status_code == 201 and r.json()["departed_at"].startswith("2026-12-12T09:00:00")
    # 중복 코드
    r = await client.post("/units", json={"code": "PLT-0001", "container_type_id": t["id"]})
    assert r.status_code == 409


@pytest.mark.asyncio
async def test_rules_allowed_locations_and_layout_values(client):
    t, a, b, u = await _setup(client, rules={"allowed_location_codes": ["IN"], "max_transit_minutes": 1,
                                             "site_rule": "자유 규칙"})
    r = await client.post("/movements", json={"handling_unit_id": u["id"], "to_location_id": b["id"]})
    assert r.status_code == 422

    await client.patch(f"/container-types/{t['id']}", json={"rules": {"max_transit_minutes": 1}})
    old = datetime.utcnow() - timedelta(minutes=5)
    r = await client.post("/movements", json={"handling_unit_id": u["id"], "to_location_id": b["id"],
                                              "departed_at": old.isoformat()})
    assert r.status_code == 201
    v = (await client.get("/layout-values")).json()["values"]
    assert v["unit.PLT-0001"]["value"] == "이동 중" and v["unit.PLT-0001"]["status"] == "warn"
    assert v["loc.L3.inbound"]["value"] == 1 and v["loc.L3.inbound"]["status"] == "warn"
    assert v["loc.IN.units"]["value"] == 0


@pytest.mark.asyncio
async def test_cancel_edit_delete_recompute(client):
    t, a, b, u = await _setup(client)
    m = (await client.post("/movements", json={"handling_unit_id": u["id"], "to_location_id": b["id"]})).json()
    r = await client.post(f"/movements/{m['id']}/cancel")
    assert r.json()["status"] == "cancelled"
    unit = (await client.get(f"/units/{u['id']}")).json()
    assert unit["status"] == "stored" and unit["current_location_code"] == "IN"

    t0 = datetime(2026, 12, 12, 9, 0)
    m = (await client.post("/movements", json={"handling_unit_id": u["id"], "to_location_id": b["id"],
                                                "departed_at": t0.isoformat(),
                                                "arrived_at": (t0 + timedelta(minutes=3)).isoformat()})).json()
    r = await client.patch(f"/movements/{m['id']}", json={"arrived_at": (t0 + timedelta(minutes=7)).isoformat()})
    assert r.json()["transit_sec"] == 420
    assert (await client.delete(f"/movements/{m['id']}")).status_code == 204
    # 기록을 지우면 마지막 기록 기준으로 다시 계산(남은 기록은 취소뿐 → 위치 유지)
    unit = (await client.get(f"/units/{u['id']}")).json()
    assert unit["status"] == "stored"


@pytest.mark.asyncio
async def test_roles(client):
    client.app.state.role = "viewer"
    assert (await client.get("/units")).status_code == 200
    assert (await client.post("/locations", json={"code": "X", "name": "x"})).status_code == 403
    client.app.state.role = "internal"
    assert (await client.post("/container-types", json={"code": "B", "name": "박스"})).status_code == 403


@pytest.mark.asyncio
async def test_overlapping_movements_rejected(client):
    t, a, b, u = await _setup(client)
    t0 = datetime(2026, 12, 12, 9, 0)
    m1 = (await client.post("/movements", json={"handling_unit_id": u["id"], "to_location_id": b["id"],
                                                 "departed_at": t0.isoformat(),
                                                 "arrived_at": (t0 + timedelta(hours=1)).isoformat()})).json()
    # 09:30 출발은 09:00~10:00 이동과 겹침
    r = await client.post("/movements", json={"handling_unit_id": u["id"], "from_location_id": b["id"], "to_location_id": a["id"],
                                              "departed_at": (t0 + timedelta(minutes=30)).isoformat(),
                                              "arrived_at": (t0 + timedelta(minutes=50)).isoformat()})
    assert r.status_code == 409
    # 10:30 출발은 허용
    m2 = (await client.post("/movements", json={"handling_unit_id": u["id"], "to_location_id": a["id"],
                                                 "departed_at": (t0 + timedelta(minutes=90)).isoformat(),
                                                 "arrived_at": (t0 + timedelta(minutes=100)).isoformat()})).json()
    # 수정으로 겹치게 만드는 것도 거부
    r = await client.patch(f"/movements/{m1['id']}", json={"arrived_at": (t0 + timedelta(minutes=95)).isoformat()})
    assert r.status_code == 409
    h = (await client.get(f"/units/{u['id']}/history")).json()
    assert all(m["dwell_sec"] is None or m["dwell_sec"] >= 0 for m in h["movements"])
    assert m2["status"] == "completed"
