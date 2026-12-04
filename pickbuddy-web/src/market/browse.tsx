import { useState, useEffect } from "react";
import { Sparkles, ArrowRight, Search, Ticket, Store, SlidersHorizontal } from "lucide-react";
import {
  useData,
  Row,
  yuan,
  act,
  useCategories,
  Art,
  Card,
  Form,
  Head,
  Blank,
  Toggle,
  Link,
  go,
  date,
} from "./shared";

export function Browse({ shop = 0, q = "" }) {
  const { cats, children } = useCategories();
  const [sub, setSub] = useState("");
  const [cat, setCat] = useState(""),
    [sort, order] = useState("popular"),
    [page, jump] = useState(0),
    [max, setMax] = useState(""),
    [stock, only] = useState(false);
  const list = useData(
    "/api/listings?" +
      new URLSearchParams({
        q,
        category: cat,
        subcategory: sub,
        shop: String(shop),
        sort,
        page: String(page),
        max: String(Math.round(+max * 100)),
        stocked: String(stock),
      }),
  );
  const s = useData<Row>(shop ? "/api/shops/" + shop : "", {});
  const featured = !q && !shop;
  const offers = useData(featured ? "/api/campaigns" : "");

  return (
    <>
      {featured ? (
        <div className="hero">
          <div className="intro">
            <span className="badge">
              <Sparkles size={15} />
              PickBuddy 选购助手
            </span>
            <h1>想买什么？一起选。</h1>
            <p>说说你的预算和用途，比较站内商品、到手价与选购笔记。</p>
            <form
              className="ask"
              onSubmit={(e) => {
                e.preventDefault();
                go("ask?text=" + encodeURIComponent(String(new FormData(e.currentTarget).get("text"))));
              }}
            >
              <input name="text" placeholder="50 元内，有什么适合通勤读的科幻小说？" required />
              <button aria-label="开始研究">
                <ArrowRight />
              </button>
            </form>
            <div className="row prompts">
              {["科幻小说", "纯棉短袖", "双人冬被", "通勤耳机"].map((v) => (
                <a href={"#ask?text=" + encodeURIComponent("推荐" + v)} key={v}>
                  {v}
                </a>
              ))}
            </div>
          </div>
          <div className="orb">
            <Art p={{ category: "综合商城" }} />
            <span className="star">✳</span>
            <span className="orbit">✦</span>
          </div>
        </div>
      ) : (
        <Head title={shop ? s.name : "“" + q + "” 的搜索结果"} sub={s.description}>
          {!!shop && <Toggle type="shop" id={shop} label="关注门店" />}
        </Head>
      )}
      {offers.length > 0 && (
        <div className="special">
          <a href="#offers">
            <Ticket />
            领券中心
          </a>
          {offers.slice(0, 3).map((o) => (
            <a href="#offers" key={o.id}>
              <small>{o.kind === "NORMAL" ? "平台券" : o.kind === "ITEM" ? "秒杀" : "限量"}</small>
              {o.title}
            </a>
          ))}
          <a href="#offers">
            更多 <ArrowRight size={16} />
          </a>
        </div>
      )}
      <Head title={featured ? "逛逛商城" : "在售商品"}>
        <Link to="shops">
          <Store size={17} />
          全部门店
        </Link>
      </Head>
      <div className="row between filters">
        <div className="tabs categories" aria-label="全部品类">
          {["", ...cats].map((x) => (
            <button
              className={cat === x ? "chosen" : ""}
              key={x}
              onClick={() => {
                setCat(x);
                setSub("");
                jump(0);
              }}
            >
              {x || "全部"}
            </button>
          ))}
        </div>
        {children(cat).length > 0 && (
          <div className="tabs subtopics" aria-label="细分类目">
            {["", ...children(cat)].map((x) => (
              <button
                key={x}
                aria-pressed={x === sub}
                className={sub === x ? "chosen" : ""}
                onClick={() => {
                  setSub(x);
                  jump(0);
                }}
              >
                {x || (cat === "图书" ? "全部题材" : "全部" + cat)}
              </button>
            ))}
          </div>
        )}
        <div className="row refine">
          <SlidersHorizontal size={16} />
          <input
            type="number"
            aria-label="最高价"
            step="0.01"
            min="1"
            placeholder="最高价 ¥"
            value={max}
            onChange={(e) => {
              setMax(e.target.value);
              jump(0);
            }}
          />
          <label className="row">
            <input
              type="checkbox"
              checked={stock}
              onChange={() => {
                only(!stock);
                jump(0);
              }}
            />
            有货
          </label>
          <select
            value={sort}
            onChange={(e) => {
              order(e.target.value);
              jump(0);
            }}
          >
            <option value="popular">综合推荐 · 同款合并</option>
            <option value="price">价格升序</option>
            <option value="new">最新上架</option>
          </select>
        </div>
      </div>
      <div className="grid">
        {list.map((p) => (
          <Card p={p} key={p.id} />
        ))}
      </div>
      {!list.length && <Blank>没有符合条件的商品</Blank>}
      <div className="center">
        <button disabled={!page} onClick={() => jump(page - 1)}>
          上一页
        </button>{" "}
        {page + 1}{" "}
        <button disabled={list.length < 24} onClick={() => jump(page + 1)}>
          下一页
        </button>
      </div>
    </>
  );
}
export function Shops() {
  const list = useData("/api/shops");
  return (
    <>
      <Head title="探索门店" sub="从一家店开始，找到适合自己的好物。" />
      <div className="grid three">
        {list.map((s) => (
          <div className="panel" key={s.id}>
            <Store />
            <h3>{s.name}</h3>
            <p>{s.description}</p>
            <Link to={"shop/" + s.id}>进入门店</Link>
          </div>
        ))}
      </div>
    </>
  );
}
export function Item({ id }: { id: string }) {
  const p = useData<Row>("/api/listings/" + id, {}),
    posts = useData("/api/community/feed?listing=" + id),
    offers = useData("/api/campaigns");
  const [qty, set] = useState(1);
  if (!p.id)
    return (
      <Blank>
        暂未获取到商品，可能已下架。<a href="#">返回商城</a>
      </Blank>
    );
  return (
    <>
      <div className="detail">
        <Art p={p} />
        <div>
          <Link to={"shop/" + p.shop_id}>{p.shop_name}</Link>
          <h1>
            {p.brand} {p.model}
          </h1>
          <p>
            {p.spec} · {p.category} {p.subcategory} · 编号 {p.id}
          </p>
          <div className="row">
            <strong>{yuan(p.price)}</strong>运费 {yuan(p.freight)} · 库存 {p.available}
          </div>
          <p>{p.description}</p>
          <div className="row">
            {offers
              .filter(
                (o) =>
                  (!o.shop_id || o.shop_id === p.shop_id) &&
                  (!o.category || o.category === p.category) &&
                  (!o.listing_id || o.listing_id === p.id) &&
                  p.price >= o.threshold_cents,
              )
              .map((o) => (
                <a className="coupon" href="#offers" key={o.id}>
                  {o.title}
                </a>
              ))}
          </div>
          <div className="row actions">
            <input
              type="number"
              aria-label="数量"
              min="1"
              max="99"
              value={qty}
              onChange={(e) => set(+e.target.value)}
            />
            <button
              disabled={!p.available}
              className="primary"
              onClick={() => act("/api/cart/items", { listingId: p.id, qty }, "POST", "已加入购物车", "cart")}
            >
              加入购物车
            </button>
            <a
              className="button ai"
              href={
                "#ask?item=" +
                id +
                "&text=" +
                encodeURIComponent(p.model + " 适合我吗？请核对价格和选购注意事项")
              }
            >
              <Sparkles size={17} />
              问助手
            </a>
            <Toggle type="favorite" label="收藏" id={p.id} />
          </div>
          <details>
            <summary>创建站内提醒</summary>
            <Form
              submit="开启追踪"
              run={(v) =>
                act("/api/me/tracking", {
                  listingId: p.id,
                  target: Math.round(+v.price * 100),
                  days: +v.days,
                  period: +v.period,
                  signal: v.signal,
                  keyword: v.keyword,
                  scope: v.scope,
                })
              }
            >
              <select name="signal">
                <option value="PRICE">目标价（含运费，不抵券）</option>
                <option value="RESTOCK">补货</option>
                <option value="NEW">同品类上新</option>
                <option value="REVIEW">新测评与笔记</option>
                <option value="RISK">商品下架或停业</option>
              </select>
              <select name="scope">
                <option value="SKU">当前门店与规格</option>
                <option value="SAME">各店同款同规格</option>
                <option value="CATEGORY">整个品类</option>
              </select>
              <input name="keyword" placeholder="需求关键词（选填）" />
              <label>
                目标价（仅降价提醒使用）
                <input name="price" type="number" step=".01" defaultValue={(p.price + p.freight) / 100} />
              </label>
              <label>
                有效天数
                <input type="number" min="1" max="365" name="days" defaultValue="30" />
              </label>
              <select name="period">
                <option value="60">每分钟检查</option>
                <option value="3600">每小时检查</option>
                <option value="86400">每天检查</option>
              </select>
            </Form>
          </details>
          <details>
            <summary>站内历史价格</summary>
            {p.history.map((h: Row, i: number) => (
              <p key={i}>
                {date(h.changed_at)} · {yuan(h.price)}
              </p>
            ))}
          </details>
        </div>
      </div>
      <Head title="同款不同店" sub="比较含运费价格，留意规格和套装内容。" />
      <div className="scroll panel">
        {p.variants
          .sort((a: Row, b: Row) => a.price + a.freight - b.price - b.freight)
          .map((v: Row) => (
            <a className="line" href={"#item/" + v.id} key={v.id}>
              <b>{v.shop_name}</b>
              {v.spec} <span>{yuan(v.price + v.freight)} →</span>
            </a>
          ))}
      </div>
      <Head title="相关笔记与评价">
        <Link to={"write?item=" + id}>写笔记</Link>
      </Head>
      {posts.length ? (
        posts.map((x) => (
          <a className="line" href={"#post/" + x.id} key={x.id}>
            {x.title}
            <small>{x.verified ? "购后评价" : x.nickname}</small>
          </a>
        ))
      ) : (
        <Blank>还没有站内分享</Blank>
      )}
    </>
  );
}
