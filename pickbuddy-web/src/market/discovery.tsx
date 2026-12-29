import { useRef, useState } from "react";
import { ArrowUpRight, ArrowLeft, ArrowRight, TrendingUp, Sparkles, TicketPercent } from "lucide-react";
import { api, date, flash, Head, isAdmin, key, refresh, Row, useData, useMe, yuan } from "./shared";
import "./discovery.css";

export function HotProducts() {
  const rows = useData("/api/community/hot", [], 60000) as Row[];
  const track = useRef<HTMLDivElement>(null);
  if (!rows.length) return null;
  function scroll(direction: number) {
    const list = track.current;
    if (list) list.scrollBy({ left: direction * list.clientWidth, behavior: "smooth" });
  }
  return (
    <section className="hot-list" aria-label="热门商品">
      <div className="row between">
        <div className="row">
          <TrendingUp size={20} />
          <h3>大家正在研究</h3>
          <small>近 24 小时 · 按调研人数排名</small>
        </div>
        {rows.length > 4 && (
          <div className="row hot-arrows">
            <button aria-label="上一组热门商品" onClick={() => scroll(-1)}>
              <ArrowLeft size={16} />
            </button>
            <button aria-label="下一组热门商品" onClick={() => scroll(1)}>
              <ArrowRight size={16} />
            </button>
          </div>
        )}
      </div>
      <div className="hot-track" ref={track}>
        {rows.map((item, index) => (
          <a href={"#hot/" + item.id} key={item.id}>
            <div className="row between">
              <span className="rank">{String(index + 1).padStart(2, "0")}</span>
              <small>{item.people} 人调研</small>
            </div>
            <b>{item.title}</b>
            <div className="row between">
              <strong>{yuan(item.price)}</strong>
              <small>{item.channel}</small>
            </div>
          </a>
        ))}
      </div>
    </section>
  );
}

export function OfferList({ products }: { products: Row[] }) {
  const [first, ...others] = products;
  return (
    <>
      {others.length > 0 && <h3>首选商品</h3>}
      <div className="grid quotes">
        <OfferCard p={first} />
      </div>
      {others.length > 0 && (
        <>
          <h3>其他可选商品</h3>
          <div className="grid quotes alternatives">
            {others.map(p => <OfferCard key={p.id} p={p} difference={p.price - first.price} />)}
          </div>
        </>
      )}
    </>
  );
}

export function OfferCard({ p, difference }: { p: Row; difference?: number }) {
  const seller = p.seller || p.shop_name;
  return (
    <article className="panel external-offer">
      <div className="row between">
        <div>
          <strong>{yuan(p.price)}</strong>
          {difference !== undefined && (
            <small className="price-difference">
              {difference === 0 ? "与首选同价" : "比首选" + (difference < 0 ? "便宜 " : "贵 ") + yuan(Math.abs(difference))}
            </small>
          )}
        </div>
        <a className="button primary" href={p.url} target="_blank" rel="noopener noreferrer">
          前往{p.channel} <ArrowUpRight size={16} />
        </a>
      </div>
      <b>{p.title || p.model}</b>
      {p.spec && p.spec !== (p.title || p.model) && <p>{p.spec}</p>}
      <small>{seller && seller + " · "}SKU {p.sku || p.id}</small>
      <small>{p.channel} · {date(new Date(p.observed_ms || p.observed).toISOString())} 查询</small>
    </article>
  );
}

export function HotDetail({ id }: { id: string }) {
  const p = useData<Row>("/api/community/hot/" + id, {});
  return (
    <div className="narrow hot-detail">
      <Head title="商品详情">
        <a href="#community">返回社区</a>
      </Head>
      {!p.id && <p>正在读取商品信息。如果商品已过期，请返回社区查看最新热榜。</p>}
      {p.id && (
        <>
          <OfferCard p={p} />
          <div className="row between panel">
            <div>
              <b>想确认它是否适合你？</b>
              <p>打开助手后可补充预算和用途，发送前不扣额度。</p>
            </div>
            <a
              className="button"
              href={"#ask?text=" + encodeURIComponent("请分析这款商品是否值得购买 " + p.url)}
            >
              <Sparkles size={16} /> 让 AI 帮我分析
            </a>
          </div>
        </>
      )}
    </div>
  );
}

const state: Row = {
  PENDING: "待支付",
  PAID: "已支付，额度发放中",
  FULFILLED: "已到账",
  CLOSED: "已关闭",
  HELD: "研究中，已预留",
  RELEASED: "已退回",
  USED: "已使用",
  CREDITED: "套餐到账",
};

export function Credits() {
  const me = useMe();
  const data = useData<Row>("/api/credits", {}, 5000);
  const unlimited = data.unlimited ?? isAdmin(me.kind);
  const coupons = useData(unlimited ? "" : "/api/me/coupons").filter(
    (c) => c.category === "AI决策套餐" && c.state === "AVAILABLE",
  );
  const [coupon, choose] = useState("");
  const [busy, setBusy] = useState(false);
  const selected = coupons.find((c) => c.id === coupon);
  const [paying, setPaying] = useState(false);
  async function order(units: number) {
    if (coupon && !selected) return flash("这张券已不可用，请重新选择");
    const name = "buy-" + me.id + "-" + units + "-" + coupon;
    const req = sessionStorage.getItem(name) || key();
    sessionStorage.setItem(name, req);
    setBusy(true);
    try {
      await api("/api/credits/orders", { units, couponId: selected?.id }, "POST", req);
      sessionStorage.removeItem(name);
      choose("");
      flash("订单已创建，请在下方完成模拟支付");
      refresh();
    } finally {
      setBusy(false);
    }
  }
  async function pay(id: string) {
    setPaying(true);
    try {
      const o = await api("/api/credits/orders/" + id + "/simulate-payment", {});
      flash(o.state === "CLOSED" ? "订单已超时关闭" : "模拟支付已确认，请稍候查看额度");
      refresh();
    } finally {
      setPaying(false);
    }
  }
  return (
    <>
      <Head
        title="决策额度"
        sub={unlimited
          ? "管理权限生效期间，使用选购助手不会扣减原有额度。"
          : "每完成一次选购决策使用 1 次。当前为体验套餐，模拟支付不会真实扣款。"}
      >
        {!unlimited && <a className="button" href="#offers">去领券</a>}
      </Head>
      <div className="credit-wallet panel row between">
        <div>
          <div className="row">
            <Sparkles size={18} /> 我的决策额度
          </div>
          <h2>{unlimited ? "不限次数" : `可用 ${data.available ?? "…"} 次`}</h2>
        </div>
        {!unlimited && <label>
          <span className="row">
            <TicketPercent size={17} /> 套餐抵扣券
          </span>
          <select aria-label="套餐抵扣券" value={coupon} onChange={(e) => choose(e.target.value)}>
            <option value="">不使用优惠券</option>
            {coupons.map((c) => (
              <option key={c.id} value={c.id}>
                {c.title}
              </option>
            ))}
          </select>
        </label>}
      </div>
      {!unlimited && <div className="grid three credit-plans">
        {data.plans?.map((p: Row) => {
          const ok = !selected || p.cents >= selected.threshold_cents;
          const amount = Math.max(0, p.cents - ((ok && selected?.discount) || 0));
          return (
            <div className="panel" key={p.units}>
              <h3>{p.units} 次决策</h3>
              <div className="row">
                <strong>{yuan(amount)}</strong>
                {amount < p.cents && <del>{yuan(p.cents)}</del>}
              </div>
              <small>每次约 ¥{(Math.round(amount / p.units) / 100).toFixed(2)}</small>
              <button className="primary" disabled={busy || !ok} onClick={() => order(p.units)}>
                {ok ? "创建订单" : "未达到用券门槛"}
              </button>
            </div>
          );
        })}
      </div>}
      <Head title="套餐订单" sub="待支付订单保留 15 分钟，超时自动关闭并释放优惠券。" />
      {!data.orders?.length && <small>暂无套餐订单</small>}
      {data.orders?.map((o: Row) => (
        <div className="line credit-order" key={o.id}>
          <div>
            <b>
              {o.units} 次套餐 · {yuan(o.amount)}
            </b>
            <br />
            <small>
              {date(o.created_at)} · {o.id}
            </small>
          </div>
          <span>{state[o.state]}</span>
          {o.state === "PENDING" && (
            <div className="row">
              <small>截止 {date(o.deadline)}</small>
              <button className="primary" disabled={paying} onClick={() => pay(o.id)}>
                模拟支付
              </button>
            </div>
          )}
        </div>
      ))}
      <Head title="额度明细" sub={unlimited ? "展示最近 50 条额度变动记录。" : "新账户初始可用 3 次，展示最近 50 条记录。"} />
      {data.ledger?.length === 0 && <small>还没有额度变动记录</small>}
      {data.ledger?.map((x: Row) => (
        <div className="line" key={x.id}>
          <span>{date(x.created_at)}</span>
          <span>{state[x.state]}</span>
          <b>{x.state === "RELEASED" ? "净扣减 0" : (x.units > 0 ? "+" : "") + x.units} 次</b>
        </div>
      ))}
    </>
  );
}
