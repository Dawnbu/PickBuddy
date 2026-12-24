import { useEffect, useState } from "react";
import { Access } from "../evaluationAccess";
import { Collect } from "../badCases";
import ToolHealth, { tools, circuit } from "../toolHealth";
import { Row, api, useMe, date, Form, go, Link, Blank } from "./shared";
import "./runTrace.css";

export const traceTabs: Row = {
  runtime: "运行概览",
  runs: "助手轨迹",
  errors: "错误记录",
};
const url = "/api/ai/runs";
const states: Row = {
  Running: "运行中",
  Pending: "待处理",
  WaitingChildren: "并行研究",
  Recovering: "恢复中",
  WaitingUser: "待澄清",
  Completed: "已完成",
  Cancelled: "已取消",
  Failed: "失败",
};
const names: Row = {
  start: "启动",
  memory_start: "记忆检查",
  memory_result: "记忆召回",
  model_start: "请求模型",
  decision: "模型决策",
  delegate: "委派",
  tool_start: "请求工具",
  tool_result: "工具返回",
  retry: "调用失败",
  rejected: "拒绝动作",
  failure: "任务失败",
  finish: "完成",
  question: "等待澄清",
  recovery: "重启恢复",
  join: "汇总",
  terminal: "运行结束",
  stop: "终止",
};
const n = (x?: number) => (x == null ? "—" : x.toLocaleString("zh-CN"));
const cost = (x?: number) =>
  x == null
    ? "—"
    : "¥" + x.toLocaleString("zh-CN", { maximumFractionDigits: 10 });
const ms = (x?: number) => (x == null ? "—" : n(x) + " ms");
const stamp = (at: number) =>
  at ? new Date(at * 1000).toISOString().slice(11, 23) : "—";
const billText = (b: Row, k: string) =>
  (k === "cost" ? cost : n)(b["known_" + k]) +
  (b["missing_" + k] ? " · 缺 " + b["missing_" + k] + " 笔" : "");
function Summary({ data: d }: { data: Row }) {
  const b = d.bill;
  return (
    <>
      <div className="trace-stats">
        {Object.entries({
          [d.rid ? "模型调用" : "研究次数"]: n(d.rid ? b.count : d.count),
          已知输入: billText(b, "input_tokens"),
          已知输出: billText(b, "output_tokens"),
          "已知 Token": billText(b, "tokens"),
          费用估算: billText(b, "cost"),
        }).map(([label, x]) => (
          <div key={label}>
            <small>{label}</small>
            <strong>{x}</strong>
          </div>
        ))}
      </div>
      <div className="trace-table">
        <table>
          <thead>
            <tr>
              {[
                "角色 / 来源",
                "调用",
                "输入",
                "输出",
                "命中缓存",
                "推理",
                "总 Token",
                "费用估算",
              ].map((x) => (
                <th key={x}>{x}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {Object.entries(d.roles as Record<string, Row>).map(([role, s]) => (
              <tr key={role}>
                <td>{role}</td>
                <td>{s.count}</td>
                {[
                  "input_tokens",
                  "output_tokens",
                  "cached_tokens",
                  "reasoning_tokens",
                  "tokens",
                  "cost",
                ].map((k) => (
                  <td key={k}>{billText(s, k)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <small>
        缓存命中和推理已包含在输入、输出中。缺失用量和字符估算不计入已知小计。费用按调用时的单价估算，最终以服务商账单为准。
      </small>
    </>
  );
}
function Ledger({ d, jump }: { d: Row; jump: (seq: number) => void }) {
  const calls: Row[] = [
    ...(d.metrics.model_usage?.calls || []),
    ...d.extras,
  ].sort((a, b) => a.started - b.started);
  return (
    <section className="panel">
      <h3>逐次用量与计费</h3>
      {!calls.length && <Blank>没有模型调用明细</Blank>}
      {calls.map((c, i) => (
        <details key={i}>
          <summary>
            <span className="trace-charge">
              <b>
                {i + 1} · {c.role}
              </b>
              <span
                className={
                  c.code || c.status?.includes("UNAVAILABLE") ? "fault" : ""
                }
              >
                {c.status || "未记录结果"}
              </span>
              <span>{ms(c.duration_ms)}</span>
              <span>
                {c.estimated ? "约 " : ""}
                {c.tokens == null ? "用量未知" : n(c.tokens) + " tokens"}
              </span>
              <span>{c.cost == null ? "费用未知" : cost(c.cost)}</span>
            </span>
          </summary>
          <p>
            {c.model || "未知模型"} · {c.target || "历史记录"} ·{" "}
            {c.operation_id || "独立调用"} · 第 {c.attempt || 1} 次尝试
          </p>
          <p>
            输入 {n(c.input_tokens)}（缓存命中 {n(c.cached_tokens)}） · 输出{" "}
            {n(c.output_tokens)}（推理 {n(c.reasoning_tokens)}）
          </p>
          <p>
            用量来源 ·{" "}
            {(
              {
                response: "响应 usage",
                sum: "响应输入与输出之和",
                estimate: "字符估算，未计费",
                inconsistent: "响应合计与分项不符，暂停估价",
                missing: "服务未返回用量",
              } as Row
            )[c.usage_source] || "无来源标记"}
          </p>
          <p>
            {c.cost == null
              ? c.tokens == null ||
                c.estimated ||
                c.usage_source === "inconsistent"
                ? "用量待核实"
                : "单价未配置或分项不全"
              : "每百万 Token · 输入 " +
                cost(c.input_price) +
                " · 缓存 " +
                cost(c.cached_price ?? c.input_price) +
                " · 输出 " +
                cost(c.output_price)}
          </p>
          {(c.start_seq || c.seq) && (
            <button onClick={() => jump(c.start_seq || c.seq)}>
              定位请求 #{c.start_seq || c.seq}
            </button>
          )}
          {c.end_seq && (
            <button onClick={() => jump(c.end_seq)}>
              定位返回 #{c.end_seq}
            </button>
          )}
        </details>
      ))}
    </section>
  );
}

function Detail({ d, params }: { d: Row; params: URLSearchParams }) {
  const steps: Row[] = d.steps;
  const [focus, select] = useState(Number(params.get("seq")) || 1);
  const [task, choose] = useState("");
  const [kind, filter] = useState("");
  const [report, set] = useState<Row>();
  const [play, toggle] = useState(false);
  const staff = useMe();
  const current = steps[focus - 1];
  useEffect(() => {
    if (play)
      document
        .getElementById("step-" + focus)
        ?.scrollIntoView({ block: "nearest" });
  }, [focus, play]);
  const shown = steps.filter(
    (s) =>
      (!task || s.task === task) &&
      (!kind || (kind === "error" ? s.code : s.kind === kind)),
  );
  const tasks: Record<string, Row> = d.metrics.tasks || {};
  const start = steps[0]?.at,
    end = steps.at(-1)?.at;
  const finished = ["Completed", "Failed", "Cancelled", "WaitingUser"].includes(
    d.state,
  );
  function jump(seq: number) {
    choose("");
    filter("");
    select(seq);
    toggle(false);
    setTimeout(
      () =>
        document
          .getElementById("step-" + seq)
          ?.scrollIntoView({ block: "center" }),
      30,
    );
  }
  useEffect(() => {
    if (!play) return;
    if (focus >= steps.length) {
      toggle(false);
      return;
    }
    const id = setTimeout(() => select(focus + 1), 750);
    return () => clearTimeout(id);
  }, [play, focus, steps.length]);
  useEffect(() => {
    if (params.get("seq")) jump(Number(params.get("seq")));
  }, []);
  async function download() {
    const packet = await api(
      "/api/admin/runs/" + encodeURIComponent(d.rid) + "/replay",
    );
    const a = document.createElement("a");
    a.href = URL.createObjectURL(
      new Blob([JSON.stringify(packet, null, 2)], { type: "application/json" }),
    );
    a.download = "trace-" + d.rid + ".json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  const slow = [...steps]
    .filter((s) => s.duration_ms != null)
    .sort((a, b) => b.duration_ms - a.duration_ms)[0];
  return (
    <>
      <div className="row">
        <Link to="admin/runs">全部轨迹</Link>
        <Link to={"admin/research?ref=" + d.rid}>核对报价和引用</Link>
        <Link to={"admin/research?ref=" + d.sid}>所属会话</Link>
      </div>
      <h2>
        {states[d.state] || d.state} · {d.rid}
      </h2>
      <p>
        配置版本 {d.metrics.revision ?? "—"} · {steps.length} 个事件 ·{" "}
        {start && end ? ms(Math.round((end - start) * 1000)) : "时间未记录"} ·{" "}
        {(
          {
            complete: "全部完成",
            partial: "部分完成，存在子任务失败或降级",
            failed: "执行失败",
            cancelled: "已取消",
          } as Row
        )[d.metrics.impact] || (d.pending ? "正在采集" : "—")}
      </p>
      <Summary data={d} />
      <section className="panel">
        <h3>任务时间线</h3>
        {Object.entries(tasks)
          .sort(
            ([, a], [, b]) => (a.started || Infinity) - (b.started || Infinity),
          )
          .map(([id, t]) => {
            const span = Math.max(0.001, (end || start) - start);
            return (
              <button
                key={id}
                className={
                  "trace-task" + (t.state === "Failed" ? " fault" : "")
                }
                aria-pressed={id === task}
                onClick={() => choose(id === task ? "" : id)}
              >
                <span>
                  {t.parent ? "↳ " : ""}
                  {id} · {t.role}
                </span>
                <span className="trace-track">
                  <i
                    style={{
                      left:
                        Math.max(0, (100 * (t.started - start)) / span) + "%",
                      width:
                        Math.max(
                          0.5,
                          (100 * ((t.ended || end) - t.started)) / span,
                        ) + "%",
                    }}
                  />
                </span>
                <span>
                  {states[t.state] || t.state} ·{" "}
                  {t.started
                    ? ms(Math.round(((t.ended || end) - t.started) * 1000))
                    : "—"}
                </span>
              </button>
            );
          })}
        {d.metrics.limits && (
          <small>
            运行上限　{d.metrics.limits.models} 次模型 ·{" "}
            {d.metrics.limits.seconds} 秒 ·{" "}
            {Object.entries((d.metrics.tool_usage as Record<string, Row>) || {})
              .map(([key, t]) => key + " " + t.used + "/" + t.limit + " 次工具")
              .join("　")}
          </small>
        )}
        {!d.metrics.trace_version && (
          <small>历史记录只显示当时保存的字段，无法补出未记录的用量。</small>
        )}
      </section>
      <Ledger d={d} jump={jump} />
      <section className="panel">
        <div className="row between">
          <h3>执行回放</h3>
          <button disabled={!finished} onClick={download}>
            导出脱敏轨迹
          </button>
          <button
            disabled={!finished}
            onClick={async () =>
              set(await api(url, { action: "replay", rid: d.rid }))
            }
          >
            复算工具治理
          </button>
          {finished && (
            <Access.Provider
              value={{
                role: "owner",
                sensitive: true,
                username: staff.username,
                expires: 0,
              }}
            >
              <Collect id={d.rid} />
            </Access.Provider>
          )}
        </div>
        {report && (
          <details open>
            <summary>
              {report.passed
                ? "复算通过"
                : report.tools.length
                  ? "需核查"
                  : "无工具调用"}{" "}
              · {report.checks.length} 次治理核对
            </summary>
            <pre>{JSON.stringify(report, null, 2)}</pre>
          </details>
        )}
        <div className="row">
          <select
            aria-label="筛选任务"
            value={task}
            onChange={(e) => choose(e.target.value)}
          >
            <option value="">所有任务</option>
            {[...new Set(steps.map((s) => s.task))].map((t) => (
              <option key={t}>{t}</option>
            ))}
          </select>
          <select
            aria-label="筛选事件"
            value={kind}
            onChange={(e) => filter(e.target.value)}
          >
            <option value="">所有事件</option>
            <option value="error">异常</option>
            {[...new Set(steps.map((s) => s.kind))].map((k) => (
              <option key={k} value={k}>
                {names[k] || k}
              </option>
            ))}
          </select>
          {Object.entries({
            首个异常: steps.find((s) => s.code),
            最慢步骤: slow,
            重启位置: steps.find((s) => s.kind === "recovery"),
          }).map(([k, v]) => (
            <button key={k} disabled={!v} onClick={() => jump(v!.seq)}>
              {k}
            </button>
          ))}
        </div>
        <div className="row">
          <button disabled={focus <= 1} onClick={() => jump(focus - 1)}>
            上一步
          </button>
          <button
            onClick={() => {
              choose("");
              filter("");
              if (focus >= steps.length) select(1);
              toggle(!play);
            }}
          >
            {play ? "暂停" : "播放"}
          </button>
          <button
            disabled={focus >= steps.length}
            onClick={() => jump(focus + 1)}
          >
            下一步
          </button>
          <input
            type="range"
            aria-label="回放事件"
            min={1}
            max={steps.length}
            value={focus}
            onChange={(e) => jump(+e.target.value)}
          />
          <small>
            #{focus} / {steps.length} · 时间 UTC
          </small>
        </div>
        <div className="trace-events">
          <div>
            {shown.map((e) => (
              <button
                key={e.seq}
                id={"step-" + e.seq}
                aria-pressed={e.seq === focus}
                className={e.code ? "fault" : ""}
                onClick={() => {
                  select(e.seq);
                  toggle(false);
                }}
              >
                <small>
                  #{e.seq} · {stamp(e.at)} · {e.task}
                </small>
                <br />
                <b>{names[e.kind] || e.kind}</b>　{" · "}
                {e.code || tools[e.tool] || e.action || e.role}{" "}
                {e.tokens != null ? "· " + n(e.tokens) + " tokens" : ""}
              </button>
            ))}
          </div>
          {current && (
            <div className="trace-focus">
              <b>
                #{current.seq}　{current.message || names[current.kind]}
              </b>
              <p>
                {current.role} · {current.task} · 第 {current.batch || 0} 批
              </p>
              <p>
                {[
                  current.operation_id,
                  current.attempt && "第 " + current.attempt + " 次尝试",
                  current.duration_ms != null && ms(current.duration_ms),
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
              {current.code && (
                <p className="fault">
                  {current.code} · {current.advice}
                </p>
              )}
              {current.gate && (
                <p>
                  准入 {current.admission} · {circuit(current.gate)} · 并发{" "}
                  {current.gate.active}/{current.gate.policy.concurrent}
                </p>
              )}
              {current.validation && (
                <p className="fault">{current.validation}</p>
              )}
              {current.model_index != null && (
                <p>
                  调用 #{current.model_index + 1} · {current.model} · 输入{" "}
                  {n(current.input_tokens)} · 输出 {n(current.output_tokens)} ·
                  本次费用 {cost(current.cost)}
                </p>
              )}
              {current.ids?.length > 0 && (
                <p>证据编号　{current.ids.join("、")}</p>
              )}
              {current.usage && (
                <p>
                  累计　模型 {current.usage.models} · 工具 {current.usage.tools}{" "}
                  · 已知 Token{" "}
                  {n(current.usage.known_tokens ?? current.usage.tokens)}
                  {current.usage.missing_tokens > 0 &&
                    "（缺 " + current.usage.missing_tokens + " 笔）"}
                  {current.usage.known_cost != null &&
                    " · 已知费用估算 " + cost(current.usage.known_cost)}
                </p>
              )}
              {current.operation_id && (
                <div className="row">
                  关联事件{" "}
                  {steps
                    .filter((s) => s.operation_id === current.operation_id)
                    .map((s) => (
                      <button key={s.seq} onClick={() => jump(s.seq)}>
                        #{s.seq}
                      </button>
                    ))}
                </div>
              )}
              <details open>
                <summary>事件字段</summary>
                <pre>{JSON.stringify(current, null, 2)}</pre>
              </details>
            </div>
          )}
        </div>
      </section>
    </>
  );
}

export function RunTrace({ tab }: { tab: string }) {
  const params = new URLSearchParams(location.hash.split("?")[1] || "");
  const rid = params.get("rid"),
    page = Number(params.get("page") || 0);
  const [d, store] = useState<Row>(),
    [error, warn] = useState("");
  useEffect(() => {
    let terminal = false,
      alive = true,
      timer = 0;
    async function load() {
      clearTimeout(timer);
      if (!alive) return;
      try {
        const query = new URLSearchParams(params);
        query.set("errors", String(tab === "errors"));
        const data = await api(
          rid
            ? "/api/admin/runs/" + encodeURIComponent(rid)
            : "/api/admin/runs?" + query,
        );
        terminal = Boolean(rid && !data.pending);
        if (alive) {
          store(data);
          warn("");
        }
      } catch (e) {
        if (alive) {
          store(undefined);
          warn((e as Error).message);
        }
      } finally {
        if (alive && !terminal)
          timer = window.setTimeout(load, rid ? 3000 : 10000);
      }
    }
    void load();
    window.addEventListener("sync", load);
    return () => {
      alive = false;
      clearTimeout(timer);
      window.removeEventListener("sync", load);
    };
  }, []);
  const link = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    next.delete("page");
    next.set(key, value);
    return "admin/" + tab + "?" + next;
  };
  if (error) return <p role="alert">{error}</p>;
  if (!d) return <p>正在读取执行记录…</p>;
  return (
    <div className="trace-view">
      {rid ? (
        <Detail d={d} params={params} />
      ) : (
        <>
          <Form
            cls="trace-query"
            submit="查询"
            run={async (v) => go("admin/" + tab + "?" + new URLSearchParams(v))}
          >
            <input
              name="ref"
              placeholder="运行或会话编号"
              defaultValue={params.get("ref") || ""}
            />
            <select
              name="days"
              aria-label="时间范围"
              defaultValue={params.get("days") || 7}
            >
              <option value="0">全部时间</option>
              {[1, 7, 30].map((x) => (
                <option key={x} value={x}>
                  近 {x} 天
                </option>
              ))}
            </select>
            <select
              name="state"
              aria-label="运行状态"
              defaultValue={params.get("state") || ""}
            >
              <option value="">全部状态</option>
              {Object.entries(states).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
            <select
              name="role"
              aria-label="调用角色"
              defaultValue={params.get("role") || ""}
            >
              <option value="">全部角色</option>
              {[
                "Coordinator",
                "Product Search",
                "Review Search",
                "Memory Agent",
                "偏好提取",
                "历史摘要",
                "检索向量",
              ].map((k) => (
                <option key={k}>{k}</option>
              ))}
            </select>
            {tab === "errors" && (
              <>
                <input
                  name="code"
                  placeholder="错误码"
                  defaultValue={params.get("code") || ""}
                />
                <select
                  name="tool"
                  aria-label="故障工具"
                  defaultValue={params.get("tool") || ""}
                >
                  <option value="">所有工具</option>
                  {Object.entries(tools).map(([k, v]) => (
                    <option value={k} key={k}>
                      {v}
                    </option>
                  ))}
                </select>
              </>
            )}
            <Link to={"admin/" + tab}>重置</Link>
          </Form>
          <div className="row">
            {Object.entries(d.states).map(([k, v]) => (
              <Link key={k} to={link("state", k)}>
                {states[k] || k} {String(v)}
              </Link>
            ))}
          </div>
          <p>
            完成与失败研究的耗时中位数 {ms(d.median)} · 模型请求 {d.bill.count}{" "}
            次 · 工具调用 {d.tools} 次 · 调用失败 {d.retries} 次
          </p>
          <Summary data={d} />
          {tab === "runtime" && <ToolHealth />}
          {tab === "errors" && (
            <div className="row">
              {Object.entries(d.faults).map(([k, v]) => (
                <Link key={k} to={link("code", k)}>
                  {k} × {String(v)}
                </Link>
              ))}
            </div>
          )}
          <h3>{tab === "errors" ? "异常调用与恢复" : "运行记录"}</h3>
          {!d.rows.length && <Blank>当前范围没有记录</Blank>}
          {d.rows.map((x: Row) => (
            <section className="panel" key={x.rid}>
              <div className="row between">
                <Link to={"admin/runs?rid=" + x.rid}>Trace · {x.rid}</Link>
                <b>
                  {x.impact === "partial"
                    ? "部分完成"
                    : states[x.state] || x.state}
                </b>
              </div>
              <p>
                {date(x.created)} · {ms(x.duration_ms)} · {x.events} 个事件 ·{" "}
                {x.bill.count} 次模型调用 · {billText(x.bill, "tokens")} tokens
                · {billText(x.bill, "cost")}
              </p>
              {x.errors.map((e: Row) => (
                <p key={e.seq} className="fault">
                  <Link to={"admin/runs?rid=" + x.rid + "&seq=" + e.seq}>
                    #{e.seq} · {e.code}
                  </Link>
                  　{e.role} {e.tool} {e.operation_id}{" "}
                  {e.attempt ? "第 " + e.attempt + " 次" : ""}{" "}
                  {e.recovered ? "重试成功" : e.retryable ? "允许重试" : ""}{" "}
                  {e.advice}
                </p>
              ))}
            </section>
          ))}
          <div className="row">
            {page > 0 && (
              <Link to={link("page", String(page - 1))}>上一页</Link>
            )}
            {(page + 1) * 25 < d.count && (
              <Link to={link("page", String(page + 1))}>下一页</Link>
            )}
          </div>
        </>
      )}
    </div>
  );
}
