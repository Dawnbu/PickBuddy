import re

from buddy.shopping import catalog as local
from buddy.shopping.requirements import outside_catalog
from buddy.shopping.tools import cards

MARKER = re.compile(
    r"(?<![A-Za-z0-9])(?:[PRO]demo\d+-[a-z]+-\d+-s\d+(?:-[qr]\d+)?|[OR]\d+|P(?:A2?|B|C))(?![A-Za-z0-9])"
)
REAL_MARKER = re.compile(r"Preal01-[a-z0-9-]+|Rkb[0-9]+")


def has_condition(reason):
    condition = re.sub(
        r"[\s，。！？!?,.]+|我|想|打算|决定|暂缓|先不买了?|再等等|暂时不买了?|以后再说|再看看|暂时",
        "",
        reason,
    )
    return bool(re.search(r"[\w]", condition)) and condition not in {
        "无",
        "没有",
        "未知",
        "待定",
        "不确定",
    }


def decision_hint(r, suggestion):
    """Optional prefill only. Never accept model-authored amounts or notes."""
    delta = r.get("delta", {})
    message = delta.get("text", "").strip()
    if (
        delta.get("kind") not in {"message", "reply", "replace"}
        or not message
        or re.search(
            "如果|假如|要是|是否|要不要|还没决定|还没买|假设|[？?]|吗[。！]?$", message
        )
    ):
        return None
    signs = {
        "bought": r"(?<!不)(?<!不用)(?<!需要)(?<!不必)(?:买了|买下了|入手了|购入了|下单了|已购买|已经购买)",
        "keep": r"继续(?:使)?用|接着用|先用原来",
        "defer": r"暂缓|等到|等降价|再等等|等.*再买|先不买",
        "abandon": r"放弃|决定不买|不打算买",
        "unneeded": r"不用买|不需要买|无需购买|不必买|不换了|不买了",
    }
    candidates = [k for k, pattern in signs.items() if re.search(pattern, message)]
    if not candidates:
        return None
    proposal = suggestion if isinstance(suggestion, dict) else {}
    outcome = proposal.get("outcome")
    reason = proposal.get("reason")
    outcome = outcome if outcome in candidates else candidates[0]
    if (
        not isinstance(reason, str)
        or not reason.strip()
        or reason not in message
        or len(reason) > 500
    ):
        reason = message[:500]
    if outcome == "defer" and not has_condition(reason):
        reason = ""
    return {"outcome": outcome, "reason": reason}


def finish(r, a):
    if (
        not r["batches"]
        and not outside_catalog(r)
        and not re.search("已解决|不需要买|不用买", r["input"])
        and r.get("previous")
        and r.get("delta", {}).get("changes", {}).keys()
        & {"budget", "member", "no_in_ear"}
    ):
        raise ValueError("修改条件后须重新核价")
    # Some providers put citation markers in prose instead of the refs array.
    marker = REAL_MARKER if r.get("catalog", {}).get("batch") == local.REAL else MARKER
    markers = marker.findall(a.text)
    a.refs = list(dict.fromkeys(a.refs + markers))
    if not r["batches"] and a.refs:
        r["evidence"].update(r["cache"])
    if not set(a.refs) <= r["evidence"].keys():
        raise ValueError("引用不存在")
    if r["evidence"] and not a.refs and not r["gaps"]:
        raise ValueError("研究结论缺少依据")
    for card in cards(r):
        if card["in_ear"] is False and re.search(
            re.escape(card["name"].replace("款", ""))
            + r"[^。，；！？]{0,12}(?:为|是|属于|采用)入耳",
            a.text.replace("款", ""),
        ):
            raise ValueError("佩戴属性与已核价表冲突")
    available = [p for p in cards(r) if not p["reason"]]
    if len(available) == 2:
        amount = re.search(
            r"(?:两款|两者|甲乙)(?:实际|到手价)?(?:差价|相差|差)\s*(\d{1,9}(?:\.\d{1,2})?)\s*元",
            a.text,
        )
        if amount and round(float(amount[1]) * 100) != abs(
            available[0]["total"] - available[1]["total"]
        ):
            raise ValueError("差价与已核价表冲突")
    allowed = {p["spec"] for p in available}
    if not set(a.recommend) <= allowed:
        raise ValueError("候选未核价或不符合条件")
    if any(
        not any(r["evidence"][ref]["spec"] == s for ref in a.refs) for s in a.recommend
    ):
        raise ValueError("建议缺少引用")
    difference = None
    if len(allowed) == 2:
        prices = [p["total"] for p in available]
        difference = abs(prices[0] - prices[1])
    return {
        "text": a.text,
        "refs": a.refs,
        "recommend": a.recommend,
        "difference": difference,
    }
