import { createContext, useState, useEffect, type FormEvent } from "react";
import {
  UserCog,
  ListChecks,
  ScrollText,
  LayoutDashboard,
  Users,
  MessagesSquare,
  MessageSquareText,
  ClipboardList,
  Package,
  Tags,
  BookOpen,
  DatabaseZap,
  Gauge,
  Settings2,
  Menu,
  X,
  ListTree,
  TriangleAlert,
  LogOut,
  RefreshCw,
  ArrowUpRight,
  Copy,
  ChevronRight,
  ShieldCheck,
  Clock3,
  Activity,
  CheckCircle2,
  CircleDashed,
  Database,
  Cpu,
  Wrench,
  Layers,
  Ban,
} from "lucide-react";
import { Brand } from "./main";
import Trace from "./trace";
import ToolHealth, {tools as toolNames} from "./toolHealth";
import Business from "./business";
import { AgentConfigs, EvalCenter } from "./agents";
import { Knowledge, Evaluations } from "./knowledge";
import "./admin.css";
import "./business.css";

const base = "/api/admin",
  path = location.pathname,
  params = new URLSearchParams(location.search);
const loginPath = "/admin/login";
const isLogin = path === loginPath;
const channel = new BroadcastChannel("pb-admin-session");
const abort = new AbortController();
type User = {
  username: string;
  expires: number;
  role: string;
  sensitive: boolean;
};
export const Access = createContext<User>({
  username: "",
  expires: 0,
  role: "viewer",
  sensitive: false,
});
export const roleNames: Record<string, string> = {
  owner: "主管理员",
  operator: "运营",
  reviewer: "复核",
  publisher: "发布",
  viewer: "只读",
};

let expired = false;
function leave(back = true) {
  if (expired) return;
  expired = true;
  abort.abort();
  document.getElementById("root")!.hidden = true;
  location.replace(
    loginPath +
      (back ? "?next=" + encodeURIComponent(path + location.search) : ""),
  );
}
export async function api<T>(url: string, body?: object): Promise<T> {
  const response = await fetch(base + url, {
    signal: abort.signal,
    cache: "no-store",
    ...(body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : {}),
  });
  if (response.status === 401 && !isLogin) leave();
  if (!response.ok) {
    if ([403, 409, 422].includes(response.status))
      throw Error((await response.json()).detail || "请核对权限或刷新页面");
    const wait = response.headers.get("Retry-After");
    throw Error(
      response.status === 429
        ? "尝试过多，请在 " + wait + " 秒后再试"
        : response.status === 401
          ? "账号或密码错误"
          : response.status === 503
            ? "后台未启用，请在本机配置管理员账号"
            : response.status === 404
              ? "未找到这条记录"
              : response.status === 422
                ? "请检查查询条件"
                : "暂时无法读取数据，请稍后重试",
    );
  }
  return response.json();
}
function Login() {
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  async function login(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    try {
      await api("/login", Object.fromEntries(new FormData(e.currentTarget)));
      const next = params.get("next") || "";
      location.replace(allowedPage(next) ? next : "/admin");
    } catch (err) {
      setMessage((err as Error).message);
      setBusy(false);
    }
  }
  return (
    <div className="ops login">
      <form onSubmit={login}>
        <Brand />
        <h1>管理员登录</h1>
        <p>登录后查看业务数据与运行记录</p>
        <label>
          账号
          <input
            autoComplete="username"
            name="username"
            required
            autoFocus
            maxLength={128}
          />
        </label>
        <label>
          密码
          <input
            autoComplete="current-password"
            type="password"
            name="password"
            required
            maxLength={1024}
          />
        </label>
        {message && <p role="alert">{message}</p>}
        <button className="primary" disabled={busy}>
          {busy ? "正在登录…" : "登录"}
        </button>
        <small>
          <ShieldCheck size={15} /> 仅供本机管理员使用
        </small>
      </form>
    </div>
  );
}

const nav = [
  { href: "/admin", icon: LayoutDashboard, label: "全站概览" },
  {
    href: "/admin/sessions",
    icon: MessagesSquare,
    label: "会话管理",
    group: "业务数据",
  },
  { href: "/admin/users", icon: Users, label: "账号管理" },
  { href: "/admin/decisions", icon: ClipboardList, label: "选购决策" },
  { href: "/admin/feedback", icon: MessageSquareText, label: "用户反馈" },
  { href: "/admin/community", icon: MessagesSquare, label: "社区审核" },
  { href: "/admin/tickets", icon: ListChecks, label: "工单中心" },
  { href: "/admin/products", icon: Package, label: "商品规格" },
  { href: "/admin/offers", icon: Tags, label: "商家报价" },
  { href: "/admin/reviews", icon: BookOpen, label: "口碑内容" },
  { href: "/admin/sources", icon: DatabaseZap, label: "数据来源" },
  { href: "/admin/knowledge", icon: BookOpen, label: "知识库", group: "知识与评测" },
  { href: "/admin/evaluations", icon: ListChecks, label: "评测中心" },
  { href: "/admin/agent-configs", icon: Settings2, label: "Agent 配置" },
  {
    href: "/admin/runtime",
    icon: Gauge,
    label: "运行概览",
    group: "运行与诊断",
  },
  { href: "/admin/runs", icon: ListTree, label: "运行记录" },
  { href: "/admin/errors", icon: TriangleAlert, label: "错误记录" },
  {
    href: "/admin/system",
    icon: Settings2,
    label: "系统信息",
    group: "系统管理",
  },
  { href: "/admin/staff", icon: UserCog, label: "后台成员" },
  { href: "/admin/audit", icon: ScrollText, label: "审计记录" },
];
export function allowedPage(value: string) {
  const p = value.split("?")[0];
  return (
    nav.some((item) => item.href === p) ||
    /^\/admin\/runs\/[a-f0-9]{32}$/.test(p)
  );
}
export default function Admin() {
  const [user, setUser] = useState<User>();
  const [menuOpen, setMenuOpen] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (isLogin) return;
    let timer: number;
    channel.onmessage = () => leave(false);
    async function verify() {
      try {
        const me = await api<User>("/me");
        setUser(me);
        requestAnimationFrame(() =>
          document
            .querySelector("nav [aria-current]")
            ?.scrollIntoView({ inline: "nearest", block: "nearest" }),
        );
        window.clearTimeout(timer);
        timer = window.setTimeout(
          () => leave(),
          Math.max(0, me.expires * 1000 - Date.now()),
        );
      } catch (err) {
        setUser(undefined);
        setError((err as Error).message);
      }
    }
    void verify();
    const hide = () => {
      document.getElementById("root")!.hidden = true;
    };
    const restore = (e: PageTransitionEvent) => {
      if (e.persisted) location.reload();
    };
    window.addEventListener("pagehide", hide);
    window.addEventListener("pageshow", restore);
    return () => {
      clearTimeout(timer);
      window.removeEventListener("pagehide", hide);
      window.removeEventListener("pageshow", restore);
    };
  }, []);
  async function logout() {
    try {
      await api("/logout", {});
      channel.postMessage("logout");
      leave(false);
    } catch {
      setError("退出失败，请检查连接后重试");
    }
  }
  if (isLogin) return <Login />;
  if (!user)
    return (
      <div className="ops blank">
        {error ? <Retry message={error} /> : "正在验证管理员身份…"}
      </div>
    );
  const permitted = (href: string) =>
    user.role === "owner" ||
    (href === "/admin/community"
      ? user.role === "reviewer"
      : !["/admin/staff", "/admin/audit"].includes(href));
  const trace = path.startsWith("/admin/runs/");
  function remember(e: React.MouseEvent) {
    const anchor = (e.target as HTMLElement).closest("a");
    if (
      !anchor ||
      !anchor.pathname.startsWith("/admin/runs/") ||
      e.ctrlKey ||
      e.metaKey
    )
      return;
    const q = new URLSearchParams(anchor.search);
    if (trace) return;
    q.set("back", path + location.search);
    q.set("y", String(Math.round(scrollY)));
    anchor.search = q.toString();
  }
  return (
    <div className="ops shell" onClick={remember}>
      <aside>
        <div className="nav-heading">
          <Brand />
          <button
            className="menu-btn"
            aria-label="后台导航"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen(!menuOpen)}
          >
            {menuOpen ? <X size={21} /> : <Menu size={21} />}
          </button>
        </div>
        <nav className={menuOpen ? "expanded" : ""}>
          {nav
            .filter((n) => permitted(n.href))
            .map((n) => (
              <div key={n.href}>
                {n.group && <div className="section-label">{n.group}</div>}
                <a
                  href={n.href}
                  aria-current={
                    path === n.href || (trace && n.href.endsWith("runs"))
                      ? "page"
                      : undefined
                  }
                >
                  <n.icon size={18} />
                  {n.label}
                </a>
              </div>
            ))}
        </nav>
        <div className="readonly">
          <ShieldCheck size={16} /> {roleNames[user.role]} ·{" "}
          {user.sensitive ? "已授权详情" : "仅摘要"}
        </div>
      </aside>
      <div className="workspace">
        <div className="topstrip">
          <span>
            管理后台 <ChevronRight size={14} />{" "}
            {trace ? "Trace 详情" : nav.find((n) => n.href === path)?.label}
          </span>
          <span>
            <b>{user.username}</b>
            <button onClick={logout}>
              <LogOut size={15} />
              退出登录
            </button>
          </span>
        </div>
        <Access.Provider value={user}>
          <div className="canvas">
            {error && <p role="alert">{error}</p>}
            {!permitted(path) ? (
              <p>当前账号无权访问此页面</p>
            ) : path === "/admin/knowledge" ? (
              <Knowledge />
            ) : path === "/admin/evaluations" ? (
              <EvalCenter><Evaluations /></EvalCenter>
            ) : path === "/admin/agent-configs" ? (
              <AgentConfigs />
            ) : path === "/admin/community" ? (
              <CommunityReview />
            ) : trace ? (
              <Trace
                rid={path.split("/").at(-1)!}
                target={Number(params.get("seq"))}
              />
            ) : ["/admin/runtime", "/admin/runs", "/admin/errors"].includes(
                path,
              ) ? (
              <Report />
            ) : (
              <Business title={nav.find((n) => n.href === path)!.label} />
            )}
          </div>
        </Access.Provider>
      </div>
    </div>
  );
}

export const states: Record<string, string> = {
  Pending: "待执行",
  Running: "执行中",
  WaitingChildren: "等待检索",
  Recovering: "恢复中",
  WaitingUser: "等待回答",
  Completed: "已完成",
  Failed: "失败",
  Cancelled: "已取消",
};
export const impacts: Record<string, string> = {
  failed: "整轮失败",
  partial: "部分结果",
  recovered: "已恢复",
  pending: "处理中",
  unknown: "未确定",
};
export type RunRow = {
  rid: string;
  session_id: string;
  created: number;
  ended: number | null;
  summary: string;
  status: string;
  impact: string;
  recovered: boolean;
  models: number;
  tools: number;
  tokens: number | null;
  estimated: boolean;
  legacy: boolean;
};
export type Fault = {
  rid: string;
  seq: number;
  at: number;
  role: string;
  code: string;
  message: string;
  source?: string;
  tool?: string;
  impact: string;
  attempt?: number;
};
type Overview = {
  total: number;
  failed: number;
  partial: number;
  cancelled: number;
  median: number | null;
  models: number;
  tools: number;
  tokens: number;
  estimated: boolean;
  missing: boolean;
  errors: Fault[];
};
type Page<T> = {
  page: number;
  page_size: number;
  total: number;
  items: T[];
  codes?: Record<string, string>;
};
export function date(t: number) {
  return new Date(t * 1000).toLocaleString("zh-CN", {
    timeZone: "Asia/Shanghai",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}
export function seconds(t: number | null) {
  return t == null
    ? "—"
    : t < 60
      ? t.toFixed(2) + " s"
      : Math.floor(t / 60) + " 分 " + Math.floor(t % 60) + " 秒";
}
export function duration(r: RunRow) {
  return seconds(
    r.ended
      ? r.ended - r.created
      : ["Completed", "Failed", "Cancelled"].includes(r.status)
        ? null
        : Date.now() / 1000 - r.created,
  );
}
export function tokens(r: RunRow) {
  return (r.estimated ? "≈ " : "") + (r.tokens?.toLocaleString() ?? "未记录");
}
export function CopyId({ id }: { id: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      title={id}
      aria-label={"复制 " + id}
      className="copy"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(id);
          setDone(true);
          setTimeout(() => setDone(false), 1500);
        } catch {
          window.prompt("复制编号", id);
        }
      }}
    >
      {done ? "已复制" : <Copy size={14} />}
    </button>
  );
}
export function Retry({
  message,
  retry,
}: {
  message: string;
  retry?: () => void;
}) {
  return (
    <div className="retry" role="alert">
      {message}
      <button onClick={retry || (() => location.reload())}>重试</button>
    </div>
  );
}
export function Status({ row: r }: { row: RunRow }) {
  return (
    <span className="labels">
      <span className={"pill " + r.status}>{states[r.status]}</span>
      {r.impact === "partial" && <span className="pill partial">部分结果</span>}
      {r.recovered && <span className="pill recovered">重试恢复</span>}
    </span>
  );
}

function traceLink(rid: string, seq?: number) {
  return "/admin/runs/" + rid + (seq ? "?seq=" + seq : "");
}
export function Faults({ items }: { items: Fault[] }) {
  if (!items.length)
    return (
      <div className="empty">
        <CheckCircle2 size={30} />
        当前范围内没有错误记录
      </div>
    );
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            {[
              "发生时间",
              "错误类型",
              "角色 / 来源",
              "尝试",
              "影响",
              "关联运行",
            ].map((t) => (
              <th key={t}>{t}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {items.map((e) => (
            <tr key={e.rid + e.seq}>
              <td data-label="发生时间">{date(e.at)}</td>
              <td data-label="错误类型">
                <a href={traceLink(e.rid, e.seq)}>
                  {e.message} <ArrowUpRight size={14} />
                </a>
                <small>{e.code}</small>
              </td>
              <td data-label="角色 / 来源">
                {e.role}
                <small>{e.tool || e.source || "未记录"}</small>
              </td>
              <td data-label="尝试">
                {e.attempt ? "第 " + e.attempt + " 次" : "未记录"}
              </td>
              <td data-label="影响">
                <span className={"pill " + e.impact}>{impacts[e.impact]}</span>
              </td>
              <td data-label="关联运行">
                <a href={traceLink(e.rid, e.seq)}>
                  <code>
                    {e.rid.slice(0, 8)} · #{e.seq}
                  </code>
                </a>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
function Rows({ items }: { items: RunRow[] }) {
  if (!items.length)
    return (
      <div className="empty">
        <Database size={28} />
        未找到匹配的运行记录
      </div>
    );
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            {[
              "开始时间 / Run ID",
              "研究摘要",
              "运行状态",
              "耗时",
              "模型 / 工具",
              "Token",
              "",
            ].map((t) => (
              <th key={t}>{t}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {items.map((r) => (
            <tr key={r.rid}>
              <td data-label="开始时间 / Run ID">
                {date(r.created)}
                <small>
                  <code>{r.rid.slice(0, 8)}</code>
                  <CopyId id={r.rid} />
                </small>
              </td>
              <td data-label="研究摘要">
                <a href={traceLink(r.rid)}>{r.summary}</a>
              </td>
              <td data-label="运行状态">
                <Status row={r} />
              </td>
              <td data-label="耗时">{duration(r)}</td>
              <td data-label="模型 / 工具">
                {r.models} / {r.tools}
              </td>
              <td data-label="Token">{tokens(r)}</td>
              <td data-label="详情">
                <a className="accent" href={traceLink(r.rid)}>
                  Trace <ChevronRight size={14} />
                </a>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
function OverviewPanel({ data: d, range }: { data: Overview; range: string }) {
  const stats = [
    { name: "运行总数", value: d.total, icon: Activity, filter: "" },
    {
      name: "整轮失败",
      value: d.failed,
      icon: TriangleAlert,
      filter: "&status=Failed",
    },
    {
      name: "部分结果",
      value: d.partial,
      icon: CircleDashed,
      filter: "&impact=partial",
    },
    { name: "耗时中位数", value: seconds(d.median), icon: Clock3, filter: "" },
  ];
  return (
    <>
      <div className="metrics">
        {stats.map((s) => (
          <a key={s.name} href={"/admin/runs?" + range + s.filter}>
            <span>
              <s.icon size={17} />
              {s.name}
              <ArrowUpRight size={15} />
            </span>
            <strong>{s.value}</strong>
          </a>
        ))}
      </div>
      <div className="usage panel">
        <span>
          <Cpu />
          模型请求 <b>{d.models}</b>
        </span>
        <span>
          <Wrench />
          工具请求 <b>{d.tools}</b>
        </span>
        <span>
          <Layers />
          Token 用量{" "}
          <b>
            {d.estimated ? "≈ " : ""}
            {d.tokens.toLocaleString()}
            {d.missing ? "（部分缺失）" : ""}
          </b>
        </span>
        <a href={"/admin/runs?" + range + "&status=Cancelled"}>
          <Ban />
          已取消 <b>{d.cancelled}</b>
        </a>
      </div>
      <p className="note">
        耗时统计已完成和失败的运行，包含等待回答与停机时间。请求次数含重试。
      </p>
      <ToolHealth />
      <section className="panel">
        <div className="panel-title">
          <h2>最近异常</h2>
          <a className="accent" href={"/admin/errors?" + range}>
            全部错误 <ChevronRight size={15} />
          </a>
        </div>
        <Faults items={d.errors} />
      </section>
    </>
  );
}
export function Filter({
  name,
  title,
  options,
}: {
  name: string;
  title: string;
  options: Record<string, string>;
}) {
  return (
    <select
      name={name}
      aria-label={title}
      defaultValue={params.get(name) || ""}
    >
      <option value="">{title}</option>
      {Object.entries(options).map(([k, v]) => (
        <option key={k} value={k}>
          {v}
        </option>
      ))}
    </select>
  );
}
function Report() {
  const home = path === "/admin/runtime",
    errors = path === "/admin/errors";
  const [data, setData] = useState<Overview | Page<RunRow> | Page<Fault>>();
  const [error, setError] = useState("");
  const exact = params.get("run_id") || params.get("session_id");
  const [now] = useState(() => Math.floor(Date.now() / 1000) + 1);
  const days = params.get("days") || "1";
  const to = Number(params.get("to")) || now;
  const range = new URLSearchParams({
    days,
    to: String(to),
    from:
      days === "all"
        ? "0"
        : days === "week"
          ? String(Math.floor((to + 28800) / 86400) * 86400 - 28800 - 6 * 86400)
          : String(to - Number(days) * 86400),
  });
  useEffect(() => {
    const query = new URLSearchParams(params);
    query.delete("days");
    query.delete("y");
    if (exact) {
      query.delete("from");
      query.delete("to");
    } else {
      query.set("from", range.get("from")!);
      query.set("to", String(to));
    }
    api<Overview | Page<RunRow> | Page<Fault>>(
      (home ? "/overview" : path.slice(6)) + "?" + query,
    )
      .then(setData)
      .catch((e) => setError(e.message));
  }, []);
  useEffect(() => {
    if (data && params.get("y")) window.scrollTo(0, Number(params.get("y")));
  }, [data]);
  function navigate(change: Record<string, string>) {
    const q = new URLSearchParams(params);
    q.delete("y");
    q.delete("page");
    q.delete("to");
    q.delete("from");
    for (const k of ["run_id", "session_id"]) if (change.days) q.delete(k);
    Object.entries(change).forEach(([k, v]) => q.set(k, v));
    location.search = q.toString();
  }
  function filter(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const q = new URLSearchParams(range);
    form.forEach((v, k) => {
      if (String(v).trim() && k !== "field")
        q.set(k === "id" ? String(form.get("field")) : k, String(v).trim());
    });
    location.search = q.toString();
  }
  const page = data && "items" in data ? data : null;
  function pageUrl(n: number) {
    return (
      "?" +
      new URLSearchParams({
        ...Object.fromEntries(params),
        ...Object.fromEntries(range),
        page: String(n),
      })
    );
  }
  return (
    <>
      <div className="report-head">
        <div>
          <h1>{home ? "运行概览" : errors ? "错误记录" : "运行记录"}</h1>
          <small>
            {exact
              ? "精确查找 · 不限时间"
              : (errors ? "按错误时间" : "按运行开始时间") +
                " · 北京时间" +
                (days === "week" ? " · 近 7 个自然日" : "")}
            · 更新于 {date(exact ? now : to)}
          </small>
        </div>
        <div className="tools">
          <div className="toggle">
            {["1", "7", "all"].map((d) => (
              <button
                key={d}
                aria-pressed={!exact && d === days}
                onClick={() => navigate({ days: d })}
              >
                {d === "1" ? "近 24 小时" : d === "7" ? "近 7 天" : "全部时间"}
              </button>
            ))}
          </div>
          <button className="outline" onClick={() => navigate({})}>
            <RefreshCw size={15} />
            刷新
          </button>
        </div>
      </div>
      {error ? (
        <Retry message={error} />
      ) : !data ? (
        <div className="empty">正在读取记录…</div>
      ) : home ? (
        <OverviewPanel data={data as Overview} range={range.toString()} />
      ) : (
        page && (
          <section className="panel">
            <form className="filters" onSubmit={filter}>
              {errors ? (
                <>
                  <Filter
                    name="code"
                    title="所有错误类型"
                    options={page.codes || {}}
                  />
                  <Filter name="tool" title="全部工具" options={toolNames} />
                  <Filter
                    name="role"
                    title="全部角色"
                    options={Object.fromEntries(
                      ["Coordinator", "Product Search", "Review Search", "Memory Agent"].map(
                        (x) => [x, x === "Review Search" ? "Research Agent" : x],
                      ),
                    )}
                  />
                </>
              ) : (
                <>
                  <select
                    aria-label="编号类型"
                    name="field"
                    defaultValue={
                      params.has("session_id") ? "session_id" : "run_id"
                    }
                  >
                    <option value="run_id">Run ID</option>
                    <option value="session_id">会话 ID</option>
                  </select>
                  <input
                    name="id"
                    defaultValue={exact || ""}
                    aria-label="完整编号"
                    placeholder="输入完整编号"
                    maxLength={32}
                  />
                  <Filter name="status" title="全部状态" options={states} />
                </>
              )}
              <Filter
                name="impact"
                title="全部影响"
                options={
                  errors
                    ? impacts
                    : {
                        partial: "部分结果",
                        recovered: "重试恢复",
                        failed: "整轮失败",
                      }
                }
              />
              <button className="primary">查询</button>
              <a href={path}>重置</a>
            </form>
            {errors ? (
              <Faults items={page.items as Fault[]} />
            ) : (
              <Rows items={page.items as RunRow[]} />
            )}
            <div className="pager">
              <span>共 {page.total} 条</span>
              {page.page > 1 && (
                <a href={pageUrl(page.page - 1)}>上一页</a>
              )}第 {page.page} 页
              {page.page * page.page_size < page.total && (
                <a href={pageUrl(page.page + 1)}>下一页</a>
              )}
            </div>
          </section>
        )
      )}
    </>
  );
}

type ReviewEntry = {
  id: string;
  version: number;
  author: string;
  status: string;
  reason: string;
  parent_id?: string;
  content: {
    type: string;
    title?: string;
    body: string;
    relation?: string;
    source?: string;
    citation?: string;
  };
  cases: { kind: string; reason: string }[];
};
function CommunityReview() {
  const [entries, set] = useState<ReviewEntry[]>([]),
    [error, warn] = useState(""),
    [busy, wait] = useState(false),
    [filter, show] = useState("全部");
  const [notice, say] = useState("");
  async function load() {
    try {
      set(await api<ReviewEntry[]>("/community"));
      warn("");
    } catch (e) {
      warn((e as Error).message);
    }
  }
  useEffect(() => {
    void load();
  }, []);
  async function review(e: FormEvent<HTMLFormElement>, item: ReviewEntry) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const action = (e.nativeEvent as SubmitEvent).submitter?.getAttribute(
      "value",
    );
    if (!action) return;
    wait(true);
    say("");
    try {
      await api("/community", {
        id: item.id,
        version: item.version,
        action,
        reason: form.get("reason"),
      });
      say("已处理并记录审计日志");
      await load();
    } catch (err) {
      warn((err as Error).message);
    } finally {
      wait(false);
    }
  }
  const visible = entries.filter(
    (x) =>
      filter === "全部" ||
      (filter === "待处理" ? x.cases.length > 0 : x.status === "removed"),
  );
  return (
    <div className="community-review">
      <div className="row">
        <h1>社区审核</h1>
        <button onClick={load}>刷新</button>
      </div>
      <div className="share-actions">
        {["全部", "待处理", "已下架"].map((k) => (
          <button key={k} aria-pressed={filter === k} onClick={() => show(k)}>
            {k}{" "}
            {k === "待处理" ? entries.filter((x) => x.cases.length).length : ""}
          </button>
        ))}
      </div>
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {!visible.length && <p>暂无相关内容</p>}
      {visible.map((x) => (
        <details
          className="panel"
          key={x.id + "-" + x.version + "-" + x.cases.length}
        >
          <summary>
            {x.cases.length > 0 && <b>待处理 · {x.cases.length}　</b>}
            {x.status === "removed" && "已下架 · "}
            {x.content.type}　{x.content.title || x.content.body.slice(0, 60)}　
            <small>{x.author}</small>
          </summary>
          <small>
            {x.id} · 第 {x.version} 版　{x.content.source}　{x.content.relation}
            　{x.content.citation}
          </small>
          {x.parent_id && (
            <p>
              <a
                href={"/community?post=" + encodeURIComponent(x.parent_id)}
                target="_blank"
                rel="noreferrer"
              >
                查看所属文章
              </a>
            </p>
          )}
          <p className="draft-label">{x.content.body}</p>
          {x.reason && <p>上次处置 · {x.reason}</p>}
          {x.cases.map((c, i) => (
            <p key={i}>
              <b>{c.kind === "report" ? "举报" : "申诉"} · </b>
              {c.reason}
            </p>
          ))}
          <form className="share-actions" onSubmit={(e) => review(e, x)}>
            <input
              name="reason"
              required
              maxLength={500}
              aria-label="处理理由"
              placeholder="填写处理理由，作者可能看到这段说明"
            />
            {x.cases.length > 0 && (
              <button disabled={busy} value="dismiss">
                {x.status === "removed" ? "维持下架" : "驳回举报"}
              </button>
            )}
            <button
              disabled={busy}
              value={x.status === "removed" ? "restore" : "remove"}
            >
              {x.status === "removed" ? "恢复公开" : "下架内容"}
            </button>
          </form>
        </details>
      ))}
    </div>
  );
}
