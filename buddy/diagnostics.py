"""Read models for v0.1 and v0.1.1 events. Never return raw event data."""

import json
import os
import re

from . import store as db

CODES = {
    "MODEL_CONFIG": "模型配置缺失",
    "MODEL_AUTH": "模型认证或授权失败",
    "MODEL_RATE_LIMIT": "模型服务限流",
    "MODEL_UPSTREAM": "模型服务响应异常",
    "MODEL_TIMEOUT": "模型请求超时",
    "MODEL_UNAVAILABLE": "模型连接中断",
    "TOOL_TIMEOUT": "工具调用超时",
    "TOOL_UNAVAILABLE": "工具暂时不可用",
    "TOOL_ARGUMENT": "工具参数无效",
    "INVALID_ACTION": "动作格式或执行条件无效",
    "INVALID_REFERENCE": "引用缺失或无效",
    "PERMISSION_DENIED": "动作越权",
    "BUDGET_EXCEEDED": "执行预算耗尽",
    "RUN_TIMEOUT": "研究超时",
    "INTERNAL_ERROR": "执行中断",
    "UNKNOWN": "旧记录未记录原因",
}
MASK = "[已隐藏]"
SECRET_FIELD = re.compile(
    r"password|passwd|secret|token|authorization|cookie|key|credential|dsn|connectionstring|prompt|reasoning|chainofthought|stack|traceback|headers",
    re.IGNORECASE,
)
PRIVATE = re.compile(
    r"\b(?:authorization|(?:set-)?cookie|password|(?:ark[_-]?)?api[_-]?key|access[_-]?token|secret)\b[\"']?\s*[:=]\s*[^\r\n]+"
    r"|(?:postgres(?:ql)?(?:\+\w+)?|mysql|redis)://[^\s]+"
    r"|(?:ark-|sk-|bearer\s+)[\w.+/=-]+|[\w.+-]+@[\w.-]+|(?:\+?86[ -]?)?1[3-9]\d[ -]?\d{4}[ -]?\d{4}",
    re.IGNORECASE,
)


def clean_identifier(value):
    # Generated UUIDs may contain a digit sequence resembling a phone number.
    if isinstance(value, str) and re.fullmatch(
        r"[a-f0-9]{8}(?P<sep>-?)[a-f0-9]{4}(?P=sep)4[a-f0-9]{3}(?P=sep)[89ab][a-f0-9]{3}(?P=sep)[a-f0-9]{12}",
        value,
    ):
        return value
    return clean(value)


def clean(value):
    if isinstance(value, str):
        for key in (
            "RAG_JUDGE_KEY",
            "ARK_API_KEY",
            "VIKING_ACCESS_KEY",
            "VIKING_SECRET_KEY",
            "PG_PASSWORD",
            "ADMIN_PASSWORD_HASH",
        ):
            secret = os.getenv(key)
            if secret:
                value = value.replace(secret, MASK)
        return PRIVATE.sub(MASK, value)
    if isinstance(value, list):
        return [clean(v) for v in value]
    if isinstance(value, dict):
        return {
            clean(k): clean_identifier(v)
            if k in {"rid", "sid", "message_id"}
            else clean(v)
            for k, v in value.items()
            if not SECRET_FIELD.search(re.sub("[^a-zA-Z]", "", k))
        }
    return value


def content(value):
    try:
        body = json.dumps(clean(value), ensure_ascii=False, indent=2)
        return {"text": body[:8000], "truncated": len(body) > 8000}
    except (TypeError, ValueError, RecursionError):
        return {"text": "内容不可展示", "truncated": False}


def pick(obj, keys):
    return {key: obj[key] for key in keys.split() if key in obj}


def title(r):
    needs = r["needs"]
    labels = [
        {"product": "查价", "review": "查口碑", "full": "综合选购"}.get(r["mode"])
    ]
    if needs.get("budget") is not None:
        labels.append(f"预算 {needs['budget']} 元")
    if (
        needs.get("no_in_ear")
        and r.get("sources", {}).get("no_in_ear", {}).get("source") != "memory"
    ):
        labels.append("不入耳")
    return (" · ".join(filter(None, labels)) or "暂无摘要")[:60]


def summary(r):
    ended = r.get("ended") or r.get("legacy_end")
    return {
        "rid": r["id"],
        "session_id": r["sid"],
        "status": r["state"],
        "summary": title(r),
        "created": r["created"],
        "ended": ended,
        "impact": r["impact"],
        "tools": r["tools"],
        "models": r["models"],
        "tokens": r["tokens"],
        "estimated": bool(r.get("estimated")),
        "legacy": not r.get("trace_version"),
    }


def event_code(e):
    if e.get("code"):
        return e["code"] if e["code"] in CODES else "UNKNOWN"
    if "error_seq" not in e and (
        e["kind"] in ("retry", "rejected", "failure")
        or e["kind"] == "terminal"
        and e["status"] == "Failed"
    ):
        return "UNKNOWN"


def impact(status, recovered):
    if recovered:
        return "recovered"
    return {"Completed": "partial", "Failed": "failed", "Cancelled": "unknown"}.get(
        status, "pending"
    )


def event_summary(e):
    result = pick(
        e,
        "seq at kind task status operation_id attempt duration_ms source action tool call tokens input_tokens output_tokens error_seq depth hits",
    )
    if "ids" in e:
        result["count"] = len(e["ids"])
    if code := event_code(e):
        result.update(code=code, message=CODES[code])
    return result


def expanded(r, events, section, seq):
    if "memory_epoch" in r and section in {"conversation", "tool"}:
        return content("涉及个人记忆，仅提供运行摘要。")
    if section == "conversation":
        return content(
            {
                "question": r["input"],
                "clarifications": [
                    o["question"]
                    for o in r["tasks"]["root"]["observations"]
                    if "question" in o
                ],
                "answer": (r["result"] or {}).get("text"),
            }
        )
    event = next((x for x in events if x["seq"] == seq), None)
    if not event:
        raise db.Missing()
    task = r["tasks"][event["task"]]
    if section == "error" and (code := event_code(event)):
        operation = event.get("operation_id")
        related = [
            x for x in events if operation and x.get("operation_id") == operation
        ]
        recovered = any(
            x["seq"] > seq and x["kind"] in {"decision", "tool_result"} for x in related
        )
        return content(
            dict(
                code=code,
                message=CODES[code],
                role=task["role"],
                impact=impact(r["state"], recovered or task["state"] == "Completed")
                if operation or code != "UNKNOWN"
                else "unknown",
                attempts=max((x.get("attempt", 1) for x in related), default=None),
                **pick(
                    event,
                    "source reason exception http_status request_id attempt duration_ms retryable",
                ),
            )
        )
    if section == "tool" and event["kind"] in {"tool_start", "tool_result"}:
        call = event["call"]
        starts = [x for x in events if x["kind"] == "tool_start" and x["call"] == call]
        start = (
            event if event["kind"] == "tool_start" else starts[-1] if starts else None
        )
        if not start:
            return content({"ids": event.get("ids", [])})
        end = next(
            (
                x
                for x in events
                if x["seq"] > start["seq"]
                and x["task"] == start["task"]
                and x["kind"]
                in {"tool_start", "tool_result", "retry", "failure", "rejected"}
            ),
            None,
        )
        value = {"tool": start["tool"], "input": start["args"]}
        if end and end["kind"] == "tool_result" and end["call"] == call:
            results = [
                o
                for o in task["observations"]
                if o.get("tool") == start["tool"] and o.get("args") == start["args"]
            ]
            value["output"] = (
                results[0]["result"] if len(results) == 1 else {"ids": end["ids"]}
            )
        else:
            value["output"] = "调用失败" if end and event_code(end) else "未记录"
        return content(value)
    raise db.Missing()
