from common import Client, key, until

user = Client()
name = "check" + key()[:12]
u = user.post(
    "/api/auth/register",
    username=name,
    password=key(),
    nickname="回归用户",
    consent=True,
)
admin = Client("PB_TEST_ADMIN")
user.get("/api/admin/dashboard", 403)
assert user.get("/api/credits")["available"] == 3
pid = user.post(
    "/api/community/posts",
    title=name + " 试听",
    body="通勤耳机的降噪测试方法。",
    relation="自费",
)["id"]
purl = "/api/community/posts/" + str(pid)
user.post(purl + "/grant", version=1)


def article():
    return next((x for x in admin.get("/api/ai/knowledge") if x["id"] == pid), None)


assert until(article)["state"] == "pending"
admin.post("/api/ai/knowledge", action="approve", id=pid, version=2)
assert any(
    x["postId"] == pid
    for x in admin.post("/api/ai/knowledge", action="search", query=name)
)
user.post(purl + "/withdraw", version=2)
assert not any(
    x["postId"] == pid
    for x in admin.post("/api/ai/knowledge", action="search", query=name)
)
until(lambda: not article())
print("PASS knowledge grant review retrieval and removal")
