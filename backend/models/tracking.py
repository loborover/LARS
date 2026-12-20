"""물류 이동이력 추적 모델.

추적 단위는 규격 용기(대차, 박스, Hand-Carry, Pallet 등)입니다. 사용처마다 규칙이 다르므로
용기 종류(ContainerType)는 코드에 고정하지 않고 데이터로 정의합니다. 분류(category)는 자유 문자열,
규칙(rules)과 속성(attributes)은 자유 JSON입니다. 시스템이 직접 해석하는 규칙 키는
tracking_service.KNOWN_RULES 에 정리되어 있습니다.

위치는 factory_locations(층 + x, y)를 그대로 씁니다.
"""
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import JSON, Column
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

# PostgreSQL에서는 JSONB, 그 밖(테스트용 SQLite)에서는 JSON
JsonType = JSON().with_variant(JSONB(), "postgresql")


class ContainerType(SQLModel, table=True):
    __tablename__ = "container_types"

    id: Optional[int] = Field(default=None, primary_key=True)
    code: str = Field(unique=True, index=True)          # 예: PLT-1100
    name: str                                            # 예: 표준 팔레트 1100x1100
    category: Optional[str] = Field(default=None, index=True)  # 예: 대차, 박스, Hand-Carry, Pallet (자유 입력)
    capacity: Optional[float] = None
    capacity_unit: Optional[str] = None                  # 예: EA, kg, BOX
    rules: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JsonType, nullable=False, default=dict))
    description: Optional[str] = None
    is_active: bool = Field(default=True)
    created_at: Optional[datetime] = Field(default_factory=datetime.utcnow)
    updated_at: Optional[datetime] = Field(default_factory=datetime.utcnow)


class HandlingUnit(SQLModel, table=True):
    """실제로 움직이는 용기 한 개(예: 팔레트 PLT-0032)."""
    __tablename__ = "handling_units"

    id: Optional[int] = Field(default=None, primary_key=True)
    code: str = Field(unique=True, index=True)
    container_type_id: int = Field(foreign_key="container_types.id", index=True)
    # stored: 위치에 있음, in_transit: 이동 중, retired: 사용 중지
    status: str = Field(default="stored", index=True)
    current_location_id: Optional[int] = Field(default=None, foreign_key="factory_locations.id", index=True)
    # 적재 내용: [{"part_number": "...", "qty": 10, "item_id": 3}] 처럼 자유 형식
    contents: List[Dict[str, Any]] = Field(default_factory=list, sa_column=Column(JsonType, nullable=False, default=list))
    attributes: Dict[str, Any] = Field(default_factory=dict, sa_column=Column(JsonType, nullable=False, default=dict))
    note: Optional[str] = None
    is_active: bool = Field(default=True)
    created_at: Optional[datetime] = Field(default_factory=datetime.utcnow)
    updated_at: Optional[datetime] = Field(default_factory=datetime.utcnow)


class MovementEvent(SQLModel, table=True):
    """용기 한 개의 이동 한 번. 출발 시각과 도착 시각 사이가 소요시간입니다."""
    __tablename__ = "movement_events"

    id: Optional[int] = Field(default=None, primary_key=True)
    handling_unit_id: int = Field(foreign_key="handling_units.id", index=True)
    from_location_id: Optional[int] = Field(default=None, foreign_key="factory_locations.id", index=True)
    to_location_id: int = Field(foreign_key="factory_locations.id", index=True)
    departed_at: datetime = Field(index=True)
    arrived_at: Optional[datetime] = Field(default=None, index=True)
    # in_transit: 출발만 기록됨, completed: 도착 완료, cancelled: 취소(통계 제외)
    status: str = Field(default="in_transit", index=True)
    carrier: Optional[str] = None                       # 운반 수단(지게차, AGV, 수작업 등) 자유 입력
    worker: Optional[str] = None                        # 작업자 이름 자유 입력
    contents: List[Dict[str, Any]] = Field(default_factory=list, sa_column=Column(JsonType, nullable=False, default=list))
    source: str = Field(default="manual")               # manual, scan, erp, ai ...
    note: Optional[str] = None
    recorded_by: Optional[int] = Field(default=None, foreign_key="users.id")
    created_at: Optional[datetime] = Field(default_factory=datetime.utcnow)
    updated_at: Optional[datetime] = Field(default_factory=datetime.utcnow)
