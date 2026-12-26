"""v0.3.7 local cutover. Snapshot public schema, verify isolated restore, import supported rows only."""

import argparse
import hashlib
import json
import os
import subprocess
import uuid
from pathlib import Path

import psycopg
import pymysql
from dotenv import dotenv_values
from psycopg import sql
from psycopg.rows import dict_row

root = Path(__file__).resolve().parents[1]
archive = root / ".runtime" / "v04" / "migration"
archive.mkdir(exist_ok=True, parents=True)
batch = uuid.uuid4().hex
parser = argparse.ArgumentParser()
parser.add_argument("--apply", action="store_true")
args = parser.parse_args()
container = "pickbuddy-v01-db-1"


def docker(*cmd, data=None):
    return subprocess.run(
        ["docker", "exec", "-i", container, *cmd],
        input=data,
        check=True,
        stdout=subprocess.PIPE,
    ).stdout


def connect(db):
    return psycopg.connect(
        host="127.0.0.1",
        port=55438,
        user="buddy",
        dbname=db,
        password=dotenv_values(os.getenv("PB_PRIVATE_ENV") or root / ".env", interpolate=False)["PG_PASSWORD"],
        row_factory=dict_row,
    )


def inventory(c):
    out = {}
    for x in c.execute(
        "select tablename from pg_tables where schemaname='public' order by tablename"
    ):
        t = x["tablename"]
        rows = c.execute(
            sql.SQL("SELECT to_jsonb(t)::text AS v FROM public.{} t ORDER BY 1").format(
                sql.Identifier(t)
            )
        )
        h = hashlib.sha256()
        for row in rows:
            h.update((row["v"] + "\n").encode())
        out[t] = dict(count=rows.rowcount, sha256=h.hexdigest())
    return out


def migrate(c):
    with pymysql.connect(
        host="127.0.0.1",
        port=53304,
        database="pickbuddy",
        user="buddy",
        password=os.environ["PB_DB"],
        charset="utf8mb4",
    ) as db:
        cursor = db.cursor()
        run = cursor.execute
        run(
            """CREATE TABLE IF NOT EXISTS source_account (source_id varchar(64) PRIMARY KEY,uid bigint UNIQUE,batch char(32))"""
        )
        copied = 0
        for u in c.execute("SELECT * FROM users"):
            if run("SELECT uid FROM source_account WHERE source_id=%s", (u["id"],)):
                continue
            if run("SELECT id FROM account WHERE username=%s", (u["username_norm"],)):
                raise ValueError("账号冲突，已回滚导入")
            run(
                """INSERT INTO account(username,nickname,password_hash,enabled,recovery,created_at,consent)
                  VALUES(%s,%s,%s,%s,%s,%s,0)""",
                (
                    u["username_norm"],
                    u["nickname"],
                    u["password_hash"],
                    u["enabled"],
                    u["recovery_digest"].hex() if u["recovery_digest"] else None,
                    u["created_at"],
                ),
            )
            uid = cursor.lastrowid
            run("INSERT INTO source_account VALUES(%s,%s,%s)", (u["id"], uid, batch))
            for p in c.execute("SELECT * FROM purchases WHERE owner_id=%s", (u["id"],)):
                run(
                    "INSERT INTO personal(uid,kind,body,created_at) VALUES(%s,'历史消费',%s,%s)",
                    (
                        uid,
                        json.dumps(
                            {
                                k: p[k]
                                for k in (
                                    "name",
                                    "private_note",
                                    "paid_cents",
                                    "purchased_on",
                                )
                            },
                            ensure_ascii=False,
                            default=str,
                        ),
                        p["created_at"],
                    ),
                )
            for t in c.execute("SELECT * FROM tickets WHERE owner_id=%s", (u["id"],)):
                run(
                    "INSERT INTO ticket(uid,kind,ref,detail) VALUES(%s,'旧版工单',%s,%s)",
                    (uid, t["id"], t["description"]),
                )
            for s in c.execute("SELECT * FROM sessions WHERE owner_id=%s", (u["id"],)):
                run(
                    "INSERT INTO chat_session(id,uid,title) VALUES(%s,%s,%s)",
                    (s["id"], uid, "历史选购"),
                )
                version = 0
                for old in c.execute(
                    "SELECT id FROM runs WHERE sid=%s ORDER BY id", (s["id"],)
                ):
                    version += 1
                    run(
                        """INSERT INTO chat_run(id,sid,uid,req,question,version,state,params,answer)
                        VALUES(%s,%s,%s,%s,'旧版研究',%s,'Cancelled','{}',%s)""",
                        (
                            old["id"],
                            s["id"],
                            uid,
                            old["id"],
                            version,
                            json.dumps({"text": "旧来源已停用，请发起站内研究。"}),
                        ),
                    )
                run(
                    "UPDATE chat_session SET version=%s WHERE id=%s", (version, s["id"])
                )
            copied += 1
        print("new accounts", copied)
        if args.apply:
            db.commit()
        else:
            db.rollback()


backup = docker("pg_dump", "-U", "buddy", "-d", "pickbuddy", "--schema=public", "-Fc")
(archive / (batch + ".dump")).write_bytes(backup)
db = "verify_" + batch
docker("createdb", "-U", "buddy", db)
try:
    docker(
        "pg_restore",
        "-U",
        "buddy",
        "--clean",
        "--if-exists",
        "--exit-on-error",
        "--no-owner",
        "-d",
        db,
        data=backup,
    )
    with connect("pickbuddy") as source, connect(db) as restored:
        source.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        original = inventory(source)
        assert original == inventory(restored), "快照与当前数据不一致，请冻结写入后重试"
        print(
            "restore verified",
            len(original),
            "tables",
            original["users"]["count"],
            "accounts",
        )
        (archive / (batch + ".json")).write_text(
            json.dumps(original, indent=2), encoding="utf-8"
        )
        migrate(restored)
finally:
    docker("dropdb", "-U", "buddy", db)
