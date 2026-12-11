import base64
import datetime as dt
import hashlib
import hmac
import os
import secrets
import struct
import time
from typing import Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import jwt, JWTError
from passlib.context import CryptContext
from sqlalchemy.orm import Session
import collections

_rate_limit_records = collections.defaultdict(collections.deque)


def check_rate_limit(request_key: str, max_requests: int = 30, window_seconds: int = 60) -> None:
    """In-memory sliding window rate limiter."""
    now = time.time()
    dq = _rate_limit_records[request_key]
    while dq and dq[0] < now - window_seconds:
        dq.popleft()
    if len(dq) >= max_requests:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please wait before retrying.",
        )
    dq.append(now)

from app.config import settings
from app.database.db import get_db
from app.models.entities import User, RoleEnum, RevokedToken, RefreshToken

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 15


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def create_access_token(
    subject: str,
    role: str,
    expires_delta: Optional[dt.timedelta] = None,
    jti: Optional[str] = None,
) -> str:
    token_jti = jti or secrets.token_hex(16)
    delta = expires_delta or dt.timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    expire = dt.datetime.now(dt.timezone.utc) + delta
    payload = {
        "sub": subject,
        "role": role,
        "exp": expire,
        "jti": token_jti,
        "iat": dt.datetime.now(dt.timezone.utc),
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def create_refresh_token(subject: str, days: int = 7) -> str:
    return secrets.token_urlsafe(64)


def decode_token(token: str) -> Optional[dict]:
    try:
        return jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    except JWTError:
        return None


def check_account_lockout(user: User) -> None:
    """Raises HTTP 423 if user account is currently locked."""
    if user.locked_until:
        now = dt.datetime.now(dt.timezone.utc)
        locked_until = user.locked_until
        if locked_until.tzinfo is None:
            locked_until = locked_until.replace(tzinfo=dt.timezone.utc)
        if now < locked_until:
            rem = int((locked_until - now).total_seconds() / 60) + 1
            raise HTTPException(
                status_code=status.HTTP_423_LOCKED,
                detail=f"Account locked due to consecutive failed logins. Try again in {rem} minutes.",
            )


def handle_failed_login(user: Optional[User], db: Session) -> None:
    if not user:
        return
    user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
    if user.failed_login_attempts >= MAX_FAILED_ATTEMPTS:
        user.locked_until = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=LOCKOUT_MINUTES)
    db.commit()


def handle_successful_login(user: User, db: Session) -> None:
    user.failed_login_attempts = 0
    user.locked_until = None
    db.commit()


# ── RFC 6238 TOTP Multi-Factor Authentication (Zero Third-Party Drift) ────────

def generate_mfa_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("utf-8")


def generate_totp_code(secret: str, time_step: int = 30) -> str:
    """Generates standard 6-digit TOTP code for the current time step."""
    key = base64.b32decode(secret, casefold=True)
    counter = int(time.time() // time_step)
    msg = struct.pack(">Q", counter)
    h = hmac.new(key, msg, hashlib.sha1).digest()
    offset = h[-1] & 0x0F
    code = (struct.unpack(">I", h[offset:offset + 4])[0] & 0x7FFFFFFF) % 1000000
    return f"{code:06d}"


def verify_mfa_code(secret: str, code: str, window: int = 1) -> bool:
    """Verifies 6-digit TOTP code across current and adjacent time windows."""
    if not secret or not code or len(code) != 6 or not code.isdigit():
        return False
    key = base64.b32decode(secret, casefold=True)
    current_counter = int(time.time() // 30)

    for i in range(-window, window + 1):
        msg = struct.pack(">Q", current_counter + i)
        h = hmac.new(key, msg, hashlib.sha1).digest()
        offset = h[-1] & 0x0F
        expected_code = (struct.unpack(">I", h[offset:offset + 4])[0] & 0x7FFFFFFF) % 1000000
        if f"{expected_code:06d}" == code:
            return True
    return False


# ── Authentication Dependencies ───────────────────────────────────────────────

def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    payload = decode_token(token)
    if payload is None:
        raise credentials_exception

    # Check denylist
    jti = payload.get("jti")
    if jti:
        revoked = db.query(RevokedToken).filter(RevokedToken.jti == jti).first()
        if revoked:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token has been revoked. Please sign in again.",
            )

    email = payload.get("sub")
    if not email:
        raise credentials_exception

    user = db.query(User).filter(User.email == email).first()
    if user is None:
        raise credentials_exception
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated. Please contact an administrator.",
        )
    return user


def require_role(*allowed_roles: RoleEnum):
    def _dependency(user: User = Depends(get_current_user)) -> User:
        allowed_values = {r.value if isinstance(r, RoleEnum) else str(r) for r in allowed_roles}
        user_role_val = user.role.value if isinstance(user.role, RoleEnum) else str(user.role)
        if user_role_val not in allowed_values:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user_role_val}' is not authorized for this resource.",
            )
        return user
    return _dependency
