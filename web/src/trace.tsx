import { useContext, useEffect, useState } from "react";
import Rerun from "./rerun";
import { Collect } from "./badCases";
import { circuit, type Gate } from "./toolHealth";
import { ChevronDown, ArrowLeft, ArrowUpRight, Clock3 } from "lucide-react";
import {
  api,
  Access,
  allowedPage,
  Retry,
  Status,
  CopyId,
  date,
  duration,
  seconds,
  tokens,
  states,
  type RunRow,
} from "./admin";

type Task = {
  role: string;
  state: string;
  started?: number;
  ended?: number;
  batch?: number;
  goal?: string;
};
import Usage, { type UsageData } from "./usage";

type Run = RunRow & UsageData & {
  tasks: Record<string, Task>;
  seq: number;
  model?: string;
  stop_reason?: string;
  agent_version?: string;
  rerun_blocked?: string;
  trace_version?: number;
  limits?: Record<string, number>;
  role_models?: Record<string, string>;
  evidence: { id: string; rid?: string; seq?: number; cited: boolean }[];
};
type EventRow = {
  seq: number;
  at: number;
  kind: string;
  task: string;
  code?: string;
  message?: string;
  action?: string;
  tool?: string;
  operation_id?: string;
  attempt?: number;
  duration_ms?: number;
  count?: number;
  depth?: string;
  hits?: number;
  tokens?: number;
  estimated?: boolean;
  cost?: number;
  input_tokens?: number;
  output_tokens?: number;
  call?: string;
  source?: string;
  error_seq?: number;
  status: string;
  task_state?: string;
  usage?: Record<string, number>;
  advice?: string;
  gate?: Gate;
  admission?: string;
  circuit_after?: string;
  streak?: number;
  backoff_ms?: number;
  retryable?: boolean;
  model_target?: string;
  context_chars?: number;
  before_chars?: number;
  deduplicated?: number;
  recent_turns?: number;
  summary_chars?: number;
  summary_status?: string;
  evidence_count?: number;
  http_status?: number;
  degraded?: string[];
  interrupted?: string[];
};
type Batch = { items: EventRow[]; has_more: boolean; next_after: number };
const names: Record<string, string> = {
  accepted: "接收需求",
  summary_start: "整理较早对话",
  summary_result: "会话摘要结果",
  memory_start: "检查记忆",
  memory_result: "记忆召回完成",
  start: "启动任务",
  model_start: "模型请求",
  decision: "模型决策",
  delegate: "委派任务",
  tool_start: "工具请求",
  tool_result: "工具返回",
  retry: "调用失败",
  rejected: "拒绝动作",
  failure: "任务失败",
  finish: "任务完成",
  question: "等待回答",
  recovery: "重启恢复",
  join: "汇总结果",
  terminal: "运行结束",
};
export function Content({ url, label }: { url: string; label: string }) {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState<{ text: string; truncated: boolean }>();
  const [error, setError] = useState("");
  if (!useContext(Access).sensitive) return null;
  function load() {
    setOpen(true);
    setError("");
    api<{ text: string; truncated: boolean }>(url)
      .then(setData)
      .catch((e) => setError(e.message));
  }
  return (
    <div className="disclosure">
      <button
        aria-expanded={open}
        onClick={() => {
          if (open) {
            setOpen(false);
            setData(undefined);
          } else load();
        }}
      >
        {label}
        <ChevronDown size={14} />
      </button>
      {open &&
        (error ? (
          <Retry message={error} retry={load} />
        ) : data ? (
          <pre>
            {data.text}
            {data.truncated ? "\n（内容已截断）" : ""}
          </pre>
        ) : (
          <small>正在读取…</small>
        ))}
    </div>
  );
}
function Timeline({
  run: r,
  events,
  task,
  choose,
}: {
  run: Run;
  events: EventRow[];
  task: string;
  choose: (id: string) => void;
}) {
  const total = Math.max(
    0.001,
    (r.ended || events.at(-1)?.at || r.created) - r.created,
  );
  const percent = (s: number) =>
    Math.min(100, (100 * Math.max(s, 0)) / total) + "%";
  return (
    <section className="panel timeline">
      <div className="panel-title">
        <h2>任务时间线</h2>
        <button onClick={() => choose("")}>
          {task ? "清除任务筛选" : "全部任务"} · {Object.keys(r.tasks).length}
        </button>
      </div>
      <div className="axis">
        <span>任务 / 批次</span>
        <div>
          <span>0 s</span>
          <span>{seconds(total / 2)}</span>
          <span>{seconds(total)}</span>
        </div>
        <span>持续时间</span>
      </div>
      {Object.entries(r.tasks)
        .sort(([a], [b]) =>
          a === "root" ? -1 : b === "root" ? 1 : a.localeCompare(b),
        )
        .map(([id, t]) => (
          <button
            className="task"
            key={id}
            aria-pressed={id === task}
            onClick={() => choose(task === id ? "" : id)}
          >
            <span>
              {t.batch && <i>└ {t.batch}</i>}
              {t.role}
              <small>{states[t.state]}</small>
            </span>
            <div className="bar">
              {t.started && (
                <i
                  className={t.role.split(" ")[0]}
                  style={{
                    left: percent(t.started - r.created),
                    width: percent((t.ended ?? r.created + total) - t.started),
                  }}
                />
              )}
            </div>
            <span>
              {t.started
                ? seconds((t.ended ?? r.created + total) - t.started)
                : "—"}
            </span>
          </button>
        ))}
      <small>条形表示任务起止跨度，包含等待时间。点击任务筛选下方事件。</small>
      {events.map((e, i) =>
        e.kind === "question" || e.kind === "recovery" ? (
          <small key={e.seq}>
            <Clock3 size={13} />
            {e.kind === "question" ? "等待回答" : "重启前记录间隔"} ·{" "}
            {seconds(
              e.kind === "question"
                ? (events[i + 1]?.at ?? r.ended ?? Date.now() / 1000) - e.at
                : e.at - (events[i - 1]?.at ?? e.at),
            )}
          </small>
        ) : null,
      )}
    </section>
  );
}
function Playback({
  r,
  events,
  current,
  jump,
}: {
  r: Run;
  events: EventRow[];
  current: EventRow;
  jump: (seq: number) => void;
}) {
  const [notice, setNotice] = useState("");
  const user = useContext(Access);
  const slow = events
    .filter((e) => e.duration_ms != null)
    .sort((a, b) => b.duration_ms! - a.duration_ms!)[0];
  const fault = events.find((e) => e.code);
  const recovered =
    fault?.operation_id &&
    events.find(
      (e) =>
        e.operation_id === fault.operation_id &&
        e.seq > fault.seq &&
        ["decision", "tool_result"].includes(e.kind),
    );
  const index = events.indexOf(current);
  const usage = current.usage;
  const lastRecovery = events.filter((e) => e.kind === "recovery").at(-1);
  async function download() {
    try {
      const data = await api<{ checks: { match: boolean }[] }>(
        "/runs/" + r.rid + "/replay",
      );
      const href = URL.createObjectURL(
        new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
      );
      const link = document.createElement("a");
      link.href = href;
      link.download = "trace-" + r.rid + ".json";
      link.click();
      setTimeout(() => URL.revokeObjectURL(href), 1000);
      const n = data.checks.length;
      setNotice(
        n
          ? "已复算 " +
              n +
              " 项工具治理决策，差异 " +
              data.checks.filter((x) => !x.match).length +
              " 项。"
          : "该记录没有可复算的工具治理快照，仅导出事件。",
      );
    } catch (e) {
      setNotice((e as Error).message);
    }
  }
  return (
    <section className="panel trace-replay">
      <div className="panel-title">
        <h2>执行回放</h2>
        {user.sensitive && r.ended && (
          <button className="accent" onClick={download}>
            复算并导出脱敏诊断包
          </button>
        )}
      </div>
      <small>
        只读历史事件，不调用模型或工具。
        {r.trace_version !== 3 && "旧记录缺失的字段不会补算。"}
      </small>
      {notice && <p role="status">{notice}</p>}
      <div className="trace-steps">
        {fault ? (
          <button className="fault-link" onClick={() => jump(fault.seq)}>
            首个异常 #{fault.seq} · {fault.message}
          </button>
        ) : (
          <small>未记录异常</small>
        )}
        {recovered && (
          <button className="accent" onClick={() => jump(recovered.seq)}>
            调用恢复 #{recovered.seq}
          </button>
        )}
        {lastRecovery && (
          <button className="accent" onClick={() => jump(lastRecovery.seq)}>
            重启恢复 #{lastRecovery.seq}
          </button>
        )}
        {slow && (
          <button className="accent" onClick={() => jump(slow.seq)}>
            最慢步骤 #{slow.seq} · {slow.duration_ms} ms
          </button>
        )}
      </div>
      <div className="trace-steps">
        <button
          className="outline"
          disabled={index === 0}
          onClick={() => jump(events[index - 1].seq)}
        >
          上一步
        </button>
        <input
          type="range"
          aria-label="回放事件"
          min="0"
          max={events.length - 1}
          value={index}
          onChange={(e) => jump(events[Number(e.target.value)].seq)}
        />
        <button
          className="outline"
          disabled={index === events.length - 1}
          onClick={() => jump(events[index + 1].seq)}
        >
          下一步
        </button>
      </div>
      <p>
        <b>
          #{current.seq} / {r.seq}　{r.tasks[current.task]?.role} ·{" "}
          {names[current.kind]}　{current.tool || current.action}
        </b>
        {" · "}
        {states[current.status]}　+{seconds(current.at - r.created)}
      </p>
      {usage && (
        <small>
          截至此步　模型 {usage.models} / {r.limits?.models ?? "—"}　工具{" "}
          {usage.tools} 次（合计）　Token {usage.tokens ?? "未知"}
        </small>
      )}
      {current.advice && (
        <p className="trace-help">
          {current.message} · {current.advice}
        </p>
      )}
      {user.sensitive && ["owner", "operator"].includes(user.role) && (
        <Rerun key={r.rid} rid={r.rid} blocked={r.rerun_blocked} jump={jump} />
      )}
    </section>
  );
}
function Details({
  events,
  e,
  r,
  url,
  select,
}: {
  events: EventRow[];
  e: EventRow;
  r: Run;
  url: string;
  select: (id: number) => void;
}) {
  const task = r.tasks[e.task];
  const related = e.operation_id
    ? events.filter((x) => x.operation_id === e.operation_id)
    : [];
  const planned = related.find((x) => x.kind === "model_start");
  const target = planned?.model_target;
  const gate = e.gate;
  const follow = related.find(
    (x) => x.seq > e.seq && ["tool_result", "decision"].includes(x.kind),
  );
  const gateName =
    ({ allow: "放行", probe: "恢复探测" } as Record<string, string>)[
      e.admission ?? ""
    ] || "拒绝";
  const fields = [
    ["执行角色", task?.role],
    ["任务状态", e.task_state && states[e.task_state]],
    [
      "调用模型",
      target === "personal"
        ? r.model
        : target === "system"
          ? r.role_models?.[task?.role]
          : null,
    ],
    [
      "服务类型",
      target === "personal"
        ? "个人服务"
        : target === "system"
          ? "系统服务"
          : null,
    ],
    ["上下文字数", planned?.context_chars],
    ["精简前字数", planned?.before_chars],
    ["去重条目", planned?.deduplicated],
    ["近期对话轮数", planned?.recent_turns],
    ["历史摘要字数", planned?.summary_chars],
    [
      "摘要处理",
      e.summary_status &&
        (
          {
            ok: "已更新",
            timeout: "请求超时",
            budget: "预算不足",
            invalid: "格式无效",
            unavailable: "服务不可用",
          } as Record<string, string>
        )[e.summary_status],
    ],
    ["已有证据", planned?.evidence_count],
    ["HTTP 状态", e.http_status],
    ["中断操作", e.interrupted?.join("、") || null],
    ["降级通道", e.degraded?.join("、") || null],
    ["调用前", gate && circuit(gate)],
    ["治理决策", gate && gateName],
    ["当时在途", gate && gate.active + " / " + gate.policy.concurrent],
    ["近一秒", gate && gate.recent + " / " + gate.policy.rate],
    [
      "连续故障",
      gate && (e.streak ?? gate.failures) + " / " + gate.policy.threshold,
    ],
    [
      "超时 / 冷却",
      gate && gate.policy.timeout + "s / " + gate.policy.cooldown + "s",
    ],
    [
      "调用后",
      e.circuit_after &&
        (
          { open: "熔断", half_open: "等待探测", closed: "正常放行" } as Record<
            string,
            string
          >
        )[e.circuit_after],
    ],
    [
      "自动重试",
      e.retryable == null
        ? null
        : e.retryable
          ? "退避 " + e.backoff_ms + " ms"
          : "不再重试",
    ],
    ["任务", e.task],
    ["委派目标", task?.goal],
    ["批次", task?.batch],
    ["操作编号", e.operation_id],
    ["尝试次数", e.attempt],
    ["耗时", e.duration_ms != null ? e.duration_ms + " ms" : null],
    ["动作", e.action],
    ["工具", e.tool],
    ["调用编号", e.call],
    ["返回条数", e.count],
    ["读取层级", e.depth],
    ["匹配记忆", e.hits],
    ["输入 Token", e.input_tokens],
    ["输出 Token", e.output_tokens],
    [e.estimated ? "估算 Token" : "总 Token", e.tokens],
    ["预估模型费用（元）", e.cost],
    ["错误码", e.code],
    ["来源", e.source],
  ];
  return (
    <div className="inspector">
      <h3>
        #{e.seq} · {names[e.kind] || e.kind}
      </h3>
      <small>
        {date(e.at)} · +{seconds(e.at - r.created)}
      </small>
      {e.message && <p role="alert">{e.message}</p>}
      {e.advice && <p className="trace-help">{e.advice}</p>}
      {e.code && follow && <p>同一操作已在 #{follow.seq} 收到结果</p>}
      {related.length > 1 && (
        <div className="op-trail">
          {related.map((x) => (
            <button
              key={x.seq}
              aria-current={x.seq === e.seq}
              onClick={() => select(x.seq)}
            >
              #{x.seq} {names[x.kind]}
            </button>
          ))}
        </div>
      )}
      <dl>
        {fields.map(
          ([key, value]) =>
            value != null && (
              <div key={key}>
                <dt>{key}</dt>
                <dd>{value}</dd>
              </div>
            ),
        )}
      </dl>
      {e.error_seq && (
        <button className="accent" onClick={() => select(e.error_seq!)}>
          查看错误 #{e.error_seq}
        </button>
      )}
      {["tool_start", "tool_result"].includes(e.kind) && (
        <Content
          label="展开工具输入输出"
          url={url + "/content?section=tool&seq=" + e.seq}
        />
      )}
      {e.code && (
        <Content
          label="查看错误详情"
          url={url + "/content?section=error&seq=" + e.seq}
        />
      )}
    </div>
  );
}
export default function Trace({
  rid,
  target,
}: {
  rid: string;
  target: number;
}) {
  const url = "/runs/" + rid;
  const params = new URLSearchParams(location.search);
  const back = params.get("back") || "";
  const from = allowedPage(back)
    ? new URL(back, location.origin)
    : new URL("/admin/runs", location.origin);
  if (params.get("y")) from.searchParams.set("y", params.get("y")!);
  const [run, setRun] = useState<Run>();
  const [events, setEvents] = useState<EventRow[]>([]);
  const [error, setError] = useState("");
  const [task, setTask] = useState("");
  const [filter, setFilter] = useState("");
  const [seq, setSeq] = useState(target);
  const [refresh, setRefresh] = useState(0);
  const [updated, setUpdated] = useState(0);
  useEffect(() => {
    let timer: number,
      busy = false,
      alive = true,
      after = events.at(-1)?.seq || 0;
    async function poll() {
      clearTimeout(timer);
      if (document.hidden || busy || !alive) return;
      busy = true;
      try {
        const r = await api<Run>(url);
        const items: EventRow[] = [];
        let cursor = after;
        while (cursor < r.seq) {
          const batch = await api<Batch>(url + "/events?after=" + cursor);
          items.push(...batch.items.filter((e) => e.seq <= r.seq));
          cursor = Math.min(batch.next_after, r.seq);
          if (!batch.has_more) break;
        }
        if (!alive) return;
        after = cursor;
        setEvents((prev) => [
          ...prev,
          ...items.filter((e) => e.seq > (prev.at(-1)?.seq || 0)),
        ]);
        setRun(r);
        setUpdated(Date.now() / 1000);
        setError("");
        if (!["Completed", "Failed", "Cancelled"].includes(r.status))
          timer = window.setTimeout(
            poll,
            r.status === "WaitingUser" ? 15000 : 3000,
          );
      } catch (err) {
        if (alive) setError((err as Error).message);
      } finally {
        busy = false;
      }
    }
    void poll();
    document.addEventListener("visibilitychange", poll);
    return () => {
      alive = false;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", poll);
    };
  }, [refresh]);
  useEffect(() => {
    if (seq && run) {
      const row = document.getElementById("event-" + seq);
      if (row?.parentElement)
        row.parentElement.scrollTop =
          row.offsetTop -
          row.parentElement.offsetTop -
          row.parentElement.clientHeight / 2;
      if (seq === target && target) row?.scrollIntoView({ block: "nearest" });
    }
  }, [seq, !!run]);
  if (!run)
    return error ? (
      <Retry message={error} />
    ) : (
      <div className="empty">正在读取执行记录…</div>
    );
  const rows = events.filter(
    (e) =>
      (!task || task === e.task) &&
      (!filter ||
        (filter === "error"
          ? e.code
          : filter === "tool"
            ? e.tool
            : e.kind === "decision" || e.kind === "model_start")),
  );
  const selected = events.find((e) => e.seq === seq) ?? rows.at(-1);
  function select(n: number) {
    setSeq(n);
    params.set("seq", String(n));
    history.replaceState(null, "", location.pathname + "?" + params);
  }
  function jump(n: number) {
    setFilter("");
    setTask("");
    select(n);
  }
  const faults = events.filter((e) => e.code);
  return (
    <>
      <a className="back" href={from.href}>
        <ArrowLeft size={15} />
        返回记录
      </a>
      <div className="report-head">
        <div>
          <h1>
            运行 Trace <Status row={run} />
          </h1>
          <small>
            {date(run.created)} · 更新于 {date(updated)}{" "}
            {run.legacy && " · 旧版记录，缺失字段未记录"}
          </small>
        </div>
        {run.ended && <Collect id={rid} />}
        <Content
          label="查看提问与回答"
          url={url + "/content?section=conversation"}
        />
      </div>
      {error && (
        <Retry message={error} retry={() => setRefresh((n) => n + 1)} />
      )}
      <section className="panel metadata">
        <div>
          Run ID <code>{rid}</code>
          <CopyId id={rid} />
        </div>
        <div>
          <a className="accent" href={"/admin/sessions?id=" + run.session_id}>
            会话 ID <code>{run.session_id}</code>
          </a>
          <CopyId id={run.session_id} />
        </div>
        {run.status === "Completed" && (
          <a className="accent" href={"/admin/decisions?id=" + rid}>
            查看选购决策 <ArrowUpRight size={14} />
          </a>
        )}
        <div>
          模型 <b>{run.model || "未记录"}</b>
        </div>
        <div>
          配置版本 <code>{run.agent_version || "未记录"}</code>
        </div>
        <div>
          总耗时 <b>{duration(run)}</b>
        </div>
        <div>
          模型 / 工具{" "}
          <b>
            {run.models} / {run.tools}
          </b>
        </div>
        <div>
          Token <b>{tokens(run)}</b>
        </div>
        {run.ended && (
          <div>
            结束时间 <b>{date(run.ended)}</b>
          </div>
        )}
        {run.stop_reason && (
          <div>
            {(
              {
                user: "主动停止",
                suspended: "账号已停用",
                revoked: "授权已撤回",
                replaced: "已替换需求",
                upgrade: "版本升级",
              } as Record<string, string>
            )[run.stop_reason] || "已停止"}
          </div>
        )}
        {faults.length > 0 && (
          <button
            className="fault-link"
            onClick={() => {
              setFilter("error");
              setTask("");
              select(faults[0].seq);
            }}
          >
            {faults.length} 条异常 · {faults[0].message}
          </button>
        )}
      </section>
      <Usage data={run} />
      {selected && (
        <Playback r={run} events={events} current={selected} jump={jump} />
      )}
      <Timeline
        run={run}
        events={events}
        task={task}
        choose={(id) => {
          setTask(id);
          select(0);
        }}
      />
      <section className="panel">
        <div className="panel-title">
          <h2>执行事件 · {rows.length}</h2>
          <select
            aria-label="筛选事件"
            value={filter}
            onChange={(e) => {
              setFilter(e.target.value);
              select(0);
            }}
          >
            <option value="">全部类型</option>
            <option value="model">模型调用</option>
            <option value="tool">工具调用</option>
            <option value="error">异常</option>
          </select>
        </div>
        <div className="inspections">
          <div className="event-list">
            {rows.map((e) => (
              <button
                key={e.seq}
                id={"event-" + e.seq}
                aria-pressed={selected?.seq === e.seq}
                onClick={() => select(e.seq)}
              >
                <code>#{e.seq}</code>
                <span>{run.tasks[e.task]?.role}</span>
                <b className={e.code ? "fault-link" : ""}>
                  {e.message || names[e.kind]}
                  <small>{e.tool || e.action || e.code}</small>
                </b>
                <span>+{seconds(e.at - run.created)}</span>
              </button>
            ))}
            {!rows.length && <div className="empty">没有匹配事件</div>}
          </div>
          {seq && !events.some((e) => e.seq === seq) ? (
            <p>未找到指定事件</p>
          ) : (
            selected && (
              <Details
                key={selected.seq}
                r={run}
                e={selected}
                url={url}
                events={events}
                select={jump}
              />
            )
          )}
        </div>
      </section>
      {run.evidence.length > 0 && (
        <section className="panel sources">
          <h2>证据来源</h2>
          {run.status === "Completed" && (
            <a href={"/admin/decisions?id=" + rid}>核对历史报价与引用</a>
          )}
          {run.evidence.map((e) => (
            <span className="row-actions" key={e.id}>
              <a
                href={
                  "/admin/" +
                  (e.id.startsWith("P")
                    ? "products?id=" + e.id.slice(1)
                    : e.id.startsWith("R")
                      ? "reviews?id=" + e.id
                      : "offers?id=" + e.id)
                }
              >
                {e.id} {e.cited ? "已引用" : ""}
              </a>
              {e.rid ? (
                <a href={"/admin/runs/" + e.rid + "?seq=" + e.seq}>
                  {e.rid !== rid ? "复用自 " + e.rid.slice(0, 8) + " · " : ""}#
                  {e.seq}
                  <ArrowUpRight size={13} />
                </a>
              ) : (
                <small>来源未记录</small>
              )}
            </span>
          ))}
        </section>
      )}
    </>
  );
}
