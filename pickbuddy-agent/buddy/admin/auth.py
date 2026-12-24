"""Role-scoped administrator sessions, independent of shopping sessions."""

import os
import secrets
import time
from getpass import getpass
from pathlib import Path
from threading import Lock
from typing import Annotated

from argon2.exceptions import InvalidHashError, VerificationError
from dotenv import set_key
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from buddy.core import database as db
from buddy.core.security import digest, hasher

PREFIX = "/api/admin"
COOKIE = "pb_admin"
TTL = 8 * 3600
sessions = {}
failures = {}
lock = Lock()
router = APIRouter(prefix=PREFIX)


def configure(name, password, path=Path(".env")):
    if not name.strip() or not password or "\n" in name or "\r" in name:
        raise ValueError("请填写账号和密码")
    set_key(path, "ADMIN_USERNAME", name.strip())
    set_key(path, "ADMIN_PASSWORD_HASH", hasher.hash(password))


class Credentials(BaseModel):
    username: str = Field(max_length=128)
    password: str = Field(max_length=1024)


def settings():
    name, encoded = os.getenv("ADMIN_USERNAME"), os.getenv("ADMIN_PASSWORD_HASH", "")
    if not name or not encoded.startswith("$argon2id$"):
        raise HTTPException(503, "后台未启用")
    return name, encoded


class GatewayAdmin(dict):
    """Internal identity created only after authenticating the Java gateway."""


def validate(c, session, *, writing=False):
    if isinstance(session, GatewayAdmin):
        return
    name, _ = settings()
    if session["role"] == "owner":
        valid = session["username"] == name
    else:
        valid = session["username"].casefold() != name.casefold() and c.scalar(
            text(
                "SELECT enabled FROM staff WHERE username=:username AND version=:version"
                + (" FOR SHARE" if writing else "")
            ),
            session,
        )
    if not valid:
        raise HTTPException(401, "后台权限已更新，请重新登录")


def current(request: Request):
    settings()
    key = digest(request.cookies.get(COOKIE, ""))
    with lock:
        session = sessions.get(key)
        if not session or session["expires"] <= time.time():
            sessions.pop(key, None)
            raise HTTPException(401, "请重新登录")
    request.state.actor = session["username"]
    with db.engine.connect() as c:
        validate(c, session)
    return session


Admin = Annotated[dict, Depends(current)]


def require(session, role=None, *, sensitive=False):
    if (role and session["role"] not in ("owner", role)) or (
        sensitive and not session["sensitive"]
    ):
        raise HTTPException(403, "当前账号无此权限")


def sensitive(session: Admin):
    require(session, sensitive=True)


def owner(session: Admin):
    require(session, "owner")
    return session


Owner = Annotated[dict, Depends(owner)]


@router.post("/login")
def login(request: Request, response: Response, body: Credentials):
    name, encoded = settings()
    info = {"username": name, "role": "owner", "version": 0, "sensitive": True}
    if name != body.username:
        with db.engine.connect() as c:
            staff = (
                c.execute(
                    text("SELECT * FROM staff WHERE username=:username AND enabled"),
                    {"username": body.username},
                )
                .mappings()
                .first()
            )
        if staff and body.username.casefold() != name.casefold():
            info = {k: staff[k] for k in ("username", "role", "version", "sensitive")}
            encoded = staff.password_hash
    address = request.client.host if request.client else "local"
    with lock:
        now = time.time()
        count, until = failures.get(address, (0, 0))
        if until > now:
            raise HTTPException(
                429, "登录尝试过多", headers={"Retry-After": str(int(until - now) + 1)}
            )
        try:
            valid = (
                hasher.verify(encoded, body.password)
                and body.username == info["username"]
            )
        except (VerificationError, InvalidHashError):
            valid = False
        if not valid:
            if count >= 4:
                failures[address] = (0, now + 300)
                raise HTTPException(429, "登录尝试过多", headers={"Retry-After": "300"})
            failures[address] = (count + 1, 0)
            raise HTTPException(401, "账号或密码错误")
        failures.pop(address, None)
        for key in list(sessions):
            if sessions[key]["expires"] <= now:
                del sessions[key]
        sessions.pop(digest(request.cookies.get(COOKIE, "")), None)
        token = secrets.token_urlsafe(32)
        session = {**info, "expires": now + TTL}
        request.state.actor = info["username"]
        sessions[digest(token)] = session
    response.set_cookie(
        COOKIE,
        token,
        max_age=TTL,
        path=PREFIX,
        secure=request.url.scheme == "https",
        httponly=True,
        samesite="strict",
    )
    return session


@router.get("/me")
def identity(session: Annotated[dict, Depends(current)]):
    return session


@router.post("/logout")
def logout(request: Request, response: Response):
    with lock:
        info = sessions.pop(digest(request.cookies.get(COOKIE, "")), None)
        if info:
            request.state.actor = info["username"]
    response.delete_cookie(COOKIE, path=PREFIX)
    return {"ok": True}


if __name__ == "__main__":
    username = input("管理员账号 [admin] ") or "admin"
    password = getpass("管理员密码 ")
    if password != getpass("再次输入密码 "):
        raise SystemExit("两次输入不一致")
    configure(username, password)
    print("已更新本地配置，重启服务后生效。")
