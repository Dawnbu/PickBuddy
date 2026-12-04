"""Read only the local, authenticated xiaohongshu-mcp service."""

import json
import os
import re

import httpx

from .extract import matches
from .fetch import Stop
from .notes import feedback

URL = "http://127.0.0.1:18060/mcp"
TOOLS = {
    "get_login_qrcode",
    "check_login_status",
    "delete_cookies",
    "search_feeds",
    "get_feed_detail",
}


async def call(tool, **args):
    token = os.getenv("XHS_MCP_TOKEN")
    if not token or tool not in TOOLS:
        raise Stop("小红书 MCP 未配置或操作不允许")
    headers = {
        "Authorization": "Bearer " + token,
        "Accept": "application/json, text/event-stream",
    }
    async with httpx.AsyncClient(
        headers=headers, timeout=32, trust_env=False
    ) as client:

        async def rpc(method, params, seq=None):
            data = {"jsonrpc": "2.0", "method": method, "params": params}
            if seq:
                data["id"] = seq
            r = await client.post(URL, json=data)
            if r.status_code == 401:
                raise Stop("小红书 MCP 鉴权失败")
            r.raise_for_status()
            if seq is None:
                return
            if seq == 1 and "mcp-session-id" in r.headers:
                client.headers["Mcp-Session-Id"] = r.headers["mcp-session-id"]
            chunks = [s[5:] for s in r.text.splitlines() if s.startswith("data:")]
            for chunk in chunks or [r.text]:
                result = json.loads(chunk)
                if result.get("id") == seq and "result" in result:
                    return result["result"]
            raise Stop("小红书 MCP 协议响应异常")

        try:
            init = await rpc(
                "initialize",
                {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "PickBuddy", "version": "0.3.7"},
                },
                1,
            )
            client.headers["MCP-Protocol-Version"] = init["protocolVersion"]
            await rpc("notifications/initialized", {})
            result = await rpc("tools/call", {"name": tool, "arguments": args}, 2)
            parts = result["content"]
            text = next((p["text"] for p in parts if p["type"] == "text"), "")
            if result.get("isError"):
                if re.search("未登录|请登录|登录失效", text):
                    raise Stop("登录失效，请重新连接")
                if re.search("验证|风控|受限|安全限制", text):
                    raise Stop("平台要求验证，已停止读取")
                raise Stop("小红书 MCP 执行失败 · " + tool)
            if tool == "check_login_status":
                if "未登录" in text:
                    return False
                if "已登录" in text:
                    return True
                raise Stop("登录状态未知")
            if tool == "get_login_qrcode":
                for p in parts:
                    if p["type"] == "image" and re.fullmatch(
                        r"[A-Za-z0-9+/=]{50,300000}", p["data"]
                    ):
                        return "data:image/png;base64," + p["data"]
                raise Stop("二维码不可用，请检查登录")
            if tool != "delete_cookies":
                return json.loads(text)
        except httpx.TimeoutException:
            raise Stop("小红书 MCP 超时") from None
        except httpx.HTTPError:
            raise Stop("小红书 MCP 未启动或连接异常") from None
        except (ValueError, TypeError, AttributeError, KeyError):
            raise Stop("小红书 MCP 数据格式异常") from None


async def read(reader, task):
    reader.spend(task.role)
    feeds = (await call("search_feeds", keyword=task.keywords("小红书"))).get("feeds")
    if not feeds:
        if not await call("check_login_status"):
            raise Stop("登录失效，请重新连接")
        return []
    terms = task.keywords("小红书").split()

    def rank(hit):
        title = (hit.get("noteCard") or {}).get("displayTitle") or ""
        return sum(word in title for word in terms) + bool(
            re.search("实测|体验|自用|测评|使用|用了|分享|佩戴", title)
        )

    for hit in sorted(feeds[:6], key=rank, reverse=True):
        key, token = hit.get("id", ""), hit.get("xsecToken")
        if not re.fullmatch("[a-f0-9]{24}", key) or not token:
            continue
        if task.direct:
            if task.direct.split("/")[-1] != key:
                continue
        elif not matches(task, (hit.get("noteCard") or {}).get("displayTitle", "")):
            continue
        reader.check()
        reader.spend(task.role)
        payload = await call(
            "get_feed_detail", feed_id=key, xsec_token=token, load_all_comments=False
        )
        rows = feedback(task, key, payload)
        if not rows:
            raise Stop("笔记已读取，未找到符合条件的使用体验")
        return rows
    raise Stop("搜索有结果，标题未匹配品类或型号")
