import os
import secrets
import time
import uuid
from hashlib import sha256

import httpx
import pymysql

secret = os.environ["PB_DB"]
base = "http://127.0.0.1:8027"
mysql_port = 53304


def key():
    return uuid.uuid4().hex


def sql(stmt, *params):
    with pymysql.connect(
        host="127.0.0.1",
        port=mysql_port,
        database="pickbuddy",
        user="buddy",
        password=secret,
        autocommit=True,
    ) as db:
        with db.cursor() as c:
            c.execute(stmt, params)
            return c.fetchall()


def sample_sessions(n):
    """Short-lived local fixtures, with disabled passwords and a stable user order."""
    with pymysql.connect(
        host="127.0.0.1",
        port=mysql_port,
        database="pickbuddy",
        user="buddy",
        password=secret,
    ) as db:
        with db.cursor() as c:
            c.executemany(
                """INSERT IGNORE INTO account(username,nickname,password_hash,sample)
                   VALUES(%s,%s,%s,%s)""",
                [(f"pb-load-{i:05}", "本地压测", "!", 1) for i in range(n)],
            )
            c.execute(
                """SELECT id FROM account WHERE username LIKE 'pb-load-%%'
                         AND sample=1 AND password_hash='!' AND enabled=1 ORDER BY id LIMIT %s""",
                (n,),
            )
            rows = c.fetchall()
            if len(rows) != n:
                raise RuntimeError("可用的隔离测试用户不足")
            pairs = [(uid, secrets.token_hex(32)) for (uid,) in rows]
            c.execute("SELECT NOW()+INTERVAL 5 MINUTE")
            expires = c.fetchone()[0]
            c.executemany(
                "INSERT INTO login_token(digest,uid,expires) VALUES(%s,%s,%s)",
                [(sha256(t.encode()).hexdigest(), uid, expires) for uid, t in pairs],
            )
        db.commit()
    return pairs


def until(fn, timeout=20):
    limit = time.monotonic() + timeout
    while time.monotonic() < limit:
        value = fn()
        if value:
            return value
        time.sleep(0.2)
    raise AssertionError(fn)


class Client:
    def __init__(self, account_env=None):
        self.http = httpx.Client(
            base_url=base, trust_env=False, headers={"X-PB-Request": "1"}, timeout=12
        )
        if account_env:
            self.post("/api/auth/login", username=os.environ[account_env], password=os.environ[account_env + "_PASSWORD"])

    def call(self, method, url, data=None, expect=None, req=None):
        r = self.http.request(
            method, url, json=data, headers={"Idempotency-Key": req or key()}
        )
        assert r.status_code == expect if expect else r.is_success, (
            url,
            r.status_code,
            r.text[:300],
        )
        return (
            r.json()
            if r.content and "json" in r.headers.get("content-type", "")
            else None
        )

    def get(self, url, expect=None):
        return self.call("GET", url, expect=expect)

    def post(self, url, expect=None, req=None, **kwargs):
        if url == "/sessions" and "model" not in kwargs and os.getenv("PB_TEST_MODEL"):
            kwargs.update(model=os.environ["PB_TEST_MODEL"], confirm=True)
        return self.call("POST", url, kwargs, expect=expect, req=req)

    def chat(self, sid, q, version=0, **more):
        r = self.post(
            "/sessions/" + sid + "/messages",
            text=q,
            request_id=key(),
            version=version,
            **more,
        )
        return until(
            lambda: (
                x
                if (x := self.get("/runs/" + r["id"]))["state"]
                not in ("Running", "Pending")
                else None
            ),
            timeout=210,
        )
