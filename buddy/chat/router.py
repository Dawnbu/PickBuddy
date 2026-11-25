import asyncio
import json
import os

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from buddy.chat import history, runs
from buddy.chat import presentation as public
from buddy.chat import service as chat_service
from buddy.chat.schemas import Message, Stop
from buddy.core import database as db
from buddy.shopping import requirements
from buddy.shopping.live.chat import attach
from buddy.user import accounts
from buddy.user.accounts import User

router = APIRouter()


@router.delete("/sessions/{sid}", status_code=204)
async def delete(request: Request, sid: str, uid: User, body: history.Delete):
    rid = history.delete(sid, uid, body)
    if rid:
        request.app.state.runtime.interrupt(rid)


@router.post("/sessions/{sid}/messages")
async def submit(request: Request, sid: str, msg: Message, uid: User):
    rid, old, fresh = chat_service.submit(
        sid,
        msg,
        lambda prev: requirements.initial(prev, os.getenv("SCENARIO", "base")),
        uid,
        online=getattr(request.app.state.runtime, "online", False),
    )
    if old:
        request.app.state.runtime.interrupt(old)
    if fresh:
        request.app.state.runtime.launch(rid)
    return dict(runs.run_view(uid, rid), accepted_version=msg.version + 1)


@router.get("/runs/{rid}")
def snapshot(rid: str, uid: User):
    return attach(runs.run_view(uid, rid))


@router.post("/runs/{rid}/cancel")
async def cancel(request: Request, rid: str, body: Stop, uid: User):
    runs.stop(rid, owner=uid, version=body.version)
    request.app.state.runtime.interrupt(rid)
    return runs.run_view(uid, rid)


@router.get("/runs/{rid}/events")
async def subscribe(rid: str, request: Request, uid: User, after: int = 0):
    runs.run_view(uid, rid)
    try:
        cursor = max(after, int(request.headers.get("last-event-id", "0")))
    except ValueError:
        raise HTTPException(422, "无效事件序号")

    async def stream():
        nonlocal cursor
        previous = None
        checking = False
        while not await request.is_disconnected():
            try:
                if accounts.current(request) != uid:
                    return
                events = runs.events(rid, cursor)
                r = runs.read(rid)
            except (db.Missing, HTTPException):
                return
            for e in events:
                cursor = e["seq"]
                checking = checking or e["kind"] == "join"
                event = public.stage(e, checking)
                if previous == event["label"] and not event["refresh"]:
                    continue
                previous = event["label"]
                yield f"id: {cursor}\ndata: {json.dumps(event)}\n\n"
            if (
                not events
                and r["seq"] <= cursor
                and r["state"] in db.TERMINAL | {"WaitingUser"}
            ):
                break
            await asyncio.sleep(0.35)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/runs/{rid}/trace", include_in_schema=False)
def retired_trace(rid: str):
    raise HTTPException(404)
