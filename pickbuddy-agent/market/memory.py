"""Adapter used by the shared Memory Agent, scoped to one authorized market run."""

import re

from psycopg.types.json import Jsonb

from buddy.memory import policy, short_term
from buddy.memory.long_term import ALLOW, DENY

from . import memory_index
from . import preferences as prefs
from .consolidation import SAVE, excerpts
from .criteria import budget, specs, topic
from .policy import local_json
from .storage import connect, java


def valid(c, uid, refs):
    if not refs:
        return True
    rows = c.execute(
        "SELECT id,version FROM memory_active WHERE uid=%s AND id=ANY(%s)",
        (uid, [int(k) for k in refs]),
    ).fetchall()
    return {str(x["id"]): x["version"] for x in rows} == {
        str(k): v for k, v in refs.items()
    }


def history(c, r, options):
    uid = r["uid"]
    epoch = prefs.clock(c, uid)
    row = c.execute(
        "SELECT snapshot FROM memory_turn WHERE rid=%s AND uid=%s AND sid=%s AND epoch=%s",
        (r.get("parent_run"), uid, r["sid"], epoch),
    ).fetchone()
    old = row["snapshot"] if row else {}
    if old and not valid(c, uid, old.get("refs")):
        old = {}
    if old and old.get("model") != options.get("model"):
        # A confirmed switch retains the selection, never prior messages or summaries.
        allowed = {
            "category",
            "sub",
            "term",
            "cap",
            "specs",
            "features",
            "scene",
            "brand",
            "models",
            "related",
            "candidates",
            "gift",
            "ignored",
            "no_in_ear",
        }
        old = {k: v for k, v in old.items() if k in allowed}
    return epoch, old


class Conversation:
    def __init__(self, market, request, options, epoch, old):
        self.market = market
        self.options = options
        self.memory_model = market.engine
        if market.engine.startswith("personal:"):
            from .models import system_ready

            self.memory_model = "system" if system_ready() else ""
        self.epoch = epoch
        self.request = request
        self.old = old
        self.forget = None
        self.measured = {}
        self.begin_recall = None
        self.pending = False
        self.msg = msg = request["question"]
        self.gift = bool(re.search(policy.GIFT, msg))
        if old.get("gift") and not re.search(r"自己|本人|我用|我戴|给我买|我想", msg):
            self.gift = True
        self.disabled = bool(
            request["params"].get("ignore_memory") or not options.get("memory", True)
        )
        self.enabled = not (self.disabled or self.gift or market.external)
        self.command = ""
        self.scene = prefs.scene(msg)
        self.parts = (
            excerpts(
                msg,
                request["params"].get("kind", "message"),
                options.get("automatic", False),
            )
            if self.enabled
            else []
        )
        if not market.external:
            if re.search(
                "回顾(?:一下)?(?:本轮|本次|这次|当前)?(?:对话|会话)|这次对话最开始", msg
            ):
                self.command = "recap"
                self.parts = []
            elif re.search(policy.FORGET, msg):
                self.command = "forget"
            elif re.search(policy.RECALL, msg) and not re.search(
                "推荐|帮我选|帮我挑", msg
            ):
                self.command = "recall"
            elif (
                re.match(SAVE, msg) or self.parts and market.clarify
            ) and not re.search("推荐|帮我选|帮我挑", msg):
                self.command = "save"
        if (
            market.external
            or self.gift != old.get("gift", False)
            or bool(old.get("ignored")) != self.disabled
            or (self.scene and old.get("scene") and self.scene != old.get("scene"))
            or (market.cat and market.cat != old.get("category"))
            or request["params"].get("kind") == "replace"
        ):
            self.old = {}
        if not self.command and self.old:
            self.inherit()
        self.scene = self.scene or self.old.get("scene", "")
        # Only explicit, same-session constraints survive across turns. Never persist
        # constraints projected from long-term memory as if the user had typed them.
        self.constraints = {
            "category": market.cat,
            "sub": market.sub,
            "term": market.term,
            "cap": market.cap,
            "specs": list(market.specs),
            "features": list(market.features),
            "scene": self.scene,
            "brand": market.brand,
            "models": market.models,
            "related": list(market.related),
        }
        self.no_in_ear = bool("入耳" in msg and re.search(DENY + "|非入耳", msg))
        if "入耳" not in msg:
            self.no_in_ear = self.old.get("no_in_ear", False)
        self.constraints["no_in_ear"] = self.no_in_ear
        self.avoid = set()

    def inherit(self):
        m, old = self.market, self.old
        if not m.cat:
            m.cat = old.get("category", "")
        if not m.cat:
            return
        m.clarify = False
        if (
            not m.sub
            and not m.models
            and not m.related
            and not re.search("不限|换个题材|所有品类", self.msg)
        ):
            m.sub, m.term = old.get("sub", ""), old.get("term", "")
            m.related = set(old.get("related", []))
        if not m.cap and not re.search("不限预算|不考虑价格|预算不限", self.msg):
            m.cap = old.get("cap")
        if not m.specs and not re.search("不限尺码|不限规格", self.msg):
            m.specs = set(old.get("specs", []))
        if not m.features:
            m.features = set(old.get("features", []))
        if not m.models and re.search(
            "刚才|上面|这款|那款|它们|这两|第一款|第二款", self.msg
        ):
            last = old.get("candidates", [])
            if last:
                m.models = (
                    last[1:2]
                    if "第二款" in self.msg
                    else last[:1]
                    if "第一款" in self.msg
                    else last
                )
        if not m.brand and "换" not in self.msg and not m.models:
            m.brand = old.get("brand", "")

    def attach(self, r):
        r.update(
            version=self.request["version"],
            delta={"text": self.msg},
            subject="other" if self.gift else "self",
        )
        # Restore full answers only after Java rechecks the authorizations of cited posts.
        turns = self.old.get("pending_history", []) + self.old.get("recent", [])
        ids = [t["rid"] for t in turns[-6:] if t.get("rid")]
        answers = (
            java.post(f"runs/{r['id']}/history", json=ids).raise_for_status().json()
            if ids
            else {}
        )
        for key in ("recent", "pending_history"):
            r[key] = [
                {**t, "回答": answers.get(t.get("rid"), t.get("回答", ""))}
                for t in self.old.get(key, [])
            ]
        r["summary"] = self.old.get("summary", "")
        if self.command == "recap":
            history = [self.old.get("summary", "")] + [
                t["提问"]
                for t in self.old.get("pending_history", [])
                + self.old.get("recent", [])
            ]
            r["memory_command"] = (
                "本次对话中你提到过以下内容。\n" + "\n".join(filter(None, history))
                if any(history)
                else "本次对话还没有可回顾的内容。"
            )
        elif self.enabled:
            r["memory_epoch"] = self.epoch
            if self.command == "recall":
                r["memory_command"] = "recall"
        elif self.command:
            r["memory_command"] = "本次未使用长期记忆，可在个人中心管理。"

    def recall(self, r):
        uid = self.market.uid
        if self.command == "save":
            return (
                [],
                (
                    "将根据这条消息整理长期偏好，请在「我的记忆」中查看。"
                    if self.parts
                    else "未找到可保存的长期偏好。临时条件、金额和敏感信息不会自动记录。"
                ),
                "skip",
            )
        with connect() as c:
            if prefs.clock(c, uid) != self.epoch:
                return [], "记忆已变更，请重新提交。", "skip"
            if self.command == "forget":
                return self.delete_target(c)
            if self.command == "recall":
                return self.details(c)
            scope = self.market.cat
            if not scope or self.market.only_knowledge:
                return [], None, "skip"
            scopes = prefs.scopes(scope)
            rows = c.execute(
                """SELECT id,version,body,scope,attribute,scene,strength FROM memory_active
                 WHERE uid=%s AND scope=ANY(%s) AND (scene='' OR scene=%s OR position(scene in %s)>0)
                 ORDER BY (scene<>'') DESC,array_position(%s::text[],scope),changed DESC,id DESC""",
                (uid, scopes, self.scene, self.msg, scopes),
            ).fetchall()
        selected = self.apply(rows)
        r["memory_used"] = [x["body"] for x in selected]
        return selected, None, "overview"

    def apply(self, rows):
        m = self.market
        selected = []
        used = set()
        for x in rows:
            fact, attr = x["body"], x["attribute"]
            if attr == fact and x["strength"] != "experience":
                attr = prefs.attribute(fact)
            if attr in used or (len(selected) >= 8 and x["strength"] != "hard"):
                continue
            if attr == "预算":
                if m.cap or "不限" in self.msg:
                    continue
                m.cap = budget(fact)
            if attr == "入耳限制":
                if (
                    "入耳" in self.msg
                    or self.constraints["no_in_ear"]
                    or re.search(ALLOW, self.msg)
                ):
                    continue
                if x["strength"] == "hard" and re.search(DENY + "|非入耳", fact):
                    self.no_in_ear = True
            if attr in ("尺码", "床品尺寸"):
                if m.specs or "不限" in self.msg:
                    continue
                m.specs = specs(fact)
            if attr in ("阅读题材", "面料", "纸芯"):
                if (attr == "阅读题材" and (m.sub or m.models or m.related)) or (
                    attr != "阅读题材" and m.features
                ):
                    continue
                if attr == "阅读题材":
                    sub = topic(fact, m.names)[1]
                    if sub:
                        if re.search(DENY, fact):
                            self.avoid.add(sub)
                        else:
                            m.sub = sub
                elif x["strength"] == "hard":
                    for v in re.findall("纯棉|无芯|有芯", fact):
                        if re.search(DENY, fact):
                            self.avoid.add(v)
                        else:
                            m.features.add(v)
            used.add(attr)
            selected.append(x)
        m.preference = " ".join(x["body"] for x in selected)
        return selected

    def details(self, c):
        uid = self.market.uid
        # First read small topic summaries. Detail and source text stay out of model selection.
        rows = c.execute(
            """SELECT scope,items FROM memory_overview WHERE uid=%s
                AND (%s='' OR scope=ANY(%s)) ORDER BY scope""",
            (uid, self.market.cat, prefs.scopes(self.market.cat)),
        ).fetchall()
        rows = [
            {**item, "scope": group["scope"]}
            for group in rows
            for item in group["items"]
        ]
        msg = self.msg
        hits = [
            x
            for x in rows
            if x["attribute"] in msg or (x["attribute"] == "入耳限制" and "入耳" in msg)
        ]
        if not hits and re.search(
            "我的记忆|我的偏好|记住了什么|记得什么|偏好|记住了哪些", msg
        ):
            hits = rows
        if not hits and rows:
            scores = memory_index.rank(msg, [x["id"] for x in rows])
            choices = sorted(rows, key=lambda x: -scores.get(x["id"], 0))[:40]
            if self.memory_model and self.begin_recall:
                self.begin_recall()
            choice = local_json(
                self.memory_model,
                '从摘要选相关记录，返回 JSON {"ids":[整数编号]}，无关时返回空数组。',
                {"问题": msg, "摘要": choices},
                measured=self.measured,
            )
            ids = choice.get("ids")
            hits = (
                [x for x in choices if x["id"] in ids]
                if isinstance(ids, list)
                else [
                    x
                    for x in choices
                    if scores.get(x["id"], 0) >= 0.2
                    or (x["scope"] and x["scope"] in msg)
                ]
            )
        selected = hits[:4]
        if not selected:
            return [], "没有找到可核实的相关记忆。", "abstract"
        details = c.execute(
            """SELECT id,body,(SELECT quote FROM memory_source WHERE atom=a.id ORDER BY rid LIMIT 1) AS quote
            FROM memory_active a WHERE uid=%s AND id=ANY(%s)""",
            (uid, [x["id"] for x in selected]),
        ).fetchall()
        text = "\n".join(
            x["body"]
            + ("。当时的原话是「" + x["quote"] + "」" if x["quote"] else "（手动记录）")
            for x in details
        )
        return selected, text or "记忆已更新，请重试。", "detail"

    def delete_target(self, c):
        rows = c.execute(
            "SELECT id,version,body FROM preference WHERE uid=%s", (self.market.uid,)
        ).fetchall()
        query = re.sub(policy.FORGET, "", self.msg).strip(" 「」“”。！")
        matches = [
            x
            for x in rows
            if x["body"] == query
            or (
                query in ("这条", "这条记忆", "这个偏好", "这条偏好")
                and str(x["id"]) in self.old.get("last_refs", {})
            )
        ]
        if len(matches) == 1:
            self.forget = matches[0]
            return [], "已删除这条记忆。历史对话可单独管理。", "detail"
        return [], "请提供要忘记的完整原话，或在个人中心选择具体记录。", "abstract"

    def save(self, c, r, state):
        uid = self.market.uid
        if prefs.clock(c, uid, True) != self.epoch or not valid(
            c, uid, {**self.old.get("refs", {}), **r.get("memory_refs", {})}
        ):
            return False
        if state != "Completed" or self.market.external:
            return True
        if self.forget:
            prefs.manage(c, uid, {"action": "remove", **self.forget})
            return True
        refs = {str(k): v for k, v in r.get("memory_refs", {}).items()}
        snap = {
            "model": self.market.engine,
            "memory_model": self.memory_model,
            "learn": bool(self.parts),
            "automatic": self.options.get("automatic", False),
            "refs": {**self.old.get("refs", {}), **refs},
            "last_refs": refs,
            "ignored": self.disabled,
            "gift": self.gift,
        }
        if self.command == "recap":
            snap = {**self.old, **snap}
        elif not self.command:
            models = [p["model"] for p in self.market.products]
            recent, pending = short_term.window(
                self.old.get("recent", [])
                + [{"提问": self.msg, "rid": r["id"], "候选": models}],
                self.old.get("pending_history", []),
            )
            snap.update(
                self.constraints,
                recent=recent,
                summary=r.get("summary", ""),
                summary_mode=self.old.get("summary_mode"),
                pending_history=pending,
                candidates=models,
            )
        else:
            snap["category"] = self.market.cat
        if re.search(prefs.PRIVATE, self.msg):
            return True
        self.pending = bool(self.parts or len(snap.get("pending_history", [])) >= 3)
        c.execute(
            """INSERT INTO memory_turn(rid,uid,sid,epoch,snapshot,processed)
                  VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
            (
                r["id"],
                uid,
                self.request["sid"],
                self.epoch,
                Jsonb(snap),
                not self.pending,
            ),
        )
        return True
