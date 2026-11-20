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
            raise error
        body = res.json()
        return parse(body)


def payload(model_id, base, system, context):
    payload = {
        "model": model_id,
        "temperature": 0.1,
        "max_tokens": 900,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
        ],
    }
    if base.startswith("https://ark.cn-beijing.volces.com/"):
        payload["thinking"] = {"type": "disabled"}
    return payload


def parse(body):
    usage = body.get("usage") or {}
    return (
        body["choices"][0]["message"]["content"],
        usage.get("total_tokens"),
        {
            "input_tokens": usage.get("prompt_tokens"),
            "output_tokens": usage.get("completion_tokens"),
        },
    )
