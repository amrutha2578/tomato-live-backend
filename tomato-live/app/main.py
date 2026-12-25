import hashlib, hmac, json, time, asyncio
from datetime import datetime, timedelta, timezone
from fastapi import FastAPI, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.db import Base, engine, get_db
from app.models import Actor, Rider, Restaurant, Order, Offer, PaymentEvent, OrderEvent
from app.schemas import OrderCreate, StatusUpdate, LocationUpdate, EvalActors, SupportAsk
from app.auth import current_actor, make_token, require_role
from app.config import settings
from app.redis_store import save_location, publish, r
from app.worker import dispatch_order

app = FastAPI(title="Tomato Live API", version="1.0.0")
Base.metadata.create_all(bind=engine)

@app.exception_handler(HTTPException)
async def http_error(request, exc):
    detail = exc.detail
    if not isinstance(detail, dict) or "error" not in detail:
        detail = {"error":{"code":"REQUEST_ERROR","message":str(detail)}}
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=exc.status_code, content=detail)

def event(db, order_id, kind, payload=None):
    db.add(OrderEvent(order_id=order_id, event_type=kind, payload=json.dumps(payload or {})))
    db.flush()
    publish(order_id, json.dumps({"type":kind, **(payload or {})}))

@app.get("/health")
def health(): return {"status":"ok"}

@app.post("/api/eval/actors")
def create_eval_actors(body: EvalActors, db: Session=Depends(get_db)):
    if not settings.enable_eval_actors:
        raise HTTPException(404, detail={"error":{"code":"NOT_FOUND","message":"Disabled"}})
    lat, lng = float(body.near.get("lat", 17.385)), float(body.near.get("lng", 78.4867))
    result = {"riders":[], "restaurants":[], "customers":[]}
    for role, count in [("rider",body.riders),("restaurant",body.restaurants),("customer",body.customers)]:
        for i in range(count):
            actor = Actor(role=role, token_subject="eval")
            db.add(actor); db.flush()
            token = make_token(actor.id, role)
            if role == "rider":
                obj = Rider(actor_id=actor.id, capacity=body.rider_capacity, lat=lat, lng=lng)
                db.add(obj); db.flush()
                save_location(obj.id, lat, lng)
                result["riders"].append({"id":obj.id,"token":token,"capacity":obj.capacity})
            elif role == "restaurant":
                obj = Restaurant(actor_id=actor.id, lat=lat, lng=lng)
                db.add(obj); db.flush()
                result["restaurants"].append({"id":obj.id,"token":token})
            else:
                result["customers"].append({"id":actor.id,"token":token})
    db.commit()
    return result

@app.post("/api/orders")
def create_order(body: OrderCreate, request: Request, actor=Depends(current_actor), db: Session=Depends(get_db)):
    require_role(actor, "customer")
    key = request.headers.get("Idempotency-Key")
    if not key: raise HTTPException(400, detail={"error":{"code":"IDEMPOTENCY_KEY_REQUIRED","message":"Idempotency-Key header required"}})
    existing = db.scalar(select(Order).where(Order.idempotency_key==key))
    if existing: return {"id":existing.id,"status":existing.status,"total":existing.total}
    restaurant = db.get(Restaurant, body.restaurant_id)
    if not restaurant: raise HTTPException(404, detail={"error":{"code":"RESTAURANT_NOT_FOUND","message":"Restaurant not found"}})
    order = Order(customer_actor_id=actor["id"], restaurant_id=body.restaurant_id, total=body.total,
                  lat=body.delivery_lat, lng=body.delivery_lng, idempotency_key=key, status="PLACED")
    db.add(order)
    try: db.commit()
    except IntegrityError:
        db.rollback()
        order = db.scalar(select(Order).where(Order.idempotency_key==key))
    return {"id":order.id,"status":order.status,"total":order.total}

@app.post("/api/payments/webhook")
async def payment_webhook(request: Request, x_signature: str=Header(default=""), db: Session=Depends(get_db)):
    raw = await request.body()
    try:
        parts = dict(x.split("=",1) for x in x_signature.split(","))
        ts, supplied = parts["t"], parts["v1"]
        if abs(time.time()-int(ts)) > 300: raise ValueError()
        expected = hmac.new(settings.webhook_secret.encode(), ts.encode()+b"."+raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, supplied): raise ValueError()
        payload = json.loads(raw)
    except Exception:
        raise HTTPException(401, detail={"error":{"code":"INVALID_SIGNATURE","message":"Invalid, expired, or malformed signature"}})
    if payload.get("type") != "payment.succeeded":
        raise HTTPException(400, detail={"error":{"code":"UNSUPPORTED_EVENT","message":"Unsupported payment event"}})
    data = payload.get("data",{})
    order = db.get(Order, data.get("order_id"))
    if not order or float(data.get("amount",-1)) != float(order.total):
        raise HTTPException(400, detail={"error":{"code":"PAYMENT_MISMATCH","message":"Order or amount mismatch"}})
    if db.get(PaymentEvent, payload["id"]): return {"received":True,"duplicate":True}
    db.add(PaymentEvent(id=payload["id"], order_id=order.id))
    order.paid = True
    event(db, order.id, "payment_succeeded", {"paid":True})
    db.commit()
    return {"received":True,"duplicate":False}

@app.post("/api/orders/{order_id}/status")
def update_status(order_id: str, body: StatusUpdate, actor=Depends(current_actor), db: Session=Depends(get_db)):
    order = db.get(Order, order_id)
    if not order: raise HTTPException(404, detail={"error":{"code":"ORDER_NOT_FOUND","message":"Order not found"}})
    if actor["role"] == "restaurant":
        restaurant = db.scalar(select(Restaurant).where(Restaurant.actor_id==actor["id"]))
        if not restaurant or restaurant.id != order.restaurant_id: require_role(actor, "admin")
        if body.status not in ("ACCEPTED","READY","CANCELLED"): raise HTTPException(403, detail={"error":{"code":"INVALID_ROLE_ACTION","message":"Restaurant cannot perform this transition"}})
    elif actor["role"] == "rider":
        rider = db.scalar(select(Rider).where(Rider.actor_id==actor["id"]))
        if not rider or rider.id != order.rider_id: require_role(actor, "admin")
        if body.status not in ("PICKED_UP","DELIVERED"): raise HTTPException(403, detail={"error":{"code":"INVALID_ROLE_ACTION","message":"Rider cannot perform this transition"}})
    else: require_role(actor, "admin")
    allowed = {"PLACED":["ACCEPTED","CANCELLED"],"ACCEPTED":["READY","CANCELLED"],"READY":["CANCELLED"],"PICKED_UP":["DELIVERED"]}
    if body.status not in allowed.get(order.status, []):
        raise HTTPException(409, detail={"error":{"code":"ILLEGAL_TRANSITION","message":f"Cannot move {order.status} to {body.status}"}})
    if body.status == "ACCEPTED" and not order.paid:
        raise HTTPException(409, detail={"error":{"code":"PAYMENT_REQUIRED","message":"Order cannot be accepted before payment succeeds"}})
    order.status = body.status
    event(db, order.id, "status_changed", {"status":order.status})
    db.commit()
    if body.status == "READY": dispatch_order.delay(order.id)
    return {"id":order.id,"status":order.status,"total":order.total}

@app.post("/api/riders/{rider_id}/location")
def rider_location(rider_id: str, body: LocationUpdate, actor=Depends(current_actor), db: Session=Depends(get_db)):
    rider = db.get(Rider, rider_id)
    if not rider: raise HTTPException(404, detail={"error":{"code":"RIDER_NOT_FOUND","message":"Rider not found"}})
    if actor["role"] != "admin" and (actor["role"]!="rider" or actor["id"]!=rider.actor_id):
        require_role(actor, "admin")
    rider.lat, rider.lng, rider.last_seen = body.lat, body.lng, datetime.now(timezone.utc)
    save_location(rider.id, body.lat, body.lng)
    if rider_id:
        for order in db.scalars(select(Order).where(Order.rider_id==rider.id, Order.status.in_(["PICKED_UP","READY"]))).all():
            event(db, order.id, "rider_location", {"lat":body.lat,"lng":body.lng})
    db.commit()
    return {"ok":True}

@app.get("/api/riders/{rider_id}/offers")
def rider_offers(rider_id: str, actor=Depends(current_actor), db: Session=Depends(get_db)):
    rider = db.get(Rider, rider_id)
    if not rider: raise HTTPException(404, detail={"error":{"code":"RIDER_NOT_FOUND","message":"Rider not found"}})
    if actor["role"]!="admin" and (actor["role"]!="rider" or actor["id"]!=rider.actor_id): require_role(actor,"admin")
    offers = db.scalars(select(Offer).where(Offer.rider_id==rider_id, Offer.status=="PENDING")).all()
    now = datetime.now(timezone.utc)
    return {"offers":[{"offer_id":o.id,"order_id":o.order_id} for o in offers if (o.expires_at.replace(tzinfo=timezone.utc) if o.expires_at.tzinfo is None else o.expires_at)>now]}

@app.post("/api/riders/{rider_id}/offers/{offer_id}/accept")
def accept_offer(rider_id: str, offer_id: str, actor=Depends(current_actor), db: Session=Depends(get_db)):
    require_role(actor,"rider","admin")
    rider = db.get(Rider,rider_id); offer = db.get(Offer,offer_id)
    if not rider or not offer or offer.rider_id != rider_id:
        raise HTTPException(404, detail={"error":{"code":"OFFER_NOT_FOUND","message":"Offer not found"}})
    if actor["role"]=="rider" and actor["id"]!=rider.actor_id: require_role(actor,"admin")
    now=datetime.now(timezone.utc); expiry=offer.expires_at.replace(tzinfo=timezone.utc) if offer.expires_at.tzinfo is None else offer.expires_at
    if offer.status!="PENDING" or expiry<=now:
        offer.status="EXPIRED"; db.commit()
        raise HTTPException(409, detail={"error":{"code":"OFFER_EXPIRED","message":"Offer is no longer valid"}})
    order=db.scalar(select(Order).where(Order.id==offer.order_id).with_for_update())
    locked_rider=db.scalar(select(Rider).where(Rider.id==rider_id).with_for_update())
    if order.rider_id or order.status!="READY":
        raise HTTPException(409, detail={"error":{"code":"ORDER_ALREADY_ASSIGNED","message":"Order is no longer assignable"}})
    if locked_rider.active_load>=locked_rider.capacity:
        raise HTTPException(409, detail={"error":{"code":"RIDER_AT_CAPACITY","message":"Rider has no remaining capacity"}})
    order.rider_id=rider_id; locked_rider.active_load+=1; offer.status="ACCEPTED"
    event(db,order.id,"rider_assigned",{"rider_id":rider_id})
    db.commit()
    return {"accepted":True,"order_id":order.id}

@app.get("/api/orders/{order_id}")
def get_order(order_id: str, actor=Depends(current_actor), db: Session=Depends(get_db)):
    order=db.get(Order,order_id)
    if not order: raise HTTPException(404, detail={"error":{"code":"ORDER_NOT_FOUND","message":"Order not found"}})
    if actor["role"]=="customer" and actor["id"]!=order.customer_actor_id: require_role(actor,"admin")
    return {"id":order.id,"status":order.status,"total":order.total,"rider_id":order.rider_id,"paid":order.paid}

@app.get("/api/orders/{order_id}/track")
async def track_order(order_id: str, actor=Depends(current_actor), db: Session=Depends(get_db)):
    order=db.get(Order,order_id)
    if not order: raise HTTPException(404, detail={"error":{"code":"ORDER_NOT_FOUND","message":"Order not found"}})
    if actor["role"]=="customer" and actor["id"]!=order.customer_actor_id: require_role(actor,"admin")
    async def stream():
        last_id=0
        while True:
            with SessionLocal() as s:
                events=s.scalars(select(OrderEvent).where(OrderEvent.order_id==order_id).order_by(OrderEvent.created_at.desc()).limit(20)).all()
                for e in reversed(events):
                    # Clients can reconnect with Last-Event-ID in a production SSE implementation.
                    yield f"event: {e.event_type}\ndata: {json.dumps({'id':e.id,'payload':json.loads(e.payload)})}\n\n"
                current=s.get(Order,order_id)
                if current and current.status=="DELIVERED": break
            await asyncio.sleep(3)
    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})

@app.post("/api/support/ask")
def support_ask(body: SupportAsk, actor=Depends(current_actor), db: Session=Depends(get_db)):
    order=db.get(Order,body.order_id)
    if not order: raise HTTPException(404, detail={"error":{"code":"ORDER_NOT_FOUND","message":"Order not found"}})
    if actor["role"]=="customer" and actor["id"]!=order.customer_actor_id: require_role(actor,"admin")
    q=body.question.lower()
    if "late" in q or "delay" in q:
        reason = "Restaurant preparation or rider assignment is taking longer than expected." if order.status in ("PLACED","ACCEPTED","READY") else "Delivery is in progress; traffic or route conditions may affect arrival."
        answer=f"Your order is currently {order.status}. Possible delay category: {reason}"
        classification="PREPARATION_OR_ASSIGNMENT" if order.status in ("PLACED","ACCEPTED","READY") else "ON_ROUTE"
    else:
        answer=f"Your order status is {order.status}. " + (f"Your rider is assigned." if order.rider_id else "A rider has not been assigned yet.")
        classification="NONE"
    return {"answer":answer,"order":{"id":order.id,"status":order.status,"total":order.total,"rider_id":order.rider_id},"delay_classification":classification}
