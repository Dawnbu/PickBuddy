"""Isolated local shopping samples. Populated explicitly by buddy.seed_catalog."""

from alembic import op

revision = "007"
down_revision = "006"


def upgrade():
    op.execute("""CREATE TABLE demo_products(
        id text PRIMARY KEY, batch text NOT NULL, category text NOT NULL,
        brand text NOT NULL, model text NOT NULL,
        tier text NOT NULL CHECK(tier IN ('入门','主流','高端')),
        UNIQUE(batch, category, brand, model))""")
    op.execute("""CREATE TABLE demo_skus(
        id text PRIMARY KEY, product_id text NOT NULL REFERENCES demo_products(id),
        variant text NOT NULL, attrs jsonb NOT NULL CHECK(jsonb_typeof(attrs)='object'),
        UNIQUE(product_id, variant))""")
    op.execute("""CREATE TABLE demo_offers(
        id text PRIMARY KEY, sku_id text NOT NULL REFERENCES demo_skus(id),
        seller text NOT NULL, price_cents int NOT NULL CHECK(price_cents>0),
        shipping_cents int NOT NULL CHECK(shipping_cents>=0),
        member_only boolean NOT NULL, stock int NOT NULL CHECK(stock>=0),
        observed_at timestamptz NOT NULL, expires_at timestamptz NOT NULL,
        CHECK(expires_at>observed_at), UNIQUE(sku_id, seller))""")
    op.execute("""CREATE TABLE demo_reviews(
        id text PRIMARY KEY, sku_id text NOT NULL REFERENCES demo_skus(id),
        author text NOT NULL, title text NOT NULL, body text NOT NULL,
        kind text NOT NULL, scene text NOT NULL, sentiment text NOT NULL,
        sponsored boolean NOT NULL, published_at timestamptz NOT NULL,
        origin_id text, UNIQUE(sku_id,id),
        FOREIGN KEY(sku_id,origin_id) REFERENCES demo_reviews(sku_id,id),
        CHECK(origin_id<>id))""")


def downgrade():
    for table in ("demo_reviews", "demo_offers", "demo_skus", "demo_products"):
        op.drop_table(table)
