import hashlib
import hmac
import os
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.database import connect

bearer = HTTPBearer(auto_error=False)


def hash_key(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def get_team_context(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="API key is missing",
                            headers={"WWW-Authenticate": "Bearer"})
    key = credentials.credentials
    digest = hash_key(key)
    db = connect()
    try:
        row = db.execute("""SELECT k.team_id, k.key_hash, k.active
            FROM api_keys k WHERE k.key_hash = ?""", (digest,)).fetchone()
    finally:
        db.close()
    if row is None or not row["active"]:
        raise HTTPException(status_code=401, detail="Invalid API key",
                            headers={"WWW-Authenticate": "Bearer"})
    return {"team_id": row["team_id"], "key_hash": row["key_hash"], "api_key": key}


def verify_api_key(context=Depends(get_team_context)):
    return context["team_id"]


def require_admin(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    expected = os.getenv("ADMIN_API_KEY", "")
    if not expected or credentials is None:
        raise HTTPException(status_code=401, detail="Admin authorization required")
    if not hmac.compare_digest(credentials.credentials, expected):
        raise HTTPException(status_code=403, detail="Invalid admin key")
    return True
