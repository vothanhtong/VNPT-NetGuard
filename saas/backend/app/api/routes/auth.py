from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import DB, Reader, Writer
from app.core.config import get_settings
from app.core.security import create_access_token, hash_password, verify_password
from app.db.models import Organization, User
from app.schemas import LoginIn, RegisterIn, TokenOut, UserCreate, UserOut

router = APIRouter(tags=["auth"])

# Hash giả để thời gian phản hồi như nhau dù email có tồn tại hay không (chống dò tài khoản)
_DUMMY_HASH = hash_password("timing-equaliser-not-a-password")


def _token(user: User) -> TokenOut:
    return TokenOut(
        access_token=create_access_token(user.id, user.org_id, user.role),
        expires_in=get_settings().jwt_ttl_minutes * 60,
    )


@router.post("/auth/register", response_model=TokenOut, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterIn, db: DB) -> TokenOut:
    """Tạo tổ chức mới, người đăng ký là owner."""
    org = Organization(name=body.org_name)
    db.add(org)
    await db.flush()
    user = User(org_id=org.id, email=body.email.lower(), password_hash=hash_password(body.password), role="owner")
    db.add(user)
    try:
        await db.commit()
    except IntegrityError:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email đã được đăng ký") from None
    return _token(user)


@router.post("/auth/login", response_model=TokenOut)
async def login(body: LoginIn, db: DB) -> TokenOut:
    user = await db.scalar(select(User).where(func.lower(User.email) == body.email.lower()))
    if not verify_password(body.password, user.password_hash if user else _DUMMY_HASH) or user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Email hoặc mật khẩu không đúng")
    return _token(user)


@router.get("/auth/me", response_model=UserOut)
async def me(p: Reader, db: DB) -> User:
    user = await db.get(User, p.user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Tài khoản không còn tồn tại")
    return user


@router.get("/users", response_model=list[UserOut])
async def list_users(p: Reader, db: DB) -> list[User]:
    return list(await db.scalars(select(User).where(User.org_id == p.org_id).order_by(User.created_at)))


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_user(body: UserCreate, p: Writer, db: DB) -> User:
    """Admin thêm thành viên vào tổ chức của mình."""
    user = User(org_id=p.org_id, email=body.email.lower(), password_hash=hash_password(body.password), role=body.role)
    db.add(user)
    try:
        await db.commit()
    except IntegrityError:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email đã được đăng ký") from None
    return user
