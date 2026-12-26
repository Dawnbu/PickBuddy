import { useState, useEffect } from "react";
import {
  Row,
  isAdmin,
  useMe,
  useData,
  api,
  act,
  Head,
  Blank,
  Form,
  Art,
  yuan,
  date,
  go,
  refresh,
  flash,
  key,
  Link,
} from "./shared";

export function Address({
  rows,
  value,
  select,
}: {
  rows: Row[];
  value: number;
  select: (n: number) => void;
}) {
  return (
    <>
      <div className="row">
        收货地址
        <select aria-label="收货地址" value={value} onChange={(e) => select(+e.target.value)}>
          {rows.map((a) => (
            <option value={a.id} key={a.id}>
              {a.detail}
            </option>
          ))}
        </select>
      </div>
      <details open={!rows.length}>
        <summary>管理地址</summary>
        {rows.map((a) => (
          <div key={a.id} className="line">
            {a.detail}
            <div className="row">
              <button
                onClick={() => {
                  const s = prompt("收货信息", a.detail);
                  if (s) act("/api/me/addresses/" + a.id, { version: a.version, detail: s }, "PATCH");
                }}
              >
                编辑
              </button>
              <button onClick={() => act("/api/me/addresses/" + a.id, {}, "DELETE", "已移除")}>移除</button>
            </div>
          </div>
        ))}
        <Form
          cls="row"
          submit="新增地址"
          run={async (v) => {
            const a = await api("/api/me/addresses", v);
            refresh();
            select(a.id);
          }}
        >
          <input name="detail" placeholder="体验地址，请勿填写真实隐私信息" required />
        </Form>
      </details>
    </>
  );
}
function useAddress(on: boolean) {
  const rows = useData(on ? "/api/me/addresses" : ""),
    [n, set] = useState(0);
  return { rows, value: rows.some((a) => a.id === n) ? n : rows[0]?.id || 0, select: set };
}
function Timer({ end }: { end: string }) {
  const [now, set] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(() => set(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  const secs = Math.max(0, Math.ceil((Date.parse(end) - now) / 1000));
  return (
    <span>
      {Math.floor(secs / 86400)} 天 {Math.floor((secs % 86400) / 3600)} 时 {Math.floor((secs % 3600) / 60)} 分{" "}
      {secs % 60} 秒
    </span>
  );
}
export function Offers() {
  const me = useMe(),
    address = useAddress(!!me.id && !me.online),
    campaigns = useData("/api/campaigns", [] as Row[], 6000).filter(c => (c.category === "AI决策套餐") === !!me.online);
  const claims = useData(me.id ? "/api/me/claims" : "", [] as Row[], 4000).filter(c => (c.category === "AI决策套餐") === !!me.online),
    coupons = useData(me.id ? "/api/me/coupons" : "").filter(c => (c.category==="AI决策套餐")===!!me.online);
  const pending = (me.online ? "pending-credit-" : "pending-") + me.id;
  const [id, set] = useState(sessionStorage.getItem(pending) || "");
  const result = useData<Row>(id ? "/api/claims/" + id : "", {}, 1300);
  useEffect(() => {
    if (["CREATED", "RELEASED", "FAILED"].includes(result.state)) {
      sessionStorage.removeItem(pending);
      set("");
      refresh();
      flash(result.state === "CREATED" ? "已成功，请查看券包或订单" : result.reason);
    }
  }, [result.state]);
  async function claim(c: Row) {
    const item = c.kind === "ITEM";
    if (!me.id) {
      sessionStorage.next = "#offers";
      go("login");
      return;
    }
    const amount = c.price + c.freight - c.discount;
    if (item && !address.value) return flash("请先新增收货地址");
    if (
      item &&
      !confirm("确认以 " + yuan(amount) + " 抢购 " + c.model + "？成功后需要在 15 分钟内模拟支付。")
    )
      return;
    const req = "claim-" + me.id + "-" + c.id;
    const ref = sessionStorage.getItem(req) || key();
    sessionStorage.setItem(req, ref);
    const r = await api(
      "/api/campaigns/" + c.id + "/claims",
      item ? { amount, addressId: address.value } : {},
      "POST",
      ref,
    );
    sessionStorage.removeItem(req);
    sessionStorage.setItem(pending, r.claimId);
    set(r.claimId);
    refresh();
  }
  return (
    <>
      <Head title={me.online ? "决策套餐限量券" : "领券与限时购"} sub="每人每场一次 · 受理后请在本页查询最终结果">
        <Link to={me.online ? "credits" : "orders"}>{me.online ? (isAdmin(me.kind) ? "查看决策额度" : "购买决策额度") : "我的订单"}</Link>
      </Head>
      {me.id && !me.online && (
        <div className="panel">
          <Address {...address} />
        </div>
      )}
      {id && <p className="coupon">正在核对受理号 {id} · 请勿重复提交</p>}
      <div className="grid three">
        {campaigns.map((c) => {
          const taken =
            coupons.some((x) => x.campaign_id === c.id) ||
            claims.some((x) => x.campaign_id === c.id && x.state === "CREATED");
          return (
            <div className="panel deal" key={c.id}>
              <small>
                {c.kind === "LIMITED" ? "限量券" : c.kind === "ITEM" ? "商品秒杀" : "普通券"} ·{" "}
                {c.shop_id ? "店铺 " + c.shop_id : "平台"} {c.category}{" "}
                {c.listing_id ? "商品 #" + c.listing_id : ""}
              </small>
              <h2>{c.title}</h2>
              {c.kind === "ITEM" ? (
                <Link to={"item/" + c.listing_id}>
                  {c.model} · 含运费 {yuan(c.price + c.freight - c.discount)}
                </Link>
              ) : (
                <b>
                  满 {yuan(c.threshold_cents)} 减 {yuan(c.discount)}
                </b>
              )}
              <p>
                剩余 {c.remaining} / {c.total}
              </p>
              <small>
                距结束 <Timer end={c.ends} />
              </small>
              <button
                className="primary"
                disabled={!!id || taken || !c.remaining || Date.parse(c.starts) > Date.now()}
                onClick={() => claim(c)}
              >
                {taken
                  ? "已参与"
                  : !c.remaining
                    ? "已抢完"
                    : Date.parse(c.starts) > Date.now()
                      ? "未开始"
                      : c.kind === "ITEM"
                        ? "立即抢购"
                        : "领取优惠券"}
              </button>
            </div>
          );
        })}
      </div>
      <Head title="我的券包" />
      {coupons.length ? (
        coupons.map((v) => (
          <div className="line" key={v.id}>
            <b>{v.title}</b>有效期至 {date(v.expires)}
            <span>{label(v.state)}</span>
          </div>
        ))
      ) : (
        <Blank>{me.id ? "暂无优惠券" : "登录后查看"}</Blank>
      )}
      <Head title="参与记录">
        <Link to="me/tickets">遇到问题</Link>
      </Head>
      {claims.map((c) => (
        <div className="line" key={c.claimId}>
          <b>{c.title}</b>
          <small>{c.claimId}</small>
          {c.reason || label(c.state)}
          {c.resultId && c.kind === "ITEM" && <Link to={"order/" + c.resultId}>查看订单</Link>}
        </div>
      ))}
    </>
  );
}
export function Cart() {
  const cart = useData("/api/cart/items"),
    coupons = useData("/api/me/coupons"),
    address = useAddress(true);
  const [skip, omit] = useState<number[]>([]),
    [couponId, choose] = useState(""),
    [quote, set] = useState<Row>();
  const [busy, lock] = useState(false);
  const groups = [...new Set(cart.map((p) => p.shop_id))];
  useEffect(() => set(undefined), [couponId, address.value, skip, cart]);
  async function checkout(shop: number) {
    const items = cart
      .filter((p) => !skip.includes(p.id) && p.shop_id === shop)
      .map((p) => ({ id: p.id, qty: p.qty, cartVersion: p.cart_version }));
    if (!items.length || !address.value) return flash("请选择商品和地址");
    set(await api("/api/quotes", { items, couponId, addressId: address.value }));
  }
  async function submit() {
    if (!quote || busy) return;
    lock(true);
    try {
      const order = await api("/api/orders", { quoteId: quote.quoteId }, "POST", quote.quoteId);
      go("order/" + order.id);
      refresh();
    } finally {
      lock(false);
    }
  }
  return (
    <>
      <Head title="购物车" sub="按店铺分别结算，每单可使用一张优惠券。" />
      <div className="panel">
        <Address {...address} />
        <div className="row">
          使用优惠券
          <select value={couponId} onChange={(e) => choose(e.target.value)}>
            <option value="">不使用</option>
            {coupons
              .filter((c) => c.state === "AVAILABLE")
              .map((c) => (
                <option value={c.id} key={c.id}>
                  {c.title}
                </option>
              ))}
          </select>
          <Link to="offers">去领券</Link>
        </div>
      </div>
      {!cart.length && (
        <Blank>
          还没有加入商品。<Link to="home">去逛逛</Link>
        </Blank>
      )}
      {groups.map((g) => (
        <div className="panel" key={g}>
          <h3>{cart.find((p) => p.shop_id === g)?.shop_name}</h3>
          {cart
            .filter((p) => p.shop_id === g)
            .map((p) => (
              <div key={p.id} className="line">
                <input
                  type="checkbox"
                  checked={!skip.includes(p.id)}
                  onChange={() =>
                    omit(skip.includes(p.id) ? skip.filter((id) => id !== p.id) : [...skip, p.id])
                  }
                />
                <Art p={p} />
                <a className="grow" href={"#item/" + p.id}>
                  <b>{p.model}</b>
                  <p>
                    {p.spec} ·{" "}
                    {p.state === "LIVE" && p.shop_state === "OPEN" ? "库存 " + p.available : "已失效"}
                  </p>
                </a>
                <div className="row">
                  {[-1, 1].map((d) => (
                    <button
                      key={d}
                      disabled={p.qty + d < 1 || p.qty + d > 99}
                      onClick={() =>
                        act("/api/cart/items/" + p.id, { qty: p.qty + d, version: p.cart_version }, "PATCH")
                      }
                    >
                      {d < 0 ? "−" : "+"}
                    </button>
                  ))}{" "}
                  × {p.qty}
                </div>
                <b>{yuan(p.price * p.qty)}</b>
                <button onClick={() => act("/api/cart/items/" + p.id, {}, "DELETE", "已移除")}>移除</button>
              </div>
            ))}
          <button className="primary" onClick={() => checkout(g)}>
            核算本店到手价
          </button>
        </div>
      ))}
      {quote && (
        <div className="panel checkout">
          <Head title="确认订单" sub={quote.address} />
          {quote.items.map((x: Row) => (
            <p key={x.id}>
              {x.model} · {x.spec} × {x.qty} · 优惠 {yuan(x.deduct || 0)}
            </p>
          ))}
          <p>
            商品 {yuan(quote.goods)} + 运费 {yuan(quote.freight)} − 优惠 {yuan(quote.discount)}
          </p>
          <div className="row between">
            <strong>应付 {yuan(quote.payable)}</strong>
            <button disabled={busy} className="primary" onClick={submit}>
              提交订单
            </button>
          </div>
        </div>
      )}
    </>
  );
}
export const label = (x: string) =>
  (
    ({
      PENDING: "待处理",
      SHIPPED: "已发货",
      PAID: "已支付",
      DONE: "已完成",
      CLOSED: "已关闭",
      REVIEW: "售后审核",
      REFUNDED: "已退款",
      AVAILABLE: "可使用",
      LOCKED: "已锁定",
      USED: "已核销",
      EXPIRED: "已过期",
      HELD: "排队中",
      RECORDED: "正在建单",
      CREATED: "已成功",
      FAILED: "失败",
      RELEASED: "已释放",
      ACTIVE: "进行中",
      STOPPED: "已停止",
      PAUSED: "暂停中",
      LIVE: "在售",
      HIDDEN: "已下架",
      OPEN: "已开放",
      PUBLISHED: "已发布",
      DRAFT: "草稿",
      WITHDRAWN: "已撤回",
    }) as Row
  )[x] || x;
export function OrderBox({ o, merchant = false }: { o: Row; merchant?: boolean }) {
  const me = useMe();
  const url = "/api/" + (merchant ? "merchant/" : "") + "orders/" + o.id;
  const operate = (op: string, b: Row = {}) => act(url + "/" + op, { ...b, version: o.version });
  async function pay() {
    const p = o.payments?.find((x: Row) => x.state === "PROCESSING");
    const r = await api(url + "/payments", { outcome: "SUCCESS", amount: o.amount }, "POST", p?.req || o.id);
    flash(r.state === "SUCCESS" ? "模拟支付成功" : "请核对流水");
    refresh();
  }
  const promptAction = (op: string, field: string) => {
    const v = prompt(field === "shipment" ? "填写模拟物流单号" : "请填写原因");
    if (v) operate(op, { [field]: v });
  };
  return (
    <div className="panel">
      <div className="row between">
        <b>
          {o.shop_name} · {o.state === "PENDING" ? "待付款" : label(o.state)}
        </b>
        <small>
          {date(o.created_at)} · {o.id}
        </small>
      </div>
      {o.snapshot.items.map((x: Row) => (
        <div className="line" key={x.id}>
          <a href={"#item/" + x.id}>
            {x.brand} {x.model} · {x.spec} × {x.qty}
          </a>
          {!merchant && o.state === "DONE" && (
            <div className="row">
              <Link to={"write?item=" + x.id + "&order=" + o.id}>评价 / 追评</Link>
              {!!me.consent && (
                <button
                  onClick={() =>
                    act("/api/ai/memory", { action: "purchase", orderId: o.id, listingId: x.id })
                  }
                >
                  记住买过这件商品
                </button>
              )}
            </div>
          )}
        </div>
      ))}
      <p>
        {o.snapshot.address} {o.shipment && " · 物流 " + o.shipment}
      </p>
      {o.state === "PENDING" && (
        <p>
          付款剩余 <Timer end={o.deadline} />
        </p>
      )}
      <div className="row between">
        <strong>{yuan(o.amount)}</strong>
        <div className="row">
          {merchant ? (
            <>
              {o.state === "PAID" && (
                <button className="primary" onClick={() => promptAction("ship", "shipment")}>
                  模拟发货
                </button>
              )}
              {o.state === "REVIEW" &&
                [true, false].map((v) => (
                  <button
                    key={String(v)}
                    onClick={() => {
                      const reason = prompt(v ? "确认已验收退货或未发货，输入同意理由" : "驳回原因");
                      if (reason) operate("review", { reason, approve: v, received: v });
                    }}
                  >
                    {v ? "同意退款" : "驳回"}
                  </button>
                ))}
            </>
          ) : (
            <>
              {!o.history ? (
                <Link to={"order/" + o.id}>订单详情</Link>
              ) : (
                <>
                  {o.state === "PENDING" && (
                    <>
                      <button onClick={() => operate("cancel")}>取消订单</button>
                      <button className="primary" onClick={pay}>
                        模拟支付
                      </button>
                    </>
                  )}
                  {o.state === "SHIPPED" && (
                    <button className="primary" onClick={() => operate("receive")}>
                      确认收货
                    </button>
                  )}
                  {["PAID", "DONE"].includes(o.state) && (
                    <button onClick={() => promptAction("after-sales", "reason")}>申请整单退款</button>
                  )}
                </>
              )}
            </>
          )}
        </div>
      </div>
      {o.history && (
        <details open>
          <summary>交易记录</summary>
          {o.history.map((x: Row, i: number) => (
            <p key={i}>
              {date(x.created_at)} · {x.detail || x.action}
            </p>
          ))}
          {[...o.payments, ...o.refunds].map((x) => (
            <small key={x.id}>
              {x.state} · {yuan(x.amount)} · {x.id}
            </small>
          ))}
        </details>
      )}
    </div>
  );
}
export function Orders({ id }: { id: string }) {
  const result = useData<any>("/api/orders" + (id ? "/" + id : ""), null, 8000);
  const [filter, setFilter] = useState(""),
    [search, setSearch] = useState("");
  const rows: Row[] = (result ? (id ? [result] : result) : []).filter((order: Row) =>
    !id
      ? (!filter || order.state === filter) &&
        [order.id, order.shop_name, ...order.snapshot.items.map((x: Row) => x.brand + " " + x.model)]
          .join(" ")
          .toLowerCase()
          .includes(search.toLowerCase())
      : true,
  );
  return (
    <>
      <Head title={id ? "订单详情" : "我的订单"} sub="本地模拟交易，不涉及真实资金。">
        <Link to={id ? "orders" : "offers"}>{id ? "全部订单" : "查看优惠"}</Link>
      </Head>
      {!id && (
        <div className="row">
          <input
            placeholder="订单号、店铺或商品"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <select aria-label="订单状态" value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value="">全部状态</option>
            {["PENDING", "PAID", "SHIPPED", "DONE", "CLOSED", "REVIEW", "REFUNDED"].map((v) => (
              <option key={v} value={v}>
                {v === "PENDING" ? "待付款" : label(v)}
              </option>
            ))}
          </select>
        </div>
      )}
      {id && <Link to="me/tickets">订单反馈与申诉</Link>}
      {rows.map((o) => (
        <OrderBox key={o.id} o={o} />
      ))}
      {!rows.length && <Blank>尚无订单</Blank>}
    </>
  );
}
