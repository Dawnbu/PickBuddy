import { useEffect, useState } from "react";
import { request } from "./account";
import { Database, Globe, NotebookText } from "lucide-react";
import "./sources.css";

type Source = { connected: boolean; pending: boolean; last: string; qr?: string; sample?: { url: string; title: string; excerpt: string } };
const path = "/api/me/sources";
type Overview = { jd?: Source; xhs?: Source; justone?: { configured: boolean } };
const connections = [
  { id: "jd", name: "京东浏览器", icon: Globe, hint: "通过独立 Edge 窗口核对商品页，登录后请保留窗口。" },
  { id: "xhs", name: "小红书 MCP", icon: NotebookText, hint: "通过本机 MCP 服务优先读取相关笔记正文。" },
] as const;

export function SourceConnections() {
  const [sources, setSources] = useState<Overview>({});
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    request<Overview>(path).then(setSources).catch(e => setError(e.message));
  }, []);

  useEffect(() => {
    if (!sources.xhs?.qr && !sources.jd?.sample && !sources.xhs?.sample) return;
    const timer = window.setTimeout(() => {
      const clear = (s?: Source) => s && { ...s, sample: undefined, qr: undefined };
      setSources(prev => ({ ...prev, jd: clear(prev.jd), xhs: clear(prev.xhs) }));
    }, 300000);
    return () => window.clearTimeout(timer);
  }, [sources]);

  async function change(site: "jd" | "xhs", action: string) {
    setBusy(site);
    setError("");
    try {
      const next = await request<Source>(path + "/" + site + "/" + action, {});
      setSources(prev => ({
        ...prev,
        [site]: { ...next, qr: next.qr || (next.pending ? prev[site]?.qr : undefined) },
      }));
    } catch (e) {
      setError((e as Error).message);
      const current = await request<Overview>(path).catch(() => ({}));
      setSources(current);
    } finally {
      setBusy("");
    }
  }

  if (!sources.jd && !error) return null;
  return (
    <section className="source-settings">
      <h3>联网数据源</h3>
      <small>仅当前账号可用。查询时按需发送关键词或商品、笔记编号，第三方接口可能计费。</small>
      {sources.justone && <div className="source-provider">
        <h4><Database size={16}/> JustOneAPI
          <span className={sources.justone.configured ? "ready" : ""}>{sources.justone.configured ? "已配置" : "未配置"}</span>
        </h4>
        <small>京东选购直接使用搜索结果中的价格，不额外查价。小红书 MCP 未命中时补查笔记。</small>
        <small>{sources.justone.configured ? "无需扫码。查询结果和错误提示见回答下方的来源与覆盖情况。" : "由部署者在服务端配置令牌。"}</small>
      </div>}
      {connections.map(({ id: site, name, icon: Icon, hint }) => {
        const s = sources[site];
        return s && <div className="source-provider" key={site}>
          <h4><Icon size={16}/> {name} <span className={s.connected ? "ready" : ""}>{s.connected ? "已登录" : s.pending ? "等待扫码确认" : "未连接"}</span></h4>
          <small>{hint}</small>
          {s.qr && <img width="180" height="180" src={s.qr} alt="请使用小红书 App 扫码" />}
          {s.pending && <p>{site === "jd" ? "请在弹出的京东页面完成登录，并保留窗口。" : "请使用小红书 App 扫码确认，二维码过期可重新连接。"}</p>}
          {s.connected && <p>最近读取 · {s.last}</p>}
          {s.sample && <p><a href={s.sample.url} target="_blank" rel="noreferrer">{s.sample.title}</a><br />{s.sample.excerpt}</p>}
          {s.connected && <button disabled={!!busy} className="major" onClick={() => change(site, "probe")}>试读蓝牙耳机</button>}
          {!s.connected && <button disabled={!!busy} className="major" onClick={() => change(site, "connect")}>{s.pending ? "重新连接" : "连接"}</button>}
          {(s.pending || s.connected) && <>
            <button disabled={!!busy} onClick={() => change(site, "check")}>检查登录</button>
            <button disabled={!!busy} onClick={() => change(site, "disconnect")}>断开连接</button>
          </>}
          {busy === site && <span role="status"> 正在连接…</span>}
        </div>;
      })}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
