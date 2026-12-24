import { api as market } from "./market/shared";
import { useEffect, useState } from "react";
import { api } from "./evaluationAccess";
import "./harness.css";

export type Gate = {
  policy: {
    rate: number;
    concurrent: number;
    threshold: number;
    cooldown: number;
    timeout: number;
  };
  active: number;
  recent: number;
  failures: number;
  cooldown_ms: number;
  circuit: "open" | "closed" | "half_open";
  probing: boolean;
};
type Health = Gate & {
  version: string;
  calls: number;
  errors: number;
  blocked: number;
};
export const tools: Record<string, string> = {
  calculate_offers: "报价核算",
  get_product_detail: "商品详情",
  get_review_detail: "口碑详情",
  search_products: "商品检索",
  search_reviews: "口碑检索",
};
export function circuit(g: Gate) {
  if (g.probing) return "探测中";
  if (g.circuit === "half_open") return "等待探测";
  if (g.circuit === "open")
    return "熔断中 · " + Math.ceil(g.cooldown_ms / 1000) + " 秒";
  return g.failures ? "出现故障" : "正常";
}

export default function ToolHealth() {
  const [data, set] = useState<Record<string, Health>>();
  const [error, warn] = useState("");
  async function refresh() {
    try {
      if (location.hash.startsWith("#admin/")) {
        const cfg = await market("/api/ai/config");
        set(
          Object.fromEntries(
            Object.entries(cfg.gates as Record<string, Health>).map(
              ([k, v]) => [k, { ...v, version: String(cfg.revision) }],
            ),
          ),
        );
      } else set(await api<Record<string, Health>>("/tool-health"));
      warn("");
    } catch (e) {
      warn((e as Error).message);
    }
  }
  useEffect(() => {
    void refresh();
    const id = setInterval(() => {
      if (!document.hidden) void refresh();
    }, 5000);
    return () => clearInterval(id);
  }, []);
  return (
    <section className="panel health">
      <div className="panel-title">
        <h2>工具健康</h2>
        <small>当前进程 · 每 5 秒刷新</small>
      </div>
      {error ? (
        <p role="alert">{error}</p>
      ) : !data ? (
        <small>正在加载…</small>
      ) : (
        <div className="health-grid">
          {Object.entries(data).map(([tool, g]) => (
            <article key={tool}>
              <div>
                <b>{tools[tool] || tool}</b>
                <span className={g.failures ? "warn" : ""}>{circuit(g)}</span>
              </div>
              <small>{tool}</small>
              <p>
                在途 {g.active}/{g.policy.concurrent}　近一秒 {g.recent}/
                {g.policy.rate}
              </p>
              <p>
                连续失败 {g.failures}/{g.policy.threshold}
              </p>
              <p>
                超时 {g.policy.timeout}s　冷却 {g.policy.cooldown}s
              </p>
              <a
                className="accent"
                href={
                  (location.hash.startsWith("#admin/")
                    ? "#admin/errors?days=0&tool="
                    : "/admin/errors?days=all&tool=") + tool
                }
              >
                调用 {g.calls} · 故障 {g.errors} · 拦截 {g.blocked} ↗
              </a>
            </article>
          ))}
        </div>
      )}
      <small>
        当前策略 {data && Object.values(data)[0]?.version.slice(0, 7)} ·
        计数从服务启动开始，跨版本共享。冷却结束后由下一次实际调用探测恢复。
      </small>
    </section>
  );
}
