"""One transactional expansion of the local demo. Prices are example CNY quotes."""

import json
import os
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pymysql


def seed(cur):
    run = cur.execute
    if not run("SELECT 1 FROM account WHERE id=1 AND username=%s AND sample=1", (os.environ["PB_TEST_CUSTOMER"],)):
        return
    if not run("INSERT IGNORE INTO demo_batch(name) VALUES ('v0.4-lifestyle')"):
        return
    run("SELECT category,subcategory FROM catalog_topic")
    topics = set(cur.fetchall())

    def store(name, group):
        run(
            "INSERT INTO shop(owner,name,description,state) VALUES(2,%s,%s,'OPEN')",
            (name, f"{group} · 站内示范门店"),
        )
        return cur.lastrowid

    general = [
        store(n, "综合百货")
        for n in ["一隅百货", "云巷生活集", "小满百货", "木棉生活馆"]
    ]
    guides = items = 0
    for line in (
        Path(__file__)
        .with_name("assortment.txt")
        .read_text(encoding="utf-8")
        .splitlines()
    ):
        if line.startswith("@"):
            cat, names = line[1:].split("|")
            shops = [store(n, cat) for n in names.split()] + general
        elif line.startswith("#"):
            sub, title, note = line[1:].split("|")
            if (cat, sub) not in topics:
                raise ValueError((cat, sub))
            first = True
        elif line.strip():
            brand, model, price, specs, use = line.split()
            cents = int(Decimal(price) * 100)
            for spec in specs.split("/"):
                for i, shop in enumerate(shops):
                    quote = cents + (cents * [0, 4, -3, 6, 1, -2][i] // 1000) * 10
                    freight = [0, 0, 600, 0, 0, 300][i]
                    desc = f"{use}。{cat} · {sub}，{brand} {model}，{spec}。站内演示商品，规格、价格和库存为示例。"
                    run(
                        """INSERT INTO listing(shop_id,category,subcategory,brand,model,spec,description,price,freight,state)
                           VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,'LIVE')""",
                        (shop, cat, sub, brand, model, spec, desc, quote, freight),
                    )
                    lid = cur.lastrowid
                    run(
                        "INSERT INTO stock(listing_id,available) VALUES(%s,%s)",
                        (lid, 45 + lid % 93),
                    )
                    run(
                        "INSERT INTO price_history(listing_id,price,version) VALUES(%s,%s,1)",
                        (lid, quote),
                    )
                    items += 1
                    if first:
                        run(
                            """INSERT INTO post(uid,listing_id,title,body,kind,state,relation,granted)
                            VALUES(%s,%s,%s,%s,'ARTICLE','PUBLISHED','站内编辑示例 · 选购指南',1)""",
                            (
                                80 + guides,
                                lid,
                                f"{sub}｜{title}",
                                f"{cat} · {sub}选购笔记\n\n{note}\n\n站内示例参考：{brand} {model}，{spec}。",
                            ),
                        )
                        event = {"postId": cur.lastrowid, "version": 1, "seed": True}
                        run(
                            "INSERT INTO outbox(event_id,topic,body) VALUES(%s,'knowledge.review',%s)",
                            (uuid4().hex, json.dumps(event)),
                        )
                        guides += 1
                        first = False

    for cat, threshold, discount in [
        ("图书", 29, 5),
        ("纸品湿巾", 19, 3),
        ("床上用品", 129, 20),
        ("服饰", 69, 10),
    ]:
        run(
            """INSERT INTO campaign(title,kind,category,threshold_cents,discount,total,remaining,starts,ends,expires,state)
               VALUES(%s,'NORMAL',%s,%s,%s,3000,3000,NOW(),NOW()+INTERVAL 60 DAY,NOW()+INTERVAL 90 DAY,'PREPARING')""",
            (
                f"{cat}满 {threshold} 减 {discount}",
                cat,
                threshold * 100,
                discount * 100,
            ),
        )
    print(f"新增 {items} 条门店报价、{guides} 篇选购指南")


if __name__ == "__main__":
    with pymysql.connect(
        host="127.0.0.1",
        port=53304,
        user="buddy",
        password=os.environ["PB_DB"],
        database="pickbuddy",
        charset="utf8mb4",
    ) as db:
        seed(db.cursor())
        db.commit()
