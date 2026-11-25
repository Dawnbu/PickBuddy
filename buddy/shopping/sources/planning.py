"""Build small, domain-bound queries. Raw messages never become search terms."""

import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import parse_qsl, quote_plus, urlencode, urlsplit

PRODUCT = "Product Search"
RESEARCH = "Research Agent"
MALLS = ("淘宝", "京东", "拼多多")
SOCIAL = ("小红书", "知乎")


@dataclass(frozen=True)
class Site:
    host: str
    path: str
    detail: str = ""
    articles: str = ""

    @property
    def hosts(self):
        return (self.host, self.detail or self.host) + (
            (self.articles,) if self.articles else ()
        )


JD_GUIDE = "京东指南"
SITES = {
    JD_GUIDE: Site("dir.jd.com", "/search?q={}"),
    "兰蔻": Site("www.lancome.com.cn", "/search?q={}"),
    "雅诗兰黛": Site("www.esteelauder.com.cn", "/search?search={}"),
    "淘宝": Site("s.taobao.com", "/search?q={}", "item.taobao.com"),
    "京东": Site("search.jd.com", "/Search?keyword={}", "item.jd.com"),
    "拼多多": Site("mobile.yangkeduo.com", "/search_result.html?search_key={}"),
    "小红书": Site("www.xiaohongshu.com", "/search_result?keyword={}"),
    "知乎": Site(
        "www.zhihu.com", "/search?type=content&q={}", articles="zhuanlan.zhihu.com"
    ),
    "Apple": Site("www.apple.com.cn", "/cn/search/{}"),
    "联想": Site("psref.lenovo.com", "/Search?kw={}"),
    "Intel": Site("www.intel.com", "/content/www/us/en/search.html?ws=text#q={}"),
    "NVIDIA": Site("www.nvidia.com", "/en-us/geforce/laptops/40-series/"),
    "Adobe": Site(
        "helpx.adobe.com",
        "/premiere/desktop/get-started/technical-requirements/adobe-premiere-26x-technical-requirements.html",
    ),
    "索尼": Site("www.sony.com.cn", "/search.html?keyword={}"),
    "小米": Site("www.mi.com", "/search?keyword={}"),
    "RTINGS": Site("www.rtings.com", "/search?q={}"),
    "Notebookcheck": Site("www.notebookcheck.net", "/Search.8222.0.html?q={}"),
    "The Ordinary": Site("theordinary.com", "/en-us/search?q={}"),
    "CosIng": Site("ec.europa.eu", "/growth/tools-databases/cosing/"),
}
CATEGORIES = {
    "笔记本": r"笔记本|轻薄本|游戏本|MacBook|ThinkPad|拯救者|RTX|酷睿|剪辑本",
    "手机": r"手机|iPhone|红米|Mate\s*\d|Galaxy S",
    "平板": r"平板|iPad",
    "耳机": r"耳机|AirPods|W[HF]-1000",
    "相机": r"相机|微单|单反|摄影机",
    "扫地机器人": r"扫地机|扫拖|洗地机",
    "护肤品": r"护肤|精华|面霜|烟酰胺|成分|配方|乳液|洁面",
}
TOPICS = {
    "通话": r"通话|打电话|麦克风|风噪",
    "户外": r"室外|户外|风噪",
    "佩戴": r"眼镜|夹头|佩戴|久戴",
    "续航": r"续航|电量",
    "散热": r"散热|发热|温度",
    "噪音": r"噪音|噪声|风扇",
    "剪辑": r"剪辑|Premiere|PR\b",
    "显存": r"显存|显卡|GPU",
    "处理器": r"CPU|处理器|酷睿",
    "成分": r"成分|烟酰胺|配方",
    "录像": r"录像|拍摄|帧率",
    "越障": r"门槛|越障",
    "兼容": r"兼容|触控笔|配件",
    "拍照": r"拍照|焦段|镜头",
    "屏幕": r"屏幕|亮度",
}
BRANDS = [
    "苹果",
    "华为",
    "小米",
    "联想",
    "索尼",
    "三星",
    "戴尔",
    "惠普",
    "佳能",
    "尼康",
    "石头",
    "科沃斯",
    "追觅",
    "理肤泉",
    "修丽可",
    "兰蔻",
    "雅诗兰黛",
    "欧莱雅",
    "红米",
    "拯救者",
    "小黑瓶",
    "小棕瓶",
    "烟酰胺",
    "玻尿酸",
    "视黄醇",
    "维生素C",
    "雅漾",
]
MODEL = re.compile(
    r"(?<![a-z0-9@])(?:the ordinary|(?:iphone|ipad|airpods|macbook|thinkpad|galaxy|mate|rtx|redmi|ryzen|intel|amd|sony|premiere|lenovo|dell|apple|xiaomi)(?:\s*(?:pro|max|mini|plus|air|ultra|ti|laptop|[a-z]{0,3}\d{1,4}[a-z]{0,3})){0,4}|[a-z]{1,6}[-]?\d{1,5}[a-z\d-]{0,7}|\d{1,4}\s*(?:GB|TB|G\b|T\b|ml|代|英寸|寸|K\b)|国行|美版|港版|全新|套机|单机身|Pro Max|Pro|Plus|Ultra|Max|\d{1,3}(?=\s*(?:代|Pro|Max|Ultra|Plus)))"
)
VARIANT = re.compile(
    r"\d+\s*(?:GB|TB|G|T|ml|K)|国行|全新|Pro|Plus|Max|Ultra", re.IGNORECASE
)
URL = re.compile(r"https?://[^\s，。？！]+")


def norm(s):
    return re.sub(r"[\s\-＋+]", "", unicodedata.normalize("NFKC", s)).lower()


# Additional hosts are accepted only as index links. Never crawl them.
INDEX = {
    "京东": ("www.jd.com", "dir.jd.com", "item.m.jd.com"),
    "淘宝": ("www.taobao.com",),
}


def safe_url(raw, name, *, indexed=False):
    try:
        u = urlsplit(raw)
        if (
            u.scheme != "https"
            or u.netloc
            not in SITES[name].hosts + (INDEX.get(name, ()) if indexed else ())
            or not u.path.startswith("/")
            or re.search(r"[\s\\\x00-\x1f]", raw)
        ):
            return ""
        args = {
            k: v
            for k, v in parse_qsl(u.query)
            if k in {"id", "goods_id", "sku", "skuId"} and v.isdigit() and len(v) <= 24
        }
        order = ("id", "goods_id", "sku", "skuId")
        return u._replace(
            query=urlencode([(k, args[k]) for k in order if k in args]), fragment=""
        ).geturl()
    except ValueError:
        return ""


DETAILS = {
    JD_GUIDE: r"^/(?:guide|comparison|wiki)/[a-zA-Z0-9_-]+",
    "淘宝": r"^/item\.htm\?id=\d+",
    "京东": r"^/\d+\.html",
    "拼多多": r"^/goods\.html\?goods_id=\d+",
    "小红书": r"^/(explore|discovery/item|search_result)/[\da-f]+",
    "知乎": r"^/(question/\d+/answer/|p/)\d+",
}


def detail_url(raw, name):
    url = safe_url(raw, name)
    if not url:
        return ""
    if name == "知乎" and url.startswith("https://zhuanlan.zhihu.com/"):
        return (
            url
            if re.fullmatch(r"/p/\d+", urlsplit(url).path) and not urlsplit(url).query
            else ""
        )
    site = SITES[name]
    path = url.removeprefix("https://" + site.hosts[1])
    return (
        url
        if name not in DETAILS or re.fullmatch(DETAILS[name] + r"(?:&skuId=\d+)?", path)
        else ""
    )


@dataclass(frozen=True)
class Task:
    role: str
    sites: tuple[str, ...]
    category: str
    terms: tuple[str, ...]
    topics: tuple[str, ...] = ()
    direct: str = ""
    budget: int | None = None
    live_only: bool = False
    needs_quote: bool = False

    query: str = ""
    ranking_terms: tuple[
        str, ...
    ] = ()  # Local ranking only. Never append to outbound keywords.

    def keywords(self, name=""):
        if self.query:
            return self.query
        if name == JD_GUIDE:
            return (
                " ".join(t for t in self.terms if not VARIANT.fullmatch(t))[:100]
                or self.category
            )
        if name == "Adobe":
            return "Premiere Pro 技术要求"
        return " ".join((*self.terms, *self.topics) or (self.category,))[:120]

    def entry(self, name):
        if self.direct and detail_url(self.direct, name):
            return self.direct
        site = SITES[name]
        return (
            "https://" + site.host + site.path.format(quote_plus(self.keywords(name)))
        )


def plan(text, platforms=()):
    links = URL.findall(text)
    text = URL.sub("", text)
    targets = [
        (n, url) for link in links for n in SITES if (url := detail_url(link, n))
    ]
    if links and (len(targets) != 1 or len(links) != 1):
        return []
    categories = [c for c, r in CATEGORIES.items() if re.search(r, text, re.IGNORECASE)]
    if len(categories) > 1:
        return []
    category = next(iter(categories), "")
    topics = tuple(t for t, r in TOPICS.items() if re.search(r, text, re.IGNORECASE))[
        :3
    ]
    sku = re.search(r"(?i)(?:京东\s*|SKU[:： ]*)(\d{6,16})(?!\d)", text)
    if sku and re.fullmatch(r"1[3-9]\d{9}", sku[1]) and "sku" not in text.lower():
        return []
    if sku and not links:
        targets = [("京东", f"https://item.jd.com/{sku[1]}.html")]
    direct = targets[0][1] if targets else ""
    clean = re.sub(r"\S+@\S+|\b\d{6,}\b|(?:预算|不超过|以内|元)\s*\d+", "", text)
    clean = re.sub(r"\d{6,}|\d{3,5}\s*(?=元|以内)|[a-zA-Z0-9_-]{18,}", " ", clean)
    terms = tuple(
        dict.fromkeys(
            [
                m[0].strip()
                for m in re.finditer(
                    "|".join(
                        BRANDS + [MODEL.pattern, r"(?<=[米为想果星尼头])\s*\d{1,3}"]
                    ),
                    clean,
                    re.IGNORECASE,
                )
            ]
        )
    )[:10]
    terms = tuple(
        part
        for t in terms
        for part in re.split(r"\s+(?=\d{2,4}\s*(?:GB|TB|ml))", t, flags=re.IGNORECASE)
        if part
    )
    if direct and not terms and not sku and targets[0][0] in MALLS:
        terms = tuple(re.findall(r"\d{5,}", direct)[:1])
    if not direct and all(VARIANT.fullmatch(t) for t in terms):
        if not category:
            return []
        terms = (category, *terms)
    named = {n for n in MALLS + SOCIAL if n in text}
    if targets:
        named.add(targets[0][0])
    selected = set(platforms) or set(SITES)
    if named:
        selected &= named
        # A store constraint applies to the price check. A separate explicit
        # research question may still need non-store sources.
        if (
            named <= set(MALLS)
            and not platforms
            and not targets
            and not re.search("只查|只看|仅限|仅查|只要", text)
            and re.search("是否|适合|能否|体验|测评|对比|用户反馈", text)
        ):
            selected.update(set(SITES) - set(MALLS))
    if targets:
        selected &= {targets[0][0]}
    price = bool(
        re.search(
            "价格|多少钱|查价|报价|售价|低价|比价|到手价|哪买|库存|推荐|预算|选购|买哪|元以内",
            text,
        )
    )
    feedback = bool(
        re.search(
            "口碑|亲历|反馈|体验|评价|用户|踩坑|通话|佩戴|风噪|久戴|噪音|眼镜|夹头",
            text,
        )
    )
    expert = bool(
        topics
        or re.search(
            "适合|要求|区别|性能|实测|测评|参数|配置|对比|比较|差异|跑得动", text
        )
    )
    limit = re.search(
        r"(?:预算|不超过|低于|最多|上限)\s*(\d{2,6})|(\d{2,6})\s*元?以内", text
    )
    budget = int(limit[1] or limit[2]) * 100 if limit else None
    result = []
    malls = tuple(n for n in MALLS if n in selected)
    if (
        malls
        and (price or named or platforms or not (feedback or expert))
        and not re.search("不查价|不用查价|不要查价", text)
    ):
        result.append(
            Task(
                PRODUCT,
                malls,
                category,
                terms or (category or sku and sku[1] or "商品",),
                direct=direct,
                budget=budget,
                needs_quote=bool(
                    re.search("价格|报价|标价|多少钱|查价|售价|比价", text)
                ),
                live_only=bool(
                    re.search(
                        "实时|现价|库存|现货|到手|当前|最低价|今天|现在|最新|券后|补贴|今日",
                        text,
                    )
                ),
            )
        )
    research = [
        n
        for n in SOCIAL
        if n in selected and (feedback or n in named or n in platforms)
    ]
    if expert and not re.search(
        r"只(?:查|要|看).{0,6}(?:价格|报价|口碑|体验|反馈)", text
    ):
        sources = []
        if "剪辑" in topics:
            sources.append("Adobe")
        if re.search("RTX|显卡", text, re.IGNORECASE):
            sources.append("NVIDIA")
        if "处理器" in topics:
            sources.append("Intel")
        if category == "护肤品":
            if "ordinary" in text.lower():
                sources.append("The Ordinary")
            if "小棕瓶" in text or "雅诗兰黛" in text:
                sources.append("雅诗兰黛")
            if "小黑瓶" in text or "兰蔻" in text:
                sources.append("兰蔻")
            sources.append("CosIng")
        if any(
            x in text.lower()
            for x in ("苹果", "apple", "iphone", "ipad", "airpods", "macbook")
        ):
            sources.append("Apple")
        for brand in ("小米", "联想", "索尼"):
            if brand in text:
                sources.append(brand)
        if category in ("耳机", "相机", "扫地机器人"):
            sources.append("RTINGS")
        if category in ("笔记本", "手机", "平板") and not sources:
            sources.append("Notebookcheck")
        research.extend(n for n in dict.fromkeys(sources) if n in selected)
    if targets and not selected and targets[0][0] != JD_GUIDE:
        return []
    if targets and targets[0][0] == JD_GUIDE:
        if "京东" not in (platforms or ["京东"]) or re.search(
            "实时|库存|到手|现货|现价", text
        ):
            return []
        return [
            Task(
                PRODUCT,
                (JD_GUIDE,),
                category,
                terms or (category or "商品",),
                direct=direct,
                budget=budget,
            )
        ]
    if targets and not malls:
        research = [targets[0][0]]
    if research:
        sites = (
            tuple(n for n in research if n in SOCIAL)
            + tuple(n for n in research if n not in SOCIAL)[:3]
        )
        result.append(
            Task(
                RESEARCH,
                sites,
                category,
                terms or (category or "产品",),
                topics or (("体验",) if feedback else ()),
                direct,
            )
        )
    return result


def destination(text):
    links = URL.findall(text)
    if links:
        if len(links) == 1:
            for site in SITES:
                if url := detail_url(links[0], site):
                    return site, url
        return None, ""
    sku = re.search(r"(?i)(?:京东\s*|SKU[:： ]*)(\d{6,16})(?!\d)", text)
    if sku and ("sku" in text.lower() or not re.fullmatch(r"1[3-9]\d{9}", sku[1])):
        return "京东", f"https://item.jd.com/{sku[1]}.html"
    return "", ""


def scope(text, platforms):
    site, direct = destination(text)
    selected = set(platforms or SITES) - {JD_GUIDE}
    if site != "":
        selected &= {site}
    restriction = re.search(
        r"(?:只查|只看|仅限|仅查|只要|仅在|只在)\s*((?:淘宝|京东|拼多多|小红书|知乎)(?:[和、及与 ]*(?:淘宝|京东|拼多多|小红书|知乎))*)",
        text,
    )
    if restriction:
        selected = {s for s in selected if s in restriction[1]}
    restricted = bool(platforms or restriction)
    return selected, direct, restricted
