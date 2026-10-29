import { useContext, useEffect, useState } from "react";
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
type Run = RunRow & {
  tasks: Record<string, Task>;
  seq: number;
  model?: string;
  stop_reason?: string;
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
  input_tokens?: number;
  output_tokens?: number;
  call?: string;
  source?: string;
  error_seq?: number;
};
type Batch = { items: EventRow[]; has_more: boolean; next_after: number };
const names: Record<string, string> = {
  accepted: "接收需求",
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
function Details({
  e,
  r,
  url,
  select,
}: {
  e: EventRow;
  r: Run;
  url: string;
  select: (id: number) => void;
}) {
  const task = r.tasks[e.task];
  const fields = [
    ["执行角色", task?.role],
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
    ["总 Token", e.tokens],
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
      {e.tool && (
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
    if (seq && run)
      document
        .getElementById("event-" + seq)
        ?.scrollIntoView({ block: "center" });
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
                select={select}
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
