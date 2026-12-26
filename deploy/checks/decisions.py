"""Local role, personal record and ticket lifecycle. No external services."""

from common import Client, key


def register():
    u = Client()
    user = "case" + key()[:10]
    password = key()
    u.post(
        "/api/auth/register",
        username=user,
        password=password,
        nickname="工单验证",
        consent=True,
    )
    return u, user, password


def check():
    u, _, _ = register()
    reviewer, user, password = register()
    admin = Client("PB_TEST_ADMIN")
    uid = reviewer.get("/api/me")["id"]
    endpoint = f"/api/admin/users/{uid}/role"
    owner = admin.get("/api/me")
    assert owner["kind"] == "SUPER_ADMIN"
    reviewer.get("/api/admin/tickets", expect=403)
    reviewer.get("/api/ai/config", expect=403)
    reviewer.post("/api/auth/admin-login", username=user, password=password, expect=403)
    admin.post(endpoint, role="SUPER_ADMIN", expect=422)
    admin.post(f"/api/admin/users/{owner['id']}/role", role="USER", expect=403)
    admin.post(endpoint, role="ADMIN")
    try:
        assert reviewer.get("/api/me")["guest"]
        reviewer.post("/api/auth/admin-login", username=user, password=password)
        assert reviewer.get("/api/me")["kind"] == "ADMIN"
        reviewer.get("/api/admin/users")
        reviewer.get("/api/ai/config")
        reviewer.post(endpoint, role="USER", expect=403)
        reviewer.post(f"/api/admin/users/{owner['id']}/status", enabled=True, reason="test", expect=409)
        tickets(u, reviewer, admin)
    finally:
        admin.post(endpoint, role="USER")
    assert reviewer.get("/api/me")["guest"]
    reviewer.post("/api/auth/login", username=user, password=password)
    reviewer.get("/api/admin/users", expect=403)
    print("PASS roles, session revocation, private records and ticket review")


def tickets(u, reviewer, admin):
    sid = u.post("/sessions")["session_id"]
    query = "/api/admin/research?ref=" + sid + "&state=Empty&days=1"
    reviewer.get(query)
    u.get(query, expect=403)
    empty = admin.get(query)
    assert empty["counts"] == {"sessions": 1, "runs": 0, "n": 1}
    assert empty["rows"][0]["sid"] == sid
    for row in admin.get("/api/admin/research?state=Completed")["rows"][:1]:
        detail = "/api/admin/research/" + row["rid"]
        u.get(detail, expect=403)
        report = admin.get(detail)
        assert set(report) == {"products", "sources", "events", "steps"}
        assert report["events"] and "question" not in str(report)
    path = "/api/personal"
    u.post(
        path, kind="物品", body="床单", amount=3490, purchased="2026-01-02", note="纯棉"
    )
    item = u.get(path)[0]
    assert item["amount"] == 3490 and item["note"] == "纯棉"
    assert reviewer.get(path) == []
    u.post(path, id=item["id"], version=item["version"], kind="物品", body="被单")
    assert u.get(path)[0]["body"] == "被单"
    u.post(path, kind="决定", body="等活动", decision="暂缓", expect=422)
    u.post(path, kind="决定", body="等活动", decision="暂缓", condition="打折")
    path = "/api/me/tickets"
    tid = u.post(path, kind="隐私查阅", detail="请说明如何查阅记录")["id"]
    url = f"/api/admin/tickets/{tid}"
    mine = path + "/" + str(tid)
    u.post(url, action="claim", version=1, expect=403)
    admin.post(url, action="claim", version=1)
    admin.post(
        url,
        action="draft",
        version=2,
        answer="请查看个人中心",
        reason="本人权限",
        impact="本账号",
    )
    assert "draft" not in u.get(path)[0]
    admin.post(url, action="approve", version=3, expect=409)
    reviewer.post(url, action="approve", version=3)
    admin.post(url, action="publish", version=4)
    assert "个人中心" in u.get(path)[0]["answer"] and u.get("/api/me/notices")
    u.post(mine, action="appeal", version=5, detail="请补充步骤")
    u.post(mine, action="withdraw", version=6)
    assert not u.get(path) and not u.get("/api/me/notices")


if __name__ == "__main__":
    check()
