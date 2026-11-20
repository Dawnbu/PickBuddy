"""Run browser acceptance against a temporary schema and a scripted model."""

import asyncio
import base64
import os
import secrets
import shutil
import socket
import subprocess
import sys
from threading import Thread

import uvicorn

from buddy import main as api
from buddy.admin import auth
from buddy.agent.runtime import Runtime
from buddy.shopping import demo as seed_catalog
from buddy.shopping import domain as shop
from tests.support import (
    action,
    scripted,
    submit,
    temporary_database,
)


async def seed():
    for mode in ("outage", "base"):
        await Runtime(shop, scripted).run(
            submit("测试提问 13812345678 <script> 预算800", scenario=mode)
        )


async def browser_model(system, ctx):
    if shop.ROOT in system:
        if "修好了" in ctx["任务"]:
            return action(
                text="继续使用即可",
                decision={"outcome": "unneeded", "reason": "耳机修好了"},
            )
        if "慢速测试" in ctx["任务"]:
            await asyncio.sleep(30)
        if "追问测试" in ctx["任务"] and ctx["已执行"]:
            return action(text="保留未知条件")
        if "追问测试" in ctx["任务"] and not ctx["已执行"]:
            return action("ASK_USER", text="谁听不清？")
        if ctx["已执行"] and ctx["需求"].get("budget") == 600:
            return action(
                text="甲超预算，乙的户外表现未知 O3", refs=["O3"], recommend=["B"]
            )
    return await scripted(system, ctx)


def main():
    password = secrets.token_urlsafe()
    os.environ.update(
        MODEL_ID="scripted",
        PROFILE_MASTER_KEY=base64.b64encode(os.urandom(32)).decode(),
        ADMIN_USERNAME="tester",
        ADMIN_PASSWORD_HASH=auth.hasher.hash(password),
        ARK_API_KEY="",
        SCENARIO="base",
    )
    catalog = "--catalog" in sys.argv
    api.app.state.runtime = Runtime(shop, browser_model)
    with temporary_database(), socket.socket() as sock:
        if catalog:
            from tests.shopping.scenario import agent

            seed_catalog.seed()
            api.app.state.runtime = Runtime(shop, agent)
        else:
            asyncio.run(seed())
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(api.app, log_level="warning"))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]})
        thread.start()
        try:
            env = dict(
                os.environ,
                APP_URL=f"http://127.0.0.1:{port}",
                LIVE_MODEL="0",
                PB_TEST_CATALOG="1" if catalog else "0",
                PB_TEST_PASSWORD=password,
            )
            subprocess.run(
                [
                    shutil.which("npm"),
                    "test",
                    "--prefix",
                    "web",
                    *(["--", "--grep", "PostgreSQL"] if catalog else []),
                ],
                check=True,
                env=env,
            )
        finally:
            server.should_exit = True
            thread.join()


if __name__ == "__main__":
    main()
