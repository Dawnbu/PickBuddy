from contextlib import contextmanager

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from buddy.core import database as store
from buddy.shopping import demo as seed_catalog


@contextmanager
def sandbox(corpus, *, legacy=False):
    original = store.engine
    schema = "replay_" + store.uid()
    with original.begin() as c:
        c.execute(text("CREATE SCHEMA " + schema))
    try:
        store.engine = create_engine(
            original.url, connect_args={"options": "-csearch_path=" + schema}
        )
        command.upgrade(Config("alembic.ini"), "head")
        with store.engine.begin() as c:
            assert c.scalar(text("SELECT current_schema()")) == schema
            c.execute(
                text("""INSERT INTO users(id,username_norm,password_hash,recovery_digest,nickname,consent_version,consented_at)
             VALUES('benchmark','benchmark','disabled',:digest,'模拟评测',:notice,now())"""),
                {"digest": bytes(32), "notice": store.NOTICE},
            )
        if legacy:
            yield
            return
        tables = seed_catalog.generate()
        for doc in corpus:
            if doc["origin"].endswith("-alt"):
                tables["demo_reviews"].append(
                    {
                        "id": doc["origin"],
                        "sku_id": doc["spec"],
                        "title": doc["title"],
                        "body": doc["body"],
                        "scene": doc["scene"],
                        "kind": "使用体验",
                        "author": "模拟补充作者",
                        "sentiment": "负面" if doc["risk"] else "有取舍",
                        "sponsored": False,
                        "published_at": seed_catalog.AS_OF,
                        "origin_id": None,
                    }
                )
        seed_catalog.insert_batch(seed_catalog.BATCH, tables)
        yield
    finally:
        if store.engine is not original:
            store.engine.dispose()
        store.engine = original
        with original.begin() as c:
            c.execute(text("DROP SCHEMA " + schema + " CASCADE"))
