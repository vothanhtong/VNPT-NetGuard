"""Tài khoản, đăng nhập bằng cookie phiên và phân quyền (kiểm tra ở backend cho từng route).

- Mật khẩu băm scrypt (thư viện chuẩn); phiên là token ngẫu nhiên, DB chỉ giữ SHA-256.
- Khoá tài khoản = xoá mọi phiên; mỗi request còn kiểm tra lại `active` và `role` trong DB.
- Đăng nhập sai quá số lần cho phép bị chặn tạm thời theo email và theo IP.
"""
import base64
import hashlib
import hmac
import re
import secrets
import sqlite3
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .config import settings
from .store import Store

COOKIE = "ng_session"
SESSION_TTL_S = 12 * 3600
FAIL_WINDOW_S = 15 * 60
MAX_FAILS_EMAIL = 5
MAX_FAILS_IP = 30
MIN_PASSWORD = 10
ROLES = {"manager": "Quản lý", "staff": "Nhân viên"}

EMAIL_RE = re.compile(r"^[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[A-Za-z]{2,}$")
_N, _R, _P = 2**15, 8, 3    # scrypt: ~32 MB, khuyến nghị OWASP


def one_line(s: str, n: int) -> str:
    return " ".join(s.split())[:n]


def valid_email(addr: str) -> bool:
    return len(addr) <= 254 and bool(EMAIL_RE.match(addr))


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=256 * n * r, dklen=32)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return f"scrypt${_N}${_R}${_P}${b64(salt)}${b64(_scrypt(password, salt, _N, _R, _P))}"


def verify_password(password: str, hashed: str) -> bool:
    _, n, r, p, salt, want = hashed.split("$")
    return hmac.compare_digest(_scrypt(password, base64.b64decode(salt), int(n), int(r), int(p)),
                               base64.b64decode(want))


_dummy_hash = ""


def _dummy() -> str:
    """Email không tồn tại vẫn tốn đúng một lần băm: không dò được tài khoản qua thời gian phản hồi."""
    global _dummy_hash
    _dummy_hash = _dummy_hash or hash_password(secrets.token_hex(16))
    return _dummy_hash


def _sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class AccountError(ValueError):
    """Lỗi nghiệp vụ, thông báo hiện thẳng cho người dùng."""


class LoginBlocked(Exception):
    def __init__(self, retry_after: int):
        self.retry_after = retry_after


_PUBLIC = "id, email, name, role, active, created_at"


class Accounts:
    def __init__(self, store: Store):
        self.store = store

    # ---- tài khoản ----
    def list(self) -> list[dict]:
        return self.store._all(
            f"SELECT {_PUBLIC}, (SELECT COUNT(*) FROM work_orders w WHERE w.assignee_id=users.id AND "
            "w.status IN ('ASSIGNED','SEEN','IN_PROGRESS')) AS open_work_orders FROM users ORDER BY active DESC, role, name")

    def get(self, uid: int) -> dict | None:
        return self.store._one(f"SELECT {_PUBLIC} FROM users WHERE id=?", (uid,))

    def by_email(self, email: str) -> dict | None:
        return self.store._one(f"SELECT {_PUBLIC} FROM users WHERE email=?", (email.strip(),))

    def create(self, email: str, name: str, role: str, password: str) -> dict:
        email, name = email.strip(), one_line(name, 80)
        if not name:
            raise AccountError("Nhập họ tên")
        if not valid_email(email):
            raise AccountError("Email không hợp lệ")
        if role not in ROLES:
            raise AccountError("Vai trò không hợp lệ")
        self._check_password(password)
        try:
            uid = self.store._exec("INSERT INTO users(email,name,role,password_hash,created_at) VALUES(?,?,?,?,?)",
                                   (email, name, role, hash_password(password), time.time())).lastrowid
        except sqlite3.IntegrityError:
            raise AccountError("Email này đã có tài khoản") from None
        return self.get(uid)

    @staticmethod
    def _check_password(password: str) -> None:
        if not MIN_PASSWORD <= len(password) <= 128:
            raise AccountError(f"Mật khẩu cần từ {MIN_PASSWORD} đến 128 ký tự")

    def set_password(self, uid: int, password: str, keep_token: str = "") -> None:
        """Đổi mật khẩu và huỷ mọi phiên khác của người đó."""
        self._check_password(password)
        hashed = hash_password(password)
        with self.store.tx() as c:
            c.execute("UPDATE users SET password_hash=? WHERE id=?", (hashed, uid))
            c.execute("DELETE FROM sessions WHERE user_id=? AND token_hash<>?", (uid, _sha(keep_token)))

    def update(self, uid: int, name: str | None = None, role: str | None = None, active: bool | None = None) -> dict:
        with self.store.tx() as c:
            u = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            if not u:
                raise AccountError("Không tìm thấy tài khoản")
            new_name = one_line(name, 80) if name is not None else u["name"]
            new_role = role or u["role"]
            new_active = int(active) if active is not None else u["active"]
            if not new_name:
                raise AccountError("Nhập họ tên")
            if u["role"] == "manager" and u["active"] and not (new_role == "manager" and new_active):
                others = c.execute("SELECT COUNT(*) FROM users WHERE role='manager' AND active=1 AND id<>?",
                                   (uid,)).fetchone()[0]
                if not others:
                    raise AccountError("Đây là quản lý duy nhất còn hoạt động, không thể khoá hoặc đổi vai trò")
            c.execute("UPDATE users SET name=?, role=?, active=? WHERE id=?", (new_name, new_role, new_active, uid))
            if not new_active:
                c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        return self.get(uid)

    # ---- phiên ----
    def login(self, email: str, password: str, ip: str) -> tuple[dict, str] | None:
        """(tài khoản, token) nếu đúng; None nếu sai hoặc bị khoá; LoginBlocked nếu sai quá nhiều lần."""
        email, now = email.strip().lower(), time.time()
        ek, ik = f"email:{email[:254]}", f"ip:{ip}"
        # Ghi nhận lượt thử TRƯỚC khi kiểm tra mật khẩu: gửi song song nhiều yêu cầu cũng không vượt được giới hạn
        with self.store.tx() as c:
            c.execute("DELETE FROM login_failures WHERE at<?", (now - FAIL_WINDOW_S,))
            c.execute("DELETE FROM sessions WHERE expires_at<?", (now,))
            for key, limit in ((ek, MAX_FAILS_EMAIL), (ik, MAX_FAILS_IP)):
                n, oldest = c.execute("SELECT COUNT(*), MIN(at) FROM login_failures WHERE key=?", (key,)).fetchone()
                if n >= limit:
                    raise LoginBlocked(int(oldest + FAIL_WINDOW_S - now) + 1)
            rows = [c.execute("INSERT INTO login_failures(key, at) VALUES(?,?)", (k, now)).lastrowid for k in (ek, ik)]
        row = self.store._one("SELECT id, password_hash, active FROM users WHERE email=?", (email,))
        ok = verify_password(password, row["password_hash"] if row else _dummy())
        if not (ok and row and row["active"]):
            return None
        token = secrets.token_urlsafe(32)
        with self.store.tx() as c:
            c.execute("DELETE FROM login_failures WHERE key=? OR id=?", (ek, rows[1]))
            c.execute("INSERT INTO sessions VALUES(?,?,?,?)", (_sha(token), row["id"], now, now + SESSION_TTL_S))
        return self.get(row["id"]), token

    def session_user(self, token: str | None) -> dict | None:
        if not token:
            return None
        return self.store._one(
            f"SELECT {', '.join('u.' + c for c in _PUBLIC.split(', '))} FROM sessions s JOIN users u ON u.id=s.user_id "
            "WHERE s.token_hash=? AND s.expires_at>? AND u.active=1", (_sha(token), time.time()))

    def logout(self, token: str | None) -> None:
        if token:
            self.store._exec("DELETE FROM sessions WHERE token_hash=?", (_sha(token),))


# ── Phụ thuộc FastAPI ──
def _accounts(request: Request) -> Accounts:
    return request.app.state.svc.accounts


Acc = Annotated[Accounts, Depends(_accounts)]


def optional_user(request: Request, acc: Acc) -> dict | None:
    return acc.session_user(request.cookies.get(COOKIE))


OptionalUser = Annotated[dict | None, Depends(optional_user)]


def current_user(user: OptionalUser) -> dict:
    if not user:
        raise HTTPException(status_code=401, detail="Cần đăng nhập")
    return user


User = Annotated[dict, Depends(current_user)]


def manager(user: User) -> dict:
    if user["role"] != "manager":
        raise HTTPException(status_code=403, detail="Chỉ quản lý được thực hiện thao tác này")
    return user


Manager = Annotated[dict, Depends(manager)]

# ── Route ──
router = APIRouter(prefix="/api")


class LoginRequest(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)


@router.post("/login")
def login(req: LoginRequest, request: Request, response: Response, acc: Acc):
    try:
        res = acc.login(req.email, req.password, request.client.host if request.client else "?")
    except LoginBlocked as exc:
        raise HTTPException(status_code=429, headers={"Retry-After": str(exc.retry_after)},
                            detail=f"Đăng nhập sai quá nhiều lần. Thử lại sau {-(-exc.retry_after // 60)} phút.") from exc
    if not res:
        raise HTTPException(status_code=401, detail="Email hoặc mật khẩu không đúng, hoặc tài khoản đã bị khoá")
    user, token = res
    response.set_cookie(COOKIE, token, max_age=SESSION_TTL_S, httponly=True, samesite="strict", path="/",
                        secure=settings.app_base_url.startswith("https://"))
    return {"user": user}


@router.post("/logout")
def logout(request: Request, response: Response, acc: Acc):
    acc.logout(request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(user: OptionalUser):
    """200 cả khi chưa đăng nhập: NOC Dashboard xem tự do dùng để biết có hiện nút thao tác không."""
    return {"user": user}


class PasswordChange(BaseModel):
    current: str = Field(max_length=128)
    new: str = Field(max_length=128)


@router.post("/me/password")
def change_password(req: PasswordChange, request: Request, user: User, acc: Acc):
    ip = request.client.host if request.client else "?"
    try:    # dùng chung bộ đếm sai với đăng nhập
        res = acc.login(user["email"], req.current, ip)
    except LoginBlocked as exc:
        raise HTTPException(status_code=429, detail="Nhập sai quá nhiều lần, thử lại sau") from exc
    if not res:
        raise HTTPException(status_code=403, detail="Mật khẩu hiện tại không đúng")
    try:
        acc.set_password(user["id"], req.new, keep_token=request.cookies.get(COOKIE, ""))
    except AccountError as exc:
        acc.logout(res[1])
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"ok": True}


class UserCreate(BaseModel):
    email: str = Field(max_length=254)
    name: str = Field(max_length=200)
    role: Literal["manager", "staff"] = "staff"
    password: str = Field(max_length=128)


class UserUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    role: Literal["manager", "staff"] | None = None
    active: bool | None = None
    password: str | None = Field(default=None, max_length=128)


@router.get("/users")
def list_users(_: Manager, acc: Acc):
    return acc.list()


@router.post("/users")
def create_user(req: UserCreate, _: Manager, acc: Acc):
    try:
        return acc.create(req.email, req.name, req.role, req.password)
    except AccountError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.patch("/users/{uid}")
def update_user(uid: int, req: UserUpdate, me_: Manager, acc: Acc):
    if not acc.get(uid):
        raise HTTPException(status_code=404, detail="Không tìm thấy tài khoản")
    if uid == me_["id"] and (req.active is False or req.role == "staff"):
        raise HTTPException(status_code=409, detail="Không thể tự khoá hoặc tự hạ vai trò của mình")
    try:
        if req.password is not None:
            acc.set_password(uid, req.password)
        return acc.update(uid, req.name, req.role, req.active)
    except AccountError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
