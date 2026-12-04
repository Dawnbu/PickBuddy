"""Personal memory in the Agent database. A user's epoch fences delayed work."""

import re
from datetime import UTC, datetime

from buddy.memory import long_term as legacy
from fastapi import HTTPException

from .criteria import budget, topic
from .storage import java

PRIVATE = (
    r"密码|密钥|身份证|银行卡|验证码|手机号|电话|https?://|1[3-9]\d{9}|[\w.-]+@[\w.-]+"
)
DEPARTMENTS = {
    "电子类": {"手机", "平板", "相机", "耳机", "键盘", "扫地机"},
    "生活类": {"家居收纳", "家清日用", "厨房餐具", "纸品湿巾", "床上用品", "美妆个护"},
}


def scopes(category):
    result = [category]
    if category == "耳机":
        result.append("个人画像")
    result.extend(group for group, items in DEPARTMENTS.items() if category in items)
    return result + [""]


SCENES = (
    "通勤",
    "运动",
    "办公",
    "户外",
    "室内",
    "游戏",
    "开会",
    "旅行",
    "睡前",
    "宿舍",
    "居家",
    "跑步",
)


def scene(text):
    return next((s for s in SCENES if s in text), "")


def attribute(fact):
    if budget(fact):
        return "预算"
    for key, pattern in [
        ("尺码", r"(?:XXL|XL|L|M|S|\d{2})\s*码"),
        ("床品尺寸", r"\d{3}\s*[x×*]\s*\d{3}"),
        ("纸芯", "无芯|有芯"),
        ("面料", "纯棉|涤纶|亚麻|羊毛|真丝"),
        ("阅读题材", "科幻|推理|悬疑|文学|历史|漫画|武侠|科普|绘本|诗歌"),
        ("佩戴方式", "头戴|挂耳|开放式"),
    ]:
        if re.search(pattern, fact, re.IGNORECASE):
            return key
    return legacy.attribute(fact)


def classify(body, names):
    cat = topic(body, names)[0]
    if "入耳" in body or "夹头" in body:
        return "耳机"
    if not cat and re.search("电子产品|电子类|数码产品", body):
        return "电子类"
    if (
        re.search("生活用品|生活类|日用品", body)
        and not topic(re.sub("生活用品|生活类|日用品", "", body), names)[0]
    ):
        return "生活类"
    if not cat and "眼镜" in body:
        return "个人画像"
    if not cat and re.search("纯棉|穿.*码", body):
        return "服饰"
    return cat


def clock(c, uid, lock=False):
    if lock:
        c.execute(
            "INSERT INTO memory_clock(uid) VALUES(%s) ON CONFLICT DO NOTHING", (uid,)
        )
    row = c.execute(
        "SELECT epoch FROM memory_clock WHERE uid=%s" + (" FOR UPDATE" if lock else ""),
        (uid,),
    ).fetchone()
    return row["epoch"] if row else 1


def invalidate(c, uid):
    c.execute("UPDATE memory_clock SET epoch=epoch+1 WHERE uid=%s", (uid,))
    c.execute("DELETE FROM memory_turn WHERE uid=%s", (uid,))


def put(
    c, uid, body, scope, scene_name, strength, expires=None, source=None, replace=False
):
    attr = attribute(body) if strength != "experience" else body
    old = c.execute(
        """SELECT * FROM preference WHERE uid=%s AND scope=%s AND scene=%s AND attribute=%s FOR UPDATE""",
        (uid, scope, scene_name, attr),
    ).fetchone()
    if (
        old
        and source
        and (
            old["status"] == "disabled"
            or old["status"] == "conflict"
            and old["body"] == body
            and not replace
            or old["last_seq"] > source["seq"]
            and old["body"] != body
            or old["expires_at"]
            and old["expires_at"] <= datetime.now(UTC)
        )
    ):
        return
    if old and source and old["body"] == body and old["status"] == "active":
        aid = old["id"]
    else:
        conflict = bool(old and source and not replace and old["body"] != body)
        if old:
            c.execute("DELETE FROM memory_source WHERE atom=%s", (old["id"],))
        aid = c.execute(
            """INSERT INTO preference(uid,body,scope,scene,attribute,strength,status,manual,expires_at,previous)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT(uid,scope,scene,attribute) DO UPDATE SET body=excluded.body,
            strength=excluded.strength,status=excluded.status,manual=excluded.manual,
            expires_at=excluded.expires_at,previous=excluded.previous,changed=now(),version=preference.version+1,indexed=false
            RETURNING id""",
            (
                uid,
                body,
                scope,
                scene_name,
                attr,
                strength,
                "conflict" if conflict else "active",
                not source,
                expires,
                old["body"] if conflict else None,
            ),
        ).fetchone()["id"]
    if source:
        c.execute(
            "UPDATE preference SET last_seq=greatest(last_seq,%s) WHERE id=%s",
            (source["seq"], aid),
        )
        c.execute(
            """INSERT INTO memory_source(atom,sid,rid,quote) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
            (aid, source["sid"], source["rid"], source["quote"]),
        )


def revoke(c, uid, sid=None):
    clock(c, uid, True)
    if sid:
        c.execute(
            """DELETE FROM memory_source s USING preference a WHERE s.atom=a.id AND s.sid=%s AND a.uid=%s""",
            (sid, uid),
        )
        c.execute(
            """DELETE FROM preference a WHERE uid=%s AND NOT manual AND NOT EXISTS
                  (SELECT 1 FROM memory_source s WHERE s.atom=a.id)""",
            (uid,),
        )
        c.execute(
            "UPDATE preference SET previous=NULL WHERE uid=%s AND previous IS NOT NULL",
            (uid,),
        )
        c.execute("DELETE FROM memory_turn WHERE uid=%s AND sid=%s", (uid, sid))
        return
    c.execute("DELETE FROM preference WHERE uid=%s", (uid,))
    invalidate(c, uid)


def manage(c, uid, cmd):
    action = cmd.get("action")
    if action:
        clock(c, uid, True)
    if action in ("edit", "remove", "disable", "enable"):
        if type(cmd.get("id")) is not int:
            raise HTTPException(422)
        row = c.execute(
            "SELECT * FROM preference WHERE uid=%s AND id=%s FOR UPDATE",
            (uid, cmd.get("id")),
        ).fetchone()
        if not row:
            raise HTTPException(404)
        if row["version"] != cmd.get("version", row["version"]):
            raise HTTPException(409)
        if action in ("remove", "edit"):
            c.execute("DELETE FROM preference WHERE id=%s", (row["id"],))
        else:
            c.execute(
                """UPDATE preference SET status=%s,previous=NULL,indexed=false,version=version+1,
                       changed=now() WHERE id=%s""",
                ("active" if action == "enable" else "disabled", row["id"]),
            )
    elif action == "clear":
        c.execute("DELETE FROM preference WHERE uid=%s", (uid,))
    elif action and action != "save":
        raise HTTPException(422)
    if action in ("save", "edit"):
        body = cmd.get("body", "")
        if (
            not isinstance(body, str)
            or not 1 <= len(body.strip()) <= 240
            or re.search(PRIVATE, body)
        ):
            raise HTTPException(422)
        names = java.get("catalog/models").raise_for_status().json()
        scope = cmd.get("scope", classify(body, names))
        context = cmd.get("scene", scene(body))
        strength = cmd.get(
            "strength",
            "hard"
            if attribute(body) == "入耳限制" and re.search(legacy.DENY, body)
            else "soft",
        )
        if (
            not isinstance(scope, str)
            or scope
            not in {
                "",
                "个人画像",
                *DEPARTMENTS,
                *(n["category"] for n in names),
            }
            or strength not in ("soft", "hard", "experience")
        ):
            raise HTTPException(422)
        if (
            not isinstance(context, str)
            or len(context) > 24
            or re.search(PRIVATE, context)
        ):
            raise HTTPException(422)
        if cmd.get("expires_at") is not None and not isinstance(cmd["expires_at"], str):
            raise HTTPException(422)
        body, context = body.strip(), context.strip()
        if (
            action == "edit"
            and c.execute(
                "SELECT 1 FROM preference WHERE uid=%s AND scope=%s AND scene=%s AND attribute=%s",
                (
                    uid,
                    scope,
                    context,
                    body if strength == "experience" else attribute(body),
                ),
            ).fetchone()
        ):
            raise HTTPException(409)
        put(
            c,
            uid,
            body,
            scope,
            context,
            strength,
            legacy.expiry(cmd.get("expires_at")),
        )
    if action:
        invalidate(c, uid)
    return c.execute(
        """SELECT a.id,body,scope,scene,attribute,strength,status,manual,previous,version,expires_at,
        coalesce(expires_at<=now(),false) AS expired,
        coalesce((SELECT jsonb_agg(jsonb_build_object('sid',sid,'quote',quote)) FROM memory_source WHERE atom=a.id),'[]') AS sources
        FROM preference a WHERE uid=%s ORDER BY changed DESC,id DESC""",
        (uid,),
    ).fetchall()
