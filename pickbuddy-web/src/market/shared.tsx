import React, { useState, useEffect, useContext, createContext } from "react";
import { Plus, ArrowUpRight } from "lucide-react";

export type Row = Record<string, any>;
import { Goods } from "./goods";
const devices = ["耳机", "手机", "相机", "键盘", "平板", "扫地机"];

export function useCategories() {
  const topics = useData("/api/listings/categories");
  return {
    cats: topics.filter((t) => !t.subcategory).map((t) => t.category as string),
    children: (cat: string) =>
      topics.filter((t) => t.category === cat && t.subcategory).map((t) => t.subcategory as string),
  };
}
export const yuan = (n: number) => "¥" + (n / 100).toLocaleString("zh-CN", { maximumFractionDigits: 2 });
export const date = (v: string) => new Date(v).toLocaleString("zh-CN", { hour12: false });
export const go = (route: string) => {
  location.hash = route;
};
export const identity = createContext<Row>({});
export function useMe() {
  return useContext(identity);
}
export function isAdmin(kind?: string) {
  return kind === "ADMIN" || kind === "SUPER_ADMIN";
}

export function RoleBadge({ kind }: { kind?: string }) {
  if (!isAdmin(kind)) return null;
  return <span className="role-badge">{kind === "SUPER_ADMIN" ? "超级管理员" : "管理员"}</span>;
}

export function flash(message: string) {
  window.dispatchEvent(new CustomEvent("toast", { detail: message }));
}
export function refresh() {
  window.dispatchEvent(new Event("sync"));
}
export const key = (): string => crypto.randomUUID();
export async function api(
  url: string,
  data?: Row,
  method = data ? "POST" : "GET",
  req = key(),
): Promise<any> {
  const response = await fetch(url, {
    method,
    headers: { "Content-Type": "application/json", "X-PB-Request": "1", "Idempotency-Key": req },
    body: data ? JSON.stringify(data) : undefined,
  });
  const result = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401) {
      sessionStorage.next = location.hash;
      go("login");
    }
    const message =
      result?.detail ||
      ({ 401: "请先登录", 403: "无操作权限", 429: "请求过于频繁，请稍后重试" } as Row)[response.status] ||
      "请求失败，请刷新后重试";
    throw Error(
      {
        STALE_VERSION: "数据已更新，请刷新后重试",
        QUOTE_CHANGED: "报价发生变化，请重新结算",
        SOLD_OUT: "已抢完",
        INACTIVE: "活动不在开放时间",
      }[message as "SOLD_OUT"] || message,
    );
  }
  return result;
}
export function useData<T = Row[]>(url: string, initial: T = [] as T, period = 0): T {
  const [state, set] = useState({ url: "", data: initial });
  useEffect(() => {
    if (!url) return;
    let active = true,
      seq = 0;
    const load = () => {
      const n = ++seq;
      api(url)
        .then((data) => {
          if (active && n === seq) set({ url, data });
        })
        .catch((e) => {
          if (active) flash(e.message);
        });
    };
    load();
    window.addEventListener("sync", load);
    const t = period ? window.setInterval(load, period) : 0;
    return () => {
      active = false;
      clearInterval(t);
      window.removeEventListener("sync", load);
    };
  }, [url, period]);
  return url && state.url === url ? state.data : initial;
}
export async function act(
  url: string,
  data: Row | undefined = {},
  method = "POST",
  msg = "已保存",
  dest = "",
) {
  await api(url, data, method);
  refresh();
  flash(msg);
  if (dest) go(dest);
}
export function Blank({ children }: { children: React.ReactNode }) {
  return <div className="blank">{children}</div>;
}
export function Head({ title, sub, children }: { title: string; sub?: string; children?: React.ReactNode }) {
  return (
    <div className="row between heading">
      <div>
        <h2>{title}</h2>
        {sub && <p>{sub}</p>}
      </div>
      {children}
    </div>
  );
}
export function Form({
  run,
  children,
  submit = "保存",
  cls = "",
}: {
  run: (v: Row) => Promise<unknown>;
  children: React.ReactNode;
  submit?: string;
  cls?: string;
}) {
  const [busy, set] = useState(false);
  return (
    <form
      className={cls}
      onSubmit={async (e) => {
        e.preventDefault();
        if (busy) return;
        const node = e.currentTarget;
        set(true);
        try {
          await run(Object.fromEntries(new FormData(node)));
          if (!node.dataset.keep) node.reset();
        } catch (e: any) {
          flash(e.message);
        } finally {
          set(false);
        }
      }}
    >
      {children}
      {submit && (
        <button disabled={busy} className="primary">
          {busy ? "请稍候…" : submit}
        </button>
      )}
    </form>
  );
}
export function Fields({ items }: { items: Record<string, string> }) {
  return (
    <>
      {Object.entries(items).map(([name, label]) => (
        <label key={name}>
          {label}
          <input
            name={name}
            required={!label.includes("选填")}
            placeholder={label}
            type={/password/i.test(name) ? "password" : "text"}
          />
        </label>
      ))}
    </>
  );
}
export function Toggle({ type, id, label }: { type: string; id: number; label: string }) {
  const me = useMe();
  const list = useData(me.id ? "/api/me/reactions" : "");
  const on = list.some((r) => r.kind === type && r.target === id);
  return (
    <button
      className={on ? "chosen" : ""}
      onClick={() =>
        act("/api/follows/" + type + "/" + id, {}, on ? "DELETE" : "POST", on ? "已取消" : label + "成功")
      }
    >
      {on ? "取消" + label : label}
    </button>
  );
}
export function Art({ p }: { p: Row }) {
  const ix = devices.indexOf(p.category),
    seed = Number(p.id) || 1;
  const palette = ["#d6ddeb", "#f4dcce", "#dfe5c8", "#d5eae5", "#eadff4", "#e8dfd1"];
  const base = ["#39476d", "#e08b5a", "#525630", "#278370", "#8253a2", "#947346"];
  const k = (ix + Math.floor(seed / 12)) % 6;
  const col = base[k] || "#365d7b";
  const id = React.useId().replace(/\W/g, "");
  const grad = "url(#" + id + ")";
  if (ix < 0) return <Goods p={p} />;
  return (
    <div className="art" style={{ background: palette[k] }}>
      <svg viewBox="0 0 240 172" aria-label={p.category + "示意图"} role="img">
        <defs>
          <linearGradient id={id} x1="0" x2="1" y1="0" y2=".8">
            <stop stopColor="#fff" />
            <stop offset=".18" stopColor={col} />
            <stop offset=".82" stopColor="#253044" />
            <stop offset="1" stopColor={col} />
          </linearGradient>
        </defs>
        <g transform="rotate(-13 120 86)" fill={grad}>
          {ix === 0 ? (
            <>
              <path d="M66 97V80a54 54 0 0 1 108 0v17" stroke={grad} strokeWidth="16" fill="none" />
              {[0, 1].map((i) => (
                <g key={i} transform={i ? "translate(240 0) scale(-1 1)" : ""}>
                  <rect x="65" y="81" width="32" height="67" rx="16" fill="#243044" />
                  <rect x="51" y="86" width="36" height="59" rx="17" />
                  <ellipse cx="65" cy="114" rx="14" ry="25" fill={col} />
                  <path d="M62 110l4 5-5 4" fill="none" stroke="#fffd" strokeWidth="2" />
                </g>
              ))}
            </>
          ) : ix === 2 ? (
            <>
              <rect x="42" y="55" width="156" height="90" rx="14" />
              <path d="M87 58l10-22h44l11 22" />
              <rect x="54" y="47" width="24" height="9" rx="3" />
              {[48, 40, 35, 26, 17].map((r, j) => (
                <circle key={j} cx="127" cy="99" r={r} fill={j % 2 ? grad : "#182435"} />
              ))}
              <circle cx="119" cy="90" r="8" fill="#aed6ff66" />
            </>
          ) : ix === 3 ? (
            <>
              <rect x="18" y="45" width="204" height="83" rx="10" />
              {Array.from({ length: 70 }, (_, i) => (
                <rect
                  key={i}
                  x={23 + (i % 14) * 14}
                  y={50 + Math.floor(i / 14) * 15}
                  width="12"
                  height="12"
                  rx="2"
                  fill={[0, 41, 69].includes(i) ? "#ff9359" : i % 3 ? "#efede7" : "#abb4c5"}
                />
              ))}
            </>
          ) : ix === 5 ? (
            <>
              <ellipse cx="120" cy="98" rx="74" ry="53" />
              <ellipse cx="120" cy="84" rx="74" ry="53" fill="#fafafa" stroke={col} strokeWidth="2" />
              <ellipse cx="120" cy="65" rx="23" ry="15" />
              <ellipse cx="120" cy="59" rx="23" ry="14" fill="#e7e9ed" />
              <path d="M58 87h124" stroke="#bcc3cf" />
            </>
          ) : (
            <>
              <rect
                x={ix === 1 ? 81 : 43}
                y="16"
                width={ix === 1 ? 78 : 154}
                height="140"
                rx="14"
                stroke="#212c3f"
                strokeWidth="4"
              />
              {ix === 1 ? (
                <>
                  {[34, 54].map((y) => (
                    <circle key={y} cx="99" cy={y} r="9" fill="#102436" stroke="#fffb" strokeWidth="2" />
                  ))}
                  <circle cx="120" cy="93" r="8" fill="#fff6" />
                </>
              ) : (
                <path d="M55 125Q123 22 190 63Q175 140 84 145" fill={col} />
              )}
            </>
          )}
        </g>
      </svg>
    </div>
  );
}
export function Card({ p }: { p: Row }) {
  return (
    <div className="card">
      <a href={"#item/" + p.id}>
        <Art p={p} />
        <div className="meta">
          {p.subcategory && <span className="kind">{p.subcategory}</span>} {p.brand} · {p.spec}
        </div>
        <h3>{p.model}</h3>
        <small>
          {p.shop_name} · {p.available > 0 ? (p.freight ? "运费 " + yuan(p.freight) : "包邮") : "暂时售罄"}
        </small>
      </a>
      <div className="row between">
        <strong>{yuan(p.total ?? p.price)}</strong>
        <button
          aria-label="加入购物车"
          disabled={!p.available}
          onClick={() => act("/api/cart/items", { listingId: p.id, qty: 1 }, "POST", "已加入购物车")}
        >
          <Plus size={18} />
        </button>
      </div>
    </div>
  );
}
export function Link({ to, children }: { to: string; children: React.ReactNode }) {
  return (
    <a className="link" href={"#" + to}>
      {children}
      <ArrowUpRight size={16} />
    </a>
  );
}
