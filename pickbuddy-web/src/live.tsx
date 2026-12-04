import { ExternalLink } from "lucide-react";
import Usage, { type UsageData } from "./usage";
import "./live.css";

type Source = {
  id: string; title: string; url: string; kind: string;
  api_cents?: number; sku?: string; seller?: string;
  site: string; excerpt: string; observed: string; product_url?: string; link_type?: string; price_cents?: number; display_cents?: number; published?: string; reference_cents?: number;
};

type Step = { kind: string; batch: number; role: string; ids?: string[] };
const stepNames: Record<string, string> = {
  delegate: "分派任务", join: "汇合证据", tool_result: "查询完成",
  retry: "处理调用失败", rejected: "校验未通过", failure: "分支中止", finish: "完成判断",
};
export type Answer = UsageData & {
  trace: Step[];
  answer: string; sources: Source[]; coverage: Record<string, string>; clarify?: boolean;
};
function SourceCard({ source: s }: { source: Source }) {
  const excerpt = s.reference_cents != null
    ? s.excerpt.replace(/ · 指南参考价 [¥￥][\d,. ]+ · /, " · ").replace("，非实时售价，库存未知", "，库存未知")
    : s.excerpt;
  return (
    <article className="live-source">
      <small>{s.id} · {s.site} · {s.kind} {s.published && " · 发布 " + s.published} · {new Date(s.observed).toLocaleString()}</small>
      {s.api_cents != null && <div className="source-quote">
        <strong>¥{(s.api_cents / 100).toFixed(2)}</strong> {s.kind.endsWith("商品搜索") ? "京东搜索价" : "京东详情参考价"}
        <span>实际价格以京东结算页为准</span>
      </div>}
      <a href={s.url} target="_blank" rel="noreferrer noopener">{s.title}{s.link_type === "平台搜索" && "（平台搜索入口）"} <ExternalLink size={14}/></a>
      {s.sku && <small>{s.seller && s.seller + " · "}SKU {s.sku}</small>}
      {s.reference_cents != null && <div><strong>指南参考价 ¥{(s.reference_cents / 100).toFixed(2)}</strong> · 非实时售价</div>}
      {excerpt !== s.title && <div>{excerpt}</div>}
      {s.product_url && <a href={s.product_url} target="_blank" rel="noreferrer noopener">
        前往商品页核实当前价格 <ExternalLink size={14}/>
      </a>}
    </article>
  );
}

export default function LiveResult({ answer }: { answer: Answer }) {
  const hasApiPrices = answer.sources.some(s => s.api_cents != null);
  return (
      <section aria-live="polite">
        <p className="answer live-answer">{answer.answer}</p>
        {!!answer.tool_usage?.["Product Search"]?.used && !answer.sources.some(s => s.price_cents != null) && (
          <p className="gap">{hasApiPrices
            ? "库存及优惠请在同款商品页核实。"
            : "未查到可核实的在售标价。搜索页展示价、联盟和指南参考价、搜索摘要仅供参考。"}</p>
        )}
        <Usage data={answer} />
        {answer.trace?.some(step => step.kind === "delegate") && (
          <details className="live-coverage">
            <summary>本轮执行过程</summary>
            <ol>
              {answer.trace.map((step, i) => stepNames[step.kind] && (
                <li key={i}>第 {step.batch} 批 · {step.role === "Review Search" ? "Research Agent" : step.role}
                  {" · "}{step.kind === "delegate" && step.batch > 1 ? "发起补查" : stepNames[step.kind]}
                  {step.ids && " · " + step.ids.length + " 条新证据"}
                </li>
              ))}
            </ol>
          </details>
        )}
        {answer.sources.map(source => <SourceCard key={source.id} source={source} />)}
        {!!Object.keys(answer.coverage).length && <details open className="live-coverage">
          <summary>来源与覆盖情况</summary>
          {Object.entries(answer.coverage).map(([name, label]) =>
            <div key={name} className={/不足|未配置|超时|受限|失败/.test(label) ? "source-warning" : ""}>
              {name} · {label}
            </div>)}
        </details>}
      </section>
  );
}
