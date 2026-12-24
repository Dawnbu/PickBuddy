"""Account/model isolation tests. Never calls an outside provider."""

import json

from common import Client, key


def account():
    client = Client()
    client.post(
        "/api/auth/register",
        username="key" + key()[:12],
        password=key(),
        nickname="配置验收",
        consent=True,
    )
    return client


u, v = account(), account()
url = "/api/ai/profiles"
secret = key()
form = dict(name="测试", model="chat", key=secret, base="https://example.invalid/v1")
u.post(url, action="upsert", **{**form, "base": "http://localhost:9000"}, expect=422)
options = u.post(url, action="upsert", **form)
assert secret not in json.dumps(options)
p = options["items"][0]
assert not v.get(url)["items"]
v.post(url, action="check", model=p["ref"], confirm=True, expect=409)
v.post(url, action="delete", id=p["id"], version=p["version"], expect=409)
u.post(url, action="test", ref=p["ref"], expect=422)
u.post(url, action="save", model=p["ref"], memory=True, expect=422)
u.post(url, action="save", model=p["ref"], confirm=True, memory=True)
sid = u.post("/sessions", model=p["ref"])["session_id"]
path = "/sessions/" + sid
assert u.get(path)["model_ref"] == p["ref"]
form.pop("key")
u.post(
    url,
    action="upsert",
    id=p["id"],
    version=1,
    **{**form, "base": "https://another.invalid/v1"},
    expect=422,
)
new = u.post(url, action="upsert", id=p["id"], version=1, **form, key=key())["items"][0]
assert new["version"] == 2 and new["ref"] != p["ref"]
u.post(url, action="check", model=p["ref"], confirm=True, expect=409)
choice = dict(selection=0, version=0, model=new["ref"], confirm=True)
u.call("PUT", path + "/model-profile", choice)
u.call("PUT", path + "/model-profile", choice, expect=409)
u.post(
    path + "/messages",
    request_id=key(),
    text="test",
    version=0,
    selection=0,
    expect=409,
)
u.post(url, action="delete", id=p["id"], version=1, expect=409)
u.post(url, action="delete", id=p["id"], version=2)
assert not u.get(url)["items"]
print(
    "PASS model ownership, confirmation, no plaintext, key change, version fences, deletion"
)
