"""Ordinary accounts. No administrator credential can authorize shopping."""

import secrets
import time
from threading import Lock
from typing import Annotated

from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from . import store as db
from .auth import digest, hasher

router = APIRouter(prefix="/api")
COOKIE = "pb_user"
NOTICE = db.NOTICE
failures = {}
lock = Lock()
dummy_hash = hasher.hash(secrets.token_urlsafe())
Password = Annotated[str, Field(min_length=15, max_length=128)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False, strict=True)


class Credentials(Body):
    username: str = Field(pattern=r"^[a-zA-Z0-9_]{3,32}$")
    password: Password


class Recovery(Body):
    username: str = Field(pattern=r"^[a-zA-Z0-9_]{3,32}$")
    recovery_code: str = Field(max_length=100)
    new_password: Password


class Verify(Body):
    password: Password


class Change(Verify):
    new_password: Password


class Profile(Body):
    nickname: str = Field(min_length=1, max_length=32)
    avatar_id: int = Field(ge=0, le=5)


class Consent(Body):
    accepted: bool
    notice_version: int


def token(request):
    return digest(request.cookies.get(COOKIE, ""))


def current(request: Request):
    with db.engine.connect() as c:
        uid = c.scalar(
            text("""SELECT user_id FROM user_sessions t JOIN users u ON t.user_id=u.id WHERE token_digest=:key
          AND u.enabled AND t.revoked_at IS NULL AND expires_at>now()"""),
            {"key": token(request)},
        )
    if not uid:
        raise HTTPException(401, "请先登录")
    if request.headers.get("x-pb-user", uid) != uid:
        raise HTTPException(401, "账号已切换")
    return uid


User = Annotated[str, Depends(current)]


def account(c, uid):
    return db.row(
        c,
        """SELECT id, username_norm AS username,nickname,avatar_id,
        coalesce(consent_version=:v AND revoked_at IS NULL,false) AS consent,
        EXISTS(SELECT 1 FROM notices n JOIN tickets t ON t.id=n.ticket_id WHERE t.owner_id=:uid AND NOT n.seen) AS unread,
        :v AS notice_version FROM users WHERE id=:uid""",
        uid=uid,
        v=NOTICE,
    )


def limited(request, name):
    keys = (
        "ip:" + (request.client.host if request.client else "local"),
        "name:" + name,
    )
    now = time.monotonic()
    with lock:
        for k in list(failures):
            if failures[k][1] <= now:
                del failures[k]
        for k in keys:
            count, until = failures.get(k, (0, now + 300))
            if count >= 5:
                raise HTTPException(
                    429,
                    "尝试过多，请稍后重试",
                    headers={"Retry-After": str(int(until - now) + 1)},
                )
        for k in keys:
            count, until = failures.get(k, (0, now + 300))
            failures[k] = (count + 1, now + 300 if count == 4 else until)
    return keys


def success(keys):
    with lock:
        for k in keys:
            failures.pop(k, None)


def issue(c, request, response, uid):
    key = secrets.token_urlsafe(32)
    c.execute(
        text("UPDATE user_sessions SET revoked_at=now() WHERE token_digest=:old"),
        {"old": token(request)},
    )
    c.execute(
        text("""INSERT INTO user_sessions(token_digest,user_id,expires_at)
        VALUES(:key,:uid,now()+interval '7 days')"""),
        {"key": digest(key), "uid": uid},
    )
    response.set_cookie(
        COOKIE,
        key,
        max_age=7 * 86400,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="lax",
    )
    return account(c, uid)


def code():
    return "-".join(secrets.token_hex(4) for _ in range(4))


def verify(encoded, password):
    try:
        hasher.verify(encoded, password)
    except VerificationError:
        raise HTTPException(401, "账号或凭据不正确") from None


@router.post("/auth/register")
def register(body: Credentials, request: Request, response: Response):
    name = body.username.lower()
    keys = limited(request, name)
    recovery = code()
    encoded = hasher.hash(body.password)
    with db.engine.begin() as c:
        uid = c.scalar(
            text("""INSERT INTO users(id,username_norm,password_hash,recovery_digest,nickname)
          VALUES(:uid,:name,:encoded,:recovery,:nickname) ON CONFLICT DO NOTHING RETURNING id"""),
            {
                "uid": db.uid(),
                "name": name,
                "encoded": encoded,
                "recovery": digest(recovery),
                "nickname": body.username,
            },
        )
        if not uid:
            raise HTTPException(409, "该用户名不可用")
        data = issue(c, request, response, uid)
    success(keys)
    return dict(data, recovery_code=recovery)


@router.post("/auth/login")
def login(body: Credentials, request: Request, response: Response):
    name = body.username.lower()
    keys = limited(request, name)
    with db.engine.begin() as c:
        row = c.execute(
            text(
                "SELECT id,password_hash FROM users WHERE enabled AND username_norm=:name FOR UPDATE"
            ),
            {"name": name},
        ).first()
        verify(row.password_hash if row else dummy_hash, body.password)
        if not row:
            raise HTTPException(401, "账号或凭据不正确")
        data = issue(c, request, response, row.id)
    success(keys)
    return data


@router.post("/auth/logout")
def logout(request: Request, response: Response):
    with db.engine.begin() as c:
        c.execute(
            text("UPDATE user_sessions SET revoked_at=now() WHERE token_digest=:key"),
            {"key": token(request)},
        )
    response.delete_cookie(COOKIE)
    return {"ok": True}


def credentials(c, uid, password=None, recovery=None):
    if password:
        c.execute(
            text("UPDATE users SET password_hash=:h WHERE id=:uid"),
            {"uid": uid, "h": hasher.hash(password)},
        )
        c.execute(
            text(
                "UPDATE user_sessions SET revoked_at=now() WHERE user_id=:uid AND revoked_at IS NULL"
            ),
            {"uid": uid},
        )
    if recovery:
        c.execute(
            text("UPDATE users SET recovery_digest=:d WHERE id=:uid"),
            {"uid": uid, "d": digest(recovery)},
        )
        return {"recovery_code": recovery}
    return {"ok": True}


@router.post("/auth/recover")
def recover(body: Recovery, request: Request):
    name = body.username.lower()
    keys = limited(request, name)
    with db.engine.begin() as c:
        row = c.execute(
            text(
                "SELECT id,recovery_digest FROM users WHERE username_norm=:name FOR UPDATE"
            ),
            {"name": name},
        ).first()
        if not row or not secrets.compare_digest(
            row.recovery_digest, digest(body.recovery_code.strip())
        ):
            raise HTTPException(401, "账号或凭据不正确")
        result = credentials(c, row.id, body.new_password, code())
    success(keys)
    return result


def change(uid, body, request):
    keys = limited(request, uid)
    with db.engine.begin() as c:
        row = db.row(
            c, "SELECT password_hash FROM users WHERE id=:uid FOR UPDATE", uid=uid
        )
        verify(row.password_hash, body.password)
        result = (
            credentials(c, uid, body.new_password)
            if isinstance(body, Change)
            else credentials(c, uid, recovery=code())
        )
    success(keys)
    return result


@router.post("/auth/password")
def password(uid: User, body: Change, request: Request):
    return change(uid, body, request)


@router.post("/auth/recovery-code")
def rotate(uid: User, body: Verify, request: Request):
    return change(uid, body, request)


@router.get("/me")
def me(uid: User):
    with db.engine.connect() as c:
        return account(c, uid)


@router.patch("/me")
def profile(uid: User, body: Profile):
    if not body.nickname.strip():
        raise HTTPException(422, "请输入昵称")
    with db.engine.begin() as c:
        c.execute(
            text("UPDATE users SET nickname=:n,avatar_id=:a WHERE id=:uid"),
            {"n": body.nickname.strip(), "a": body.avatar_id, "uid": uid},
        )
        return account(c, uid)
