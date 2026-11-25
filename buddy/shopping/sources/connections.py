"""Local deployment, one explicitly bound owner. No credentials in run state."""

import asyncio
import os
from typing import Literal

from fastapi import APIRouter, HTTPException
from playwright.async_api import Error
from playwright.async_api import TimeoutError as BrowserTimeout

from buddy.core import database as db
from buddy.user import accounts
from buddy.user.accounts import User

from . import jd_browser, xhs_mcp
from .fetch import Reader, Stop
from .justoneapi.client import configured
from .planning import PRODUCT, RESEARCH, Task

router = APIRouter(prefix="/api/me/sources")
sites = {"京东": "jd", "小红书": "xhs"}
jd = jd_browser.Browser()
locks = {site: asyncio.Lock() for site in sites.values()}
active = set()
pending = set()
last = {}
reading = {}


def bound(uid):
    return bool(uid and uid == os.getenv("SHOPPING_SOURCE_OWNER"))


def enabled(uid, name):
    return bound(uid) and sites.get(name) in active


def status(site):
    return {
        "connected": site in active,
        "pending": site in pending,
        "last": last.get(site, "尚未读取"),
    }


@router.get("")
def overview(uid: User):
    if not bound(uid):
        return {}
    return {**{s: status(s) for s in locks}, "justone": {"configured": configured()}}


async def disconnect(site):
    active.discard(site)
    pending.discard(site)
    last.pop(site, None)
    if site in reading:
        reading[site].cancel()
    async with locks[site]:
        if site == "jd":
            await jd.close()
        else:
            await xhs_mcp.call("delete_cookies")


async def revoke(uid):
    if bound(uid):
        await asyncio.gather(
            *(disconnect(s) for s in active | pending), return_exceptions=True
        )


@router.post("/{site}/{action}")
async def manage(
    site: Literal["jd", "xhs"],
    action: Literal["connect", "check", "disconnect", "probe"],
    uid: User,
):
    if not bound(uid):
        raise HTTPException(403, "该账号未绑定本机数据源")
    try:
        if action == "disconnect":
            await disconnect(site)
            return status(site)
        with db.engine.connect() as c:
            if not accounts.account(c, uid).consent:
                raise HTTPException(403, "请先确认使用授权")
        if action == "probe":
            name = "京东" if site == "jd" else "小红书"
            role = PRODUCT if site == "jd" else RESEARCH
            task = Task(
                role,
                (name,),
                "耳机",
                ("耳机",),
                query="无线蓝牙耳机"
                if site == "jd"
                else "入耳式 蓝牙耳机 听歌 音质 实测",
            )
            try:
                async with asyncio.timeout(30):
                    rows = await read(uid, Reader(lambda: None), task, name)
                return dict(status(site), sample=rows[0] if rows else None)
            except TimeoutError:
                raise HTTPException(504, "试读超时") from None
        if locks[site].locked():
            raise HTTPException(409, "该来源正在使用，请稍后再试")
        async with locks[site]:
            if action == "connect":
                active.discard(site)
                pending.add(site)
                last.pop(site, None)
                if site == "jd":
                    await jd.connect()
            elif site not in active | pending:
                raise HTTPException(409, "请先连接")
            ok = (
                await jd.authenticated()
                if site == "jd"
                else await xhs_mcp.call("check_login_status")
            )
            if site not in active | pending:
                raise HTTPException(409, "连接已取消")
            if ok:
                active.add(site)
                pending.discard(site)
            else:
                active.discard(site)
                pending.add(site)
                if action == "connect" and site == "xhs":
                    qr = await xhs_mcp.call("get_login_qrcode")
                    if site not in pending:
                        raise HTTPException(409, "连接已取消")
                    return dict(status(site), qr=qr)
            return status(site)
    except Stop as exc:
        raise HTTPException(503, str(exc)) from None
    except (Error, OSError, NotImplementedError):
        raise HTTPException(
            503, "京东浏览器无法打开，请检查 Edge 和登录页连接"
        ) from None


async def read(owner, reader, task, name):
    site = sites[name]
    if locks[site].locked():
        raise Stop("站点繁忙")
    async with locks[site]:
        if not enabled(owner, name):
            raise Stop("连接已断开")
        reading[site] = asyncio.current_task()
        try:
            try:
                adapter = jd if site == "jd" else xhs_mcp
                rows = await adapter.read(reader, task)
                reader.check()
                if not enabled(owner, name):
                    raise Stop("连接已断开")
            except BrowserTimeout:
                raise Stop("京东页面加载超时") from None
            except Error:
                raise Stop("京东浏览器已关闭或网页不可读") from None
            except (KeyError, AttributeError, ValueError, TypeError):
                raise Stop("来源数据格式异常") from None
            last[site] = rows[0]["kind"] if rows else "无匹配证据"
            return rows
        except Stop as exc:
            last[site] = str(exc)
            if "登录失效" in str(exc) or "要求验证" in str(exc):
                active.discard(site)
                pending.add(site)
            raise
        except asyncio.CancelledError:
            if site not in active:
                return []
            last[site] = "读取超时或任务已取消"
            raise
        finally:
            reading.pop(site, None)


async def shutdown():
    await jd.close()
