import jwt
from fastapi import Header, HTTPException
from app.config import settings

def make_token(actor_id: str, role: str):
    return jwt.encode({"sub": actor_id, "role": role}, settings.jwt_secret, algorithm="HS256")

def current_actor(authorization: str | None = Header(default=None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, detail={"error":{"code":"UNAUTHORIZED","message":"Bearer token required"}})
    try:
        data = jwt.decode(authorization[7:], settings.jwt_secret, algorithms=["HS256"])
        return {"id": data["sub"], "role": data["role"]}
    except Exception:
        raise HTTPException(401, detail={"error":{"code":"INVALID_TOKEN","message":"Invalid or expired token"}})

def require_role(actor, *roles):
    if actor["role"] not in roles:
        raise HTTPException(403, detail={"error":{"code":"FORBIDDEN","message":"Role not permitted"}})
