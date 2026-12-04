import re

from pydantic import BaseModel, ConfigDict, Field

from buddy.shopping import catalog as local


class Needs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    budget: int | None = Field(None, ge=0, le=10000000)
    member: bool | None = None
    no_in_ear: bool | None = None
    scene: str | None = Field(None, max_length=120)
    wearer: str | None = Field(None, max_length=50)
    deadline: str | None = Field(None, max_length=60)
    owned: str | None = Field(None, max_length=100)
    priority: str | None = Field(None, max_length=120)
    flexible: str | None = Field(None, max_length=120)
    required: str | None = Field(None, max_length=120)


def initial(old, scenario):
    if old and any("kb" in x for x in old["evidence"].values()):
        old = dict(old, result=None, cache={}, evidence={})
    return {
        "scenario": scenario,
        "needs": dict(old["needs"]) if old else Needs().model_dump(),
        "pending_needs": dict(old.get("pending_needs", {})) if old else {},
        "sources": dict(old.get("sources", {})) if old else {},
        "previous": (old["input"][-500:] + " " + str(old.get("result") or "")[:500])
        if old
        else "",
        "cache": {**old.get("cache", {}), **old["evidence"]}
        if old and scenario == old["scenario"]
        else {},
        "mode": None,
    }


LABELS = {
    "budget": "预算",
    "member": "会员",
    "no_in_ear": "排除入耳式",
    "scene": "用途",
    "wearer": "使用者",
    "deadline": "期限",
    "owned": "已有物品",
    "priority": "优先考虑",
    "flexible": "可让步",
    "required": "其他硬条件",
}


def outside_catalog(r):
    if r.get("catalog"):
        return r["catalog"]["unsupported"]
    text = r["input"]
    return not re.search("耳机|耳麦|耳塞|入耳|头戴", text) and bool(
        re.search(
            r"(?:买|换|选|挑|推荐|对比|比较).{0,12}(?:电饭煲|冰箱|空调|洗衣机|电视|手机|平板|笔记本电脑|相机|键盘|鼠标|音箱|运动鞋)",
            text,
        )
    )


def title(message):
    category = local.category_of(message)
    for key in ("通勤", "户外", "久戴", "通话", "降噪", "开会", "游戏", "运动", "眼镜"):
        if key in message:
            return key + category + "选购"
    return category + "选购" if category else "新的选购"


def describe(changes):
    def value(k, v):
        if v is None:
            return "移除"
        if isinstance(v, bool):
            return "是" if v else "否"
        return str(v) + (" 元" if k == "budget" else "")

    return "修改需求，" + "，".join(
        LABELS[k] + "：" + value(k, v) for k, v in changes.items()
    )


def explicit(message):
    changes = {}
    prices = re.findall(
        r"(?:预算(?:降到|改为|调整为|是|降至|改成|改到|为|上限|提高到)?|最多(?:只能)?花|不超过)\s*[¥￥]?\s*(\d{1,8})(?![\d.]|\s*(?:[a-zA-Z]|毫米|厘米|英寸|克|斤|寸|小时))",
        message,
    )
    if not prices:
        prices = re.findall(
            r"(?<![\d.])(\d{2,7})\s*元\s*(?:以内|以下|左右|预算|内)", message
        )
    if prices and int(prices[-1]) <= 10000000:
        changes["budget"] = int(prices[-1])
    elif re.search("不限预算|预算不限|取消预算|去掉预算", message):
        changes["budget"] = None
    if re.search("(?:不要|不接受|不能接受|拒绝|不想要|排除|非)入耳", message):
        changes["no_in_ear"] = True
    elif re.search(
        "可以接受入耳|也能接受入耳|入耳式也行|试.{0,4}入耳|入耳式?(?:耳机)?也?(?:可以|能接受)|以后.{0,5}接受入耳",
        message,
    ):
        changes["no_in_ear"] = False
    if re.search(
        "不开会员|不想开会员|没有会员|非会员|无会员|不办会员|不使用会员", message
    ):
        changes["member"] = False
    elif re.search(
        r"(?:已有|已经是|我是|我有|具备|开通了|已开通)\s*(?:[Bb乙]\s*平台的?)?\s*会员",
        message,
    ):
        changes["member"] = True
    scenes = [
        x
        for x in (
            "地铁通勤",
            "户外开会",
            "户外通话",
            "室内开会",
            "运动健身",
            "长时间佩戴",
        )
        if x in message
    ]
    if scenes:
        changes["scene"] = "、".join(scenes)
    elif "通勤" in message:
        changes["scene"] = "通勤"
    if "戴眼镜" in message:
        changes["wearer"] = "戴眼镜"
    return changes


def apply_input(r, msg):
    changes = msg.changes if msg.kind == "edit_needs" else explicit(msg.text)
    if msg.kind == "edit_needs" and all(
        r["needs"].get(k) == v and k not in r["pending_needs"]
        for k, v in changes.items()
    ):
        raise EmptyEdit()
    r["delta"] = {"kind": msg.kind, "text": msg.text, "changes": changes}
    r["locked"] = msg.kind == "edit_needs"
    if choices := r.get("catalog", {}).get("choices"):
        question = "你指的是哪一款？" + "、".join(choices)
        r["tasks"]["root"]["pending"] = (
            {"action": "FINISH", "text": "还不能确定具体型号，暂不引用口碑或推荐。"}
            if r.get("skipped")
            else {"action": "ASK_USER", "text": question}
        )
    for k, v in changes.items():
        r["needs"][k] = v
        r["sources"][k] = {
            "version": r["version"],
            "source": "confirmed" if r["locked"] else "explicit",
        }
        r["pending_needs"].pop(k, None)
    if msg.kind == "skip":
        r["pending_needs"]["skipped"] = r["skipped"]
    if {"scene", "wearer"} & changes.keys():
        r["cache"] = {}
    if {"budget", "member", "no_in_ear"} & changes.keys():
        r["cache"] = {k: v for k, v in r["cache"].items() if k.startswith("R")}


class EmptyEdit(Exception):
    pass


def merge_needs(r, changes):
    n = r["needs"]
    if "delta" not in r:
        n.update(explicit(r["input"]))
        return
    if r["locked"]:
        return
    text = r["delta"]["text"]
    updated = Needs.model_validate(changes, strict=True).model_dump(exclude_unset=True)
    for k, v in updated.items():
        if (
            (
                k in {"scene", "wearer"}
                and n.get(k)
                and not re.search("改成|改为|换成|调整为", text)
            )
            or k in r["delta"]["changes"]
            or v is None
            or v == ""
            or v == n.get(k)
        ):
            continue
        if isinstance(v, str) and v in text and k != "required":
            n[k] = v
            r["sources"][k] = {"version": r["version"], "source": "explicit"}
            r["pending_needs"].pop(k, None)
        elif not r.get("skipped"):
            r["pending_needs"][k] = v
