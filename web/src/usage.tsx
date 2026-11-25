import "./usage.css";

type Counts = {
  input_tokens?: number | null;
  output_tokens?: number | null;
  tokens?: number | null;
  known_tokens?: number | null;
  estimated?: boolean;
  cost?: number | null;
  known_cost?: number | null;
};
type Call = Counts & { role: string; model?: string; batch: number; attempt: number };
export type UsageData = {
  model_usage?: (Counts & { calls: Call[]; roles: Record<string, Counts> }) | null;
  tool_usage?: Record<string, { used: number; limit: number }>;
};

const name = (role: string) => role === "Review Search" ? "Research Agent" : role;
const value = (n?: number | null) => n == null ? "未知" : n.toLocaleString();
function tokens(c: Counts) {
  if (c.tokens == null) return c.known_tokens == null ? "未知" : "已知 " + value(c.known_tokens);
  return (c.estimated ? "≈ " : "") + value(c.tokens);
}
function cost(c: Counts) {
  const n = c.cost ?? c.known_cost;
  if (n == null) return "未核算";
  return (c.cost == null ? "已知 " : "") + "¥" + n.toLocaleString("zh-CN", { maximumSignificantDigits: 6 });
}
function Cells({ row }: { row: Counts }) {
  return <><td>{value(row.input_tokens)}</td><td>{value(row.output_tokens)}</td>
    <td>{tokens(row)}</td><td>{cost(row)}</td></>;
}

export default function Usage({ data }: { data: UsageData }) {
  const u = data.model_usage;
  if (!u) return null;
  return (
    <details className="run-usage">
      <summary>本轮用量 · 模型 {u.calls.length} 次 · {tokens(u)} Token · 模型费用 {cost(u)}</summary>
      {Object.entries(data.tool_usage ?? {}).map(([role, t]) => (
        <span key={role}>{name(role)} 工具 {t.used} / {t.limit} 次</span>
      ))}
      {!!u.calls.length && (
        <div className="usage-scroll">
          <table>
            <thead><tr><th>调用</th><th>角色与模型</th><th>输入</th><th>输出</th><th>总 Token</th><th>预估费用</th></tr></thead>
            <tbody>
              {u.calls.map((c, i) => (
                <tr key={i}>
                  <td>#{i + 1}{c.attempt > 1 && " 重试"}</td>
                  <td>{name(c.role)}{c.batch > 0 && " · 批次 " + c.batch}
                    {c.model && <small>{c.model}</small>}</td>
                  <Cells row={c} />
                </tr>
              ))}
            </tbody>
            <tfoot>
              {Object.entries(u.roles).map(([role, row]) => (
                <tr key={role}><th colSpan={2}>{name(role)} 小计</th><Cells row={row} /></tr>
              ))}
              <tr><th colSpan={2}>整轮合计</th><Cells row={u} /></tr>
            </tfoot>
          </table>
        </div>
      )}
      <small>≈ 表示按文本长度估算。“已知”仅含可统计部分。费用按模型单价计算，不含外部搜索。</small>
    </details>
  );
}
