from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator


def to_utc_naive(v: Optional[datetime]) -> Optional[datetime]:
    """시간대가 붙은 시각은 UTC로 바꾸고, DB 관례대로 시간대 없이(naive UTC) 저장합니다."""
    if v is None or v.tzinfo is None:
        return v
    return v.astimezone(timezone.utc).replace(tzinfo=None)


class _Times(BaseModel):
    @field_validator("departed_at", "arrived_at", mode="after", check_fields=False)
    @classmethod
    def _utc(cls, v):
        return to_utc_naive(v)


# ── 용기 종류 ────────────────────────────────────────────────

class ContainerTypeCreate(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1)
    category: Optional[str] = None
    capacity: Optional[float] = None
    capacity_unit: Optional[str] = None
    rules: Dict[str, Any] = Field(default_factory=dict)
    description: Optional[str] = None


class ContainerTypeUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    capacity: Optional[float] = None
    capacity_unit: Optional[str] = None
    rules: Optional[Dict[str, Any]] = None
    description: Optional[str] = None
    is_active: Optional[bool] = None


# ── 위치 ─────────────────────────────────────────────────────

class LocationCreate(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1)
    zone: Optional[str] = None
    floor: Optional[str] = None
    x_coord: Optional[float] = None
    y_coord: Optional[float] = None
    layout_ref: Optional[str] = None


class LocationUpdate(BaseModel):
    name: Optional[str] = None
    zone: Optional[str] = None
    floor: Optional[str] = None
    x_coord: Optional[float] = None
    y_coord: Optional[float] = None
    layout_ref: Optional[str] = None
    is_active: Optional[bool] = None


# ── 용기 ─────────────────────────────────────────────────────

class HandlingUnitCreate(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    container_type_id: int
    current_location_id: Optional[int] = None
    contents: List[Dict[str, Any]] = Field(default_factory=list)
    attributes: Dict[str, Any] = Field(default_factory=dict)
    note: Optional[str] = None


class HandlingUnitUpdate(BaseModel):
    container_type_id: Optional[int] = None
    current_location_id: Optional[int] = None
    contents: Optional[List[Dict[str, Any]]] = None
    attributes: Optional[Dict[str, Any]] = None
    note: Optional[str] = None
    is_active: Optional[bool] = None


# ── 이동 ─────────────────────────────────────────────────────

class MovementCreate(_Times):
    handling_unit_id: int
    to_location_id: int
    from_location_id: Optional[int] = None   # 비우면 용기의 현재 위치
    departed_at: Optional[datetime] = None   # 비우면 지금
    arrived_at: Optional[datetime] = None    # 비우면 '이동 중'으로 기록
    carrier: Optional[str] = None
    worker: Optional[str] = None
    contents: Optional[List[Dict[str, Any]]] = None  # 비우면 용기의 현재 적재 내용
    note: Optional[str] = None
    source: str = "manual"


class MovementArrive(_Times):
    arrived_at: Optional[datetime] = None    # 비우면 지금
    note: Optional[str] = None


class MovementUpdate(_Times):
    from_location_id: Optional[int] = None
    to_location_id: Optional[int] = None
    departed_at: Optional[datetime] = None
    arrived_at: Optional[datetime] = None
    carrier: Optional[str] = None
    worker: Optional[str] = None
    note: Optional[str] = None
