"""Compare short, warmed bursts against active decision coupons; each process has separate counters."""

import asyncio
import os
import subprocess
import time

import aiohttp
import httpx
from common import Client, until


async def exercise(count, concurrency):
    elapsed = []

    async def reader(index):
        for i in range(index, count, concurrency):
            started = time.perf_counter()
            async with client.get(
                f"http://127.0.0.1:8028/api/campaigns/{ids[i % len(ids)]}"
            ) as response:
                response.raise_for_status()
                await response.read()
            elapsed.append((time.perf_counter() - started) * 1000)

    connector = aiohttp.TCPConnector(limit=concurrency)
    async with aiohttp.ClientSession(
        connector=connector, timeout=aiohttp.ClientTimeout(total=20)
    ) as client:
        start = time.perf_counter()
        await asyncio.gather(*(reader(i) for i in range(concurrency)))
        duration = time.perf_counter() - start
    elapsed.sort()
    print(
        {
            "rps": round(count / duration),
            "ms": {p: round(elapsed[count * p // 100 - 1], 2) for p in (50, 95, 99)},
        }
    )


for mode in ("off", "no-memcached", "full"):
    print("mode", mode)
    url = "http://127.0.0.1:8028"
    import socket

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 8028))
    process = subprocess.Popen(
        [
            "java",
            "-Xmx280m",
            "-XX:ActiveProcessorCount=3",
            "-jar",
            "pickbuddy-server/target/pickbuddy-server-0.4.0.jar",
        ],
        env={
            **os.environ,
            "PB_PORT": "8028",
            "PB_CANAL": "off",
            "PB_CACHE": mode,
            "PB_MEM": "off" if mode == "no-memcached" else "on",
        },
        creationflags=subprocess.CREATE_NO_WINDOW,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    try:

        def ready():
            try:
                return (
                    httpx.get(
                        url + "/api/health", timeout=2, trust_env=False
                    ).status_code
                    == 200
                )
            except httpx.HTTPError:
                return False

        until(ready, 60)
        c = Client()
        c.http.base_url = url
        c.post("/api/auth/login", username=os.environ["PB_TEST_ADMIN"], password=os.environ["PB_TEST_ADMIN_PASSWORD"])
        ids = [row["id"] for row in c.get("/api/campaigns")]
        assert ids, "Create an active coupon campaign first"
        asyncio.run(exercise(800, 50))

        def counts():
            return c.get("/api/admin/dashboard")["cache"]

        b = counts()
        for _ in range(3):
            time.sleep(3.2)
            asyncio.run(exercise(3000, 200))
        a = counts()
        print({k: a[k] - b.get(k, 0) for k in a})
    finally:
        process.terminate()
        process.wait(timeout=10)
