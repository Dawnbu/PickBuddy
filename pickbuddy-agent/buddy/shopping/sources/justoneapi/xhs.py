"""Use full text only. Search snippets and user metadata are not evidence."""

import re

from ..extract import UNSAFE, matches
from ..fetch import Stop
from ..notes import excerpt
from .client import request

LABEL = "JustOneAPI · 小红书"


def select_note(task, items):
    ranked = []
    for hit in items[:20]:
        note = hit.get("note") if isinstance(hit, dict) else None
        if not isinstance(note, dict):
            continue
        key = note.get("id")
        title = note.get("title") or ""
        if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{24}", key):
            continue
        if (
            not isinstance(title, str)
            or UNSAFE.search(title)
            or not matches(task, title)
        ):
            continue
        score = sum(term in title for term in task.keywords().split())
        ranked.append((score, key))
    return max(ranked, key=lambda pair: pair[0])[1] if ranked else None


async def lookup(task, charge, remaining, seconds, coverage):
    if task.direct:
        key = task.direct.rsplit("/", 1)[-1]
    else:
        data = await request(
            "xiaohongshu/search-note/v6",
            charge,
            keyword=task.keywords("小红书"),
            page=1,
        )
        key = select_note(task, data["items"])
    if not key or not re.fullmatch("[a-f0-9]{24}", key):
        raise Stop("没有匹配的笔记")
    if remaining() <= 0 or seconds() < 2:
        raise Stop("剩余额度或时间不足，未读取正文")
    data = await request("xiaohongshu/get-note-detail/v1", charge, noteId=key)
    for group in data or []:
        for note in group.get("note_list", []):
            if note.get("id") != key:
                continue
            stamp = note.get("time")
            rows = excerpt(
                task,
                key,
                {
                    "noteId": key,
                    "title": note.get("title"),
                    "desc": note.get("desc"),
                    "time": stamp * 1000 if type(stamp) is int else None,
                },
            )
            for row in rows:
                row["kind"] = "JustOneAPI · 用户反馈"
            coverage[LABEL] = "已匹配笔记正文" if rows else "正文缺少相关使用体验"
            return rows
    raise Stop("未返回同一笔记正文")
