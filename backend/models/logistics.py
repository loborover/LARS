from datetime import datetime
from typing import Optional
from sqlmodel import SQLModel, Field


class PlantZone(SQLModel, table=True):
    __tablename__ = "plant_zones"

    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    zone_type: str = Field(default="storage")  # storage/assembly/inbound/outbound/office/aisle
    x: float = Field(default=0.0)
    y: float = Field(default=0.0)
    width: float = Field(default=120.0)
    height: float = Field(default=80.0)
    color: str = Field(default="#94a3b8")
    description: Optional[str] = None
    created_at: Optional[datetime] = Field(default_factory=datetime.utcnow)
    updated_at: Optional[datetime] = Field(default_factory=datetime.utcnow)


class PlantRoute(SQLModel, table=True):
    __tablename__ = "plant_routes"

    id: Optional[int] = Field(default=None, primary_key=True)
    from_zone_id: int = Field(foreign_key="plant_zones.id")
    to_zone_id: int = Field(foreign_key="plant_zones.id")
    route_type: str = Field(default="forklift")  # conveyor/forklift/manual/agv
    label: Optional[str] = None
    distance_m: float = Field(default=0.0)
    duration_sec: float = Field(default=0.0)
    is_bidirectional: bool = Field(default=True)
    created_at: Optional[datetime] = Field(default_factory=datetime.utcnow)


class SupplierLocation(SQLModel, table=True):
    __tablename__ = "supplier_locations"

    id: Optional[int] = Field(default=None, primary_key=True)
    vendor_id: Optional[int] = Field(default=None, foreign_key="vendors.id")
    vendor_name: str
    address: str
    lat: float
    lng: float
    lead_time_days: float = Field(default=1.0)
    contact: Optional[str] = None
    note: Optional[str] = None
    created_at: Optional[datetime] = Field(default_factory=datetime.utcnow)
    updated_at: Optional[datetime] = Field(default_factory=datetime.utcnow)
