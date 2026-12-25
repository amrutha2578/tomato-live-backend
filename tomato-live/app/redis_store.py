import redis
from app.config import settings

try:
    r = redis.Redis.from_url(settings.redis_url, decode_responses=True)
    r.ping()
except Exception:
    r = None

def save_location(rider_id, lat, lng):
    if r:
        r.geoadd("rider:geo", (lng, lat, rider_id))
        r.setex(f"rider:seen:{rider_id}", settings.location_ttl_seconds, "1")

def nearby(lat, lng, radius_km):
    if not r: return []
    return [x[0] for x in r.georadius("rider:geo", lng, lat, radius_km, unit="km", withdist=True, sort="ASC")]

def publish(order_id, event):
    if r: r.publish(f"order:{order_id}", event)
