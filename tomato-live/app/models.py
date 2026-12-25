import uuid
from datetime import datetime, timezone
from sqlalchemy import String, Integer, Float, DateTime, ForeignKey, UniqueConstraint, Index, Boolean, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.db import Base

def uid(): return str(uuid.uuid4())
def now(): return datetime.now(timezone.utc)

class Actor(Base):
    __tablename__ = "actors"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    role: Mapped[str] = mapped_column(String(20), index=True)
    token_subject: Mapped[str] = mapped_column(String, unique=True)

class Rider(Base):
    __tablename__ = "riders"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    actor_id: Mapped[str] = mapped_column(ForeignKey("actors.id"), unique=True)
    capacity: Mapped[int] = mapped_column(Integer, default=2)
    active_load: Mapped[int] = mapped_column(Integer, default=0)
    lat: Mapped[float] = mapped_column(Float, default=0)
    lng: Mapped[float] = mapped_column(Float, default=0)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    available: Mapped[bool] = mapped_column(Boolean, default=True)

class Restaurant(Base):
    __tablename__ = "restaurants"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    actor_id: Mapped[str] = mapped_column(ForeignKey("actors.id"), unique=True)
    lat: Mapped[float] = mapped_column(Float, default=0)
    lng: Mapped[float] = mapped_column(Float, default=0)

class Order(Base):
    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    customer_actor_id: Mapped[str] = mapped_column(ForeignKey("actors.id"), index=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    status: Mapped[str] = mapped_column(String(20), default="PLACED", index=True)
    total: Mapped[float] = mapped_column(Float)
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    paid: Mapped[bool] = mapped_column(Boolean, default=False)
    rider_id: Mapped[str | None] = mapped_column(ForeignKey("riders.id"), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class Offer(Base):
    __tablename__ = "offers"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    rider_id: Mapped[str] = mapped_column(ForeignKey("riders.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="PENDING")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    __table_args__ = (UniqueConstraint("order_id", "rider_id", name="uq_offer_order_rider"),)

class PaymentEvent(Base):
    __tablename__ = "payment_events"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class OrderEvent(Base):
    __tablename__ = "order_events"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    event_type: Mapped[str] = mapped_column(String(40))
    payload: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
