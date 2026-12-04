"""Shared interpretation of catalog terms in queries and personal preferences."""

import re


def category(text):
    for name, aliases in {
        "耳机": "耳机|降噪|airpods|头戴|耳塞",
        "手机": "手机|iphone|galaxy s",
        "相机": "相机|单反|微单|摄影|拍照机身",
        "扫地机": "扫地|扫拖|机器人",
        "键盘": "键盘|机械轴",
        "平板": "平板|ipad",
    }.items():
        if re.search(aliases, text, re.IGNORECASE):
            return name
    return ""


def topic(text, names):
    """Prefer specific catalog terms, e.g. 科幻小说 over 小说."""
    text = re.sub("(双人|单人)被(?![套芯])", "被子", text.casefold())
    matches = []
    for p in names:
        cat, sub = p["category"], p.get("subcategory", "")
        for term in [cat, *(p.get("categoryTerms") or "").split()]:
            if term.casefold() in text:
                matches.append((False, len(term), cat, "", term))
        if sub:
            # “纸品湿巾” names the whole department. Only narrow it on a separate topic.
            detail = text.replace(cat.casefold(), "")
            for term in [sub, *(p.get("topicTerms") or "").split()]:
                if term.casefold() in detail:
                    matches.append((True, len(term), cat, sub, term))
    if matches:
        _, _, cat, sub, term = max(matches)
        return cat, sub, term
    return category(text) or ("图书" if "书" in text else ""), "", ""


def budget(text):
    from decimal import Decimal

    nums = re.findall(
        r"(?:预算|不超过|最多|低于|上限)\s*[¥￥]?\s*(\d{1,6}(?:\.\d{1,2})?)|(?<![a-zA-Z0-9.])(\d{1,6}(?:\.\d{1,2})?)\s*(?:元|块|以下|以内|左右)",
        text,
    )
    return int(Decimal("".join(nums[-1])) * 100) if nums else None


def specs(text):
    text = re.sub(r"\s+", "", text.lower()).replace("×", "x").replace("*", "x")
    return set(
        re.findall(
            r"\d{2,3}x\d{2,3}|\d+(?:\.\d+)?(?:斤|kg|g|卷|抽|包|码|层|片|ml)|(?<![a-z])(?:xxl|xl|l|m|s)(?=码|$|·)",
            text,
        )
    )
