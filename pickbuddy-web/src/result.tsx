import LiveResult from "./live";
import { ReplyActions, ItemActions } from "./personal";
import { useState } from "react";
import { Citation } from "./share";
import { ChevronDown, Check, SlidersHorizontal, Pencil } from "lucide-react";
import { attribute, type Run, type Needs, type Evidence } from "./types";

const money = (n: number) => "¥" + (n / 100).toLocaleString("zh-CN");
export const active = (r: Run) =>
  !["Completed", "Failed", "Cancelled", "WaitingUser"].includes(r.status);
const labels = {
  budget: "预算",
  no_in_ear: "排除入耳式",
  member: "会员资格",
  scene: "用途",
  wearer: "使用者",
  deadline: "期限",
  owned: "已有物品",
  required: "其他硬条件",
  priority: "优先考虑",
  flexible: "可让步",
};
type Key = keyof Needs;
type Edit = (delta: Partial<Needs>) => void;

function tag(k: Key, v: Needs[Key]) {
  if (k === "member") return v ? "已有会员" : "不开会员";
  if (k === "no_in_ear") return v ? "非入耳式" : "接受入耳式";
  if (k === "budget") return v + " 元以内";
  return labels[k] + " · " + v;
}
function Requirements({
  r,
  edit,
  ignore,
}: {
  r: Run;
  edit?: Edit;
  ignore?: () => void;
}) {
  const [open, toggle] = useState(false);
  const fields = (Object.keys(labels) as Key[]).filter(
    (k) => k !== "no_in_ear" || !r.batch || r.category === "耳机",
  );
  const known = fields.filter((k) => r.needs[k] != null && r.needs[k] !== "");
  const pending = fields.filter((k) => r.pending?.[k] != null);
  if (
    !r.category &&
    !known.length &&
    !pending.length &&
    !r.cards.length &&
    !r.memory_used?.length &&
    !r.ignore_memory
  )
    return null;
  return (
    <section className="needs">
      <div className="row">
        <b>
          <SlidersHorizontal size={15} />
          选购需求
        </b>
        {edit && !open && (
          <button onClick={() => toggle(true)}>
            <Pencil size={14} />
            编辑
          </button>
        )}
      </div>
      {!!r.memory_used?.length && (
        <p className="memory-applied">
          已沿用 · {r.memory_used.join("、")}
          {ignore && <button onClick={ignore}>本次忽略</button>}
        </p>
      )}
      {r.ignore_memory && (
        <p className="memory-applied">本次选购已忽略长期记忆</p>
      )}
      {open && edit ? (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const values = new FormData(e.currentTarget);
            const changes: Record<string, Needs[Key]> = {};
            for (const k of fields) {
              const raw = String(values.get(k)).trim();
              const value =
                raw === ""
                  ? null
                  : k === "budget"
                    ? Number(raw)
                    : k === "no_in_ear" || k === "member"
                      ? raw === "true"
                      : raw;
              if (value !== r.needs[k]) changes[k] = value;
            }
            if (Object.keys(changes).length) edit(changes);
            toggle(false);
          }}
        >
          <div className="edit-grid">
            {fields.map((k) => (
              <label key={k}>
                {labels[k]}
                {k === "member" || k === "no_in_ear" ? (
                  <select name={k} defaultValue={String(r.needs[k] ?? "")}>
                    <option value="">未指定</option>
                    <option value="true">是</option>
                    <option value="false">否</option>
                  </select>
                ) : (
                  <input
                    name={k}
                    type={k === "budget" ? "number" : "text"}
                    min={0}
                    max={10000000}
                    maxLength={
                      k === "wearer"
                        ? 50
                        : k === "deadline"
                          ? 60
                          : k === "owned"
                            ? 100
                            : 120
                    }
                    defaultValue={String(r.needs[k] ?? "")}
                  />
                )}
              </label>
            ))}
          </div>
          <div className="row">
            <button type="button" onClick={() => toggle(false)}>
              取消
            </button>
            <button className="major">提交修改</button>
          </div>
        </form>
      ) : (
        <>
          <div className="tags">
            {r.category && <span>{r.category}</span>}
            {known.map((k) => (
              <span key={k}>{tag(k, r.needs[k])}</span>
            ))}
          </div>
          {pending.map((k) => (
            <div key={k} className="row">
              <small>待确认 · {tag(k, r.pending[k]!)}</small>
              {edit && (
                <>
                  <button onClick={() => edit({ [k]: r.pending[k] })}>
                    确认
                  </button>
                  <button onClick={() => edit({ [k]: r.needs[k] })}>
                    移除
                  </button>
                </>
              )}
            </div>
          ))}
          {!known.length && !pending.length && (
            <small>可补充预算、用途和偏好</small>
          )}
        </>
      )}
    </section>
  );
}
export default function Result({
  run: r,
  edit,
  mid,
  ignore,
}: {
  ignore?: () => void;
  run: Run;
  edit?: Edit;
  mid?: string;
}) {
  const source =
    mid && (r.status === "Completed" || r.status === "WaitingUser")
      ? mid
      : undefined;
  const [inline, showInline] = useState("");
  const target = (id: string) =>
    r.run_id + "-" + r.version + "-" + r.seq + "-ref-" + id;
  const reviews = Object.values(r.evidence).filter((e) => e.excerpt);
  const compare = r.comparison;
  const columns =
    compare?.specs.map((s) => r.cards.find((c) => c.spec === s)!) || [];
  function show(id: string) {
    if (inline === id) {
      showInline("");
      return;
    }
    const el = document.getElementById(target(id));
    if (!el) {
      showInline(id === inline ? "" : id);
      return;
    }
    const group = el.closest("details");
    if (group) group.open = true;
    el.scrollIntoView({ block: "center" });
    el.focus();
  }
  function citation(id: string) {
    return (
      <button
        type="button"
        key={id}
        className="citation"
        onClick={() => show(id)}
      >
        〔{id}〕
      </button>
    );
  }
  function quote(e: Evidence) {
    return (
      <div className="item" id={target(e.id)} tabIndex={-1} key={e.id}>
        <b>
          {e.scene} · {e.commercial ? "商业合作" : e.kind}
        </b>
        {e.citation ? <Citation run={r.run_id} id={e.citation} /> : <p>{e.excerpt}</p>}
        <small>
          〔{e.id}〕{e.source} · {e.author} · {e.date}
          {e.repost_count ? " · 已合并转载 " + e.repost_count + " 条" : ""}
          {e.reused && " · 沿用已核实资料"}
        </small>
        {source && <ItemActions mid={source} review={e} />}
      </div>
    );
  }
  return (
    <article>
      <div className="line">
        <span className={active(r) ? "dot pulse" : "dot"} />
        {r.progress}
        {r.batch && r.batch !== "web" && <small>本地目录数据 · 非联网结果</small>}
      </div>
      {r.article && (
        <small>
          本轮引用 ·{" "}
          <a href={"/community?post=" + encodeURIComponent(r.article.id)}>
            查看社区原文
          </a>
          （提交时为第 {r.article.version} 版）
        </small>
      )}
      <Requirements r={r} edit={edit} ignore={ignore} />
      {r.web && <LiveResult answer={r.web} />}
      {!r.web && (r.question || r.result) && (
        <div className="answer">
          {r.question ||
            r.result?.text.split(/(〔\d+〕)/).map((part, i) => {
              const id = part.slice(1, -1);
              return part.startsWith("〔") && r.evidence[id] ? (
                <span key={i}>{citation(id)}</span>
              ) : (
                part
              );
            })}
          {r.result?.refs
            .filter((id) => !r.result?.text.includes("〔" + id + "〕"))
            .map(citation)}
          {inline && r.evidence[inline] && quote(r.evidence[inline])}
        </div>
      )}
      {r.gaps.map((g) => (
        <p key={g} className="gap">
          {g}
        </p>
      ))}
      {r.cards.map((c) => (
        <details key={c.spec} className="card">
          <summary id={c.product_ref ? target(c.product_ref) : undefined}>
            {r.result?.recommend.includes(c.spec) && (
              <Check size={16} color="#ef5720" />
            )}
            <b>
              {c.name}
              <small>
                {c.category || (c.in_ear ? "入耳式" : "非入耳式")} ·{" "}
                {c.checked_on ? "厂商资料 · " + c.checked_on : c.offers[0]?.day || "待核实"}
              </small>
            </b>
            <span className="reason">{c.reason}</span>
            <strong>{c.total == null ? (c.source_url ? "—" : "待核实") : money(c.total)}</strong>
            <ChevronDown size={15} />
          </summary>
          {c.attrs && (
            <div className="item">
              {Object.entries(c.attrs).map(([k,v]) =>
                k.split("_")[0] + " " + attribute(k,v)
              ).join(" · ")}
            </div>
          )}
          {c.source_url && (
            <a href={c.source_url} className="accent" target="_blank" rel="noreferrer">查看厂商资料</a>
          )}
          {source && <ItemActions mid={source} card={c} />}
          {c.offers.map((o) => (
            <div className="item" id={target(o.id)} tabIndex={-1} key={o.id}>
              <b>
                {o.platform} · {o.seller}{o.member_only && " · 会员专享"}
              </b>
              　{money(o.price)} + 运费 {money(o.ship)}
              {o.member_discount > 0 &&
                (o.applied_discount
                  ? " − 会员优惠 " + money(o.applied_discount)
                  : o.day >= o.valid_until
                    ? "（优惠已过期）"
                    : "（会员优惠未计入）")}{" "}
              = {money(o.total)}
              <small>
                〔{o.id}〕{o.title} · 模拟核验 {o.day}
                {r.evidence[o.id]?.reused && " · 沿用已核实资料"}
              </small>
            </div>
          ))}
          {reviews.filter((e) => e.spec === c.spec).map(quote)}
        </details>
      ))}
      {compare && (
        <div className="compare" tabIndex={0}>
          <table aria-label="商品对比">
            <thead>
              <tr>
                <th>关键对比</th>
                {columns.map((c) => (
                  <th key={c.spec}>{c.name}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              <tr>
                <th>到手价</th>
                {columns.map((c) => (
                  <td key={c.spec}>
                    {c.total == null ? "不可比" : money(c.total)}
                    {c.offers
                      .filter((o) => o.total === c.total)
                      .map((o) => citation(o.id))}
                  </td>
                ))}
              </tr>
              <tr>
                <th>硬性条件</th>
                {columns.map((c) => (
                  <td key={c.spec}>
                    {c.reason || (r.needs.required ? "待核实" : "符合")}
                  </td>
                ))}
              </tr>
              {[...new Set(columns.flatMap((c) => Object.keys(c.attrs || {})))].map((key) => (
                <tr key={key}>
                  <th>{key.split("_")[0]}</th>
                  {columns.map((c) => (
                    <td key={c.spec}>{attribute(key, c.attrs?.[key])}</td>
                  ))}
                </tr>
              ))}
              {compare.rows.map((row) => (
                <tr key={row.scene}>
                  <th>{row.scene}</th>
                  {row.refs.map((ids, i) => (
                    <td key={i}>
                      {ids.length
                        ? ids.map((id) => (
                            <div key={id}>
                              {r.evidence[id].excerpt}
                              {citation(id)}
                            </div>
                          ))
                        : "未知，暂无对应证据"}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {r.result?.difference != null && (
        <small>两款可选规格到手价相差 {money(r.result.difference)}</small>
      )}
      {r.model_name && <small className="model-source">{r.personal_model ? "个人 API" : "系统模型"} · {r.model_name}</small>}
      {source && <ReplyActions mid={source} r={r} />}
    </article>
  );
}
