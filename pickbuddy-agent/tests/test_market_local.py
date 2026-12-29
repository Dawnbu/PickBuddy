"""Fast tests. No credential or outbound API needed."""

import pytest


@pytest.fixture
def market(monkeypatch):
    monkeypatch.setenv("PB_INTERNAL", "test-service-credential")
    from market import research

    return research


def test_price_parse_and_category(market):
    assert market.budget("想买 800 元以内的耳机") == 80000
    assert market.budget("预算 2300") == 230000
    assert market.budget("iPhone 16") is None
    assert market.category("想买扫拖机器人") == "扫地机"


def test_excerpts_are_verbatim(market):
    from market.search import excerpt

    original = "普通段落" * 300 + "耳机试听" + "普通段落" * 105
    content, start = excerpt(original, "耳机试听")
    assert "耳机试听" in content
    assert original[start : start + len(content)] == content


def test_only_explicit_memory(market):
    assert market.memory_candidate("记住我喜欢通勤降噪", False) == "我喜欢通勤降噪"
    for question in [
        "想买耳机",
        "不要记住我的预算",
        "记住我的密码",
        "记住 https://example.invalid",
    ]:
        assert market.memory_candidate(question, False) is None
    assert market.memory_candidate("记住我喜欢轻量设备", True) is None


def test_rank_never_accepts_made_up_ids(market, monkeypatch):
    import httpx

    monkeypatch.setenv("PB_MODELS", "sandbox")

    def post(self, url, **kw):
        assert url.startswith("http://127.0.0.1:")
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"choices": [{"message": {"content": "[1,99999]"}}]},
        )

    monkeypatch.setattr(httpx.Client, "post", post)
    items = [dict(id=i, model="demo", description="x", total=500) for i in [1, 2]]
    result, state = market.rerank("sandbox", "通勤", items)
    assert result == items and state["degraded"]


def test_replay_rejects_write_tool(market):
    from market.policy import replay

    data = [dict(kind="tool_result", role=market.PRODUCT, tool="pay_order")]
    assert not replay(data)["passed"]


def test_external_question_never_asks_catalog(market, monkeypatch):
    def forbidden(*a, **kw):
        pytest.fail("unexpected call")

    monkeypatch.setattr(market.java, "get", forbidden)
    m = market.Market(
        dict(uid=1, question="爬虫 https://example.invalid", params={}, recent=[]), ""
    )
    assert not m.external and not m.candidates


def test_everyday_specs_and_budget(market):
    assert market.budget("纸巾9.90元以内") == 990
    assert market.budget("200×230cm冬被") is None
    assert market.specs("200 * 230 cm 6斤") == {"200x230", "6斤"}
    assert market.specs("XL码") == market.specs("白色·XL") == {"xl"}
    assert market.specs("L码") != market.specs("XL码")
    assert market.specs("4层140g×10卷") == {"4层", "140g", "10卷"}


def test_specific_topic_before_department():
    from market.criteria import topic

    topics = [
        {"category": "图书", "subcategory": "科幻小说", "topicTerms": "科幻"},
        {
            "category": "纸品湿巾",
            "categoryTerms": "生活用品",
            "subcategory": "卷筒卫生纸",
            "topicTerms": "卷纸 厕纸",
        },
    ]
    assert topic("50元内的科幻图书", topics)[:2] == ("图书", "科幻小说")
    assert topic("生活用品 厕纸", topics)[:2] == ("纸品湿巾", "卷筒卫生纸")

    topics.append({"category": "纸品湿巾", "subcategory": "湿巾"})
    assert topic("我想买纸品湿巾", topics)[:2] == ("纸品湿巾", "")
    assert topic("纸品湿巾里的湿巾", topics)[:2] == ("纸品湿巾", "湿巾")


def test_summary_only_keeps_real_evidence(market, monkeypatch):
    from market import consolidation as c

    turns = [
        {"提问": "预算40元", "回答": "价格 ¥34", "候选": ["三体"]},
        {"提问": "只看小说"},
    ]
    monkeypatch.setattr(
        c, "local_json", lambda *a: {"keep": [0, 42], "summary": "虚构价格"}
    )
    assert c.compress("通勤", turns, "test") == (
        "通勤；预算40元 → 三体；只看小说",
        "extractive",
    )
    monkeypatch.setattr(c, "local_json", lambda *a: {"keep": [1]})
    assert c.compress("通勤", turns, "test") == ("预算40元 → 三体；只看小说", "model")


def test_only_own_stable_excerpts(market):
    from market.consolidation import excerpts

    assert excerpts("我平时戴眼镜", "message", True) == ["我平时戴眼镜"]
    for text in (
        "我朋友喜欢科幻小说",
        "不需要你记住，我一直戴眼镜",
        "这次，请记住我喜欢跑步",
        "我平时喜欢的预算是500元",
    ):
        assert not excerpts(text, "message", True)
