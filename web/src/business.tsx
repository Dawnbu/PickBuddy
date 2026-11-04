import { attribute, type Attributes } from "./types";
import { useContext, useState, useEffect, type ReactNode } from "react";
import {
  ArrowLeft,
  ArrowUpRight,
  ChevronRight,
  RefreshCw,
  MessagesSquare,
  ClipboardList,
  Package,
  Tags,
  BookOpen,
  ListTree,
  Search,
  Database,
} from "lucide-react";
import { Operations, StatusForm } from "./operations";
import {
  Access,
  api,
  CopyId,
  date,
  Filter,
  Retry,
  states,
  type Fault,
} from "./admin";
import { outcomes, categories } from "./types";
import { Content } from "./trace";

const path = location.pathname,
  section = path.split("/")[2] || "dashboard";
const params = new URLSearchParams(location.search),
  id = params.get("id");
const labels: Record<string, string> = {
  users: "注册账号",
  feedback: "用户反馈",
  sessions: "会话",
  decisions: "选购决策",
  products: "商品规格",
  offers: "商家报价",
  reviews: "口碑内容",
  sources: "数据来源",
  runs: "研究运行",
};
type Account = {
  enabled: boolean;
  status_version: number;
  id: string;
  login: string;
  created: number;
  sessions: number;
  latest: number | null;
};
type Session = {
  owner_id: string | null;
  id: string;
  version: number;
  status: string;
  latest: number | null;
  submissions: number;
  runs: number;
  decisions: number;
};
type Study = {
  rid: string;
  session_id: string;
  version: number;
  created: number;
  status: string;
  summary: string;
  records: number;
  references: number;
  recommend: string[];
  cited?: boolean;
  recommended?: boolean;
};
type Dashboard = {
  users: number;
  account_sessions: number;
  legacy_sessions: number;
  completed: number;
  sessions: number;
  decisions: number;
  runs: number;
  offers: number;
  reviews: number;
  products: number;
  daily: { day: string; count: number }[];
  recent: Session[];
  errors: Fault[];
};
type RecordItem = {
  category?: string;
  attrs?: Attributes;
  source_url?: string;
  locator?: string;
  checked_on?: string;
  batch?: string;
  member_only?: boolean;
  active?: boolean;
  id: string;
  spec: string;
  name: string;
  in_ear: boolean;
  offers: number;
  reviews: number;
  title: string;
  stock: boolean;
  price: number;
  ship: number;
  member_discount: number;
  platform: string;
  seller: string;
  valid_until: string;
  scene: string;
  excerpt: string;
  author: string;
  source: string;
  kind: string;
  date: string;
  commercial: boolean;
  origin: string;
  retrieved: number;
  cited: number;
  group: string;
  count: number;
  specs: string[];
};
type Evidence = Omit<RecordItem, "cited"> & {
  cited: boolean;
  reused: boolean;
  total?: number;
  applied_discount: number;
  day: string;
};
type Decision = Study & {
  scenario: string;
  batch?: string;
  difference: number | null;
  needs: {
    member: boolean | null;
    budget: number | null;
    no_in_ear: boolean | null;
    scene: string;
  };
  evidence: Evidence[];
  sources: { id: string; rid: string | null; seq: number | null }[];
};
type Page<T> = {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  products: Record<string, string>;
  sources: string[];
};
type SessionDetail = Page<Study> & {
  session: Session;
  revisions: { version: number; rid: string; kind: string; fields: string[] }[];
};
type ItemDetail = Page<Study> & {
  record: RecordItem;
  related: string[];
  retrieved: number;
  cited: number;
  recommended: number;
};
type SystemInfo = {
  database: boolean;
  version: string;
  model: string | null;
  scenario: string;
  limits: Record<string, number>;
  roles: Record<string, string[]>;
  memory_jobs: Record<string, number>;
};

export function Load<T>({
  url,
  children,
}: {
  url: string;
  children: (data: T) => ReactNode;
}) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  useEffect(() => {
    api<T>(url)
      .then(setData)
      .catch((e) => setError(e.message));
  }, [url]);
  useEffect(() => {
    if (data && params.get("y")) window.scrollTo(0, Number(params.get("y")));
  }, [data]);
  return error ? (
    <Retry message={error} />
  ) : data ? (
    children(data)
  ) : (
    <div className="empty">正在读取记录…</div>
  );
}
function link(kind: string, values: Record<string, string> = {}) {
  const q = new URLSearchParams(values).toString();
  return "/admin/" + kind + (q ? "?" + q : "");
}
function here(values: Record<string, string>) {
  const q = new URLSearchParams(params);
  if (values.id && params.has("page")) q.set("listPage", params.get("page")!);
  q.delete("page");
  if (values.id === "" && q.has("listPage")) {
    q.set("page", q.get("listPage")!);
    q.delete("listPage");
  }
  q.delete("y");
  Object.entries(values).forEach(([k, v]) => (v ? q.set(k, v) : q.delete(k)));
  return path + (q.size ? "?" + q : "");
}
function money(value?: number) {
  return value == null
    ? "未记录"
    : "¥" + (value / 100).toLocaleString("zh-CN", { maximumFractionDigits: 2 });
}
export function Table({
  columns,
  rows,
}: {
  columns: string[];
  rows: ReactNode[][];
}) {
  return !rows.length ? (
    <div className="empty">
      <Database size={28} />
      暂无匹配记录
    </div>
  ) : (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c}>{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              {row.map((cell, j) => (
                <td key={j} data-label={columns[j]}>
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
export function Pager({
  data: d,
}: {
  data: { page: number; page_size: number; total: number };
}) {
  return (
    <div className="pager">
      <span>共 {d.total} 条</span>
      {d.page > 1 && (
        <a href={here({ page: String(d.page - 1) })}>上一页</a>
      )}第 {d.page} 页
      {d.page * d.page_size < d.total && (
        <a href={here({ page: String(d.page + 1) })}>下一页</a>
      )}
    </div>
  );
}
export function Fields({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="facts">
      {items.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value ?? "未记录"}</dd>
        </div>
      ))}
    </dl>
  );
}
export function Panel({
  title,
  children,
  href,
}: {
  title: string;
  children: ReactNode;
  href?: string;
}) {
  return (
    <section className="panel">
      <div className="panel-title">
        <h2>{title}</h2>
        {href && (
          <a className="accent" href={href}>
            查看全部 <ChevronRight size={15} />
          </a>
        )}
      </div>
      {children}
    </section>
  );
}
function SessionRows({ rows }: { rows: Session[] }) {
  return (
    <Table
      columns={[
        "会话编号",
        "归属",
        "最近研究",
        "需求版本",
        "提交 / 研究",
        "已完成决策",
        "最近状态",
      ]}
      rows={rows.map((s) => [
        <>
          <a
            className="accent"
            href={
              section === "sessions"
                ? here({ id: s.id })
                : link("sessions", { id: s.id })
            }
          >
            <code>{s.id.slice(0, 10)}</code>
          </a>{" "}
          <CopyId id={s.id} />
        </>,
        s.owner_id ? (
          <a href={link("users", { id: s.owner_id })}>
            {s.owner_id.slice(0, 8)}
          </a>
        ) : (
          "历史匿名"
        ),
        s.latest ? date(s.latest) : "未提交",
        "v" + s.version,
        s.submissions + " / " + s.runs,
        s.decisions,
        <span className={"pill " + s.status}>
          {states[s.status] || "空会话"}
        </span>,
      ])}
    />
  );
}
function DashboardPanel({ d }: { d: Dashboard }) {
  const max = Math.max(1, ...d.daily.map((v) => v.count));
  const cards = [
    ["sessions", MessagesSquare],
    ["decisions", ClipboardList],
    ["runs", ListTree],
    ["products", Package],
    ["offers", Tags],
    ["reviews", BookOpen],
  ] as const;
  return (
    <>
      <div className="metrics biz-metrics">
        {cards.map(([key, Icon]) => (
          <a
            key={key}
            href={key === "runs" ? "/admin/runs?days=all" : link(key)}
          >
            <span>
              <Icon size={16} />
              {labels[key]}
              <ArrowUpRight size={14} />
            </span>
            <strong>{d[key]}</strong>
          </a>
        ))}
      </div>
      <div className="filters">
        <a href="/admin/feedback">用户反馈与帮助指标</a>
        <a href="/admin/users">注册账号 {d.users}</a>
        <a href="/admin/sessions?ownership=account">
          账号会话 {d.account_sessions}
        </a>
        <a href="/admin/sessions?ownership=legacy">
          历史匿名 {d.legacy_sessions}
        </a>
        <a href="/admin/runs?days=all&status=Completed">
          已完成研究 {d.completed}
        </a>
      </div>
      <div className="overview-grid">
        <Panel title="近 7 天研究次数" href="/admin/runs?days=week">
          <div className="daily">
            {d.daily.map((v, i) => (
              <div key={v.day}>
                <b>{v.count}</b>
                <i style={{ height: Math.max(2, (98 * v.count) / max) }} />
                <span>
                  {i === 6 ? "今天" : v.day.slice(5).replace("-", "/")}
                </span>
              </div>
            ))}
          </div>
        </Panel>
        <Panel title="最近异常" href="/admin/errors?days=all">
          {d.errors.length ? (
            <div className="alerts">
              {d.errors.map((e) => (
                <a
                  key={e.rid + e.seq}
                  href={"/admin/runs/" + e.rid + "?seq=" + e.seq}
                >
                  <div>
                    {e.message}
                    <small>
                      {e.role} · {date(e.at)}
                    </small>
                  </div>
                  <ChevronRight size={15} />
                </a>
              ))}
            </div>
          ) : (
            <div className="empty">暂无异常记录</div>
          )}
        </Panel>
      </div>
      <Panel title="最近会话" href="/admin/sessions">
        <SessionRows rows={d.recent} />
      </Panel>
    </>
  );
}
function StudyRows({
  rows,
  usage = false,
}: {
  rows: Study[];
  usage?: boolean;
}) {
  return (
    <Table
      columns={[
        "开始时间 / Run ID",
        "研究摘要",
        "状态",
        "证据 / 引用",
        usage ? "关联方式" : "推荐规格",
        "详情",
      ]}
      rows={rows.map((r) => [
        <>
          {date(r.created)}
          <small>
            <code>{r.rid.slice(0, 10)}</code>
            <CopyId id={r.rid} />
          </small>
        </>,
        <>
          {r.summary}
          <small>
            <a href={link("sessions", { id: r.session_id })}>
              会话 {r.session_id.slice(0, 8)} · v{r.version}
            </a>
          </small>
        </>,
        <span className={"pill " + r.status}>{states[r.status]}</span>,
        r.records + " / " + r.references,
        usage ? (
          <>
            {r.cited ? "已引用" : "仅检索"}
            {r.recommended && " · 已推荐"}
          </>
        ) : r.recommend.length ? (
          r.recommend.map((s) => (
            <a className="spec-link" key={s} href={link("products", { id: s })}>
              {s}
            </a>
          ))
        ) : (
          "—"
        ),
        <div className="row-actions">
          {r.status === "Completed" && (
            <a
              className="accent"
              href={
                section === "decisions"
                  ? here({ id: r.rid })
                  : link("decisions", { id: r.rid })
              }
            >
              决策详情
            </a>
          )}
          <a href={"/admin/runs/" + r.rid}>Trace</a>
        </div>,
      ])}
    />
  );
}
function SessionPanel({ d }: { d: SessionDetail }) {
  const s = d.session;
  return (
    <>
      <Panel title={s.owner_id ? "账号选购会话" : "匿名选购会话"}>
        {s.owner_id && (
          <a href={link("users", { id: s.owner_id })}>
            所属账号 · {s.owner_id.slice(0, 10)}
          </a>
        )}
        <Fields
          items={[
            [
              "会话编号",
              <>
                {s.id} <CopyId id={s.id} />
              </>,
            ],
            ["当前版本", "v" + s.version],
            ["有效提交", s.submissions],
            ["研究轮数", s.runs],
            ["已完成决策", s.decisions],
            ["最近状态", states[s.status] || "未提交"],
          ]}
        />
      </Panel>
      {d.revisions.length > 0 && (
        <Panel title="需求修订">
          <Table
            columns={["版本", "类型", "变更字段", "研究"]}
            rows={d.revisions.map((v) => [
              "v" + v.version,
              (
                {
                  message: "提问",
                  replace: "替换",
                  reply: "补充",
                  skip: "跳过",
                  edit_needs: "修改条件",
                } as Record<string, string>
              )[v.kind],
              v.fields.join("、") || "—",
              <a href={"/admin/runs/" + v.rid}>查看执行</a>,
            ])}
          />
        </Panel>
      )}
      <Panel title="研究时间线 · 最新在前">
        <StudyRows rows={d.items} />
        <Pager data={d} />
      </Panel>
    </>
  );
}
function DecisionPanel({ d }: { d: Decision }) {
  const n = d.needs;
  const linked = (e: Evidence) =>
    e.id.startsWith("P")
      ? link("products", { id: e.spec })
      : link(e.id.startsWith("R") ? "reviews" : "offers", { id: e.id });
  const specs = [
    ...new Set(
      d.evidence.filter((e) => !e.id.startsWith("R")).map((e) => e.spec),
    ),
  ];
  return (
    <>
      <section className="panel">
        <div className="panel-title">
          <h2>{d.summary}</h2>
          <div className="row-actions">
            <a href={link("sessions", { id: d.session_id })}>所属会话</a>
            <a className="accent" href={"/admin/runs/" + d.rid}>
              查看 Trace <ArrowUpRight size={15} />
            </a>
          </div>
        </div>
        <Fields
          items={[
            [
              "Run ID",
              <>
                {d.rid} <CopyId id={d.rid} />
              </>,
            ],
            ["开始时间", date(d.created)],
            ["数据批次", d.batch || d.scenario],
            ["预算", n.budget == null ? "未指定" : n.budget + " 元"],
            [
              "会员",
              n.member == null ? "未确认" : n.member ? "已具备" : "不使用",
            ],
            ["使用场景", n.scene || "未记录"],
            d.batch ? ["商品品类", d.evidence.find((e) => e.category)?.category || "未记录"] : ["佩戴限制", n.no_in_ear ? "非入耳" : "未指定"],
            ["推荐规格", d.recommend.join("、") || "无推荐"],
            ["两款差价", money(d.difference ?? undefined)],
          ]}
        />
        <Content
          label="查看提问与回答"
          url={"/runs/" + d.rid + "/content?section=conversation"}
        />
      </section>
      <Panel title="当时的候选与核价">
        <Table
          columns={["商品规格", "最低到手价", "当时条件下的判断"]}
          rows={specs.map((spec) => {
            const items = d.evidence.filter((e) => e.spec === spec);
            const product = items.find((e) => e.id.startsWith("P"));
            const offers = items.filter((e) => e.total != null);
            const min = offers.length
              ? Math.min(...offers.map((e) => e.total!))
              : undefined;
            const why = d.recommend.includes(spec)
              ? "已推荐"
              : product?.in_ear && n.no_in_ear
                ? "入耳式与要求冲突"
                : min == null
                  ? "报价待核实"
                  : n.budget != null && min > n.budget * 100
                    ? "超出预算"
                    : "未推荐";
            return [
              <a className="accent" href={link("products", { id: spec })}>
                {product?.name || spec}
              </a>,
              money(min),
              why,
            ];
          })}
        />
      </Panel>
      <Panel title="研究依据 · 当时快照">
        <Table
          columns={["依据", "规格", "当时的记录", "使用情况", "原始调用"]}
          rows={d.evidence.map((e) => {
            const ref = d.sources.find((s) => s.id === e.id);
            return [
              <a className="accent" href={linked(e)}>
                {e.id} <ArrowUpRight size={13} />
              </a>,
              e.spec,
              e.total != null ? (
                <>
                  {e.platform} · {e.seller}
                  <small>
                    {money(e.price)} + 运费 {money(e.ship)} − 优惠{" "}
                    {money(e.applied_discount)} = {money(e.total)} · {e.day}
                  </small>
                </>
              ) : (
                e.name ||
                [e.scene, e.source, e.kind, e.commercial ? "付费合作" : ""]
                  .filter(Boolean)
                  .join(" · ")
              ),
              <>
                {e.cited ? "已引用" : "仅检索"}
                {e.reused && " · 复用"}
              </>,
              ref?.rid ? (
                <a href={"/admin/runs/" + ref.rid + "?seq=" + ref.seq}>
                  {ref.rid.slice(0, 8)} · #{ref.seq}
                </a>
              ) : (
                "未记录"
              ),
            ];
          })}
        />
      </Panel>
    </>
  );
}

const flags: Record<string, Record<string, string>> = {
  products: { open: "非入耳式", in_ear: "入耳式" },
  offers: { stock: "有库存", unavailable: "无库存", discount: "有会员优惠" },
  reviews: { commercial: "付费合作", repost: "转载" },
};
function Filters({
  products,
  sources,
}: {
  products?: Record<string, string>;
  sources?: string[];
}) {
  const session = section === "sessions",
    decision = section === "decisions";
  return (
    <form
      className="filters"
      onSubmit={(e) => {
        e.preventDefault();
        const q = new URLSearchParams();
        new FormData(e.currentTarget).forEach((v, k) => {
          if (String(v).trim()) q.set(k, String(v).trim());
        });
        location.href = path + (q.size ? "?" + q : "");
      }}
    >
      <input
        aria-label="关键词"
        placeholder={
          section === "feedback"
            ? "账号、会话、Run 或反馈编号"
            : section === "users"
              ? "完整账号编号或登录名"
              : session
                ? "会话编号"
                : decision
                  ? "Run 或会话编号"
                  : section === "reviews"
                    ? "编号、作者、片段或场景"
                    : "搜索编号、名称或来源"
        }
        name="q"
        maxLength={
          section === "feedback"
            ? 100
            : session || decision || section === "users"
              ? 64
              : 120
        }
        defaultValue={params.get("q") || ""}
      />
      {section === "feedback" && (
        <>
          <Filter name="category" title="全部反馈" options={feedbackLabels} />
          <input type="hidden" name="month" value={params.get("month") || ""} />
        </>
      )}
      {session && (
        <Filter
          name="ownership"
          title="全部归属"
          options={{ account: "账号会话", legacy: "历史匿名" }}
        />
      )}
      {session && (
        <Filter
          name="status"
          title="全部状态"
          options={{ ...states, Empty: "空会话" }}
        />
      )}
      {["products","offers","reviews"].includes(section) && (
        <Filter name="category" title="全部品类" options={Object.fromEntries(
          ["耳机","手机","笔记本","平板","相机","扫地机器人"].map((s) => [s,s])
        )} />
      )}
      {products && ["offers", "reviews", "decisions"].includes(section) && (
        <Filter name="spec" title="全部规格" options={products} />
      )}
      {sources?.length !== 0 && sources && section !== "sources" && (
        <Filter
          name="source"
          title="全部来源"
          options={Object.fromEntries(sources.map((s) => [s, s]))}
        />
      )}
      {flags[section] && (
        <Filter name="flag" title="全部属性" options={flags[section]} />
      )}
      {decision && (
        <>
          <Filter
            name="outcome"
            title="全部结论"
            options={{ recommended: "有推荐", none: "无推荐" }}
          />
          <input
            name="evidence"
            aria-label="引用编号"
            placeholder="引用编号"
            defaultValue={params.get("evidence") || ""}
          />
        </>
      )}
      <button className="primary">
        <Search size={14} />
        查询
      </button>
      <a href={path}>重置</a>
    </form>
  );
}
function Catalog({ d }: { d: Page<RecordItem> }) {
  const cells: Record<string, string[]> = {
    products: ["规格 / 名称", "品类", "报价", "口碑"],
    offers: ["报价 / 商家", "规格", "标价 + 运费", "会员优惠", "库存"],
    reviews: ["口碑 / 场景", "规格", "来源 / 作者", "类型", "发布日期"],
    sources: ["来源名称", "类型", "覆盖规格", "记录数"],
  };
  const columns =
    section === "sources" ? cells.sources : [...cells[section], "检索 / 引用"];
  return (
    <section className="panel">
      <Filters products={d.products} sources={d.sources} />
      <Table
        columns={columns}
        rows={d.items.map((r) => {
          const name = (
            <a className="accent" href={here({ id: r.id })}>
              {r.id} · {r.name || r.platform || r.scene}
              <ChevronRight size={14} />
            </a>
          );
          const spec = (
            <a href={link("products", { id: r.spec })}>{d.products[r.spec]}</a>
          );
          const counts = r.retrieved + " / " + r.cited;
          if (section === "products")
            return [
              name,
              r.category || (r.in_ear ? "入耳式" : "非入耳式"),
              <a href={link("offers", { spec: r.spec })}>{r.offers} 条</a>,
              <a href={link("reviews", { spec: r.spec })}>{r.reviews} 条</a>,
              counts,
            ];
          if (section === "offers")
            return [
              <>
                {name}
                <small>{r.seller}</small>
              </>,
              spec,
              money(r.price) + " + " + money(r.ship),
              r.member_only ? "会员专享" : money(r.member_discount),
              r.active === false ? "已过期" : r.stock ? "有货" : "缺货",
              counts,
            ];
          if (section === "reviews")
            return [
              name,
              spec,
              <>
                {r.source}
                <small>{r.author}</small>
              </>,
              r.commercial ? r.kind + " · 付费合作" : r.kind,
              r.date,
              counts,
            ];
          return [
            <a className="accent" href={link(r.group, { source: r.source })}>
              {r.source} <ArrowUpRight size={14} />
            </a>,
            labels[r.group],
            r.specs.map((s) => (
              <a
                className="spec-link"
                key={s}
                href={link("products", { id: s })}
              >
                {s}
              </a>
            )),
            r.count,
          ];
        })}
      />
      <Pager data={d} />
    </section>
  );
}
function ItemPanel({ d }: { d: ItemDetail }) {
  const r = d.record,
    prod = section === "products",
    relation = params.get("relation");
  const values: [string, ReactNode][] = [
    ["记录编号", r.id],
    [
      "商品规格",
      <a className="accent" href={link("products", { id: r.spec })}>
        {d.products[r.spec]}
      </a>,
    ],
  ];
  if (r.batch) values.push(["数据批次", r.batch], ["品类", r.category]);
  if (r.source_url) values.push(["厂商资料", <a className="accent" href={r.source_url} target="_blank" rel="noreferrer">{r.locator} · {r.checked_on}</a>]);
  if (r.attrs) {
    for (const [key, value] of Object.entries(r.attrs))
      values.push([key.split("_")[0], attribute(key,value)]);
  } else if (prod) values.push(["佩戴方式", r.in_ear ? "入耳式" : "非入耳式"]);
  if (prod)
    values.push(
      [
        "商家报价",
        <a className="accent" href={link("offers", { spec: r.spec })}>
          {r.offers} 条报价
        </a>,
      ],
      [
        "口碑内容",
        <a className="accent" href={link("reviews", { spec: r.spec })}>
          {r.reviews} 条口碑
        </a>,
      ],
    );
  if (section === "offers")
    values.push(
      ["报价标题", r.title],
      [
        "平台",
        <a href={link("offers", { source: r.platform })}>{r.platform}</a>,
      ],
      ["卖家", r.seller],
      ["标价", money(r.price)],
      ["运费", money(r.ship)],
      ["库存", r.stock ? "有货" : "缺货"],
      ["会员优惠", r.member_only ? "会员专享" : money(r.member_discount)],
      r.batch ? ["报价截止", r.valid_until + (r.active ? "" : " · 已过期")] : ["优惠截止日（不含）", r.member_discount ? r.valid_until : "无优惠"],
    );
  if (section === "reviews")
    values.push(
      ["适用场景", r.scene],
      [
        "内容来源",
        <a href={link("reviews", { source: r.source })}>{r.source}</a>,
      ],
      ["作者", r.author],
      ["发布日期", r.date],
      ["类型", r.kind],
      ["商业关系", r.commercial ? "付费合作" : "未标记合作"],
      [
        "原始出处",
        <a className="accent" href={link("reviews", { id: r.origin })}>
          {r.origin}
        </a>,
      ],
      [
        "同源记录",
        d.related.length
          ? d.related.map((key) => (
              <a
                key={key}
                className="spec-link"
                href={link("reviews", { id: key })}
              >
                {key}
              </a>
            ))
          : "无",
      ],
    );
  return (
    <>
      <Panel title={r.name || r.title || r.id + " · " + r.scene}>
        <Fields items={values} />
        {r.excerpt && <blockquote>{r.excerpt}</blockquote>}
      </Panel>
      <section className="panel">
        <div className="panel-title">
          <h2>关联研究</h2>
          <div className="toggle">
            {[
              ["", "全部检索 " + d.retrieved],
              ["cited", "已引用 " + d.cited],
              ...(prod ? [["recommended", "已推荐 " + d.recommended]] : []),
            ].map(([k, v]) => (
              <button
                key={k}
                aria-pressed={(relation || "") === k}
                onClick={() => (location.href = here({ relation: k }))}
              >
                {v}
              </button>
            ))}
          </div>
        </div>
        <StudyRows rows={d.items} usage />
        <Pager data={d} />
      </section>
    </>
  );
}
function SystemPanel({ d }: { d: SystemInfo }) {
  return (
    <>
      <Panel title="当前服务">
        <Fields
          items={[
            ["应用版本", "v" + d.version],
            ["PostgreSQL", d.database ? "已连接" : "连接失败"],
            ["数据环境", "本地目录 · " + d.scenario],
            ["配置模型", d.model || "未配置"],
            ["运行方式", "单机 · 单进程"],
            ["后台权限", "分角色授权"],
          ]}
        />
      </Panel>
      <Panel title="每次研究的执行上限">
        <Fields
          items={[
            ["模型请求", d.limits.models + " 次"],
            ["数据工具", d.limits.tools + " 次"],
            ["Token 预算", d.limits.tokens.toLocaleString()],
            ["执行时间", d.limits.seconds + " 秒"],
          ]}
        />
      </Panel>
      <Panel title="记忆整理任务">
        <Fields
          items={Object.entries({
            pending: "待处理",
            running: "整理中",
            done: "已完成",
            failed: "失败",
            discarded: "已失效",
          }).map(([k, v]) => [v, String(d.memory_jobs[k] || 0)])}
        />
      </Panel>
      <Panel title="Agent 工具权限">
        <Table
          columns={["角色", "可用工具"]}
          rows={Object.entries(d.roles).map(([role, tools]) => [
            role,
            tools.length ? tools.join("、") : "协调与委派",
          ])}
        />
      </Panel>
    </>
  );
}
const feedbackLabels: Record<string, string> = {
  helpful: "有帮助",
  unhelpful: "无帮助",
  ...categories,
};
type FeedbackRow = {
  category: string;
  id: string;
  message_id: string;
  owner_id: string;
  sid: string;
  rid: string;
  version: number;
  created_at: string;
};
type Feedback = Page<FeedbackRow> & {
  month: string;
  metrics: Record<string, number | null>;
  outcomes: Record<string, number>;
  corrections: Record<string, number>;
};
type FeedbackDetail = Pick<
  FeedbackRow,
  "category" | "sid" | "rid" | "message_id" | "version"
> & {
  body: string;
  detail: string;
  evidence_id: string;
  evidence: Evidence | null;
  refs: Evidence[];
  source: { seq: number; rid: string } | null;
  completed: boolean;
};
function FeedbackList({ d }: { d: Feedback }) {
  const access = useContext(Access);
  const m = d.metrics;
  const rate = (field: string, n: string, den: string) =>
    m[field] === null
      ? "暂无数据"
      : String(m[field]) + "% · " + m[n] + " / " + m[den];
  return (
    <>
      <Panel title="决策帮助">
        <div className="filters">
          <input
            type="month"
            aria-label="帮助月份"
            defaultValue={d.month}
            onChange={(e) => {
              if (e.target.value)
                location.href = here({ month: e.target.value });
            }}
          />
          <span>
            按北京时间统计。用户确认决定并对同一回复评为「有帮助」，每月计一次。
          </span>
        </div>
        <Fields
          items={[
            ["当月有效帮助用户", m.monthly_users + " 人"],
            ["累计决定记录率", rate("decision_rate", "decided", "sessions")],
            ["累计评价覆盖率", rate("coverage", "rated", "replies")],
            ["累计有帮助比例", rate("helpful_rate", "helpful", "rated")],
          ]}
        />
      </Panel>
      <div className="overview-grid">
        <Panel title="当前决定分布">
          <Fields
            items={Object.entries(outcomes).map(([key, label]) => [
              label,
              d.outcomes[key] || 0,
            ])}
          />
        </Panel>
        <Panel title="累计纠错分布">
          <Fields
            items={Object.entries(categories).map(([key, label]) => [
              label,
              d.corrections[key] || 0,
            ])}
          />
        </Panel>
      </div>
      <Panel title="全部反馈">
        <Filters />
        <Table
          columns={["提交时间", "反馈类型", "账号", "会话", "需求版本", "研究"]}
          rows={d.items.map((r) => [
            new Date(r.created_at).toLocaleString("zh-CN", {
              timeZone: "Asia/Shanghai",
            }),
            access.sensitive ? (
              <a className="accent" href={here({ id: r.id })}>
                {feedbackLabels[r.category]} <ChevronRight size={14} />
              </a>
            ) : (
              feedbackLabels[r.category]
            ),
            <a href={link("users", { id: r.owner_id })}>
              {r.owner_id.slice(0, 10)}
            </a>,
            <a href={link("sessions", { id: r.sid })}>{r.sid.slice(0, 10)}</a>,
            "v" + r.version,
            <a href={link("runs/" + r.rid)}>查看 Trace</a>,
          ])}
        />
        <Pager data={d} />
      </Panel>
    </>
  );
}
function FeedbackPanel({ d }: { d: FeedbackDetail }) {
  const evidence = d.evidence ? [d.evidence] : d.refs;
  return (
    <>
      <Panel title={feedbackLabels[d.category]}>
        <Fields
          items={[
            ["回复编号", d.message_id],
            ["需求版本", "v" + d.version],
            [
              "关联研究",
              <a className="accent" href={link("runs/" + d.rid)}>
                查看 Trace
              </a>,
            ],
            [
              "来源",
              <a className="accent" href={link("sessions", { id: d.sid })}>
                查看会话
              </a>,
            ],
          ]}
        />
        {d.detail && (
          <>
            <Fields items={[["问题说明", d.detail]]} />
            <div className="filters">
              <a className="accent" href={link("tickets", { id: id! })}>
                打开关联工单
              </a>
              {d.source?.seq && (
                <a
                  className="accent"
                  href={link("runs/" + d.source.rid, {
                    seq: String(d.source.seq),
                  })}
                >
                  查看原始工具调用
                </a>
              )}
            </div>
          </>
        )}
      </Panel>
      <Panel title="当时的回复">
        <Fields items={[["AI 回复", d.body]]} />
      </Panel>
      <Panel title={d.evidence ? "纠错对应的原始依据" : "当时引用的依据"}>
        {d.evidence_id && <Fields items={[["原始证据编号", d.evidence_id]]} />}
        {evidence.length > 0 ? (
          <Table
            columns={["规格", "来源", "当时内容"]}
            rows={evidence.map((e) => [
              e.spec,
              e.source || e.platform || "商品资料",
              e.excerpt ||
                e.name ||
                [e.title, e.seller, money(e.total)].join(" · "),
            ])}
          />
        ) : (
          <div className="empty">未引用商品或口碑</div>
        )}
        {d.completed && (
          <div className="filters">
            <a className="accent" href={link("decisions", { id: d.rid })}>
              查看完整研究与证据
            </a>
          </div>
        )}
      </Panel>
    </>
  );
}
export default function Business({ title }: { title: string }) {
  const access = useContext(Access);
  if (["staff", "audit", "tickets"].includes(section))
    return <Operations section={section} title={title} />;
  const query = new URLSearchParams(params);
  query.delete("id");
  query.delete("y");
  if (id)
    for (const key of Array.from(query.keys()))
      if (!["page", "relation"].includes(key)) query.delete(key);
  const catalog = ["products", "offers", "reviews", "sources"].includes(
    section,
  );
  const url =
    (catalog ? "/catalog/" : "/") +
    section +
    (id ? "/" + encodeURIComponent(id) : "") +
    "?" +
    query;
  const notes: Record<string, string> = {
    dashboard: "全站累计数据 · 研究趋势按北京时间统计",
    feedback: "仅展示主动评价和纠错 · 详情已脱敏",
    users: "按登录名或账号编号精确查找 · 仅展示脱敏摘要",
    sessions: "账号会话和历史匿名记录 · 同一会话可包含多次研究",
    decisions: "已完成的研究 · 保留当时的条件与依据",
    products: "本地商品库 · 检索与引用按研究轮次去重",
    offers: "模拟报价 · 历史到手价以当时的核价结果为准",
    reviews: "口碑资料 · 转载按独立记录展示",
    sources: "本地数据 · 按平台与内容来源分别统计",
    system: "只读配置摘要 · 不调用模型服务",
  };
  return (
    <div className={section === "feedback" ? "biz feedback" : "biz"}>
      {id && (
        <a className="back" href={here({ id: "", relation: "" })}>
          <ArrowLeft size={15} />
          返回{title}
        </a>
      )}
      <div className="report-head">
        <div>
          <h1>{id ? labels[section] + "详情" : title}</h1>
          <small>{notes[section]}</small>
        </div>
        <button className="outline" onClick={() => location.reload()}>
          <RefreshCw size={14} />
          刷新
        </button>
      </div>
      {section === "feedback" ? (
        id ? (
          <Load<FeedbackDetail> url={url}>
            {(d) => <FeedbackPanel d={d} />}
          </Load>
        ) : (
          <Load<Feedback> url={url}>{(d) => <FeedbackList d={d} />}</Load>
        )
      ) : section === "users" ? (
        id ? (
          <Load<Page<Session> & { user: Account }> url={url}>
            {(d) => (
              <>
                <Panel title="账号摘要">
                  <Fields
                    items={[
                      ["账号编号", d.user.id],
                      ["登录名", d.user.login],
                      ["注册时间", date(d.user.created)],
                      ["状态", d.user.enabled ? "正常" : "已停用"],
                      ["会话数", d.user.sessions],
                    ]}
                  />
                </Panel>
                {access.role === "owner" && <StatusForm user={d.user} />}
                <Panel title="选购会话">
                  <SessionRows rows={d.items} />
                  <Pager data={d} />
                </Panel>
              </>
            )}
          </Load>
        ) : (
          <Load<Page<Account>> url={url}>
            {(d) => (
              <section className="panel">
                <Filters />
                <Table
                  columns={[
                    "账号编号",
                    "登录名",
                    "账号状态",
                    "注册时间",
                    "会话数",
                    "最近研究",
                  ]}
                  rows={d.items.map((u) => [
                    <a className="accent" href={here({ id: u.id })}>
                      {u.id.slice(0, 10)}
                    </a>,
                    u.login,
                    u.enabled ? "正常" : "已停用",
                    date(u.created),
                    u.sessions,
                    u.latest ? date(u.latest) : "暂无",
                  ])}
                />
                <Pager data={d} />
              </section>
            )}
          </Load>
        )
      ) : section === "dashboard" ? (
        <Load<Dashboard> url={url}>{(d) => <DashboardPanel d={d} />}</Load>
      ) : section === "system" ? (
        <Load<SystemInfo> url={url}>{(d) => <SystemPanel d={d} />}</Load>
      ) : catalog ? (
        id ? (
          <Load<ItemDetail> url={url}>{(d) => <ItemPanel d={d} />}</Load>
        ) : (
          <Load<Page<RecordItem>> url={url}>{(d) => <Catalog d={d} />}</Load>
        )
      ) : id ? (
        section === "sessions" ? (
          <Load<SessionDetail> url={url}>{(d) => <SessionPanel d={d} />}</Load>
        ) : (
          <Load<Decision> url={url}>{(d) => <DecisionPanel d={d} />}</Load>
        )
      ) : section === "sessions" ? (
        <Load<Page<Session>> url={url}>
          {(d) => (
            <section className="panel">
              <Filters />
              <SessionRows rows={d.items} />
              <Pager data={d} />
            </section>
          )}
        </Load>
      ) : (
        <Load<Page<Study>> url={url}>
          {(d) => (
            <section className="panel">
              <Filters products={d.products} />
              <StudyRows rows={d.items} />
              <Pager data={d} />
            </section>
          )}
        </Load>
      )}
    </div>
  );
}
