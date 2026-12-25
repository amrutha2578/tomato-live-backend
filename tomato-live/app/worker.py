from celery import Celery
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from app.config import settings
from app.db import SessionLocal
from app.models import Order, Rider, Offer, OrderEvent
from app.redis_store import nearby, publish
import json

celery_app = Celery("tomato", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.task_serializer = "json"
celery_app.conf.accept_content = ["json"]

@celery_app.task(name="dispatch_order")
def dispatch_order(order_id):
    db = SessionLocal()
    try:
        order = db.get(Order, order_id)
        if not order or order.status != "READY" or order.rider_id:
            return
        candidates = nearby(order.lat, order.lng, settings.dispatch_radius_km)
        stmt = select(Rider).where(Rider.available.is_(True), Rider.active_load < Rider.capacity)
        riders = list(db.scalars(stmt).all())
        by_id = {x.id: x for x in riders}
        ordered = [by_id[x] for x in candidates if x in by_id]
        ordered += [x for x in riders if x.id not in candidates]
        for rider in ordered:
            if (datetime.now(timezone.utc) - rider.last_seen.replace(tzinfo=timezone.utc) if rider.last_seen.tzinfo is None else datetime.now(timezone.utc)-rider.last_seen).total_seconds() > settings.location_ttl_seconds:
                continue
            existing = db.scalar(select(Offer).where(Offer.order_id==order_id, Offer.rider_id==rider.id))
            if existing: continue
            offer = Offer(order_id=order_id, rider_id=rider.id, expires_at=datetime.now(timezone.utc)+timedelta(seconds=settings.offer_ttl_seconds))
            db.add(offer)
            db.commit()
            publish(order_id, json.dumps({"type":"offer_created","offer_id":offer.id}))
            return
    finally:
        db.close()

@celery_app.task(name="expire_offers")
def expire_offers():
    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        offers = list(db.scalars(select(Offer).where(Offer.status=="PENDING")).all())
        for offer in offers:
            expiry = offer.expires_at
            if expiry.tzinfo is None: expiry = expiry.replace(tzinfo=timezone.utc)
            if expiry <= now:
                offer.status = "EXPIRED"
                db.commit()
                dispatch_order.delay(offer.order_id)
    finally: db.close()
