import { useContext, useEffect, useState, type ReactNode } from "react";
import { Access, api } from "./admin";
import { tools as toolLabels, type Gate } from "./toolHealth";
import BadCases, { Collect } from "./badCases";
import "./agents.css";

type Policy = Gate["policy"];
const fields: [keyof Policy, string, number, number][] = [
  ["rate", "每秒调用上限", 1, 10000],
  ["concurrent", "最大并发数", 1, 256],
  ["timeout", "超时（秒）", 0.01, 300],
  ["threshold", "连续失败阈值", 1, 1000],
  ["cooldown", "冷却时间（秒）", 1, 3600],
];

const cfg = "/agent-configs",
  trials = "/agent-trials";
type Role = {
  provider: string;
  model: string;
  tools: string[];
  tool_limit?: number | null;
  prompt: string;
  input_price: number | null;
  output_price: number | null;
};
type Settings = {
  name: string;
  roles: Record<string, Role>;
  limits: Record<string, number>;
  followups: number;
  tool_policies: Record<string, Policy>;
};
type Config = {
  id: string;
  actor: string;
  created_at: string;
  published: boolean;
  settings: Settings;
};
type ConfigList = {
  active: string;
  version: number;
  configs: Config[];
  providers: Record<string, boolean>;
  limits: Settings["limits"];
  tools: Record<string, string[]>;
  instructions: Record<string, string>;
};
type Plan = {
  keys: string[];
  cases: string[];
  live: boolean;
  max_calls: number;
  limit: number;
  used: number;
  suite: string;
};
type Trial = {
  id: string;
  plan: Plan;
  state: string;
  created_at: string;
  error: string;
};
type Index = {
  regression: Record<string, string>;
  items: Trial[];
  cases: Record<string, string>;
};
type Turn = {
  question: string;
  expected?: [string[], string];
  actual?: [string[], string];
  ms: number;
  failures: string[];
  calls: [string, string[]][];
  expected_calls: [string, string[]][];
  refs: unknown[];
};
type Report = {
  success_rate: number;
  total: number;
  passed: number;
  tool_f1: number | null;
  p95_ms: number | null;
  cost_per_task: number | null;
  timed: number;
  tp: number;
  fp: number;
  fn: number;
  details?: Record<string, Turn[]>;
};
type Detail = Trial & {
  reports: Record<string, Report>;
  reviews: { actor: string; sample: string; reason: string }[];
};
const names: Record<string, string> = {
  models: "模型调用次数",
  tools: "每个检索角色的默认工具次数",
  seconds: "运行时限（秒）",
};
const states: Record<string, string> = {
  queued: "排队中",
  running: "执行中",
  done: "已完成",
  paused: "已暂停",
  pausing: "本题结束后暂停",
};
const stamp = (time: string) =>
  new Date(time).toLocaleString("zh-CN", { hour12: false });
const title = (c: Config) => c.settings.name + " · " + c.id.slice(0, 7);
function useConfigs() {
  const [data, set] = useState<ConfigList>(),
    [error, warn] = useState(""),
    [busy, block] = useState(false);
  const user = useContext(Access);
  const can = (role: string) =>
    user.sensitive && (user.role === "owner" || user.role === role);
  async function action(f: () => Promise<void>) {
    block(true);
    warn("");
    try {
      await f();
    } catch (e) {
      warn((e as Error).message);
    } finally {
      block(false);
    }
  }
  const load = async () => set(await api<ConfigList>(cfg));
  useEffect(() => {
    void action(load);
  }, []);
  return {
    data,
    action,
    load,
    busy,
    can,
    error: error && (
      <p className="agent-error" role="alert">
        {error}
      </p>
    ),
  };
}
function diff(a: Settings, b: Settings) {
  if (!a.roles || !b.roles) return [];
  const changes: string[] = [];
  function compare(label: string, x: unknown, y: unknown) {
    if (JSON.stringify(x) !== JSON.stringify(y))
      changes.push(
        label +
          "　" +
          (String(x ?? "") || "未设置") +
          " → " +
          (String(y ?? "") || "未设置"),
      );
  }
  for (const [role, settings] of Object.entries(a.roles)) {
    const other = b.roles[role];
    const label = role === "Review Search" ? "Research Agent" : role;
    for (const key of Object.keys(settings) as (keyof Role)[]) {
      if (key !== "tool_limit") compare(label + " · " + key, settings[key], other[key]);
    }
    compare(label + " · 工具次数上限", settings.tool_limit ?? null, other.tool_limit ?? null);
  }
  for (const k in names) compare(names[k], a.limits[k], b.limits[k]);
  compare("补查批数", a.followups, b.followups);
  for (const [key, policy] of Object.entries(a.tool_policies))
    for (const [field, label] of fields)
      compare(
        toolLabels[key] + " · " + label,
        policy[field],
        b.tool_policies[key][field],
      );
  return changes;
}
export function AgentConfigs() {
  const { data, action, load, can, busy, error } = useConfigs();
  const [selected, select] = useState(""),
    [draft, edit] = useState<Settings>(),
    [tool, setTool] = useState("search_reviews"),
    [role, setRole] = useState("Coordinator"),
    [note, notify] = useState("");
  if (!data) return error || <p>正在加载配置…</p>;
  const active = data.configs.find((c) => c.id === data.active)!;
  const item = data.configs.find((c) => c.id === selected) || active;
  const settings = draft || item.settings;
  const update = (changes: Partial<Settings>) =>
    edit({ ...settings, ...changes });
  const r = settings.roles?.[role];
  const change = (fields: Partial<Role>) =>
    update({ roles: { ...settings.roles, [role]: { ...r, ...fields } } });
  const changes = diff(active.settings, settings);
  const policies = settings.tool_policies;
  const invalid = Object.entries(policies ?? {}).flatMap(([key, policy]) =>
    fields.flatMap(([field, label, min, max]) => {
      const value = policy[field];
      return value >= min &&
        value <= max &&
        (field === "timeout" || Number.isInteger(value))
        ? []
        : [
            toolLabels[key] +
              " · " +
              label +
              " 请填写 " +
              min +
              "–" +
              max +
              (field === "timeout" ? " 之间的数值" : " 之间的整数"),
          ];
    }),
  );
  for (const slot of Object.values(settings.roles ?? {})) {
    if (slot.tool_limit != null && (!Number.isSafeInteger(slot.tool_limit) || slot.tool_limit < 1))
      invalid.push("角色工具次数上限请填写正整数，或留空使用默认值");
  }
  async function release(rollback: boolean) {
    const trial = rollback ? "" : prompt("填写当前版与候选版的真实评测报告 ID");
    if (!rollback && !trial) return;
    const reason = prompt(
      (rollback ? "回滚至" : "发布") + title(item) + "，请填写原因",
    );
    if (!reason) return;
    await api(cfg + "/" + item.id + (rollback ? "/rollback" : "/publish"), {
      version: data!.version,
      reason,
      trial,
    });
    notify("已切换，新研究将使用所选版本。");
    await load();
  }
  return (
    <div className="kbpage agent-page">
      <section className="kbheading">
        <h2>Agent 配置</h2>
        <p>
          当前生效 · {title(active)}
          　新版本保存后可在评测中心对照，已开始的研究沿用原配置。
        </p>
      </section>
      {error}
      {note && <p role="status">{note}</p>}
      <section>
        <div className="kbline">
          <label>
            查看版本
            <select
              value={item.id}
              onChange={(e) => {
                select(e.target.value);
                edit(undefined);
                notify("");
              }}
            >
              {data.configs.map((c) => (
                <option key={c.id} value={c.id}>
                  {title(c)} ·{" "}
                  {c.id === active.id ? "当前" : c.published ? "历史" : "草稿"}
                </option>
              ))}
            </select>
          </label>
          <small>
            {item.actor} · {stamp(item.created_at)}
          </small>
        </div>
        {r && (
          <>
            <div className="agent-tabs">
              {Object.keys(settings.roles).map((key) => (
                <button
                  type="button"
                  key={key}
                  aria-pressed={key === role}
                  onClick={() => setRole(key)}
                >
                  {key === "Review Search" ? "Research Agent" : key}
                </button>
              ))}
            </div>
            <fieldset disabled={!can("operator") || busy}>
              <label>
                版本名称
                <input
                  maxLength={60}
                  value={settings.name}
                  onChange={(e) => update({ name: e.target.value })}
                />
              </label>
              <div className="agent-grid">
                <label>
                  模型服务
                  <select
                    value={r.provider}
                    onChange={(e) => change({ provider: e.target.value })}
                  >
                    {Object.entries(data.providers).map(([k, v]) => (
                      <option value={k} key={k}>
                        {k} · {v ? "凭据就绪" : "未就绪"}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  模型 ID
                  <input
                    value={r.model}
                    onChange={(e) => change({ model: e.target.value })}
                  />
                </label>
                {(["input_price", "output_price"] as const).map((k) => (
                  <label key={k}>
                    {k === "input_price" ? "输入" : "输出"}单价（元 / 百万
                    Token）
                    <input
                      type="number"
                      min={0}
                      step="any"
                      placeholder="未知"
                      value={r[k] ?? ""}
                      onChange={(e) =>
                        change({
                          [k]:
                            e.target.value === ""
                              ? null
                              : Number(e.target.value),
                        })
                      }
                    />
                  </label>
                ))}
              </div>
              <label>
                补充 Prompt
                <textarea
                  rows={4}
                  value={r.prompt}
                  maxLength={4000}
                  onChange={(e) => change({ prompt: e.target.value })}
                  placeholder="填写角色任务要求。固定 JSON 协议和校验始终保留，请勿填写密钥。"
                />
              </label>
              <details>
                <summary>预览模拟目录指令</summary>
                <pre>
                  {data.instructions[role]}
                  {"\n"}
                  {r.prompt}
                </pre>
              </details>
              {!!data.tools[role].length && (
                <label>
                  本角色每轮工具次数上限
                  <input
                    type="number"
                    min={1}
                    placeholder={String(settings.limits.tools)}
                    value={r.tool_limit ?? ""}
                    onChange={(e) => change({ tool_limit: e.target.value === "" ? null : Number(e.target.value) })}
                  />
                  <small>留空沿用默认值。各角色独立计数，补查和重试沿用本轮余额。</small>
                </label>
              )}
              {data.tools[role].map((t) => (
                <label key={t} className="agent-check">
                  <input
                    type="checkbox"
                    checked={r.tools.includes(t)}
                    disabled={!t.startsWith("get_")}
                    onChange={(e) =>
                      change({
                        tools: e.target.checked
                          ? [...r.tools, t]
                          : r.tools.filter((x) => x !== t),
                      })
                    }
                  />
                  {t}
                </label>
              ))}
              <h3>全局执行策略</h3>
              <p>Token 仅用于统计用量和费用。单个角色的上限可在对应角色中调高。</p>
              <div className="agent-grid">
                {Object.entries(names).map(([k, v]) => (
                  <label key={k}>
                    {v} · 最多 {data.limits[k]}
                    <input
                      type="number"
                      min={1}
                      max={data.limits[k]}
                      value={settings.limits[k]}
                      onChange={(e) =>
                        update({
                          limits: {
                            ...settings.limits,
                            [k]: Number(e.target.value),
                          },
                        })
                      }
                    />
                  </label>
                ))}
                <label>
                  补查批数（0–2）
                  <input
                    type="number"
                    min={0}
                    max={2}
                    value={settings.followups}
                    onChange={(e) =>
                      update({ followups: Number(e.target.value) })
                    }
                  />
                </label>
              </div>
            </fieldset>
            <h3>工具治理</h3>
            <p>
              各工具独立计数，所有角色共享。连续故障达到阈值后暂停调用，冷却结束后放行一次探测。
            </p>
            <label>
              治理工具
              <select value={tool} onChange={(e) => setTool(e.target.value)}>
                {Object.entries(toolLabels).map(([id, name]) => (
                  <option key={id} value={id}>
                    {name} · {id}
                  </option>
                ))}
              </select>
            </label>
            <fieldset disabled={!can("operator") || busy}>
              <div className="agent-grid">
                {fields.map(([field, label, min, max]) => (
                  <label key={field}>
                    {label}
                    <input
                      type="number"
                      min={min}
                      max={max}
                      step={field === "timeout" ? "any" : 1}
                      value={
                        Number.isNaN(policies[tool][field])
                          ? ""
                          : policies[tool][field]
                      }
                      onChange={(e) =>
                        update({
                          tool_policies: {
                            ...policies,
                            [tool]: {
                              ...policies[tool],
                              [field]: e.target.valueAsNumber,
                            },
                          },
                        })
                      }
                    />
                  </label>
                ))}
              </div>
            </fieldset>
            {invalid.length > 0 && (
              <p className="agent-error" role="alert">
                {invalid[0]}
              </p>
            )}
            <h3>与当前版本的差异</h3>
            <pre>{changes.join("\n") || "设置相同"}</pre>
          </>
        )}
        <div className="kbline">
          {can("operator") && (
            <button
              className="agent-primary"
              disabled={busy || invalid.length > 0}
              onClick={() =>
                action(async () => {
                  const saved = await api<{ id: string }>(cfg, settings);
                  await load();
                  select(saved.id);
                  edit(undefined);
                  notify("已保存为新版本。");
                })
              }
            >
              保存为新版本
            </button>
          )}
          {!draft && (
            <a
              href={
                "/admin/evaluations?tab=agent&candidate=" +
                (item.id === active.id ? "" : item.id)
              }
            >
              对照评测 →
            </a>
          )}
          {item.id !== active.id && can("publisher") && !draft && (
            <button
              disabled={busy}
              onClick={() => action(() => release(item.published))}
            >
              {item.published ? "回滚至此版" : "发布此版本"}
            </button>
          )}
        </div>
      </section>
    </div>
  );
}

export function EvalCenter({ children }: { children: ReactNode }) {
  const tab = new URLSearchParams(location.search).get("tab");
  const agent = tab === "agent";
  const user = useContext(Access);
  const allowed = user.sensitive && ["operator", "owner"].includes(user.role);
  const cases = allowed && tab === "cases";
  return (
    <>
      <div className="agent-tabs">
        <a
          aria-current={!agent && !cases ? "page" : undefined}
          href="/admin/evaluations"
        >
          RAG 评测
        </a>
        <a
          aria-current={agent ? "page" : undefined}
          href="/admin/evaluations?tab=agent"
        >
          Agent 端到端
        </a>
        {allowed && (
          <a
            aria-current={cases ? "page" : undefined}
            href="/admin/evaluations?tab=cases"
          >
            失败案例
          </a>
        )}
      </div>
      {agent ? <Trials /> : cases ? <BadCases /> : children}
    </>
  );
}
function Trials() {
  const { data, action, can, busy, error } = useConfigs();
  const [list, set] = useState<Index>(),
    [id, select] = useState(""),
    [detail, show] = useState<Detail>();
  const [base, setBase] = useState(""),
    [requestedCandidate, setCandidate] = useState(
      new URLSearchParams(location.search).get("candidate") || "",
    ),
    [sample, setSample] = useState(
      new URLSearchParams(location.search).get("sample") || "",
    ),
    [live, toggle] = useState(false);
  async function refresh(key: string) {
    const index = await api<Index>(trials);
    set(index);
    const current = key || index.items[0]?.id;
    if (current) {
      select(current);
      show({ ...(await api<Detail>(trials + "/" + current)), id: current });
    }
  }
  useEffect(() => {
    void action(() =>
      refresh(new URLSearchParams(location.search).get("report") || ""),
    );
  }, []);
  useEffect(() => {
    if (
      !detail ||
      busy ||
      !["queued", "running", "pausing"].includes(detail.state)
    )
      return;
    const timer = setTimeout(() => void action(() => refresh(id)), 2600);
    return () => clearTimeout(timer);
  }, [id, detail, busy]);
  if (!data || !list) return error || <p>正在加载评测…</p>;
  const baseline = base || data.active;
  const candidate = data.configs.some((c) => c.id === requestedCandidate)
    ? requestedCandidate
    : "";
  const find = (key: string) => data.configs.find((c) => c.id === key)!;
  const options = data.configs.map((c) => (
    <option key={c.id} value={c.id}>
      {title(c)}
    </option>
  ));
  const delta = candidate
    ? diff(find(baseline).settings, find(candidate).settings)
    : [];
  async function start() {
    const body = { baseline, candidate, live, sample };
    const plan = await api<Plan>(trials + "/estimate", body);
    let limit = 0;
    if (live) {
      const reply = prompt(
        "本次最多 " +
          plan.max_calls +
          " 次云端模型调用，按服务商计费。单价仅用于估算。确认费用后填写调用次数上限，取消将不执行。",
        String(plan.max_calls),
      );
      if (!reply) return;
      limit = Number(reply);
    }
    const job = await api<{ id: string }>(trials, {
      ...body,
      confirm: live,
      call_limit: limit,
    });
    await refresh(job.id);
  }
  async function control(kind: string, code = "") {
    let extra = 0,
      reason = "";
    if (kind === "resume" && detail?.plan.live) {
      const input = prompt(
        "继续剩余任务，确认额外付费调用上限（不追加填 0）",
        "0",
      );
      if (input === null) return;
      extra = Number(input);
    }
    if (kind === "review") {
      reason = prompt("记录复核结论与依据，不改动原评分") || "";
      if (!reason) return;
    }
    await api(trials + "/" + id, {
      action: kind,
      extra,
      confirm: extra > 0,
      sample: code,
      reason,
    });
    await refresh(id);
  }
  return (
    <div className="kbpage agent-page">
      <section className="kbheading">
        <h2>Agent 端到端评测</h2>
        <p>
          六品类选购 ·
          六道双轮比价题，另含一项三轮耳机任务，核对记忆、预算变更和口碑证据。
        </p>
        {can("operator") && (
          <>
            <div className="agent-grid">
              <label>
                基线
                <select
                  value={baseline}
                  onChange={(e) => setBase(e.target.value)}
                >
                  {options}
                </select>
              </label>
              <label>
                候选
                <select
                  value={candidate}
                  onChange={(e) => setCandidate(e.target.value)}
                >
                  <option value="">仅运行基线</option>
                  {options}
                </select>
              </label>
              <label>
                任务范围
                <select
                  value={sample}
                  onChange={(e) => setSample(e.target.value)}
                >
                  <option value="">
                    全部 {Object.keys(list.cases).length} 题
                  </option>
                  {Object.keys(list.regression).length > 0 && (
                    <optgroup label="失败案例">
                      <option value="regression">
                        全部回归 · {Object.keys(list.regression).length} 题
                      </option>
                      {Object.entries(list.regression).map(([k, v]) => (
                        <option key={k} value={k}>
                          {v}
                        </option>
                      ))}
                    </optgroup>
                  )}
                  {Object.entries(list.cases).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                执行方式
                <select
                  value={live ? "live" : "mock"}
                  onChange={(e) => toggle(e.target.value === "live")}
                >
                  <option value="mock">本机模拟 · 免费</option>
                  <option value="live">真实模型 · 需确认费用</option>
                </select>
              </label>
            </div>
            {(sample === "regression" || sample.startsWith("bc-")) && (
              <p>失败案例回归使用独立题集。结果不计入七题发布基准。</p>
            )}
            {candidate && <pre>{delta.join("\n") || "参数一致"}</pre>}
            <div className="kbline">
              <span>
                {live
                  ? "按实际用量与配置单价估算，缺失显示未知"
                  : "模拟动作只验证流程和策略限制，无法判断模型与 Prompt 优劣。"}
              </span>
              <button
                className="agent-primary"
                disabled={busy || baseline === candidate}
                onClick={() => action(start)}
              >
                开始评测
              </button>
            </div>
          </>
        )}
      </section>
      {error}
      <section>
        <div className="kbline">
          <h3>实验记录</h3>
          <button onClick={() => action(() => refresh(id))}>刷新</button>
        </div>
        {!list.items.length ? (
          <p>暂无实验，建议先用一道模拟题试跑。</p>
        ) : (
          <select
            aria-label="实验记录"
            value={id}
            onChange={(e) => {
              const key = e.target.value;
              void action(() => refresh(key));
            }}
          >
            {list.items.map((t) => (
              <option key={t.id} value={t.id}>
                {stamp(t.created_at)} · {t.plan.live ? "真实" : "模拟"} ·{" "}
                {t.plan.suite === "regression-v1" ? "回归 · " : ""}
                {states[t.state]} · {t.id.slice(0, 7)}
              </option>
            ))}
          </select>
        )}
        {detail && (
          <>
            <div className="kbline">
              <span>
                报告 ID　{detail.id} · {states[detail.state]} {detail.error}
              </span>
              {detail.plan.live && (
                <small>
                  已用或预留 {detail.plan.used} / {detail.plan.limit} 次
                </small>
              )}
              {can("operator") &&
                ["queued", "running", "paused"].includes(detail.state) && (
                  <button
                    disabled={busy}
                    onClick={() =>
                      action(() =>
                        control(detail.state === "paused" ? "resume" : "pause"),
                      )
                    }
                  >
                    {detail.state === "paused" ? "继续" : "暂停"}
                  </button>
                )}
            </div>
            {detail.plan.keys.map((key, i) => {
              const r = detail.reports[key];
              return (
                <div key={key}>
                  <h3>
                    {i ? "候选" : "基线"} · {find(key) ? title(find(key)) : key}
                  </h3>
                  <div className="agent-scores">
                    <div>
                      任务成功率
                      <strong>{(r.success_rate * 100).toFixed(1)}%</strong>
                      <small>
                        {r.passed} / {r.total} 题
                      </small>
                    </div>
                    <div>
                      工具调用 F1<strong>{r.tool_f1?.toFixed(3) ?? "—"}</strong>
                      <small>
                        TP {r.tp} · FP {r.fp} · FN {r.fn}
                      </small>
                    </div>
                    <div>
                      端到端延迟 P95
                      <strong>
                        {r.p95_ms === null
                          ? "—"
                          : (r.p95_ms / 1000).toFixed(2) + " 秒"}
                      </strong>
                      <small>{r.timed} 道完整任务</small>
                    </div>
                    <div>
                      单任务平均成本
                      <strong>
                        {r.cost_per_task === null
                          ? "未知"
                          : "¥" + r.cost_per_task.toFixed(6)}
                      </strong>
                      <small>
                        {detail.plan.live ? "按配置单价估算" : "模拟执行"}
                      </small>
                    </div>
                  </div>
                </div>
              );
            })}
            {detail.reports[detail.plan.keys[0]].details &&
              detail.plan.cases.map((code) => {
                const tasks = detail.plan.keys.map(
                  (k) => detail.reports[k].details?.[code],
                );
                const status = tasks.map((t) =>
                  !t
                    ? "待执行"
                    : t.some((x) => x.failures.length)
                      ? "失败"
                      : "通过",
                );
                return (
                  <details key={code}>
                    <summary>
                      {list.cases[code] || list.regression[code] || code}　
                      {status.join(" → ")}
                    </summary>
                    {detail.state === "done" && status.includes("失败") && (
                      <Collect id={detail.id} sample={code} />
                    )}
                    {tasks.map(
                      (task, i) =>
                        task && (
                          <div key={i}>
                            <b>{i ? "候选" : "基线"}</b>
                            {task.map((t, j) => (
                              <div key={j}>
                                <p>
                                  第 {j + 1} 轮 · {t.question} · {t.ms} ms
                                </p>
                                <p>
                                  {t.failures.join("、") || "通过"}　预期{" "}
                                  {t.expected?.join(" ")}　实际{" "}
                                  {t.actual?.join(" ")}
                                </p>
                                <details>
                                  <summary>工具与证据</summary>
                                  <pre>
                                    {JSON.stringify(
                                      {
                                        预期调用: t.expected_calls,
                                        实际调用: t.calls,
                                        引用: t.refs,
                                      },
                                      null,
                                      2,
                                    )}
                                  </pre>
                                </details>
                              </div>
                            ))}
                          </div>
                        ),
                    )}
                    {detail.reviews
                      .filter((x) => x.sample === code)
                      .map((x, i) => (
                        <p key={i}>
                          {x.actor} · {x.reason}
                        </p>
                      ))}
                    {can("reviewer") && detail.state === "done" && (
                      <button
                        onClick={() => action(() => control("review", code))}
                      >
                        记录复核
                      </button>
                    )}
                  </details>
                );
              })}
          </>
        )}
      </section>
    </div>
  );
}
