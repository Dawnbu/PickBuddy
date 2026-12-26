import { Access } from "../evaluationAccess";
import { AgentConfigs, EvalCenter } from "../agents";
import { RunTrace, traceTabs } from "./runTrace";
import { Evaluations } from "../knowledge";
import { useState } from "react";
import {
  Row,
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
function SourceSettings({sources,technical}: {sources: Row[],technical:boolean}) {
  return <section className="panel source-settings">
    <h2>商品工具管理</h2>
    <p>每个平台选择数据源。配置对新任务生效，密钥只在服务端设置。</p>
    {sources.map(s => <Form key={[s.id,s.enabled,s.limit].join("-")} submit="保存数据源"
      run={v => act("/api/ai/config",{action:"source",id:s.id,enabled:v.enabled==="on",limit:Number(v.limit)})}>
      <div className="row between">
        <div className="row"><h3>{s.label} · {s.provider}</h3><span className={"source-state" + (s.enabled && s.configured ? " active" : "")}>{!s.enabled ? "已关闭" : s.configured ? "已启用" : "缺少凭据"}</span></div>
        <small>{s.credential} · {s.configured ? "已配置，未核验余额" : "未配置"}</small>
      </div>
      <div className="row">
        <label><input type="checkbox" name="enabled" defaultChecked={s.enabled}/> 启用</label>
        <label>候选上限 <input type="number" name="limit" min="1" max="10" required defaultValue={s.limit}/></label>
      </div>
      <small>搜索 <code>{s.endpoints.search}</code>　详情 <code>{s.endpoints.detail}</code></small>
    </Form>)}
    <hr/>
    <div className="row between">
      <div><b>专业资料 Web Search</b><p>只用于技术资料，用户口碑始终只查社区。开启后可能产生搜索费用。</p></div>
      <button onClick={()=>act("/api/ai/config",{action:"technical",enabled:!technical})}>{technical?"关闭专业搜索":"开启专业搜索"}</button>
    </div>
  </section>;
}

function campaign(url: string) {
  return (
    <details className="panel">
      <summary>新建优惠券或秒杀</summary>
      {url.startsWith("/api/admin/") && <p>发放套餐券时请选择限量券，限用品类填写「AI决策套餐」，商品编号留空。</p>}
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
  research: "会话排查",
  ...traceTabs,
  cases: "失败任务",
  config: "Agent 配置与工具管理",
  lab: "评测中心",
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
      {data.decisions && (
        <div className="panel">
          <h3>本月选购</h3>
          <p>
            完成 {data.decisions.completed} 轮 · {data.decisions.sessions}{" "}
            个会话 · {data.decisions.people} 位用户
          </p>
          <p>
            记录决定 {data.decisions.recorded || 0} 轮 · 收到评价{" "}
            {data.decisions.rated || 0} 轮 · 有帮助{" "}
            {data.decisions.helpful || 0} 轮 · 同一轮确认决定并评价有帮助{" "}
            {data.decisions.helped} 人
          </p>
          {data.distribution?.map((x: Row) => (
            <span className="badge" key={x.decision}>
              {x.decision} · 累计 {x.n}
            </span>
          ))}
        </div>
      )}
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
            <button
              onClick={() => reason("/api/admin/events/" + x.id + "/replay")}
            >
              重投
            </button>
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
  const staff = useMe();
  const menu: Row = admin
    ? staff.kind === "ADMIN"
      ? ops
      : { tickets: "工单管理" }
    : merchant;
  tab = tab || Object.keys(menu)[0];
  const stores = useData(admin ? "" : "/api/merchant/shops");
  const [selected, select] = useState(0),
    [q, search] = useState("");
  const shop = selected || stores[0]?.id;
  const root = "/api/merchant/shops/" + shop;
  const url =
    tab === "lab" || tab === "research" || Object.hasOwn(traceTabs, tab)
      ? ""
      : admin
        ? "/api/" + (ai.includes(tab) ? "ai/" : "admin/") + tab
        : tab === "shops"
          ? "/api/merchant/shops"
          : shop
            ? root + "/" + tab
            : "";
  const dashboard = ["dashboard", "config"].includes(tab);
  const rows = useData<any>(
    url,
    dashboard ? {} : [],
    ["dashboard", "evaluation"].includes(tab) ? 5000 : 0,
  );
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
                <Form
                  run={(v) =>
                    act(root + "/members/" + v.uid, { duty: v.duty }, "PUT")
                  }
                >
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
              run={(v) =>
                act(url, {
                  ...v,
                  price: money(v.price),
                  freight: money(v.freight),
                  qty: +v.qty,
                })
              }
            >
              <select
                name="category"
                aria-label="商品品类"
                onChange={(e) => setGroup(e.target.value)}
              >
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
        {tab === "config" && rows.revision === 1 && (
          <Form
            cls="row"
            submit="设置本地工具预算"
            run={(v) =>
              act(url, {
                action: "budget",
                revision: rows.revision,
                tools: +v.tools,
              })
            }
          >
            <select
              name="tools"
              key={rows.budget?.tools}
              defaultValue={rows.budget?.tools}
            >
              {[5, 6, 7, 8].map((n) => (
                <option key={n} value={n}>
                  最多 {n} 次工具调用
                </option>
              ))}
            </select>
          </Form>
        )}
        {tab === "knowledge" && (
          <section className="panel">
            <p>
              已收录的文章可以按需建立方舟语义索引。仅将授权的标题和分段文本交给向量模型，后续检索也会产生向量调用费用。
            </p>
            <button
              onClick={() =>
                window.confirm(
                  "确认对全部已收录但尚未提交的文章分段并调用向量模型？每个子段单独计费。",
                ) &&
                act(
                  url,
                  { action: "embed", id: 0, confirm: true },
                  "POST",
                  "已提交后台建库",
                )
              }
            >
              补建全部语义索引
            </button>
          </section>
        )}
        {tab === "evaluation" && (
          <Form
            cls="panel"
            submit="提交评测"
            run={(v) => act(url, { ...v, action: "evaluate" })}
          >
            <Fields
              items={{ query: "检索问题", expected: "期望命中的标题关键词" }}
            />
          </Form>
        )}
        {admin && Object.hasOwn(traceTabs, tab) ? (
          <RunTrace key={location.hash} tab={tab} />
        ) : tab === "research" && admin ? (
          <Research />
        ) : tab === "dashboard" ? (
          <Stats data={rows} />
        ) : tab === "lab" || tab === "config" ? (
          <div className="ops" key={location.hash}>
            <Access.Provider
              value={{
                role: staff.kind === "ADMIN" ? "owner" : "viewer",
                sensitive: staff.kind === "ADMIN",
                username: staff.username,
                expires: 0,
              }}
            >
              {tab === "lab" ? (
                <EvalCenter>
                  <Evaluations />
                </EvalCenter>
              ) : (
                <>
                  {staff.online && <SourceSettings sources={rows.sources || []} technical={rows.technical}/>}
                  <AgentConfigs />
                  <details>
                    <summary>工具治理与任务队列</summary>
                    <pre>{JSON.stringify(rows, null, 2)}</pre>
                  </details>
                </>
              )}
            </Access.Provider>
          </div>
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
              .filter(
                (x: Row) =>
                  !q ||
                  JSON.stringify(x).toLowerCase().includes(q.toLowerCase()),
              )
              .map((x: Row, i: number) => {
                if (tab === "orders")
                  return <OrderBox o={x} key={x.id} merchant />;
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
                        {x.id && "#" + x.id} {label(x.state)}{" "}
                        {x.created_at && date(x.created_at)}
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
                      {x.reason || x.detail || x.error}{" "}
                      {x.remaining != null && "余量 " + x.remaining}{" "}
                      {tab === "knowledge" &&
                        (x.indexed ? "已同步索引" : "等待同步")}
                    </p>
                    <div className="row">
                      {admin &&
                        ["shops", "listings"].includes(tab) &&
                        [true, false].map((v) => (
                          <button
                            key={String(v)}
                            onClick={() =>
                              reason(ref + "/review", {
                                version: x.version,
                                approve: v,
                              })
                            }
                          >
                            {v ? "通过 / 恢复" : "拒绝 / 下架"}
                          </button>
                        ))}
                      {!admin && tab === "shops" && x.state === "HIDDEN" && (
                        <Form
                          submit="重新提审"
                          run={(v) =>
                            act(
                              "/api/merchant/shops/" + x.id,
                              { ...v, version: x.version },
                              "PATCH",
                            )
                          }
                        >
                          <input name="name" required defaultValue={x.name} />
                          <input
                            name="description"
                            required
                            defaultValue={x.description}
                          />
                        </Form>
                      )}
                      {!admin && tab === "listings" && (
                        <details>
                          <summary>调价、库存与上下架</summary>
                          <Form
                            run={(v) =>
                              act(
                                "/api/merchant/listings/" + x.id,
                                {
                                  ...v,
                                  qty: +v.qty,
                                  price: money(v.price),
                                  version: x.version,
                                },
                                "PATCH",
                              )
                            }
                          >
                            <label>
                              价格（元）
                              <input
                                name="price"
                                defaultValue={x.price / 100}
                              />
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
                        <button
                          onClick={() =>
                            confirm("停止此活动？") && act(ref + "/stop")
                          }
                        >
                          停止活动
                        </button>
                      )}
                      {tab === "users" && x.kind !== "ADMIN" && (
                        <select
                          aria-label="调整账号角色"
                          value={x.kind}
                          onChange={(e) => {
                            if (
                              confirm(
                                "调整权限将使这个账号的登录失效。确认调整？",
                              )
                            )
                              act(ref + "/role", { role: e.target.value });
                          }}
                        >
                          {Object.entries({
                            USER: "普通用户",
                            SUPPORT: "工单受理",
                            REVIEWER: "工单复核",
                            PUBLISHER: "答复发布",
                            AUDITOR: "只读摘要",
                          }).map(([k, v]) => (
                            <option key={k} value={k}>
                              {v}
                            </option>
                          ))}
                        </select>
                      )}
                      {tab === "tickets" && (
                        <TicketActions row={x} url={ref} staff={staff} />
                      )}
                      {tab === "claims" && x.state === "RECORDED" && (
                        <button onClick={() => reason(ref + "/resolve")}>
                          核查原单并终止
                        </button>
                      )}
                      {tab === "events" && x.state === "DEAD" && (
                        <button
                          onClick={() =>
                            reason(url + "/" + x.event_id + "/replay")
                          }
                        >
                          重投
                        </button>
                      )}
                      {tab === "users" && x.kind !== "ADMIN" && (
                        <button
                          onClick={() =>
                            reason(ref + "/status", { enabled: !x.enabled })
                          }
                        >
                          {x.enabled ? "禁用" : "恢复"}
                        </button>
                      )}
                      {tab === "knowledge" && (
                        <>
                          <Link to={"post/" + x.id}>阅读原文</Link>
                          {x.state === "approved" &&
                            (x.requested ? (
                              <small>
                                语义索引 {x.chunks}/{x.requested}
                              </small>
                            ) : (
                              <button
                                onClick={() =>
                                  window.confirm(
                                    "按段发送此授权版本到方舟，确认向量化费用？",
                                  ) &&
                                  act(
                                    url,
                                    {
                                      action: "embed",
                                      id: x.id,
                                      version: x.version,
                                      confirm: true,
                                    },
                                    "POST",
                                    "已提交向量化",
                                  )
                                }
                              >
                                建立语义索引
                              </button>
                            ))}
                          {["approve", "reject"].map((action) => (
                            <button
                              key={action}
                              onClick={() =>
                                act(url, {
                                  id: x.id,
                                  version: x.version,
                                  action,
                                })
                              }
                            >
                              {action === "approve" ? "收录" : "移出知识库"}
                            </button>
                          ))}
                        </>
                      )}
                      {tab === "cases" && (
                        <button
                          onClick={() =>
                            act(url, { action: "retry", eid: x.eid })
                          }
                        >
                          重试任务
                        </button>
                      )}
                    </div>
                    <details
                      open={["evaluation", "reconciliation", "stats"].includes(
                        tab,
                      )}
                    >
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

function TicketActions({
  row: x,
  url,
  staff,
}: {
  row: Row;
  url: string;
  staff: Row;
}) {
  const role = (r: string) => staff.kind === r || staff.kind === "ADMIN";
  const send = (action: string, extra: Row = {}) =>
    act(url, { action, version: x.version, ...extra });
  const reason = (action: string) => {
    const reason = prompt("请说明原因");
    if (reason) send(action, { reason });
  };
  return (
    <>
      {x.state === "OPEN" && role("SUPPORT") && (
        <button onClick={() => send("claim")}>认领</button>
      )}
      {["OPEN", "ASSIGNED"].includes(x.state) && staff.kind === "ADMIN" && (
        <button
          onClick={() => {
            const id = prompt("受理人账号编号");
            if (id) send("assign", { handler: Number(id) });
          }}
        >
          分派
        </button>
      )}
      {x.state === "ASSIGNED" && staff.id === x.handler && (
        <Form submit="提交复核" run={(v) => send("draft", v)}>
          <Fields
            items={{ answer: "答复", reason: "原因", impact: "影响范围" }}
          />
        </Form>
      )}
      {x.state === "REVIEW" && role("REVIEWER") && staff.id !== x.handler && (
        <>
          <button onClick={() => send("approve")}>复核通过</button>
          <button onClick={() => reason("reject")}>退回</button>
        </>
      )}
      {x.state === "APPROVED" && role("PUBLISHER") && (
        <button onClick={() => send("publish")}>发布答复</button>
      )}
      {x.state === "ANSWERED" && x.publisher === staff.id && (
        <button onClick={() => reason("retract")}>撤回答复</button>
      )}
    </>
  );
}

function Research() {
  const query = location.hash.split("?")[1] || "";
  const filters = new URLSearchParams(query);
  const page = Number(filters.get("page")) || 0;
  const ref = filters.get("ref") || "";
  const report = useData<Row>("/api/admin/research?" + query, {});
  const rid = report.rows?.length === 1 && report.rows[0].rid;
  const detail = useData<Row>(rid ? "/api/admin/research/" + rid : "", {});
  const pageLink = (n: number) => {
    const next = new URLSearchParams(query);
    next.set("page", String(n));
    return "admin/research?" + next;
  };
  const states: Row = {
    Empty: "空会话",
    Pending: "排队中",
    Running: "运行中",
    WaitingUser: "待澄清",
    Completed: "已完成",
    Failed: "失败",
    Cancelled: "已取消",
  };
  return (
    <>
      <Form
        key={query}
        cls="panel"
        submit="查询会话"
        run={async (v) => go("admin/research?" + new URLSearchParams(v))}
      >
        <input
          name="ref"
          placeholder="会话或运行编号"
          maxLength={32}
          defaultValue={ref}
        />
        <select
          name="state"
          aria-label="研究状态"
          defaultValue={filters.get("state") || ""}
        >
          <option value="">全部状态</option>
          {Object.entries(states).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
        <select
          name="days"
          aria-label="查询范围"
          defaultValue={filters.get("days") || 0}
        >
          <option value="0">全部时间</option>
          {[1, 7, 30].map((n) => (
            <option key={n} value={n}>
              近 {n} 天
            </option>
          ))}
        </select>
      </Form>
      {report.counts && (
        <div className="row">
          <b>
            {report.counts.sessions} 个会话 · {report.counts.runs} 次研究
          </b>
          {page > 0 && <Link to={pageLink(page - 1)}>上一页</Link>}
          {(page + 1) * 25 < report.counts.n && (
            <Link to={pageLink(page + 1)}>下一页</Link>
          )}
          <Link to="admin/research">重置</Link>
        </div>
      )}
      {report.rows?.map((x: Row) => (
        <section
          className="panel"
          key={x.rid || x.sid}
          style={{ overflowWrap: "anywhere" }}
        >
          <b>
            {states[x.state] || x.state} · {date(x.stamp)}
          </b>
          <p>
            会话 <Link to={"admin/research?ref=" + x.sid}>{x.sid}</Link>
          </p>
          {x.rid && (
            <p>
              第 {x.version} 轮 ·{" "}
              <Link to={"admin/research?ref=" + x.rid}>{x.rid}</Link> ·{" "}
              <Link to={"admin/runs?rid=" + x.rid}>完整 Trace</Link>
            </p>
          )}
        </section>
      ))}
      {detail.events && (
        <section className="panel">
          <h3>状态与证据</h3>
          {detail.events.map((event: Row) => (
            <p key={event.seq}>
              {states[event.state]} · {event.label}
            </p>
          ))}
          {detail.products.map((p: Row) => (
            <p key={p.id}>
              {p.channel ? <>{p.channel} · SKU {p.sku} · 参考价</> :
                <>当时报价 <Link to={"item/" + p.id}>商品 #{p.id}</Link> · 版本 {p.version}</>} · {yuan(p.total)}
            </p>
          ))}
          {detail.sources.map((s: Row, i: number) => (
            <p key={i}>
              {s.external ? <>专业资料 · {s.id}</> :
                <>引用 <Link to={"post/" + s.id}>笔记 #{s.id}</Link> · 版本 {s.version}</>}
            </p>
          ))}
          <h3>任务与调用</h3>
          {detail.steps.length === 0 && <small>暂无执行记录</small>}
          {detail.steps.map((s: Row, i: number) => (
            <p key={i}>
              {i + 1}. 第 {s.batch ?? 0} 批 · {s.role} / {s.task} ·{" "}
              {s.message || s.kind} {s.tool} {s.action} {s.code} {s.advice}{" "}
              {s.tokens ? s.tokens + " tokens" : ""}
            </p>
          ))}
        </section>
      )}
    </>
  );
}
