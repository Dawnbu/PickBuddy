"""Short, synchronous PostgreSQL transactions. No network/model work inside a transaction."""

import os
from uuid import uuid4

from dotenv import load_dotenv
from sqlalchemy import URL, create_engine, text

NOTICE = 1
load_dotenv()
engine = create_engine(
    URL.create(
        "postgresql+psycopg",
        username="buddy",
        password=os.getenv("PG_PASSWORD"),
        host="127.0.0.1",
        port=int(os.getenv("PB_EVAL_PORT", "55438")),
        database="pickbuddy",
    ),
    pool_pre_ping=True,
)

TERMINAL = {"Completed", "Failed", "Cancelled"}


class Conflict(Exception):
    pass


class Stale(Exception):
    pass


class Missing(Exception):
    pass


def uid():
    return uuid4().hex


def row(c, sql, **kwargs):
    data = c.execute(text(sql), kwargs).mappings().first()
    if data is None:
        raise Missing()
    return data


def query(sql, **params):
    with engine.connect() as c:
        return c.execute(text(sql), params).mappings().all()
