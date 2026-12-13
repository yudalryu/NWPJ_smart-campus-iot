"""JWT 인증 · 인가 (CONTRACT.md 1절).

- 로그인 → HS256 JWT 발급. REST 는 Authorization: Bearer <token>.
- SSE 는 브라우저 EventSource 가 헤더를 못 붙이므로 ?token= 쿼리로만 인증한다.
- 토큰 없음 · 위조 · 만료 → 401, 권한 부족 → 403.
- 서명 키는 코드 · compose 에 기본값을 적지 않는다. 비어 있으면 기동할 때 무작위로 만든다
  (그래서 앱이 재시작되면 이전 토큰은 무효 → 다시 로그인).
"""
import hmac
import logging
import secrets
import time

import jwt
from fastapi import Depends, HTTPException, Request

import config

log = logging.getLogger("auth")

SECRET = config.JWT_SECRET or secrets.token_urlsafe(48)
if not config.JWT_SECRET:
    log.info("JWT_SECRET 이 비어 있어 무작위 서명 키를 만들었다")
ALGO = "HS256"

ACCOUNTS = {
    config.VIEWER_USER: (config.VIEWER_PW, "viewer"),
    config.MANAGER_USER: (config.MANAGER_PW, "manager"),
}


def login(username: str, password: str):
    acc = ACCOUNTS.get(username)
    # 계정이 없어도 비교는 한 번 해서 응답 시간으로 계정 존재 여부가 드러나지 않게 한다
    expected = acc[0] if acc else secrets.token_hex(8)
    if not hmac.compare_digest(password.encode(), expected.encode()) or acc is None:
        return None
    role = acc[1]
    now = int(time.time())
    token = jwt.encode({"sub": username, "role": role, "iat": now, "exp": now + config.JWT_TTL_S},
                       SECRET, algorithm=ALGO)
    return {"access_token": token, "token_type": "bearer", "role": role}


def decode(token: str) -> dict:
    try:
        claims = jwt.decode(token, SECRET, algorithms=[ALGO])   # 알고리즘을 고정해 'none' 위조를 막는다
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="invalid or expired token")
    if claims.get("role") not in ("viewer", "manager"):
        raise HTTPException(status_code=401, detail="invalid token")
    return claims


def current_user(request: Request) -> dict:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(status_code=401, detail="missing bearer token",
                            headers={"WWW-Authenticate": "Bearer"})
    return decode(token.strip())


def require_manager(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "manager":
        raise HTTPException(status_code=403, detail="manager role required")
    return user
