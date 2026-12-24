"""Model routing for Java-authenticated shoppers. No keys in session state."""

import asyncio
import json
import os
import uuid
from types import SimpleNamespace

import httpx
from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import ValidationError

from buddy.llm import client, profiles

from . import preferences
from .policy import local_headers, models
from .storage import connect


def system_ready():
    return all(os.getenv(k) for k in ("MODEL_BASE_URL", "MODEL_ID", "ARK_API_KEY"))


def default_model():
    return "system" if system_ready() else next(iter(models()[1:]), "")


def options(c, uid):
    row = c.execute("SELECT options FROM settings WHERE uid=%s", (uid,)).fetchone()
    opts = dict(row["options"]) if row else {"memory": True}
    if opts.get("model") in (None, "local-rules"):
        opts.update(model=default_model(), confirmed=False)
    return opts


def choices(c, uid):
    rows = c.execute(
        "SELECT id,name,base,model,version,tested FROM personal_model WHERE uid=%s ORDER BY name,id",
        (uid,),
    ).fetchall()
    for item in rows:
        item["ref"] = f"personal:{item['id']}:{item['version']}"
    names = {m: m for m in models()[1:]}
    if system_ready():
        names["system"] = "系统 API · " + os.environ["MODEL_ID"]
    names.update({p["ref"]: p["name"] + " · " + p["model"] for p in rows})
    return dict(items=rows, labels=names, models=list(names), **options(c, uid))


def check(c, uid, ref, confirm):
    if not ref or ref not in choices(c, uid)["models"]:
        raise HTTPException(409, "模型未配置或已变更，请重新选择")
    if (ref == "system" or ref.startswith("personal:")) and confirm is not True:
        raise HTTPException(422, "请先确认模型服务处理范围与费用")


def update(c, uid, cmd):
    action = cmd.get("action")
    preferences.clock(c, uid, True)
    opts = options(c, uid)
    if action == "save":
        ref = cmd.get("model", opts["model"])
        if ref != opts["model"] or cmd.get("confirm") is True:
            check(c, uid, ref, cmd.get("confirm"))
            opts["confirmed"] = True
        if not isinstance(cmd.get("memory"), bool):
            raise HTTPException(422, "记忆开关无效")
        if opts.get("memory") != cmd["memory"] or (
            opts.get("automatic") and cmd.get("automatic") is False
        ):
            preferences.invalidate(c, uid)
        opts.update(model=ref, memory=cmd["memory"])
        if "automatic" in cmd:
            opts["automatic"] = cmd["automatic"] is True
    elif action in ("upsert", "delete"):
        pid = cmd.get("id") or ""
        old = None
        if pid:
            old = c.execute(
                "SELECT * FROM personal_model WHERE uid=%s AND id=%s AND version=%s FOR UPDATE",
                (uid, pid, cmd.get("version")),
            ).fetchone()
            if not old:
                raise HTTPException(409, "配置已失效")
        if action == "delete":
            if not old:
                raise HTTPException(404, "未找到此配置")
            c.execute("DELETE FROM personal_model WHERE uid=%s AND id=%s", (uid, pid))
            changed = True
        else:
            try:
                form = profiles.Profile.model_validate(
                    {
                        k: cmd[k]
                        for k in ("name", "base", "model", "key", "version")
                        if k in cmd
                    }
                )
            except ValidationError:
                raise HTTPException(
                    422, "请检查名称、地址、模型与 API Key 格式"
                ) from None
            base = form.base.strip().rstrip("/")
            profiles.address(base)
            if not form.name.strip() or (
                not form.key and (not old or old["base"] != base)
            ):
                raise HTTPException(422, "请填写名称，新地址必须重新输入 API Key")
            pid = pid or uuid.uuid4().hex
            changed = bool(
                old and (old["model"] != form.model or form.key or old["base"] != base)
            )
            if form.key and (
                form.key in form.name or form.key in base or form.key in form.model
            ):
                raise HTTPException(422, "请勿在公开字段中填写密钥")
            if form.key:
                nonce = os.urandom(12)
                secret = nonce + profiles.encryptor().encrypt(
                    nonce, form.key.encode(), f"{uid}:{pid}".encode()
                )
            else:
                secret = old["secret"]
            c.execute(
                """INSERT INTO personal_model(id,uid,name,base,model,secret) VALUES(%s,%s,%s,%s,%s,%s)
                ON CONFLICT(id) DO UPDATE SET name=excluded.name,base=excluded.base,model=excluded.model,secret=excluded.secret,
                version=personal_model.version+%s,tested=CASE WHEN %s THEN '' ELSE personal_model.tested END
                WHERE personal_model.uid=excluded.uid""",
                (
                    pid,
                    uid,
                    form.name.strip(),
                    base,
                    form.model,
                    secret,
                    int(changed),
                    changed,
                ),
            )
        if changed:
            preferences.invalidate(c, uid)
            if opts["model"].startswith("personal:" + pid + ":"):
                opts.update(model=default_model(), confirmed=False)
    else:
        raise HTTPException(422, "未知配置操作")
    c.execute(
        "INSERT INTO settings VALUES(%s,%s) ON CONFLICT(uid) DO UPDATE SET options=excluded.options",
        (uid, Jsonb(opts)),
    )


async def personal(uid, ref, system, context, guard):
    _, pid, version = ref.split(":")

    def lookup():
        guard()
        with connect() as c:
            row = c.execute(
                "SELECT base,model,secret FROM personal_model WHERE uid=%s AND id=%s AND version=%s",
                (uid, pid, int(version)),
            ).fetchone()
        if not row:
            raise client.ModelUnavailable("个人模型配置失效，请重新选择")
        return SimpleNamespace(**row)

    return await profiles.request_action(
        str(uid),
        pid,
        lookup,
        system,
        context,
        deployment_base=os.getenv("MODEL_BASE_URL", "").rstrip("/"),
    )


def test_connection(uid, cmd):
    if cmd.get("confirm") is not True:
        raise HTTPException(422, "连接测试可能计费，请确认")
    ref = cmd.get("ref", "")
    with connect() as c:
        check(c, uid, ref, True)
    if not ref.startswith("personal:"):
        raise HTTPException(422, "请选择个人配置")
    try:
        raw, *_ = asyncio.run(
            personal(
                uid,
                ref,
                '只输出 JSON 对象 {"action":"FINISH","text":"OK"}',
                {"test": True},
                lambda: None,
            )
        )
        obj = json.loads(raw)
        status = (
            "连接正常"
            if obj.get("action") == "FINISH" and obj.get("text") == "OK"
            else "未返回预期动作"
        )
    except client.ModelUnavailable as exc:
        status = str(exc)
    _, pid, version = ref.split(":")
    with connect() as c:
        if not c.execute(
            "UPDATE personal_model SET tested=%s WHERE uid=%s AND id=%s AND version=%s",
            (status, uid, pid, int(version)),
        ).rowcount:
            raise HTTPException(409, "配置已变更")
    return {"status": status}


async def complete(ref, system, context, *, uid=None, guard=lambda: None, target=None):
    guard()
    if ref.startswith("personal:"):
        return await personal(uid, ref, system, context, guard)
    if ref == "system":
        return await client.complete(system, context, target=target)
    if ref not in models()[1:]:
        raise client.ModelUnavailable("请先在模型设置中选择可用的大模型")
    base = "http://127.0.0.1:" + str(int(os.getenv("PB_MODEL_PORT", "11434"))) + "/v1"
    payload = client.payload(ref, base, system, context)
    payload.update(temperature=0, max_tokens=650)
    async with httpx.AsyncClient(trust_env=False, timeout=30) as http:
        res = await http.post(
            base + "/chat/completions", headers=local_headers(), json=payload
        )
        if res.status_code != 200:
            raise client.ModelUnavailable("本机大模型调用失败，请检查推理服务")
        return client.parse(res.json())
