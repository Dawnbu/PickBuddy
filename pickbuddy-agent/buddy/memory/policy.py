import json
import re

from sqlalchemy import text

from buddy.memory import long_term as mem

FORGET = r"^(?:请|帮我|请帮我)?(?:忘掉|忘记|删除|清除)"
RECALL = r"以前为什么|上回|上次.{0,18}(?:哪|怎么|什么)|当时.{0,10}怎么说|记得|记住了(?:我(?:的)?)?(?:哪些|什么)|我的(?:哪些|什么)?(?:记忆|偏好)|回忆|之前我"
TEMP = r"这次|这回|本次|暂时|今天|目前|如果|假如|是否|[?？]|吗$"
STABLE = r"请记住|记一下|记住|一直|以后|长期|平时|通常|一向|日常|从来|向来|总是|习惯|每次|都不|从不|经常"
GIFT = r"代购|送礼|送给|给(?:我[的家]?)?(?:爸|妈|父|母|家人|奶奶|爷爷|孩子|朋友|同事|女友|男友|老婆|老公|别人|他|她|弟|妹|姐|哥)|帮(?!我).{1,6}(?:买|挑|选)|送(?:爸|妈|朋友|同事|家人)|给[一-龥]{1,5}(?:当礼物|作为礼物)|(?:他|她|爸爸|妈妈)(?:用|戴|喜欢|想要)"
SELF = r"自己|本人|给我|帮我|我(?:要|买|想|用|戴|平时|一直|以后|通常|不|的|通勤|习惯|选|需要)"


def prepare(c, uid, r, old, msg):
    state = mem.settings(c, uid)
    prev = dict(old or {})
    message = msg.text
    wearer = str(msg.changes.get("wearer") or "")
    other = bool(re.search(GIFT, message) or re.search("父|母|爸|妈|他人|朋友", wearer))
    subject = (
        "other"
        if other
        else "self"
        if re.search(SELF, message) or "我" in wearer
        else prev.get("subject", "unknown")
    )
    ignore = (
        msg.ignore_memory
        if msg.ignore_memory is not None
        else prev.get("ignore_memory", False)
    )
    changed = prev.get("subject", "unknown") != subject and (
        subject == "other" or prev.get("subject") == "other"
    )
    had = bool(prev.get("memory_used") or prev.get("memory_command"))
    reuse = bool(
        had
        and not changed
        and prev.get("catalog", {}).get("category")
        == r.get("catalog", {}).get("category")
        and not ignore
        and not prev.get("memory_command")
        and state
        and state.enabled
        and re.search("刚才|上面两款|这两款|刚刚", message)
        and not re.search("修改|改成|改为|预算|换成|通勤|入耳|给|忽略", message)
        and valid(c, uid, prev)
    )
    if reuse:
        r.update(
            memory_epoch=state.epoch,
            memory_used=prev["memory_used"],
            memory_refs=prev["memory_refs"],
            subject=subject,
            ignore_memory=False,
            memory_ready=True,
        )
        return
    if msg.reply_to and (changed or ignore):
        for key in (
            "recent",
            "pending_history",
            "summary",
            "history_docs",
            "history_refs",
            "dialogue",
        ):
            r.pop(key, None)
    if had or changed:
        r.update(previous="", pending_needs={}, cache={})
        if msg.reply_to:
            r["tasks"]["root"]["observations"] = []
            if changed:
                r["input"] = r["tasks"]["root"]["goal"] = message
        for k in r["needs"]:
            if changed or r["sources"].get(k, {}).get("source") == "memory":
                r["needs"][k] = None
                r["sources"].pop(k, None)
    for k in (
        "memory_used",
        "memory_command",
        "memory_ready",
        "memory_epoch",
        "memory_refs",
        "memory_candidates",
    ):
        r.pop(k, None)
    r.update(subject=subject, ignore_memory=ignore)
    if not state or not state.enabled or ignore or subject == "other":
        if (
            re.search(FORGET + "|" + RECALL + "|^(?:请|帮我)?记住", message)
            and subject != "other"
        ):
            r["memory_command"] = "本次未使用长期记忆。可在个人中心查看或管理记忆。"
        return
    r["memory_epoch"] = state.epoch
    if re.search(FORGET, message) and not re.search(
        r"别忘|[?？]|如果|能否|可以吗|以外|之外|除了", message
    ):
        # A destructive command must identify exactly one owned fact without model interpretation.
        state = mem.settings(c, uid, True)
        matches = [
            x
            for x in c.execute(
                text("SELECT id,fact,category FROM memory_atoms WHERE owner_id=:u"),
                {"u": uid},
            ).mappings()
            if (len(x.fact) > 1 and x.fact in message)
            or (
                x.id in prev.get("memory_refs", {})
                and re.fullmatch(
                    FORGET + r"(?:这条|这个)(?:偏好|记忆)?[。！]?", message
                )
            )
        ]
        if len(matches) == 1 and state.enabled:
            c.execute(
                text("DELETE FROM memory_atoms WHERE id=:id"), {"id": matches[0].id}
            )
            mem.rebuild(c, uid, [matches[0].category], True)
            r["memory_epoch"] = state.epoch + 1
            r["memory_command"] = "已删除这条记忆。历史对话仍可单独管理。"
        else:
            r["memory_command"] = (
                "未能唯一确定要删除的记忆。请在个人中心的「我的记忆」中选择。"
            )
    elif re.search(RECALL, message) and not re.search("推荐|帮我选|帮我挑", message):
        r["memory_command"] = "recall"
    elif re.match(r"^(请|帮我)?记住", message) and not re.search(
        "推荐|帮我选|帮我挑", message
    ):
        r["memory_command"] = "会根据这条消息整理长期偏好，可在「我的记忆」中查看结果。"


def valid(c, uid, r):
    if "memory_epoch" not in r:
        return True
    state = (
        c.execute(
            text("SELECT * FROM memory_settings WHERE owner_id=:u FOR SHARE"),
            {"u": uid},
        )
        .mappings()
        .first()
    )
    if not state or not state.enabled or state.epoch != r["memory_epoch"]:
        return False
    refs = {**r.get("history_refs", {}), **r.get("memory_refs", {})}
    if not refs:
        return True
    items = c.execute(
        text("""SELECT id,version FROM memory_atoms WHERE owner_id=:u AND id=ANY(:ids)
        AND status='active' AND (expires_at IS NULL OR expires_at>now())"""),
        {"u": uid, "ids": list(refs)},
    )
    return dict(items.all()) == refs


def candidates(r):
    message = r["delta"]["text"]
    if r["delta"]["kind"] not in ("message", "reply", "replace", "edit") or re.search(
        FORGET + "|" + RECALL, message
    ):
        return []
    spans = []
    for match in re.finditer(r"[^，。！？,;；\n]+[？?]?", message):
        part = match.group().strip()
        if len(part) > 120 or re.search(
            TEMP + "|" + GIFT + "|会员|库存|预算|价格|实付|\\d+元|订单|密码|密钥", part
        ):
            continue
        marked = any(
            isinstance(q, str) and q and q in part
            for q in r.get("memory_candidates", [])
        )
        if re.search(STABLE, part) or (
            marked and re.search("我|偏好|喜欢|戴过|用过", part)
        ):
            spans.append([message.index(part, match.start()), len(part)])
    return spans[:6]


def enqueue(c, r):
    if "memory_epoch" not in r or not (spans := candidates(r)):
        return
    c.execute(
        text("""INSERT INTO memory_jobs(message_id,owner_id,epoch,spans)
        SELECT m.id,s.owner_id,:epoch,CAST(:spans AS jsonb) FROM messages m JOIN sessions s ON s.id=m.sid
        WHERE m.rid=:rid AND m.version=:v AND m.kind IN ('message','reply','replace','edit')
        ON CONFLICT DO NOTHING"""),
        {
            "rid": r["id"],
            "v": r["version"],
            "epoch": r["memory_epoch"],
            "spans": json.dumps(spans),
        },
    )
