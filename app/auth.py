from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_user
from app.models import ApiKey, User
from app.ratelimit import rate_limit_ip
from app.schemas import ApiKeyCreate, ApiKeyCreated, ApiKeyOut, Token, UserCreate, UserOut
from app.security import (
    DUMMY_HASH,
    create_access_token,
    hash_password,
    new_api_key,
    verify_password,
)

router = APIRouter()


@router.post(
    "/auth/register",
    response_model=UserOut,
    status_code=201,
    tags=["auth"],
    dependencies=[Depends(rate_limit_ip("register", 10, 3600))],
)
def register(payload: UserCreate, db: Session = Depends(get_db)):
    user = User(email=payload.email.lower(), password_hash=hash_password(payload.password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Email already registered")
    return user


@router.post(
    "/auth/login",
    response_model=Token,
    tags=["auth"],
    dependencies=[Depends(rate_limit_ip("login", 5, 60))],
)
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    # OAuth2 forms call the email field "username".
    user = db.scalar(select(User).where(User.email == form.username.lower()))
    password_ok = verify_password(form.password, user.password_hash if user else DUMMY_HASH)
    if user is None or not password_ok:
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    return Token(access_token=create_access_token(user.id))


@router.get("/auth/me", response_model=UserOut, tags=["auth"])
def me(user: User = Depends(get_current_user)):
    return user


@router.post("/api-keys", response_model=ApiKeyCreated, status_code=201, tags=["api keys"])
def create_api_key(
    payload: ApiKeyCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    key, key_hash = new_api_key()
    api_key = ApiKey(user_id=user.id, name=payload.name, key_hash=key_hash)
    db.add(api_key)
    db.commit()
    db.refresh(api_key)
    return ApiKeyCreated(id=api_key.id, name=api_key.name, created_at=api_key.created_at, key=key)


@router.get("/api-keys", response_model=list[ApiKeyOut], tags=["api keys"])
def list_api_keys(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.scalars(select(ApiKey).where(ApiKey.user_id == user.id).order_by(ApiKey.id)).all()


@router.delete("/api-keys/{key_id}", status_code=204, tags=["api keys"])
def revoke_api_key(
    key_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    api_key = db.scalar(select(ApiKey).where(ApiKey.id == key_id, ApiKey.user_id == user.id))
    if api_key is None:
        raise HTTPException(status_code=404, detail="API key not found")
    db.delete(api_key)
    db.commit()
