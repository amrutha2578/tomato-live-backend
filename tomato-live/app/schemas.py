from pydantic import BaseModel, Field
from typing import Literal

class OrderCreate(BaseModel):
    restaurant_id: str
    total: float = Field(gt=0)
    delivery_lat: float = Field(ge=-90, le=90)
    delivery_lng: float = Field(ge=-180, le=180)

class StatusUpdate(BaseModel):
    status: Literal["ACCEPTED", "READY", "PICKED_UP", "DELIVERED", "CANCELLED"]

class LocationUpdate(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)

class EvalActors(BaseModel):
    riders: int = Field(ge=0, le=500)
    restaurants: int = Field(ge=0, le=100)
    customers: int = Field(ge=0, le=500)
    near: dict
    rider_capacity: int = Field(default=2, ge=1, le=20)

class SupportAsk(BaseModel):
    question: str
    order_id: str
