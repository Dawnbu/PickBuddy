"""Run after starting the loopback test fixture. No paid requests."""

import json
import os

from common import Client, key, until

if os.environ.get("PB_TEST_MODEL") != "test-fixture":
    raise SystemExit("Requires the isolated test-fixture model")
admin = Client("PB_TEST_ADMIN")
u = Client()
u.post(
    "/api/auth/register",
    username="trace" + key()[:10],
    password=key(),
    nickname="诊断验收",
    consent=True,
)
base = "/api/admin/runs"
u.get(base, expect=403)
sid = u.post("/sessions")["session_id"]
msg = "地铁通勤降噪耳机，800元内，直接推荐"
run = u.chat(sid, msg)
assert run["state"] == "Completed", run["state"]
path = base + "/" + run["id"]
for sub in ("", "/events", "/replay"):
    u.get(path + sub, expect=403)
detail = admin.get(path)
steps = detail["steps"]
charges = detail["metrics"]["model_usage"]["calls"]
assert len(charges) > 2
assert detail["bill"]["known_tokens"] == 5 * len(charges)
assert detail["bill"]["missing_cost"] == len(charges)
for c in charges:
    first, last = steps[c["start_seq"] - 1], steps[c["end_seq"] - 1]
    assert first["task"] == last["task"] == c["task"]
    assert first["operation_id"] == last["operation_id"] == c["operation_id"]
    assert (
        last["tokens"] == 5 and last["input_tokens"] == 2 and last["output_tokens"] == 3
    )
assert steps[-1]["usage"]["known_tokens"] == 5 * len(charges)
events = []
while True:
    page = admin.get(path + "/events?limit=7&after=" + str(len(events)))
    events += page["items"]
    if not page["has_more"]:
        break
assert events == steps
packet = admin.get(path + "/replay")
assert packet["events"] == steps and packet["usage"] == detail["bill"]
assert msg not in json.dumps(packet, ensure_ascii=False)
assert admin.get(base + "?ref=" + sid)["count"] == 1
print(
    "PASS admin-only, attempts, response usage, cumulative counts, event cursor and replay"
)
saved = u.chat(sid, "记住我喜欢科幻小说", run["version"])
path = base + "/" + saved["id"]


def worker():
    result = admin.get(path)
    return result if not result["pending"] and result["extras"] else None


d = until(worker, 30)
assert d["extras"][0]["role"] == "偏好提取" and d["extras"][0]["tokens"] == 5
assert d["bill"]["known_tokens"] == 5 * d["bill"]["count"]
u.call("DELETE", "/sessions/" + sid)
until(lambda: admin.get(base + "?ref=" + sid)["count"] == 0, 30)
admin.get(path, expect=404)
print("PASS asynchronous usage attribution and removal")
