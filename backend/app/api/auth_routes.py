import datetime as dt
import secrets
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status, Header
from sqlalchemy.orm import Session

from app.database.db import get_db
from app.models.entities import (
    User, ApplicantProfile, RoleEnum, RefreshToken, RevokedToken, PlatformAuditLog,
)
from app.schemas.schemas import (
    RegisterRequest, LoginRequest, TokenResponse, RefreshTokenRequest,
    MfaVerifyRequest, ForgotPasswordRequest, ResetPasswordRequest,
)
from app.auth.security import (
    hash_password, verify_password, create_access_token, create_refresh_token,
    decode_token, check_account_lockout, handle_failed_login, handle_successful_login,
    generate_mfa_secret, verify_mfa_code, get_current_user, check_rate_limit,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(req: RegisterRequest, db: Session = Depends(get_db)):
    check_rate_limit(f"reg_{req.email}")
    existing = db.query(User).filter(User.email == req.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="An account with this email already exists.")

    user = User(
        name=req.name,
        email=req.email,
        password_hash=hash_password(req.password),
        role=RoleEnum.APPLICANT,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    db.add(ApplicantProfile(user_id=user.id))

    # Issue access and refresh tokens
    refresh_str = create_refresh_token(user.email)
    exp = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=7)
    db.add(RefreshToken(token=refresh_str, user_id=user.id, expires_at=exp))
    db.commit()

    token = create_access_token(subject=user.email, role=user.role.value)
    return TokenResponse(
        access_token=token,
        refresh_token=refresh_str,
        role=user.role.value,
        name=user.name,
        user_id=user.id,
    )


@router.post("/login", response_model=TokenResponse)
def login(req: LoginRequest, db: Session = Depends(get_db)):
    check_rate_limit(f"login_{req.email}")
    user = db.query(User).filter(User.email == req.email).first()

    if user:
        check_account_lockout(user)

    if not user or not verify_password(req.password, user.password_hash):
        handle_failed_login(user, db)
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account is deactivated. Please contact an administrator.")

    handle_successful_login(user, db)

    # Issue refresh token
    refresh_str = create_refresh_token(user.email)
    exp = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=7)
    db.add(RefreshToken(token=refresh_str, user_id=user.id, expires_at=exp))

    db.add(PlatformAuditLog(
        actor_id=user.id,
        actor_email=user.email,
        action="USER_LOGIN",
        target_type="AUTH",
        target_id=str(user.id),
    ))
    db.commit()

    token = create_access_token(subject=user.email, role=user.role.value)
    return TokenResponse(
        access_token=token,
        refresh_token=refresh_str,
        role=user.role.value,
        name=user.name,
        user_id=user.id,
        mfa_required=bool(user.mfa_enabled),
    )


@router.post("/refresh", response_model=TokenResponse)
def refresh_access_token(req: RefreshTokenRequest, db: Session = Depends(get_db)):
    rf = db.query(RefreshToken).filter(RefreshToken.token == req.refresh_token).first()
    if not rf or rf.is_revoked:
        raise HTTPException(status_code=401, detail="Invalid or revoked refresh token.")

    now = dt.datetime.now(dt.timezone.utc)
    rf_exp = rf.expires_at
    if rf_exp.tzinfo is None:
        rf_exp = rf_exp.replace(tzinfo=dt.timezone.utc)
    if now > rf_exp:
        raise HTTPException(status_code=401, detail="Refresh token has expired.")

    user = rf.user
    if not user or not user.is_active:
        raise HTTPException(status_code=403, detail="User account is inactive.")

    # Token rotation: invalidate old refresh token, generate new one
    rf.is_revoked = True
    new_refresh = create_refresh_token(user.email)
    new_exp = now + dt.timedelta(days=7)
    db.add(RefreshToken(token=new_refresh, user_id=user.id, expires_at=new_exp))
    db.commit()

    new_access = create_access_token(subject=user.email, role=user.role.value)
    return TokenResponse(
        access_token=new_access,
        refresh_token=new_refresh,
        role=user.role.value,
        name=user.name,
        user_id=user.id,
    )


@router.post("/logout")
def logout(
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    """Revokes the current JWT session token by placing it on the denylist."""
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split(" ")[1]
        payload = decode_token(token)
        if payload and payload.get("jti"):
            jti = payload["jti"]
            exp_ts = payload.get("exp", dt.datetime.now(dt.timezone.utc).timestamp() + 3600)
            exp_dt = dt.datetime.fromtimestamp(exp_ts, tz=dt.timezone.utc)
            db.add(RevokedToken(jti=jti, expires_at=exp_dt))
            db.commit()

    return {"message": "Session invalidated successfully."}


@router.post("/mfa/setup")
def mfa_setup(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Generates standard RFC 6238 TOTP secret for authenticator apps."""
    secret = generate_mfa_secret()
    user.mfa_secret = secret
    db.commit()
    otpauth_url = f"otpauth://totp/CredAI:{user.email}?secret={secret}&issuer=CredAI"
    return {"secret": secret, "otpauth_url": otpauth_url}


@router.post("/mfa/verify")
def mfa_verify(
    req: MfaVerifyRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Verifies TOTP token and enables MFA on the account."""
    if not user.mfa_secret:
        raise HTTPException(status_code=400, detail="MFA setup has not been initiated.")

    if not verify_mfa_code(user.mfa_secret, req.code):
        raise HTTPException(status_code=400, detail="Invalid MFA verification code.")

    user.mfa_enabled = True
    db.commit()
    return {"message": "MFA has been successfully verified and activated.", "mfa_enabled": True}


@router.post("/forgot-password")
def forgot_password(req: ForgotPasswordRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == req.email).first()
    if user:
        user.password_reset_token = secrets.token_urlsafe(32)
        user.password_reset_expires_at = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=1)
        db.commit()
    # Always return 200 to prevent user enumeration
    return {"message": "If an account exists, a password reset link has been dispatched."}


@router.post("/reset-password")
def reset_password(req: ResetPasswordRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.password_reset_token == req.token).first()
    if not user:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token.")

    now = dt.datetime.now(dt.timezone.utc)
    exp = user.password_reset_expires_at
    if exp and exp.tzinfo is None:
        exp = exp.replace(tzinfo=dt.timezone.utc)
    if exp and now > exp:
        raise HTTPException(status_code=400, detail="Reset token has expired.")

    user.password_hash = hash_password(req.new_password)
    user.password_reset_token = None
    user.password_reset_expires_at = None
    db.commit()
    return {"message": "Password reset successful. You may now sign in."}
