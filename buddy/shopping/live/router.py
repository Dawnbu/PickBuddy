"""Transient query stream. Only owner/id tombstones outlive a request."""

import asyncio
import json
import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import Field
from sqlalchemy import text

from buddy.agent import config
from buddy.core import database as db
from buddy.core.schemas import Body
from buddy.llm import profiles
from buddy.shopping.live.engine import execute
from buddy.user import accounts
from buddy.user.accounts import User

router = APIRouter(prefix="/api/live/queries")
active = {}
finished = {}


class Query(Body):
    request_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{12,64}$")
    text: str = Field(min_length=1, max_length=1000)
    platforms: list[Literal["淘宝", "京东", "拼多多", "小红书", "知乎"]] = Field(
        default_factory=list, max_length=5
    )
    profile: profiles.Choice = Field(default_factory=profiles.Choice)
    allow_search: bool = True


def authorize(request, uid, profile):
    if accounts.current(request) != uid:
        raise HTTPException(401, "账号已切换")
    with db.engine.connect() as c:
        if not accounts.account(c, uid).consent:
            raise HTTPException(403, "请先确认模型授权")
        if profile.id:
            if not profile.confirm:
                raise HTTPException(403, "请先确认个人模型")
            profiles.owned(c, uid, profile.id, profile.version)


def cancel_user(uid):
    for (owner, _), task in list(active.items()):
        if uid == owner:
            task.cancel()


@router.post("/{request_id}/cancel", status_code=204)
async def cancel(request_id: str, uid: User):
    task = active.get((uid, request_id))
    if task:
        task.cancel()
    elif (uid, request_id) not in finished:
        raise HTTPException(404, "未找到临时查询")


@router.post("")
async def submit(request: Request, body: Query, uid: User):
    def check():
        authorize(request, uid, body.profile)

    check()
    key = (uid, body.request_id)
    now = time.monotonic()
    for k, expiry in list(finished.items()):
        if expiry <= now:
            finished.pop(k)
    if key in active or key in finished:
        raise HTTPException(409, "该查询正在执行或已结束")
    if any(owner == uid for owner, _ in active):
        raise HTTPException(409, "请先停止当前临时查询")
    with db.engine.connect() as c:
        settings = (
            c.scalar(
                text(
                    "SELECT settings FROM agent_active JOIN agent_configs ON config=id"
                )
            )
            or config.defaults()
        )
    settings.setdefault("tool_policies", config.default_policies())
    queue = asyncio.Queue()

    def progress(label):
        queue.put_nowait({"type": "progress", "label": label})

    async def run():
        try:
            async with asyncio.timeout(settings["limits"]["seconds"]):
                result = await execute(
                    uid,
                    body,
                    settings,
                    request.app.state.runtime.gates,
                    check,
                    progress,
                )
                check()
                queue.put_nowait(dict(type="result", **result))
        except TimeoutError:
            queue.put_nowait({"type": "error", "label": "查询超时，请缩小范围后再试"})
        except Exception:  # noqa: BLE001 - never expose private upstream exceptions in the stream.
            queue.put_nowait(
                {"type": "error", "label": "临时查询中止，请检查授权和配置"}
            )

    task = asyncio.create_task(run())
    active[key] = task

    def cleanup(done):
        active.pop(key, None)
        finished[key] = time.monotonic() + 300
        asyncio.get_running_loop().call_later(300, finished.pop, key, None)
        if done.cancelled():
            queue.put_nowait({"type": "error", "label": "查询已停止"})
        queue.put_nowait(None)

    task.add_done_callback(cleanup)

    async def stream():
        try:
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), 0.5)
                except TimeoutError:
                    if await request.is_disconnected():
                        break
                    try:
                        check()
                    except (HTTPException, db.Missing):
                        yield (
                            json.dumps({"type": "error", "label": "授权已失效"}) + "\n"
                        )
                        break
                    yield "\n"
                    continue
                if event is None:
                    break
                yield json.dumps(event, ensure_ascii=False) + "\n"
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(
        stream(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
