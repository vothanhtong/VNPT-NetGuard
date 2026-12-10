import uuid
from dataclasses import dataclass
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_access_token
from app.db.session import get_session

_bearer = HTTPBearer(auto_error=False)

DB = Annotated[AsyncSession, Depends(get_session)]


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    org_id: uuid.UUID
    role: str

    @property
    def can_write(self) -> bool:
        return self.role in ("owner", "admin")


def current_principal(
    cred: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    if cred is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Thiếu access token",
                            headers={"WWW-Authenticate": "Bearer"})
    try:
        p = decode_access_token(cred.credentials)
        return Principal(uuid.UUID(p["sub"]), uuid.UUID(p["org"]), p["role"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token không hợp lệ hoặc đã hết hạn",
                            headers={"WWW-Authenticate": "Bearer"}) from None


def writer(p: Annotated[Principal, Depends(current_principal)]) -> Principal:
    if not p.can_write:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Cần quyền admin")
    return p


Reader = Annotated[Principal, Depends(current_principal)]
Writer = Annotated[Principal, Depends(writer)]
