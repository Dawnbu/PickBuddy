"""只为全新的本机体验库装入站内样本。已有记录时不覆盖。"""

import json
import os
import uuid
from pathlib import Path

import pymysql
from argon2 import PasswordHasher

shops = [
    "声屿",
    "北斗",
    "放映室",
    "木白",
    "拾页",
    "初阳",
    "星河",
    "栗子",
    "竹间",
    "远山",
    "云鲸湾",
    "漫游",
    "松果",
    "鹿鸣",
    "白夜",
    "微光",
    "枫桥",
    "暖风",
    "望月",
    "桥西",
    "刺猬",
    "鲸落",
    "浅草",
    "风铃",
]
people = [
    "小满",
    "阿树",
    "老周",
    "余夏",
    "池鱼",
    "陈墨",
    "南星",
    "凌晨",
    "泡芙",
    "小鹿",
    "安琪",
    "林舟",
]
db = pymysql.connect(
    host="127.0.0.1",
    port=53304,
    user="buddy",
    password=os.environ["PB_DB"],
    database="pickbuddy",
    charset="utf8mb4",
)
cursor = db.cursor()
run = cursor.execute
if run("SELECT 1 FROM account LIMIT 1"):
    print("已初始化，跳过")
    raise SystemExit
pw = PasswordHasher(time_cost=2, memory_cost=16384, parallelism=1)
for i in range(1, 201):
    account_env, nick = {
        1: ("PB_TEST_CUSTOMER", "林小满"),
        2: ("PB_TEST_STORE", "声屿店长"),
        3: ("PB_TEST_ADMIN", "平台运营"),
    }.get(i, (None, people[i % 12] + str(i)))
    name = os.environ[account_env] if account_env else f"buddydemo{i}"
    run(
        "INSERT INTO account(id,username,nickname,password_hash,kind,consent,sample) VALUES(%s,%s,%s,%s,%s,1,1)",
        (
            i,
            name,
            nick,
            pw.hash(os.environ[account_env + "_PASSWORD"]) if account_env else "disabled",
            "SUPER_ADMIN" if i == 3 else "USER",
        ),
    )
run("INSERT INTO address(uid,detail) VALUES(1,'体验用户 · 示例市 星河路 1 号自提点')")
for i, name in enumerate(shops):
    run(
        "INSERT INTO shop(id,owner,name,description,state) VALUES(%s,%s,%s,%s,'OPEN')",
        (
            i + 1,
            2 if i < 6 else i + 4,
            name + "生活馆",
            "精选数码与生活好物 · 站内示范门店",
        ),
    )
groups = []
for line in (
    Path(__file__).with_name("catalog.txt").read_text(encoding="utf-8").splitlines()
):
    fields = line.split("|")
    if len(fields) == 5:
        groups.append((fields, []))
    else:
        groups[-1][1].append(fields)
rows = []
for si in range(12):
    for mi in range(12):
        for gi, ((cat, subject, how, check, trial), models) in enumerate(groups):
            brand, model, base, use = models[mi]
            shop = (gi + si * 2) % 24 + 1
            for spec in ["标准装", "含清洁套装"]:
                price = (
                    int(base)
                    + (si * 19 + mi * 7) % 83
                    + (49 if spec != "标准装" else 0)
                )
                freight = [10, 0, 6, 0][si % 4]
                rows.append(
                    (
                        shop,
                        cat,
                        brand,
                        model,
                        spec,
                        use + "。" + how,
                        price * 100,
                        freight * 100,
                    )
                )
            if si == 0:
                idx = len(rows) - 1
                other = models[(mi + 1) % 12]
                delta = int(other[2]) - int(base)
                stories = [
                    (
                        model + " 选购笔记 · " + subject,
                        f"考虑 {brand} {model} 时，我会先从「{use}」这个使用场景开始筛选。\n\n{how}\n\n{check}\n\n{trial}",
                    ),
                    (
                        model + " 和 " + other[1] + " 怎么选",
                        f"把两款放进同一张清单，先写用途。{model} 的站内标签是{use}，{other[1]} 则是{other[3]}。两款样本基准价相差 {abs(delta)} 元，实际以相同规格和运费结算为准。\n\n{[how, trial, check][mi % 3]}\n\n如果两款都能通过这一关，再考虑是否值得为额外的功能付差价。",
                    ),
                    (
                        model + " 到手先检查什么",
                        f"先确认包装的型号和订单都是 {brand} {model}，对照标准装和清洁套装的清单，保留外箱直到验收完毕。\n\n{trial}\n\n把试用环境和出现问题的步骤记下来。碰到异常时，先复现一次，再通过订单页联系商家。",
                    ),
                ]
                for j, (title, body) in enumerate(stories):
                    run(
                        "INSERT INTO post(uid,listing_id,title,body,kind,state,relation,granted) VALUES(%s,%s,%s,%s,'ARTICLE','PUBLISHED','站内原创示例 · 非购后评价',1)",
                        (31 + (idx + j) % 160, idx, title, body),
                    )
                    pid = cursor.lastrowid
                    run(
                        "INSERT INTO outbox(event_id,topic,body) VALUES(%s,'knowledge.review',%s)",
                        (
                            uuid.uuid4().hex,
                            json.dumps(dict(postId=pid, version=1, seed=True)),
                        ),
                    )
                    if j == 1:
                        run(
                            "INSERT INTO reply(uid,post_id,body) VALUES(%s,%s,%s)",
                            (
                                30 + idx,
                                pid,
                                f"大家选{cat}的时候更看重哪些细节？我比较关心{use}。",
                            ),
                        )
cursor.executemany(
    "INSERT INTO listing(shop_id,category,brand,model,spec,description,price,freight,state) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,'LIVE')",
    rows,
)
run("INSERT INTO stock(listing_id,available) SELECT id,50+id MOD 100 FROM listing")
run(
    "INSERT INTO price_history(listing_id,price,version) SELECT id,price,version FROM listing"
)
for title, kind, cost, off, n, item in [
    ("全场满 600 减 120", "NORMAL", 600, 120, 8888, None),
    ("全场满 2000 减 300", "LIMITED", 2000, 300, 500, None),
    ("通勤耳机限时抢购", "ITEM", 0, 150, 20, 1),
    ("全场满 99 减 10", "NORMAL", 99, 10, 10000, None),
    ("满 3999 减 600", "LIMITED", 3999, 600, 100, None),
]:
    run(
        """INSERT INTO campaign(title,kind,shop_id,listing_id,threshold_cents,discount,total,remaining,starts,ends,expires,state)
    VALUES(%s,%s,%s,%s,%s,%s,%s,%s,NOW(),NOW()+INTERVAL 60 DAY,NOW()+INTERVAL 90 DAY,'PREPARING')""",
        (title, kind, item, item, cost * 100, off * 100, n, n),
    )
    if item:
        run(
            "UPDATE stock SET available=available-%s,reserved=reserved+%s WHERE listing_id=%s",
            (n, n, item),
        )
db.commit()
print("已导入", len(rows), "条店铺报价")
