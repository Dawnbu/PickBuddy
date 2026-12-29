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
  RoleBadge,
  isAdmin,
  Head,
  Form,
  Fields,
  Blank,
  Link,
  refresh,
  go,
  yuan,
  date,
  api,
} from "./shared";
import { label } from "./commerce";
const money = (s: string) => Math.round(+s * 100);
function SourceSettings({sources,technical}: {sources: Row[],technical:boolean}) {
  return <section className="panel source-settings">
    <h2>商品工具管理</h2>
    <p>每个平台选择数据源。配置对新任务生效，凭据状态以服务端配置为准。</p>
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
      <summary>新建决策套餐优惠券</summary>
      <Form
        run={(v) =>
          act(url, {
            ...v,
            total: +v.total,
            discount: money(v.discount),
            threshold: money(v.threshold),
            days: +v.days,
            delay: +v.delay,
          })
        }
      >
        <select name="kind">
          <option value="NORMAL">普通券</option>
          <option value="LIMITED">限量券</option>
        </select>
        <Fields
          items={{
            title: "活动标题",
            threshold: "满减门槛（元）",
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
export function Desk({ tab }: { tab: string }) {
  const staff = useMe();
  const menu: Row = staff.providerEditor ? { ...ops, providers: "服务商密钥" } : ops;
  if (!Object.hasOwn(menu, tab)) tab = Object.keys(menu)[0];
  const [q, search] = useState("");
  const url = ["lab", "research", "providers"].includes(tab) || Object.hasOwn(traceTabs, tab)
    ? ""
    : "/api/" + (ai.includes(tab) ? "ai/" : "admin/") + tab;
  const dashboard = ["dashboard", "config"].includes(tab);
  const rows = useData<any>(
    tab === "users" && q.trim() ? url + "?q=" + encodeURIComponent(q.trim()) : url,
    dashboard ? {} : [],
    ["dashboard", "evaluation"].includes(tab) ? 5000 : 0,
  );
  return (
    <div className="split">
      <aside>
        {Object.entries(menu).map(([k, v]) => (
          <a
            href={"#admin/" + k}
            key={k}
            className={k === tab ? "chosen" : ""}
          >
            {v}
          </a>
        ))}
      </aside>
      <div>
        <Head title={menu[tab]} sub="平台管理">
          {tab !== "providers" && <button onClick={refresh}>刷新</button>}
        </Head>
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
        {tab === "providers" ? <ProviderEditor /> : Object.hasOwn(traceTabs, tab) ? (
          <RunTrace key={location.hash} tab={tab} />
        ) : tab === "research" ? (
          <Research />
        ) : tab === "dashboard" ? (
          <Stats data={rows} />
        ) : tab === "lab" || tab === "config" ? (
          <div className="ops" key={location.hash}>
            <Access.Provider
              value={{
                role: isAdmin(staff.kind) ? "owner" : "viewer",
                sensitive: isAdmin(staff.kind),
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
              placeholder={tab === "users" ? "按用户名、昵称或用户编号搜索" : "筛选当前记录"}
              value={q}
              onChange={(e) => search(e.target.value)}
            />
            {!rows.length && <Blank>暂无记录</Blank>}
            {rows
              .filter(
                (x: Row) =>
                  tab === "users" || !q ||
                  JSON.stringify(x).toLowerCase().includes(q.toLowerCase()),
              )
              .map((x: Row, i: number) => {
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
                        {tab === "users" && <> <RoleBadge kind={x.kind} /></>}
                      </b>
                      <small>
                        {x.id && "#" + x.id} {label(x.state)}{" "}
                        {x.created_at && date(x.created_at)}
                      </small>
                    </div>
                    <p>
                      {tab === "users" && <small>@{x.username}{!x.enabled && " · 已停用"}</small>}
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
                      {tab === "campaigns" && x.state === "ACTIVE" && (
                        <button
                          onClick={() =>
                            confirm("停止此活动？") && act(ref + "/stop")
                          }
                        >
                          停止活动
                        </button>
                      )}
                      {tab === "users" && staff.kind === "SUPER_ADMIN" && !!x.enabled &&
                        x.id !== staff.id && ["USER", "ADMIN"].includes(x.kind) && (
                          <button
                            className={x.kind === "USER" ? "primary" : ""}
                            onClick={() => {
                              const grant = x.kind === "USER";
                              const action = grant ? "设为管理员" : "撤销管理员权限";
                              if (confirm(`确认对 ${x.nickname}（@${x.username}，#${x.id}）执行「${action}」？对方需要重新登录。`))
                                act(ref + "/role", {role: grant ? "ADMIN" : "USER"}, "POST",
                                  grant ? "已设为管理员" : "已撤销管理员权限");
                            }}
                          >
                            {x.kind === "USER" ? "设为管理员" : "撤销管理员权限"}
                          </button>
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
                      {tab === "users" && x.kind === "USER" && (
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
  const send = (action: string, extra: Row = {}) =>
    act(url, { action, version: x.version, ...extra });
  const reason = (action: string) => {
    const reason = prompt("请说明原因");
    if (reason) send(action, { reason });
  };
  return (
    <>
      {x.state === "OPEN" && (
        <button onClick={() => send("claim")}>认领</button>
      )}
      {["OPEN", "ASSIGNED"].includes(x.state) && isAdmin(staff.kind) && (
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
      {x.state === "REVIEW" && staff.id !== x.handler && (
        <>
          <button onClick={() => send("approve")}>复核通过</button>
          <button onClick={() => reason("reject")}>退回</button>
        </>
      )}
      {x.state === "APPROVED" && (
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
              {p.channel ? <>{p.channel} · SKU {p.sku}</> : "历史报价"} · {yuan(p.total)}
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

function ProviderEditor() {
  const [document, setDocument] = useState<{ text: string; version: string }>();
  const [text, setText] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const changed = document && text !== document.text;
  function close() {
    if (changed && !confirm("放弃未保存的修改？")) return;
    setDocument(undefined);
    setText("");
    setMessage("");
  }
  async function load(save: boolean) {
    if (!save && changed && !confirm("重新加载会丢弃未保存的修改，继续吗？")) return;
    setBusy(true);
    try {
      const data = await api("/api/admin/providers", save ? { text, version: document?.version } : undefined,
        save ? "PUT" : "GET");
      setText(data.text);
      setDocument(data);
      setMessage(save ? "已保存，新请求和后台任务将读取新配置。" : "");
    } catch (e) {
      setMessage((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return <section className="panel">
    <h2>服务商配置 · .env</h2>
    <p>包含明文密钥。请在私密环境中打开，使用后关闭。查看和保存会记入审计。</p>
    {document && <>
      <p>每行 NAME=value，值不加引号。支持 MODEL_ID、SUMMARY_MODEL_ID 和以 _KEY、_TOKEN、_SECRET 结尾的服务商变量。新增变量还需相应接入代码。</p>
      <textarea aria-label="服务商 .env" spellCheck={false} autoComplete="off" autoCapitalize="off"
        rows={16} style={{ width: "100%", fontFamily: "monospace", lineHeight: 1.65 }}
        value={text} readOnly={busy} onChange={e => {setText(e.target.value); setMessage("");}} />
    </>}
    <div className="row">
      {document && <button className="primary" disabled={!changed || busy} onClick={() => load(true)}>保存文件</button>}
      <button disabled={busy} onClick={() => load(false)}>{document ? "重新加载" : "打开 .env"}</button>
      {document && <button disabled={busy} onClick={close}>关闭文件</button>}
    </div>
    <p role="status">{message}</p>
  </section>;
}
