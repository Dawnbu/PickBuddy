from buddy.shopping import domain as shopping
from tests.support import action

CASES = {
    "耳机": ("羽芽 1", 800, "室内通话 街边通话"),
    "手机": ("青禾 1", 3000, "白天抓拍 夜景抓拍"),
    "笔记本": ("云笺 13", 6000, "课堂续航 移动剪辑"),
    "平板": ("小舟 8", 2000, "近距离阅读 远距离网课"),
    "相机": ("拾景 C1", 8000, "窗边人像 运动追焦"),
    "扫地机器人": ("圆豆 1", 2500, "低门槛 双层门槛"),
}


async def agent(system, ctx):
    obs = ctx["已执行"]
    if shopping.ROOT in system:
        if not obs:
            return action(
                "DELEGATE", jobs={shopping.PRODUCT: "核价", shopping.REVIEW: "核实体验"}
            )
        eligible = [x for x in ctx["已核价"] if x["筛选"] == "符合"]
        if not eligible:
            return action(text="预算内没有匹配的商品")
        spec = eligible[0]["规格"]
        refs = [
            x["id"]
            for x in ctx["已有证据"]
            if x["spec"] == spec and ("total" in x or "excerpt" in x)
        ]
        return action(
            text="建议比较到手价及使用场景 " + refs[0], refs=refs, recommend=[spec]
        )
    if shopping.PRODUCT in system:
        if not obs:
            return action("CALL_TOOL", tool="search_products")
        if len(obs) == 1 and obs[0]["result"]:
            return action(
                "CALL_TOOL",
                tool="calculate_offers",
                args={"specs": [p["spec"] for p in obs[0]["result"]]},
            )
    elif not obs:
        return action(
            "CALL_TOOL", tool="search_reviews", args={"query": CASES[ctx["品类"]][2]}
        )
    return action(text="查询完成")
