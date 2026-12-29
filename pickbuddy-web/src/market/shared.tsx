import React, { useState, useEffect, useContext, createContext } from "react";

import { ArrowUpRight } from "lucide-react";

export type Row = Record<string, any>;
export function useCategories() {
  const cats = useData<string[]>("/api/community/categories", []);
  return { cats };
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
export function Link({ to, children }: { to: string; children: React.ReactNode }) {
  return (
    <a className="link" href={"#" + to}>
      {children}
      <ArrowUpRight size={16} />
    </a>
  );
}
