"""Optional functional check using the explicitly selected loopback model."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "pickbuddy-agent"))
from common import Client, key, until
from market.storage import connect

client = Client()
client.post(
    "/api/auth/register",
    username="local" + key()[:12],
    password=key(),
    nickname="本机模型回归",
    consent=True,
)
profiles = "/api/ai/profiles"
model = sys.argv[1] if len(sys.argv) > 1 else "Qwen3-4B"
assert model in client.get(profiles)["models"] and model != "local-rules"
client.post(profiles, action="save", model=model, memory=True, automatic=True)


def snapshot(r):
    def read():
        with connect() as c:
            return c.execute(
                "SELECT snapshot FROM memory_turn WHERE rid=%s AND processed",
                (r["id"],),
            ).fetchone()

    return until(read, timeout=50)["snapshot"]


try:
    first = client.chat(
        client.post("/sessions")["session_id"], "记住我一直不接受入耳式耳机"
    )
    assert snapshot(first)["model"] == model
    fact = client.get("/api/ai/memory")[0]
    assert "不接受" in fact["body"] and fact["body"] in fact["sources"][0]["quote"]
    print("PASS local preference and verbatim evidence")
    sid = client.post("/sessions")["session_id"]
    questions = [
        "找一下三体这本书",
        "三体 50元以内",
        "三体 40元以内",
        "三体有现货吗",
        "三体是哪家店",
        "三体运费多少",
    ]
    for i, q in enumerate(questions):
        r = client.chat(sid, q, i)
        assert r["state"] == "Completed", r["state"]
    s = snapshot(r)
    assert s["summary_mode"] == "model" and questions[2] in s["summary"], s["summary"]
    assert all(t.split(" → ")[0] in questions[:3] for t in s["summary"].split("；"))
    recap = client.chat(sid, "回顾本次对话", 6)["answer"]
    assert (
        recap["hasSummary"]
        and s["summary"] in recap["text"]
        and questions[-1] in recap["text"]
    )
    print(
        "PASS local model selected original excerpts, recent turns and summary recalled"
    )
finally:
    client.call("PUT", "/api/me/consent", {"accepted": False})
