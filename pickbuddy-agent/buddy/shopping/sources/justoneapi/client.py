"""Fixed JustOneAPI endpoints. Keep token-bearing URLs out of access logs."""

import os

import httpx

from buddy.agent.harness.guard import Gate, Policy, ToolFault

from ..fetch import Stop

GATE = Gate(Policy(rate=4, concurrent=2, timeout=15))
ERRORS = {
    100: "令牌无效",
    101: "访问白名单限制",
    202: "接口版本不支持该参数",
    300: "接口不可用",
    301: "上游采集失败",
    302: "请求过于频繁",
    303: "今日额度不足",
    400: "查询参数无效",
    600: "接口权限不足",
    601: "账户余额不足",
    602: "令牌额度不足",
}


def configured():
    return bool(os.getenv("JUSTONEAPI_TOKEN", "").strip())


async def request(path, charge, *, policy=None, **params):
    token = os.environ["JUSTONEAPI_TOKEN"].strip()

    async def fetch():
        # The provider requires query authentication. Use the transport directly
        # so the httpx client cannot log a full request URL, even at INFO.
        req = httpx.Request(
            "GET",
            "https://api.justoneapi.com/api/" + path,
            params={**params, "token": token},
        )
        async with httpx.AsyncHTTPTransport(trust_env=False) as transport:
            response = await transport.handle_async_request(req)
            try:
                if response.status_code not in (200, 429):
                    raise Stop(f"接口 HTTP {response.status_code}")
                await response.aread()
                if token.encode() in response.content:
                    raise Stop("响应包含敏感信息")
                payload = response.json()
            finally:
                await response.aclose()
        code = payload.get("code") if isinstance(payload, dict) else None
        if type(code) is not int:
            raise Stop("接口响应格式异常")
        if code == 0 and response.status_code != 200:
            raise Stop("请求过于频繁")
        if code in (301, 500, 503):
            raise Stop(f"{ERRORS.get(code, '上游服务异常')}（{code}）")
        return code, payload.get("data")

    try:
        (code, data), _ = await GATE.execute(fetch, lambda _: charge(), policy)
    except ToolFault as exc:
        if isinstance(exc.__context__, Stop):
            raise exc.__context__ from None
        raise Stop(
            {
                "TOOL_TIMEOUT": "请求超时",
                "TOOL_BUSY": "接口繁忙",
                "TOOL_RATE_LIMIT": "接口限流",
                "TOOL_CIRCUIT_OPEN": "接口暂时熔断",
            }.get(exc.code, "接口连接或响应异常")
        ) from None
    except ValueError:
        raise Stop("接口响应格式异常") from None
    # A depleted trial on one endpoint does not mean other endpoints are down.
    if code != 0:
        raise Stop(f"{ERRORS.get(code, '接口请求失败')}（{code}）")
    return data
