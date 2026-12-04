"""Validate the matched note and select an attributable passage."""

import re
from dataclasses import replace
from datetime import UTC, datetime
from html import escape

from .extract import UNSAFE, article, document
from .fetch import Stop


def feedback(task, key, payload):
    note = payload["data"]["note"]
    return excerpt(task, key, note)


def excerpt(task, key, note):
    if note.get("noteId") != key:
        raise Stop("笔记详情与搜索结果不符")
    title = escape(note.get("title") or "")
    body = escape(note.get("desc") or "")
    if not body:
        raise Stop("笔记无可读取的正文")
    # Keep sentences intact and include nearby context for both praise and caveats.
    if UNSAFE.search(body):
        raise Stop("笔记正文含外链或敏感信息")
    chunks = []
    for line in re.split(r"\n+|(?<=[。！？!?])", body):
        if not line.strip():
            continue
        if not chunks or len(chunks[-1]) + len(line) >= 210:
            chunks.append(line.strip())
        else:
            chunks[-1] += " " + line.strip()
    # The model can group several search terms into one topic, e.g. 听歌音质.
    terms = {w for w in task.keywords().split() if len(w) >= 2}
    topics = set(task.topics)
    topics.update(w for w in terms if any(w in t for t in task.topics))
    task = replace(task, topics=tuple(sorted(topics)))
    chunks.sort(key=lambda p: -sum(word in p for word in topics or terms))
    paragraphs = "".join(f"<p>{p}</p>" for p in chunks)
    soup = document(f"<h1>{title}</h1><article>{paragraphs}</article>")
    rows = article(task, "小红书", soup, "https://www.xiaohongshu.com/explore/" + key)
    stamp = note.get("time")
    for row in rows:
        row["published"] = (
            datetime.fromtimestamp(stamp / 1000, UTC).date().isoformat()
            if isinstance(stamp, int) and 10**12 < stamp < 4 * 10**12
            else "未知"
        )
    return rows
