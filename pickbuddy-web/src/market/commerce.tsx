import { useState, useEffect } from "react";
import {
  Row,
  isAdmin,
  useMe,
  useData,
  api,
  Head,
  Blank,
  yuan,
  date,
  go,
  refresh,
  flash,
  key,
  Link,
} from "./shared";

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
    campaigns = useData("/api/campaigns", [] as Row[], 6000);
  const claims = useData(me.id ? "/api/me/claims" : "", [] as Row[], 4000),
    coupons = useData(me.id ? "/api/me/coupons" : "");
  const pending = "pending-credit-" + me.id;
  const [id, set] = useState(sessionStorage.getItem(pending) || "");
  const result = useData<Row>(id ? "/api/claims/" + id : "", {}, 1300);
  useEffect(() => {
    if (["CREATED", "RELEASED", "FAILED"].includes(result.state)) {
      sessionStorage.removeItem(pending);
      set("");
      refresh();
      flash(result.state === "CREATED" ? "已成功，请查看券包" : result.reason);
    }
  }, [result.state]);
  async function claim(c: Row) {
    if (!me.id) {
      sessionStorage.next = "#offers";
      go("login");
      return;
    }
    const req = "claim-" + me.id + "-" + c.id;
    const ref = sessionStorage.getItem(req) || key();
    sessionStorage.setItem(req, ref);
    const r = await api(
      "/api/campaigns/" + c.id + "/claims",
      {},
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
      <Head title="决策套餐优惠券" sub="每人每场一次 · 受理后请在本页查询最终结果">
        <Link to="credits">{isAdmin(me.kind) ? "查看决策额度" : "购买决策额度"}</Link>
      </Head>
      {id && <p className="coupon">正在核对受理号 {id} · 请勿重复提交</p>}
      <div className="grid three">
        {campaigns.map((c) => {
          const taken =
            coupons.some((x) => x.campaign_id === c.id) ||
            claims.some((x) => x.campaign_id === c.id && x.state === "CREATED");
          return (
            <div className="panel deal" key={c.id}>
              <small>
                {c.kind === "LIMITED" ? "限量券" : "普通券"} · 决策套餐
              </small>
              <h2>{c.title}</h2>
                <b>
                  满 {yuan(c.threshold_cents)} 减 {yuan(c.discount)}
                </b>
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
        </div>
      ))}
    </>
  );
}
export const label = (x: string) =>
  (
    ({
      PENDING: "待处理",
      PAID: "已支付",
      DONE: "已完成",
      CLOSED: "已关闭",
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
      PUBLISHED: "已发布",
      DRAFT: "草稿",
      WITHDRAWN: "已撤回",
    }) as Row
  )[x] || x;
