import { useState } from "react";
import "./knowledge.css";

type Product = { id: string; name: string; category: string };
type List = {
  products: Product[];
  items: {
    id: string;
    title: string;
    origin: string;
    state: string;
    reason: string;
  }[];
};
const stateNames: Record<string, string> = {
  archived: "历史版本",
  pending: "待审核",
  approved: "待发布",
  building: "索引中",
  live: "已采用",
  returned: "已退回",
  withdrawn: "已撤回",
};
export const statusName = (s: string) => stateNames[s] || s;
export function Models({ products }: { products: Product[] }) {
  return (
    <select name="spec" required defaultValue="">
      <option value="">选择对应型号</option>
      {products.map((p) => (
        <option key={p.id} value={p.id}>
          {p.category} · {p.name}
        </option>
      ))}
    </select>
  );
}

async function request(url: string, data?: object) {
  const res = await fetch("/api/" + url, {
    cache: "no-store",
    ...(data
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(data),
        }
      : {}),
  });
  const body = await res.json();
  if (!res.ok)
    throw Error(
      typeof body.detail === "string" ? body.detail : "读取失败，请重试",
    );
  return body;
}

type Post = {
  id: string;
  version: number;
  content: { title: string; body: string };
};
export function ShareKnowledge({ post }: { post?: Post }) {
  const [list, setList] = useState<List>(),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const [key, reset] = useState(() => crypto.randomUUID());
  async function refresh(path?: string, body?: object) {
    setBusy(true);
    setError("");
    try {
      if (path) {
        await request("knowledge/grants" + (path === "/" ? "" : path), body);
        reset(crypto.randomUUID());
      }
      setList(await request("knowledge/grants"));
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <details
      className="kbshare"
      onToggle={(e) => e.currentTarget.open && refresh()}
    >
      <summary>
        {post ? "授权本文用于 AI 选购" : "分享使用体验与管理授权"}
      </summary>
      {error && <p role="alert">{error}</p>}
      {list && (
        <>
          {list.items
            .filter((x) => !post || x.origin === post.id)
            .map((x) => (
              <div className="kbline" key={x.id}>
                <span>
                  {x.title} · {statusName(x.state)}{" "}
                  {x.state === "returned" && x.reason}
                </span>
                {x.state !== "withdrawn" && (
                  <button
                    disabled={busy}
                    onClick={() => refresh("/" + x.id + "/revoke", {})}
                  >
                    撤回授权
                  </button>
                )}
              </div>
            ))}
          <form
            key={key}
            onSubmit={(e) => {
              e.preventDefault();
              const fields = Object.fromEntries(new FormData(e.currentTarget));
              void refresh("/", {
                ...fields,
                request_id: key,
                post: post?.id || "",
                revision: post?.version || 1,
                consent: true,
              });
            }}
          >
            <Models products={list.products} />
            <input
              name="scene"
              required
              maxLength={80}
              placeholder="使用场景，如夜间拍摄"
            />
            <input
              name="title"
              required
              maxLength={100}
              defaultValue={post?.content.title}
              readOnly={!!post}
              placeholder="标题"
            />
            <textarea
              name="body"
              required
              maxLength={8000}
              rows={4}
              defaultValue={post?.content.body}
              readOnly={!!post}
              placeholder="只填写愿意分享的内容，请勿包含私人信息"
            />
            <label>
              <input type="checkbox" required /> 允许用于 AI 选购。审核后以
              {post ? "文章署名" : "匿名方式"}
              向其他用户展示，允许云端模型索引和生成建议。可在个人中心撤回，已送达的内容无法收回。
            </label>
            <button disabled={busy}>确认提交审核</button>
          </form>
        </>
      )}
    </details>
  );
}

type Fragment = {
  title: string;
  author: string;
  excerpt: string;
  relation: string;
  url: string;
  version: number;
  unavailable?: boolean;
};
export function Citation({ run, id }: { run: string; id: string }) {
  const [item, show] = useState<Fragment>(),
    [error, warn] = useState("");
  return (
    <details
      className="kbshare"
      onToggle={async (e) => {
        const panel = e.currentTarget;
        show(undefined);
        warn("");
        if (panel.open)
          try {
            const x = await request("runs/" + run + "/citations/" + id);
            if (panel.open) show(x);
          } catch {
            warn("暂时无法读取来源");
          }
      }}
    >
      <summary>查看原文与出处</summary>
      {error ||
        (item?.unavailable
          ? "来源已失效"
          : item && (
              <>
                <p>{item.excerpt}</p>
                <small>
                  {item.title} · 第 {item.version} 版 · {item.author} ·{" "}
                  {item.relation}{" "}
                  {item.url && (
                    <a href={item.url} target="_blank" rel="noreferrer">
                      原文链接
                    </a>
                  )}
                </small>
              </>
            ))}
    </details>
  );
}
