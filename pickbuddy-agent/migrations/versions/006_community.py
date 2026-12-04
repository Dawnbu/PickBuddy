"""Public articles, comments, reactions and moderation."""

import json

from alembic import op
from sqlalchemy import text

revision = "006"
down_revision = "005"

examples = [
    (
        "1",
        "晨风",
        "2026-01-12",
        {
            "title": "通勤耳机试了三副，最后留下了最便宜的",
            "photo": "银色头戴耳机",
            "relation": "自费购入",
            "body": "为了找到一副适合通勤的耳机，我连续试用了三款不同价位的产品，最后却留下了价格最低的那一副。\n\n每天坐四十分钟地铁，出站后经常接电话。第一副隔音很好，戴着眼镜走十分钟就开始压耳朵。第二副最轻，走到路口却得反复跟对方说“你再听一下”。\n\n我带着第三副去同一个路口打了电话，又在回程戴了一路。它的隔音一般，但通话清楚，也不会压眼镜。对我来说，这两件事排在降噪前面。",
            "type": "决策分享",
            "source": "个人体验",
            "citation": "",
        },
    ),
    (
        "2",
        "林间徒步",
        "2026-01-09",
        {
            "title": "第一次买徒步包，先量背长再选容量",
            "photo": "山路上的徒步包",
            "relation": "无商业合作",
            "body": "买徒步包时，合适的背长和背负系统跟容量一样重要。我把自己试背时最有用的几个步骤写了下来。\n\n请同伴帮忙量一下从颈后最突出的骨头到两侧髋骨上沿连线的距离，对照品牌自己的尺码表。身高一样，背长可能差不少。\n\n把水、外套和午餐放进去试背。先调腰带，再收紧肩带，走几级台阶看看包底是否来回碰腰。",
            "type": "购物攻略",
            "source": "个人体验",
            "citation": "",
        },
    ),
    (
        "3",
        "禾子",
        "2026-01-06",
        {
            "title": "这盏台灯，让我的小书桌空出了一半",
            "photo": "小书桌上的台灯",
            "relation": "自费购入",
            "body": "换上这盏台灯后，我的小书桌一下子清爽了很多。它的亮度够用，简洁的设计也更省空间。\n\n我的桌深只有 50 厘米。换成细杆圆底灯之后，底座能塞进显示器边上的空位，摊开一本书也不必先挪灯。买之前可以剪一张和底座一样大的纸，在桌上试摆。\n\n它的灯臂不能拉长。如果桌面很宽，或者需要照亮两块工作区，我会选长臂款。",
            "type": "商品推荐",
            "source": "个人体验",
            "citation": "",
        },
    ),
]


def upgrade():
    op.execute("""CREATE TABLE community_entries(
        id text PRIMARY KEY, owner_id text REFERENCES users(id), author text NOT NULL,
        parent_id text REFERENCES community_entries(id), content jsonb NOT NULL,
        status text NOT NULL CHECK(status IN ('draft','published','withdrawn','removed')),
        version int NOT NULL DEFAULT 1, reason text NOT NULL DEFAULT '',
        published_at timestamptz, updated_at timestamptz NOT NULL DEFAULT now())""")
    op.execute(
        "CREATE INDEX community_feed ON community_entries(status,parent_id,published_at DESC)"
    )
    op.execute(
        "CREATE INDEX community_author ON community_entries(owner_id,updated_at DESC)"
    )
    op.execute("""CREATE TABLE community_reactions(
        entry_id text REFERENCES community_entries, owner_id text REFERENCES users,
        kind text CHECK(kind IN ('like','save')), PRIMARY KEY(entry_id,owner_id,kind))""")
    op.execute(
        "CREATE INDEX community_collection ON community_reactions(owner_id,kind)"
    )
    op.execute("""CREATE TABLE community_cases(
        entry_id text REFERENCES community_entries, version int, owner_id text REFERENCES users,
        kind text CHECK(kind IN ('report','appeal')), reason text NOT NULL,
        outcome text, created_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY(entry_id,version,owner_id,kind))""")
    for key, author, date, content in examples:
        op.get_bind().execute(
            text("""INSERT INTO community_entries(id,author,content,status,published_at)
        VALUES(:id,:author,CAST(:content AS jsonb),'published',:stamp)"""),
            {
                "id": key,
                "author": author,
                "content": json.dumps(content),
                "stamp": date,
            },
        )


def downgrade():
    op.drop_table("community_cases")
    op.drop_table("community_reactions")
    op.drop_table("community_entries")
