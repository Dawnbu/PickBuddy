import { useState, useContext, type ReactNode } from "react";
import { ArrowLeft, RefreshCw } from "lucide-react";
import { api, Access, roleNames, Filter } from "./admin";
import { Load, Fields, Panel, Table, Pager } from "./business";
import { ticketStates, ticketTitle } from "./types";
import "./operations.css";

const params = new URLSearchParams(location.search);
const id = params.get("id");
type Member = {
  username: string;
  role: string;
  enabled: boolean;
  sensitive: boolean;
  version: number;
};
type Page<T> = { items: T[]; page_size: number; total: number; page: number };
type Ticket = {
  id: string;
  topic: string;
  category: string;
  assignee: string | null;
  status: string;
  updated_at: string;
};
type Detail = Ticket & {
  version: number;
  detail: string;
  draft: string;
  scope: string;
  operators: string[];
  owner_id: string;
  correction_id: string | null;
  history: {
    actor: string;
    answer: string;
    version: number;
    action: string;
    created_at: string;
    reason: string;
    scope: string;
  }[];
};
type Audit = {
  created_at: string;
  actor: string;
  target: string;
  action: string;
  code: number;
  reason: string;
  scope: string;
  prior: Record<string, unknown>;
  afterward: Record<string, unknown>;
};
const actions: Record<string, string> = {
  assign: "分派",
  submit: "提交复核",
  approve: "复核通过",
  return: "退回修改",
  publish: "发布答复",
  rollback: "撤回答复",
  appeal: "用户申诉",
  amend: "更正反馈",
  withdraw: "撤回请求",
  staff: "后台成员变更",
  status: "账号状态变更",
};
const stamp = (s: string) =>
  new Date(s).toLocaleString("zh-CN", { hour12: false });
function Mutation({
  url,
  version,
  children,
  send,
}: {
  url: string;
  version: number;
  children?: ReactNode;
  send: string;
}) {
  const [busy, setBusy] = useState(false),
    [error, warn] = useState("");
  return (
    <form
      className="op-form"
      onSubmit={async (e) => {
        e.preventDefault();
        if (busy) return;
        const data = Object.fromEntries(new FormData(e.currentTarget));
        if (url === "/staff" && !data.password) delete data.password;
        setBusy(true);
        try {
          await api(url, {
            ...data,
            version,
            ...("enabled" in data ? { enabled: data.enabled === "yes" } : {}),
            ...(url === "/staff"
              ? { sensitive: data.sensitive === "yes" }
              : {}),
          });
          location.reload();
        } catch (err) {
          warn((err as Error).message);
          setBusy(false);
        }
      }}
    >
      {children}
      <label>
        操作原因
        <input
          required
          name="reason"
          maxLength={500}
          placeholder="内部留档，请勿填写隐私信息"
        />
      </label>
      {error && <p role="alert">{error}</p>}
      <button className="primary" disabled={busy}>
        {busy ? "正在提交…" : send}
      </button>
    </form>
  );
}
export function StatusForm({
  user,
}: {
  user: { id: string; enabled: boolean; status_version: number };
}) {
  return (
    <Panel title="账号状态管理">
      <Mutation
        url={"/users/" + user.id + "/status"}
        version={user.status_version}
        send={user.enabled ? "停用账号" : "恢复账号"}
      >
        <input
          type="hidden"
          name="enabled"
          value={user.enabled ? "no" : "yes"}
        />
        <small>
          {user.enabled
            ? "停用将注销所有设备并停止进行中的研究。原记录保留。"
            : "恢复后需重新登录。"}
        </small>
      </Mutation>
    </Panel>
  );
}
function Members({ rows }: { rows: Member[] }) {
  const [selected, edit] = useState<Member>();
  return (
    <>
      <Panel title="成员权限">
        <Table
          columns={["账号", "角色", "脱敏详情", "状态", "操作"]}
          rows={rows.map((m) => [
            m.username,
            roleNames[m.role],
            m.sensitive ? "已授权" : "仅摘要",
            m.enabled ? "正常" : "已停用",
            <button className="accent" onClick={() => edit(m)}>
              管理
            </button>,
          ])}
        />
      </Panel>
      <Panel title={selected ? "管理 " + selected.username : "新增后台成员"}>
        <Mutation
          key={selected?.username || "new"}
          url="/staff"
          version={selected?.version || 0}
          send={selected ? "保存变更" : "创建成员"}
        >
          <small>
            运营负责分派和编辑，复核负责通过与退回，发布负责通知与撤回。处理工单需授权脱敏详情。变更后该成员须重新登录。
          </small>
          <div className="op-grid">
            <label>
              成员账号
              <input
                name="username"
                required
                pattern="[A-Za-z0-9_]{3,32}"
                readOnly={!!selected}
                defaultValue={selected?.username}
                placeholder="3–32 位字母、数字或下划线"
              />
            </label>
            <label>
              {selected ? "重置密码（可留空）" : "初始密码"}
              <input
                type="password"
                name="password"
                minLength={15}
                maxLength={128}
                autoComplete="new-password"
                required={!selected}
                placeholder="至少 15 位"
              />
            </label>
            <label>
              岗位角色
              <select name="role" defaultValue={selected?.role || "viewer"}>
                {Object.entries(roleNames)
                  .filter(([k]) => k !== "owner")
                  .map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
              </select>
            </label>
            <label>
              成员状态
              <select
                name="enabled"
                defaultValue={selected?.enabled === false ? "no" : "yes"}
              >
                <option value="yes">正常</option>
                <option value="no">停用</option>
              </select>
            </label>
          </div>
          <label className="op-check">
            <input
              type="checkbox"
              value="yes"
              name="sensitive"
              defaultChecked={selected?.sensitive}
            />
            允许查看脱敏后的反馈、隐私请求及运行详情
          </label>
          {selected && (
            <button
              type="button"
              className="accent"
              onClick={() => edit(undefined)}
            >
              返回新增
            </button>
          )}
        </Mutation>
      </Panel>
    </>
  );
}
function Work({ d }: { d: Detail }) {
  const me = useContext(Access);
  const can = (role: string) => me.role === "owner" || me.role === role;
  const choices: string[] = [];
  if (can("operator") && ["working", "open"].includes(d.status)) {
    if (d.assignee === me.username) choices.push("submit");
    choices.push("assign");
  }
  if (can("reviewer") && d.status === "review" && me.username !== d.assignee)
    choices.push("approve", "return");
  if (can("publisher") && d.status === "approved") choices.push("publish");
  if (can("publisher") && d.status === "published") choices.push("rollback");
  const [picked, choose] = useState("");
  const act = picked || choices[0];
  return (
    <>
      <Panel
        title={
          ticketTitle(d.topic, d.category) + " · " + ticketStates[d.status]
        }
      >
        <Fields
          items={[
            [
              "用户账号",
              <a className="accent" href={"/admin/users?id=" + d.owner_id}>
                {d.owner_id.slice(0, 10)}
              </a>,
            ],
            ["当前处理人", d.assignee || "待分派"],
            ["工单版本", "v" + d.version],
          ]}
        />
        <blockquote>{d.detail}</blockquote>
        {d.correction_id && (
          <div className="filters">
            <a
              className="accent"
              href={"/admin/feedback?id=" + d.correction_id}
            >
              核对原始反馈、证据与工具调用
            </a>
          </div>
        )}
        {d.draft && (
          <div className="op-text">
            <strong>用户答复</strong>
            <p>{d.draft}</p>
            <small>影响范围 · {d.scope}</small>
          </div>
        )}
      </Panel>
      {act ? (
        <Panel title="处理工单">
          <Mutation
            url={"/tickets/" + d.id}
            version={d.version}
            send={actions[act]}
          >
            <label>
              处理动作
              <select
                name="action"
                value={act}
                onChange={(e) => choose(e.target.value)}
              >
                {choices.map((k) => (
                  <option value={k} key={k}>
                    {actions[k]}
                  </option>
                ))}
              </select>
            </label>
            {act === "assign" && (
              <label>
                分派给
                <select name="assignee" defaultValue={me.username}>
                  {d.operators.map((n) => (
                    <option key={n}>{n}</option>
                  ))}
                </select>
              </label>
            )}
            {act === "submit" && (
              <>
                <label>
                  答复内容
                  <textarea
                    required
                    maxLength={1500}
                    name="answer"
                    defaultValue={d.draft}
                    placeholder="说明核验结果、修正建议或后续操作，发布后用户可见"
                  />
                </label>
                <label>
                  影响范围
                  <input
                    required
                    name="scope"
                    maxLength={300}
                    defaultValue={d.scope}
                    placeholder="例如，甲款标准版会员报价"
                  />
                </label>
              </>
            )}
            {act === "publish" && (
              <small>发布后用户将在个人中心收到上方答复。</small>
            )}
            {act === "rollback" && (
              <small>原答复将标为失效，并通知用户重新处理。</small>
            )}
          </Mutation>
        </Panel>
      ) : (
        <div className="panel op-text">
          {d.status === "review" && d.assignee === me.username
            ? "需要另一位管理员复核。"
            : "当前角色在此阶段可查看处理进度。"}
        </div>
      )}
      <Panel title="处理历史">
        <Table
          columns={["时间", "处理人", "动作", "原因与记录"]}
          rows={d.history.map((h) => [
            stamp(h.created_at),
            h.actor,
            actions[h.action],
            <div className="op-long">
              {h.reason}
              {h.scope && <small>影响范围 · {h.scope}</small>}
              {h.action === "submit" && <p>{h.answer}</p>}
            </div>,
          ])}
        />
      </Panel>
    </>
  );
}
function Filters({ audit }: { audit: boolean }) {
  return (
    <form className="filters">
      <input
        aria-label="查询条件"
        name="q"
        defaultValue={params.get("q") || ""}
        maxLength={100}
        placeholder={
          audit ? "操作人、动作或资源编号" : "工单、用户编号或处理人"
        }
      />
      {audit ? (
        <Filter
          title="全部操作"
          name="mode"
          options={{ changes: "数据变更", denied: "失败与拒绝" }}
        />
      ) : (
        <Filter title="全部状态" name="status" options={ticketStates} />
      )}
      <button className="primary">查询</button>
      <a href={location.pathname}>重置</a>
    </form>
  );
}
function TicketList({ d }: { d: Page<Ticket> }) {
  const me = useContext(Access);
  return (
    <section className="panel">
      <Filters audit={false} />
      <Table
        columns={["工单编号", "类型", "当前状态", "处理人", "更新时间"]}
        rows={d.items.map((t) => [
          me.sensitive ? (
            <a
              className="accent"
              href={
                location.pathname +
                "?" +
                new URLSearchParams({ ...Object.fromEntries(params), id: t.id })
              }
            >
              {t.id.slice(0, 10)}
            </a>
          ) : (
            t.id.slice(0, 10)
          ),
          ticketTitle(t.topic, t.category),
          <span className={"stage " + t.status}>{ticketStates[t.status]}</span>,
          t.assignee || "—",
          stamp(t.updated_at),
        ])}
      />
      <Pager data={d} />
    </section>
  );
}
function Logs({ d }: { d: Page<Audit> }) {
  return (
    <section className="panel">
      <Filters audit />
      <Table
        columns={["时间", "操作人", "动作与资源", "结果", "变更详情"]}
        rows={d.items.map((a) => [
          stamp(a.created_at),
          a.actor,
          <div className="op-long">
            {actions[a.action] || a.action}
            <small>{a.target}</small>
          </div>,
          a.code,
          a.reason ? (
            <details className="op-long">
              <summary>查看变更</summary>
              <p>{a.reason}</p>
              <p>影响范围 · {a.scope}</p>
              <code>
                {JSON.stringify(a.prior)} → {JSON.stringify(a.afterward)}
              </code>
            </details>
          ) : (
            "—"
          ),
        ])}
      />
      <Pager data={d} />
    </section>
  );
}
export function Operations({
  section,
  title,
}: {
  section: string;
  title: string;
}) {
  const tickets = section === "tickets";
  const back = new URLSearchParams(params);
  back.delete("id");
  return (
    <div className="biz governance">
      {tickets && id && (
        <a className="back" href={"/admin/tickets?" + back}>
          <ArrowLeft size={15} />
          返回工单中心
        </a>
      )}
      <div className="report-head">
        <div>
          <h1>{tickets && id ? "工单详情" : title}</h1>
          <small>
            {tickets
              ? "用户纠错与隐私请求 · 答复须经独立复核"
              : section === "staff"
                ? "主管理员由本机配置维护 · 新账号使用小写登录名"
                : "按时间倒序展示访问、拒绝与操作记录"}
          </small>
        </div>
        <button className="outline" onClick={() => location.reload()}>
          <RefreshCw size={14} />
          刷新
        </button>
      </div>
      {section === "staff" ? (
        <Load<Member[]> url="/staff">{(rows) => <Members rows={rows} />}</Load>
      ) : section === "audit" ? (
        <Load<Page<Audit>> url={"/audit" + location.search}>
          {(d) => <Logs d={d} />}
        </Load>
      ) : id ? (
        <Load<Detail> url={"/tickets/" + encodeURIComponent(id)}>
          {(d) => <Work d={d} />}
        </Load>
      ) : (
        <Load<Page<Ticket>> url={"/tickets" + location.search}>
          {(d) => <TicketList d={d} />}
        </Load>
      )}
    </div>
  );
}
