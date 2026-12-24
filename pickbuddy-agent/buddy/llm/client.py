import json
import os

import httpx

from buddy.agent.harness.diagnostics import clean
from buddy.llm.providers import providers


class ModelUnavailable(Exception):
    code = "MODEL_CONFIG"


class UpstreamError(ConnectionError):
    pass


async def complete(system, context, *, target=None):
    key = os.getenv("ARK_API_KEY")
    base = os.getenv("MODEL_BASE_URL", "")
    model_id = os.getenv("MODEL_ID")
    if target:
        base, key = providers().get(target["provider"], ("", ""))
        model_id = target["model"]
    if not key or not model_id or not base:
        raise ModelUnavailable("未配置模型或密钥")
    base = base.rstrip("/")
    data = payload(model_id, base, system, context)
    async with httpx.AsyncClient(timeout=30) as client:
        res = await client.post(
            base + "/chat/completions",
            headers={"Authorization": "Bearer " + key},
            json=data,
        )
        if res.is_error:
            status = res.status_code
            error = (
                UpstreamError()
                if status in {408, 429} or status >= 500
                else ModelUnavailable("模型服务拒绝本次请求")
            )
            error.status = status
            error.code = {
                401: "MODEL_AUTH",
                403: "MODEL_AUTH",
                408: "MODEL_TIMEOUT",
                429: "MODEL_RATE_LIMIT",
            }.get(status, "MODEL_UPSTREAM")
            error.request_id = clean(res.headers.get("x-request-id", ""))[:128] or None
            try:
                error.counters = counts(res.json())
            except (ValueError, AttributeError):
                pass
            raise error
        body = res.json()
        return parse(body)


def payload(model_id, base, system, context):
    payload = {
        "model": model_id,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
        ],
    }
    if base.startswith("https://ark.cn-beijing.volces.com/"):
        payload["thinking"] = {"type": "disabled"}
    return payload


def counts(body):
    """Only allow numeric counters. Cache hits and reasoning are already in the totals."""
    u = body.get("usage")
    if not isinstance(u, dict):
        u = {}

    def number(*values):
        return next(
            (v for v in values if type(v) is int and 0 <= v <= 100_000_000), None
        )

    def detail(names, key):
        return number(*(d.get(key) for n in names if isinstance(d := u.get(n), dict)))

    inp = number(u.get("prompt_tokens"), u.get("input_tokens"))
    out = number(u.get("completion_tokens"), u.get("output_tokens"))
    hit = number(
        detail(("prompt_tokens_details", "input_tokens_details"), "cached_tokens"),
        u.get("prompt_cache_hit_tokens"),
        u.get("cache_read_input_tokens"),
    )
    reasoning = detail(
        ("completion_tokens_details", "output_tokens_details"), "reasoning_tokens"
    )
    meta = dict(input_tokens=inp, output_tokens=out)
    if hit is not None and (inp is None or hit <= inp):
        meta["cached_tokens"] = hit
    if reasoning is not None and (out is None or reasoning <= out):
        meta["reasoning_tokens"] = reasoning
    return number(u.get("total_tokens")), meta


def parse(body):
    total, meta = counts(body)
    try:
        value = body["choices"][0]["message"]["content"]
        if not isinstance(value, str):
            raise ValueError()
    except (IndexError, KeyError, ValueError, TypeError):
        exc = ModelUnavailable("模型响应缺少有效正文")
        exc.counters = (total, meta)
        raise exc from None
    return value, total, meta
