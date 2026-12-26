import os
import secrets
import uuid
from pathlib import Path

import httpx
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

SECRET = os.environ["PB_INTERNAL"]
java = httpx.Client(
    base_url=os.getenv("PB_JAVA", "http://127.0.0.1:8027") + "/internal/",
    headers={"X-PB-Service": SECRET},
    trust_env=False,
    timeout=5,
)


def connect():
    return psycopg.connect(
        host=os.getenv("PGHOST", "127.0.0.1"),
        port=int(os.getenv("PGPORT", 55439)),
        user="buddy",
        dbname="pickbuddy",
        password=os.getenv("PB_PG", os.environ["PB_DB"]),
        row_factory=dict_row,
    )


def setup():
    with connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(4041)")
        c.execute("""
        CREATE TABLE IF NOT EXISTS inbox(
          channel text, eid text, topic text, payload jsonb,digest text, state text default 'ready',
          due timestamptz default now(),lease text,attempt int default 0,reason text,created timestamptz default now(),
          primary key(channel,eid));
        ALTER TABLE inbox ADD COLUMN IF NOT EXISTS resumed boolean DEFAULT false;
        CREATE INDEX IF NOT EXISTS pending ON inbox(channel,state,due);
        CREATE TABLE IF NOT EXISTS outgoing(
          id bigserial primary key,eid text unique,topic text,payload jsonb,sent boolean default false,
          attempt int default 0,due timestamptz default now(),error text);
        CREATE TABLE IF NOT EXISTS article(
          id bigint primary key,version bigint,category text,title text,body text,model text,state text,indexed boolean default false);
        CREATE TABLE IF NOT EXISTS trace(rid text primary key,uid bigint,sid text,steps jsonb,state text,created timestamptz default now());
        ALTER TABLE trace ADD COLUMN IF NOT EXISTS metrics jsonb;
        CREATE INDEX IF NOT EXISTS trace_created ON trace(created DESC);
        CREATE TABLE IF NOT EXISTS trace_aux(
          id bigserial PRIMARY KEY,rid text NOT NULL,entry jsonb NOT NULL);
        CREATE INDEX IF NOT EXISTS trace_aux_run ON trace_aux(rid);
        CREATE TABLE IF NOT EXISTS preference(id bigserial primary key,uid bigint,body text,sid text,unique(uid,body));
        CREATE TABLE IF NOT EXISTS personal_model(
          id text PRIMARY KEY,uid bigint NOT NULL,name text NOT NULL,base text NOT NULL,model text NOT NULL,
          secret bytea NOT NULL,version int NOT NULL DEFAULT 1,tested text NOT NULL DEFAULT '');
        CREATE INDEX IF NOT EXISTS personal_owner ON personal_model(uid);
        CREATE TABLE IF NOT EXISTS market_passage(
            id bigserial PRIMARY KEY,article bigint,version bigint,a int,b int,i int,j int,indexed boolean default false,
            UNIQUE(article,version,i));
        CREATE TABLE IF NOT EXISTS agent_checkpoint(
          rid text PRIMARY KEY,uid bigint,sid text, selection text,epoch bigint, snapshot jsonb,created timestamptz DEFAULT now());
        CREATE TABLE IF NOT EXISTS settings(uid bigint primary key,options jsonb);
        CREATE TABLE IF NOT EXISTS tool_source(
          id text PRIMARY KEY, enabled boolean NOT NULL, max_results int NOT NULL CHECK(max_results BETWEEN 1 AND 10));
        CREATE TABLE IF NOT EXISTS evaluation(id bigserial primary key,query text,expected text,result jsonb,created timestamptz default now());
        """)
        c.execute(Path(__file__).with_name("memory.sql").read_text(encoding="utf-8"))
        c.execute(Path(__file__).with_name("lab.sql").read_text(encoding="utf-8"))
    from . import lab

    lab.bind()


def event(c, topic, data):
    c.execute(
        "insert into outgoing(eid,topic,payload) values (%s,%s,%s)",
        (uuid.uuid4().hex, topic, Jsonb(data)),
    )


def read_post(pid, version):
    resp = java.get(f"content/{int(pid)}", params={"version": int(version)})
    if resp.status_code in (404, 410):
        return None
    return resp.raise_for_status().json()


def authorized(header):
    return secrets.compare_digest(header or "", SECRET)
