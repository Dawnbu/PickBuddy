import { useState } from "react";
import { api, states, impacts } from "./admin";

type Summary = {
  match: boolean;
  missing: string;
  status: string;
  impact: string | null;
  models: number;
  tools: number;
  steps: number;
  same_result: boolean;
  same_recommendations: boolean;
  same_references: boolean;
  failures: { task: string; code: string }[];
  changes: {
    task: string;
    seq: number | null;
    original: string | null;
    actual: string | null;
    tool?: string;
  }[];
};
type Report = { baseline: Summary; candidate: Summary | null };
type Version = { id: string; settings: { name: string } };

export default function Rerun({
  rid,
  blocked,
  jump,
}: {
  rid: string;
  blocked?: string;
  jump: (seq: number) => void;
}) {
  const [configs, setConfigs] = useState<Version[]>(),
    [candidate, choose] = useState(""),
    [report, show] = useState<Report>(),
    [busy, wait] = useState(false),
    [error, warn] = useState("");
  async function compare() {
    wait(true);
    show(undefined);
    warn("");
    try {
      show(await api<Report>("/runs/" + rid + "/rerun", { candidate }));
    } catch (e) {
      warn((e as Error).message);
    } finally {
      wait(false);
    }
  }
  function result(title: string, s: Summary) {
    return (
      <article>
        <b>
          {title}
          {s.match ? "复现一致" : s.missing ? "无法继续" : "存在差异"}
        </b>
        <p>
          {states[s.status] || "未完成"} ·{" "}
          {s.missing ||
            (s.impact && impacts[s.impact]) ||
            (s.same_result ? "结果相同" : "结果不同")}
        </p>
        <small>
          {s.steps} 步 · 模型动作 {s.models} · 工具调用 {s.tools}
        </small>
        {!s.missing && (
          <p>
            推荐{s.same_recommendations ? "一致" : "变化"} · 引用
            {s.same_references ? "一致" : "变化"}
          </p>
        )}
        {s.failures.length > 0 && (
          <p>{s.failures.map((f) => f.code).join(" → ")}</p>
        )}
        {s.changes.map((c) => (
          <p key={c.task}>
            {c.seq && (
              <button className="accent" onClick={() => jump(c.seq!)}>
                原记录 #{c.seq} ↗
              </button>
            )}{" "}
            {c.tool || c.task} · {c.original || "无"} → {c.actual || "无"}
          </p>
        ))}
      </article>
    );
  }
  return (
    <details
      className="rerun"
      onToggle={(e) => {
        if (!blocked && e.currentTarget.open && !configs)
          api<{ configs: Version[] }>("/agent-configs")
            .then((data) => setConfigs(data.configs))
            .catch((e) => warn(e.message));
      }}
    >
      <summary>隔离重执行</summary>
      {blocked ? (
        <p>{blocked}</p>
      ) : (
        <>
          <p>
            使用历史模型动作和工具返回，重跑配置规则。不会发起真实请求或改写原研究，无法评估新模型和
            Prompt 的回答质量。
          </p>
          <div className="trace-steps">
            <select
              aria-label="对照版本"
              value={candidate}
              disabled={busy}
              onChange={(e) => {
                choose(e.target.value);
                show(undefined);
                warn("");
              }}
            >
              <option value="">仅复现原配置</option>
              {configs?.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.settings.name} · {c.id.slice(0, 7)}
                </option>
              ))}
            </select>
            <button className="accent" disabled={busy} onClick={compare}>
              {busy ? "执行中…" : "开始重执行"}
            </button>
          </div>
          {error && <p role="alert">{error}</p>}
          {report && (
            <div className="health-grid" role="status">
              {result("原版", report.baseline)}
              {report.candidate
                ? result("候选版", report.candidate)
                : candidate && <p>原版未能复现，已跳过候选版。</p>}
            </div>
          )}
        </>
      )}
    </details>
  );
}
