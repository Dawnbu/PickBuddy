import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from buddy.core import database as store
from buddy.shopping import demo as catalog
from tests.support import temporary_database


def test_coverage():
    data = catalog.generate()
    # A change in model name alone does not make another independent account.
    texts = {r["body"].split("。", 1)[1] for r in data["demo_reviews"]}
    assert len(texts) == 600
    products = data["demo_products"]
    for category in catalog.CATEGORIES:
        models = [p for p in products if p["category"] == category]
        assert [p["tier"] for p in models] == ["入门"] * 3 + ["主流"] * 4 + ["高端"] * 3
        assert len({p["brand"] for p in models}) >= 3
    for product in products:
        skus = [s for s in data["demo_skus"] if s["product_id"] == product["id"]]
        assert len(skus) == 2 and skus[0]["attrs"] != skus[1]["attrs"]
        for sku in skus:
            reviews = [
                r
                for r in data["demo_reviews"]
                if r["sku_id"] == sku["id"] and not r["origin_id"]
            ]
            assert len({r["scene"] for r in reviews}) == 5
            assert {r["sentiment"] for r in reviews} == {"正面", "负面", "有取舍"}
            assert all(
                "模拟" in r["body"] and sku["variant"] in r["body"] for r in reviews
            )


def test_migration_seed_and_conflict():
    with temporary_database():
        config = Config("alembic.ini")
        command.downgrade(config, "006")
        with store.engine.connect() as conn:
            assert conn.scalar(text("SELECT to_regclass('demo_products')")) is None
            assert conn.scalar(text("SELECT count(*) FROM community_entries")) == 3
        command.upgrade(config, "007")
        assert catalog.seed() == {
            "demo_products": 60,
            "demo_skus": 120,
            "demo_offers": 372,
            "demo_reviews": 606,
        }
        assert not any(catalog.seed().values())
        with store.engine.begin() as conn:
            counts = conn.execute(
                text("""SELECT sku_id, count(*), count(*) FILTER (WHERE NOT member_only),
                min(price_cents+shipping_cents) FILTER (WHERE NOT member_only)
                FROM demo_offers WHERE stock>0 AND observed_at<=:t AND :t<expires_at
                GROUP BY sku_id"""),
                {"t": catalog.AS_OF},
            ).all()
            assert len(counts) == 120 and all(r[1:3] == (3, 2) for r in counts)
            prices = {r[0]: r[3] for r in counts}
            assert prices["demo01-audio-01-s1"] == 15900
            assert prices["demo01-audio-02-s1"] == 19500
            assert conn.execute(
                text("""SELECT count(DISTINCT coalesce(origin_id,id)),
                count(DISTINCT body),count(*) FILTER (WHERE sponsored) FROM demo_reviews""")
            ).one() == (600, 600, 18)
            assert conn.scalar(text("SELECT count(*) FROM community_entries")) == 3
            conn.execute(
                text("DELETE FROM demo_offers WHERE id='demo01-audio-01-s1-q1'")
            )
            conn.execute(
                text(
                    "UPDATE demo_reviews SET body='changed' WHERE id='demo01-audio-01-s1-r1'"
                )
            )
        with pytest.raises(ValueError, match="demo01-audio-01-s1-r1"):
            catalog.seed()
        with store.engine.connect() as conn:
            assert conn.scalar(text("SELECT count(*) FROM demo_offers")) == 371
            assert (
                conn.scalar(
                    text(
                        "SELECT body FROM demo_reviews WHERE id='demo01-audio-01-s1-r1'"
                    )
                )
                == "changed"
            )
        with pytest.raises(IntegrityError), store.engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE demo_reviews SET origin_id='demo01-audio-01-s2-r1' WHERE id='demo01-audio-01-s1-copy'"
                )
            )
