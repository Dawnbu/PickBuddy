"""Personal Chat Completions endpoints. Secrets never enter a Run or the browser."""

import asyncio
import base64
import ipaddress
import json
import os
import socket
from urllib.parse import urlsplit

import httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import APIRouter, HTTPException
from pydantic import Field
from sqlalchemy import text

from buddy.agent.actions import Action
from buddy.chat import runs
from buddy.core import database as db
from buddy.core.schemas import Body
from buddy.llm import client as model
from buddy.user.accounts import User

router = APIRouter()
BASE = "/api/me/model-profiles"


def encryptor():
    try:
        key = base64.b64decode(os.getenv("PROFILE_MASTER_KEY", ""), validate=True)
        if len(key) != 32:
            raise ValueError()
        return AESGCM(key)
    except ValueError:
        raise HTTPException(503, "个人 API 加密密钥未配置") from None


def address(base):
    try:
        parts = urlsplit(base)
        if (
            parts.scheme != "https"
            or parts.port not in (443, None)
            or not parts.hostname
            or parts.username is not None
            or any(x in base for x in ("?", "#", "\\"))
            or not base.isascii()
            or any(ord(x) <= 32 for x in base)
            or parts.hostname.endswith((".local", ".localhost", ".internal"))
        ):
            raise ValueError()
        url = httpx.URL(base.rstrip("/") + "/chat/completions")
        if url.host != parts.hostname or "%" in url.host:
            raise ValueError()
        return url
    except (ValueError, httpx.InvalidURL):
        raise HTTPException(
            422, "请填写公网 HTTPS 接口根地址，不含凭据、参数或片段"
        ) from None


async def resolve(host):
    rows = await asyncio.get_running_loop().getaddrinfo(
        host, 443, type=socket.SOCK_STREAM
    )
    addresses = [ipaddress.ip_address(row[4][0]) for row in rows]
    if not addresses or any(
        not ip.is_global
        or ip.is_multicast
        or ip.is_reserved
        or getattr(ip, "ipv4_mapped", None)
        or getattr(ip, "sixtofour", None)
        for ip in addresses
    ):
        raise model.ModelUnavailable("个人 API 地址不可用")
    return str(addresses[0])


class Version(Body):
    version: int = Field(ge=1)


class Profile(Body):
    name: str = Field(min_length=1, max_length=48)
    base: str = Field(min_length=1, max_length=512)
    model: str = Field(min_length=1, max_length=160, pattern=r"^[A-Za-z0-9_./:-]+$")
    key: str = Field("", max_length=1024, pattern=r"^[!-~]*$")
    version: int = 0


class Choice(Body):
    id: str | None = None
    version: int | None = None
    selection: int = 0
    confirm: bool = False


def owned(c, uid, pid, version):
    row = db.row(
        c,
        "SELECT * FROM model_profiles WHERE owner_id=:uid AND id=:pid",
        uid=uid,
        pid=pid,
    )
    if row.version != version:
        raise HTTPException(409, "模型配置已变化，请重新选择")
    return row


def lock(c, uid):
    return db.row(c, "SELECT * FROM users WHERE id=:uid FOR UPDATE", uid=uid)


@router.get(BASE)
def listing(uid: User):
    with db.engine.connect() as c:
        return {
            "items": c.execute(
                text("""SELECT id,name,base,model,version,tested FROM model_profiles
                      WHERE owner_id=:uid ORDER BY name,id"""),
                {"uid": uid},
            )
            .mappings()
            .all(),
            "default": db.row(
                c, "SELECT default_profile FROM users WHERE id=:uid", uid=uid
            ).default_profile,
            "system": c.scalar(
                text("""SELECT settings->'roles'->'Coordinator'->>'model'
                    FROM agent_active JOIN agent_configs ON config=id""")
            )
            or os.getenv("MODEL_ID"),
        }


def invalidate(c, uid, pid):
    ids = c.scalars(
        text("""SELECT s.current_run FROM sessions s JOIN runs r ON s.current_run=r.id
        WHERE s.owner_id=:uid AND s.profile_id=:pid AND r.state NOT IN ('Completed','Cancelled','Failed')
        ORDER BY s.id FOR UPDATE OF s"""),
        {"uid": uid, "pid": pid},
    ).all()
    for rid in ids:
        _, r = runs.lock_run(c, rid, uid)
        runs.terminate(c, r, "Cancelled", "模型配置已失效，请重新选择")
    c.execute(
        text(
            "UPDATE users SET default_profile=NULL WHERE id=:uid AND default_profile=:pid"
        ),
        {"uid": uid, "pid": pid},
    )


@router.post(BASE)
@router.put(BASE + "/{pid}")
def save(body: Profile, uid: User, pid: str = ""):
    base = body.base.strip().rstrip("/")
    address(base)
    if not body.name.strip():
        raise HTTPException(422, "请填写名称")
    with db.engine.begin() as c:
        lock(c, uid)
        old = owned(c, uid, pid, body.version) if pid else None
        if not body.key and (not old or old.base != base):
            raise HTTPException(422, "请为此地址重新填写 API Key")
        changed = bool(
            old and (body.key or base != old.base or body.model != old.model)
        )
        if changed:
            invalidate(c, uid, pid)
        pid = pid or db.uid()
        if body.key:
            nonce = os.urandom(12)
            secret = nonce + encryptor().encrypt(
                nonce, body.key.encode(), (uid + ":" + pid).encode()
            )
        else:
            secret = old.secret
        c.execute(
            text("""INSERT INTO model_profiles(id,owner_id,name,base,model,secret)
            VALUES(:pid,:uid,:name,:base,:model,:secret)
            ON CONFLICT(id) DO UPDATE SET name=:name,base=:base,model=:model,secret=:secret,
            version=model_profiles.version+:delta,tested=CASE WHEN :delta=1 THEN '' ELSE model_profiles.tested END
            WHERE model_profiles.owner_id=:uid"""),
            {
                "pid": pid,
                "uid": uid,
                "name": body.name.strip(),
                "base": base,
                "model": body.model,
                "secret": secret,
                "delta": int(changed),
            },
        )
    return {"id": pid}


@router.delete(BASE + "/{pid}")
def delete(pid: str, body: Version, uid: User):
    with db.engine.begin() as c:
        lock(c, uid)
        owned(c, uid, pid, body.version)
        invalidate(c, uid, pid)
        c.execute(
            text("DELETE FROM model_profiles WHERE id=:pid AND owner_id=:uid"),
            {"pid": pid, "uid": uid},
        )
    return {"ok": True}


@router.post(BASE + "/default")
@router.put("/sessions/{sid}/model-profile")
def select(body: Choice, uid: User, sid: str = ""):
    with db.engine.begin() as c:
        lock(c, uid)
        if body.id is not None:
            owned(c, uid, body.id, body.version)
            if not body.confirm:
                raise HTTPException(422, "请确认所选服务的数据和费用说明")
        if not sid:
            c.execute(
                text("UPDATE users SET default_profile=:pid WHERE id=:uid"),
                {"pid": body.id, "uid": uid},
            )
            return {"ok": True}
        s = runs.owned(c, uid, sid, True)
        if s.selection != body.selection or (
            s.current_run
            and c.scalar(
                text("SELECT state FROM runs WHERE id=:rid"), {"rid": s.current_run}
            )
            not in db.TERMINAL
        ):
            raise HTTPException(409, "会话已变化或仍在研究，请刷新或先停止")
        return db.row(
            c,
            """UPDATE sessions SET profile_id=:pid,profile_version=:version,selection=selection+1
            WHERE id=:sid RETURNING selection""",
            pid=body.id,
            version=body.version if body.id else None,
            sid=sid,
        )


async def complete(uid, pid, version, system, context):
    def lookup():
        with db.engine.connect() as c:
            profile = owned(c, uid, pid, version)
            if not c.scalar(
                text("""SELECT enabled AND revoked_at IS NULL AND consent_version=:notice
                    FROM users WHERE id=:uid"""),
                {"uid": uid, "notice": db.NOTICE},
            ):
                raise model.ModelUnavailable("云端授权已失效")
            return profile

    return await request_action(uid, pid, lookup, system, context)


async def request_action(uid, pid, lookup, system, context, *, deployment_base=""):
    """Use a pinned address and recheck ownership after DNS, before decryption."""
    try:
        async with asyncio.timeout(30):
            base = lookup().base
            # Only the exact HTTPS endpoint selected by the operator may use
            # deployment DNS (e.g. split DNS). Never trust a user-supplied host/path.
            if deployment_base and base == deployment_base:
                url = endpoint = address(deployment_base)
            else:
                url = address(base)
                endpoint = url.copy_with(host=await resolve(url.host))
            async with httpx.AsyncClient(
                trust_env=False, timeout=25, follow_redirects=False
            ) as client:
                profile = lookup()
                data = profile.secret
                key = (
                    encryptor()
                    .decrypt(data[:12], data[12:], (uid + ":" + pid).encode())
                    .decode()
                )
                async with client.stream(
                    "POST",
                    endpoint,
                    extensions={"sni_hostname": url.host},
                    headers={
                        "Host": url.netloc.decode(),
                        "Authorization": "Bearer " + key,
                        "Accept-Encoding": "identity",
                    },
                    json=model.payload(profile.model, profile.base, system, context),
                ) as response:
                    if response.status_code != 200:
                        raise model.ModelUnavailable(
                            {
                                401: "个人 API 鉴权失败",
                                403: "个人 API 无模型权限",
                                402: "个人 API 余额不足",
                                429: "个人 API 已限流",
                                404: "个人 API 地址或模型不存在",
                                400: "个人 API 不支持该模型或 JSON 格式",
                            }.get(response.status_code, "个人 API 服务异常")
                        )
                    raw = bytearray()
                    async for block in response.aiter_raw():
                        raw.extend(block)
                        if len(raw) > 1_000_000:
                            raise model.ModelUnavailable("个人 API 响应过大")
                    if key.encode() in raw:
                        raise model.ModelUnavailable("个人 API 返回异常")
                    content, tokens, usage = model.parse(json.loads(raw))
                    if any(
                        v is not None
                        and (type(v) is not int or not 0 <= v <= 100_000_000)
                        for v in [tokens, *usage.values()]
                    ):
                        raise ValueError()
                    if not isinstance(content, str) or key in content:
                        raise ValueError()

                    try:
                        Action.model_validate_json(content)
                    except ValueError:
                        exc = model.ModelUnavailable("个人 API 未返回有效 JSON 动作")
                        exc.counters = (tokens, usage)
                        raise exc from None
                    return content, tokens, usage
    except (httpx.TimeoutException, TimeoutError):
        raise model.ModelUnavailable("个人 API 请求超时") from None
    except (OSError, httpx.HTTPError):
        raise model.ModelUnavailable("个人 API 地址不可用") from None
    except (HTTPException, db.Missing, InvalidTag):
        raise model.ModelUnavailable("个人 API 凭据已失效") from None
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        raise model.ModelUnavailable("个人 API 未返回有效 JSON 动作") from None


@router.post(BASE + "/{pid}/test")
async def test(pid: str, body: Choice, uid: User):
    if not body.confirm:
        raise HTTPException(422, "测试可能计费，请先确认")
    with db.engine.connect() as c:
        owned(c, uid, pid, body.version)
    try:
        content, *_ = await complete(
            uid,
            pid,
            body.version,
            '请只返回 JSON 对象 {"action":"FINISH","text":"OK"}',
            {"test": True},
        )
        answer = json.loads(content)
        status = (
            "连接正常"
            if answer.get("action") == "FINISH" and answer.get("text") == "OK"
            else "测试回复不符合要求"
        )
    except model.ModelUnavailable as exc:
        status = str(exc)
    with db.engine.begin() as c:
        c.execute(
            text(
                "UPDATE model_profiles SET tested=:status WHERE id=:pid AND owner_id=:uid AND version=:version"
            ),
            {"status": status, "uid": uid, "pid": pid, "version": body.version},
        )
    return {"status": status}
