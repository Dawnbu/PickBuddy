import { useState } from "react";
import {
  Row,
  api,
  act,
  useData,
  useMe,
  Head,
  Form,
  Fields,
  Blank,
  Link,
  refresh,
  go,
  yuan,
  date,
  useCategories,
} from "./shared";
import { OrderBox, label } from "./commerce";
const money = (s: string) => Math.round(+s * 100);
function campaign(url: string) {
  return (
    <details className="panel">
      <summary>新建优惠券或秒杀</summary>
      <Form
        run={(v) =>
          act(url, {
            ...v,
            total: +v.total,
            discount: money(v.discount),
            threshold: money(v.threshold),
            days: +v.days,
            delay: +v.delay,
            listingId: +v.listingId,
          })
        }
      >
        <select name="kind">
          <option value="NORMAL">普通券</option>
          <option value="LIMITED">限量券</option>
          <option value="ITEM">商品秒杀</option>
        </select>
        <Fields
          items={{
            title: "活动标题",
            category: "限用品类（选填）",
            listingId: "商品编号（秒杀必填，其他选填）",
            threshold: "满减门槛（元，秒杀填 0）",
            discount: "优惠金额（元）",
            total: "活动数量",
            days: "活动天数",
            delay: "延迟开始秒数（选填）",
          }}
        />
      </Form>
    </details>
  );
}
const ops: Row = {
  dashboard: "运营概览",
  shops: "门店审核",
  listings: "商品审核",
  campaigns: "促销管理",
  claims: "受理记录",
  reconciliation: "发券对账",
  events: "消息投递",
  users: "用户管理",
  tickets: "工单管理",
  audit: "操作审计",
  knowledge: "知识审核",
  evaluation: "检索评测",
  runs: "助手轨迹",
  cases: "失败任务",
  config: "工具与队列",
};
const merchant: Row = {
  shops: "店铺管理",
  listings: "商品与库存",
  campaigns: "店铺活动",
  orders: "发货与售后",
  stats: "订单统计",
};
const ai = ["knowledge", "evaluation", "runs", "cases", "config"];
function Stats({ data }: { data: Row }) {
  const labels: Row = {
    products: "商品报价",
    users: "用户",
    posts: "文章",
    orders: "订单",
    coupons: "优惠券",
    deliveries: "已处理事件",
  };
  return (
    <>
      <div className="grid three">
        {Object.entries(data.counts || {}).map(([k, v]) => (
          <div className="panel" key={k}>
            <small>{labels[k]}</small>
            <h2>{String(v)}</h2>
          </div>
        ))}
      </div>
      <div className="panel">
        <h3>
          Canal · {data.canal} · {data.cdc} 次变更
        </h3>
        {Object.entries(data.cache || {}).map(([k, n]) => (
          <span className="badge" key={k}>
            {k} {String(n)}
          </span>
        ))}
      </div>
      <div className="panel">
        <h3>消息投递</h3>
        {data.outbox?.map((x: Row, i: number) => (
          <div className="line" key={i}>
            {x.topic}
            <small>{x.state}</small>
            {x.n}
          </div>
        ))}
      </div>
      {data.issues?.map((x: Row) => (
        <div key={x.id} className="line">
          {x.reason} · {x.state}
          <small>{x.id}</small>
          {x.state === "DEAD" && (
            <button onClick={() => reason("/api/admin/events/" + x.id + "/replay")}>重投</button>
          )}
        </div>
      ))}
    </>
  );
}
function reason(url: string, b: Row = {}) {
  const reason = prompt("请输入操作原因");
  if (reason) return act(url, { ...b, reason });
}
export function Desk({ admin = false, tab }: { admin?: boolean; tab: string }) {
  const { cats, children } = useCategories();
  const [group, setGroup] = useState("");
  const subs = children(group || cats[0]);
  const menu = admin ? ops : merchant;
  tab = tab || Object.keys(menu)[0];
  const stores = useData(admin ? "" : "/api/merchant/shops");
  const [selected, select] = useState(0),
    [q, search] = useState("");
  const shop = selected || stores[0]?.id;
  const root = "/api/merchant/shops/" + shop;
  const url = admin
    ? "/api/" + (ai.includes(tab) ? "ai/" : "admin/") + tab
    : tab === "shops"
      ? "/api/merchant/shops"
      : shop
        ? root + "/" + tab
        : "";
  const dashboard = ["dashboard", "config"].includes(tab);
  const rows = useData<any>(url, dashboard ? {} : [], ["dashboard", "evaluation"].includes(tab) ? 5000 : 0);
  return (
    <div className="split">
      <aside>
        {Object.entries(menu).map(([k, v]) => (
          <a
            href={"#" + (admin ? "admin" : "merchant") + "/" + k}
            key={k}
            className={k === tab ? "chosen" : ""}
          >
            {v}
          </a>
        ))}
      </aside>
      <div>
        <Head title={menu[tab]} sub={admin ? "平台管理" : "商家工作台"}>
          <button onClick={refresh}>刷新</button>
          {!admin && !!stores.length && (
            <select value={shop} onChange={(e) => select(+e.target.value)}>
              {stores.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          )}
        </Head>
        {!admin && tab === "shops" && (
          <>
            <details className="panel" open={!stores.length}>
              <summary>申请开店</summary>
              <Form run={(v) => act(url, v)} submit="提交审核">
                <Fields items={{ name: "门店名称", description: "经营介绍" }} />
              </Form>
            </details>
            {!!shop && (
              <details className="panel">
                <summary>分配店员权限</summary>
                <Form run={(v) => act(root + "/members/" + v.uid, { duty: v.duty }, "PUT")}>
                  <Fields items={{ uid: "用户编号" }} />
                  <select name="duty">
                    <option value="PRODUCT">商品</option>
                    <option value="SHIP">发货</option>
                    <option value="PROMOTION">促销</option>
                    <option value="ALL">全部</option>
                    <option value="REMOVE">移除</option>
                  </select>
                </Form>
              </details>
            )}
          </>
        )}
        {!admin && tab === "listings" && !!shop && (
          <details className="panel">
            <summary>提交新商品</summary>
            <Form
              run={(v) => act(url, { ...v, price: money(v.price), freight: money(v.freight), qty: +v.qty })}
            >
              <select name="category" aria-label="商品品类" onChange={(e) => setGroup(e.target.value)}>
                {cats.map((v) => (
                  <option key={v}>{v}</option>
                ))}
              </select>
              {subs.length > 0 && (
                <select key={group} name="subcategory" aria-label="细分类目">
                  <option value="">选择细类或题材（选填）</option>
                  {subs.map((v) => (
                    <option key={v}>{v}</option>
                  ))}
                </select>
              )}
              <Fields
                items={{
                  brand: "品牌 / 作者",
                  model: "商品名 / 书名",
                  spec: "规格",
                  description: "介绍",
                  price: "单价（元）",
                  freight: "运费（元）",
                  qty: "库存",
                }}
              />
            </Form>
          </details>
        )}
        {tab === "campaigns" && !!url && campaign(url)}
        {tab === "config" && (
          <Form
            cls="row"
            submit="设置本地工具预算"
            run={(v) => act(url, { action: "budget", tools: +v.tools })}
          >
            <select name="tools" key={rows.budget?.tools} defaultValue={rows.budget?.tools}>
              {[5, 6, 7, 8].map((n) => (
                <option key={n} value={n}>
                  最多 {n} 次工具调用
                </option>
              ))}
            </select>
          </Form>
        )}
        {tab === "evaluation" && (
          <Form cls="panel" submit="提交评测" run={(v) => act(url, { ...v, action: "evaluate" })}>
            <Fields items={{ query: "检索问题", expected: "期望命中的标题关键词" }} />
          </Form>
        )}
        {tab === "dashboard" ? (
          <Stats data={rows} />
        ) : tab === "config" ? (
          <pre>{JSON.stringify(rows, null, 2)}</pre>
        ) : (
          <>
            <input
              className="filter"
              placeholder="筛选当前记录"
              value={q}
              onChange={(e) => search(e.target.value)}
            />
            {!rows.length && <Blank>暂无记录</Blank>}
            {rows
              .filter((x: Row) => !q || JSON.stringify(x).toLowerCase().includes(q.toLowerCase()))
              .map((x: Row, i: number) => {
                if (tab === "orders") return <OrderBox o={x} key={x.id} merchant />;
                const ref = url + "/" + x.id;
                return (
                  <div className="panel" key={x.id || i}>
                    <div className="row between">
                      <b>
                        {x.name ||
                          x.model ||
                          x.title ||
                          x.nickname ||
                          x.topic ||
                          x.query ||
                          x.action ||
                          x.kind ||
                          x.rid ||
                          x.id}
                      </b>
                      <small>
                        {x.id && "#" + x.id} {label(x.state)} {x.created_at && date(x.created_at)}
                      </small>
                    </div>
                    <p>
                      {x.spec} {x.price && yuan(x.price)}{" "}
                      {x.available != null &&
                        "可售 " +
                          x.available +
                          " · 锁定 " +
                          x.locked +
                          " · 活动 " +
                          x.reserved +
                          " · 已售 " +
                          x.sold}{" "}
                      {x.reason || x.detail || x.error} {x.remaining != null && "余量 " + x.remaining}{" "}
                      {tab === "knowledge" && (x.indexed ? "已同步索引" : "等待同步")}
                    </p>
                    <div className="row">
                      {admin &&
                        ["shops", "listings"].includes(tab) &&
                        [true, false].map((v) => (
                          <button
                            key={String(v)}
                            onClick={() => reason(ref + "/review", { version: x.version, approve: v })}
                          >
                            {v ? "通过 / 恢复" : "拒绝 / 下架"}
                          </button>
                        ))}
                      {!admin && tab === "shops" && x.state === "HIDDEN" && (
                        <Form
                          submit="重新提审"
                          run={(v) =>
                            act("/api/merchant/shops/" + x.id, { ...v, version: x.version }, "PATCH")
                          }
                        >
                          <input name="name" required defaultValue={x.name} />
                          <input name="description" required defaultValue={x.description} />
                        </Form>
                      )}
                      {!admin && tab === "listings" && (
                        <details>
                          <summary>调价、库存与上下架</summary>
                          <Form
                            run={(v) =>
                              act(
                                "/api/merchant/listings/" + x.id,
                                { ...v, qty: +v.qty, price: money(v.price), version: x.version },
                                "PATCH",
                              )
                            }
                          >
                            <label>
                              价格（元）
                              <input name="price" defaultValue={x.price / 100} />
                            </label>
                            <label>
                              可售数
                              <input name="qty" defaultValue={x.available} />
                            </label>
                            <select name="state">
                              <option value={x.state}>保留状态</option>
                              <option value="PENDING">重新提审</option>
                              <option value="HIDDEN">下架</option>
                            </select>
                            <Fields items={{ reason: "修改原因" }} />
                          </Form>
                        </details>
                      )}
                      {admin && tab === "campaigns" && x.state === "ACTIVE" && (
                        <button onClick={() => confirm("停止此活动？") && act(ref + "/stop")}>
                          停止活动
                        </button>
                      )}
                      {tab === "tickets" && (
                        <button
                          onClick={() => {
                            const answer = prompt("答复");
                            if (answer) act(ref, { answer, version: x.version });
                          }}
                        >
                          回复
                        </button>
                      )}
                      {tab === "claims" && x.state === "RECORDED" && (
                        <button onClick={() => reason(ref + "/resolve")}>核查原单并终止</button>
                      )}
                      {tab === "events" && x.state === "DEAD" && (
                        <button onClick={() => reason(url + "/" + x.event_id + "/replay")}>重投</button>
                      )}
                      {tab === "users" && x.kind !== "ADMIN" && (
                        <button onClick={() => reason(ref + "/status", { enabled: !x.enabled })}>
                          {x.enabled ? "禁用" : "恢复"}
                        </button>
                      )}
                      {tab === "knowledge" && (
                        <>
                          <Link to={"post/" + x.id}>阅读原文</Link>
                          {["approve", "reject"].map((action) => (
                            <button
                              key={action}
                              onClick={() => act(url, { id: x.id, version: x.version, action })}
                            >
                              {action === "approve" ? "收录" : "移出知识库"}
                            </button>
                          ))}
                        </>
                      )}
                      {tab === "runs" && (
                        <button
                          onClick={async () => {
                            const report = await api(url, { action: "replay", rid: x.rid });
                            alert("离线轨迹校验（不调用模型）\n" + JSON.stringify(report, null, 2));
                          }}
                        >
                          回放工具轨迹
                        </button>
                      )}
                      {tab === "cases" && (
                        <button onClick={() => act(url, { action: "retry", eid: x.eid })}>重试任务</button>
                      )}
                    </div>
                    <details open={["evaluation", "reconciliation", "stats"].includes(tab)}>
                      <summary>查看记录</summary>
                      <pre>{JSON.stringify(x, null, 2)}</pre>
                    </details>
                  </div>
                );
              })}
          </>
        )}
      </div>
    </div>
  );
}
