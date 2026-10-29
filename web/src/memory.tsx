import { useEffect, useState } from "react";
import { Brain, ChevronDown, Plus } from "lucide-react";
import { Modal, request, RequestError } from "./account";
import "./memory.css";

type Item = {
  id: string;
  fact: string;
  scope: string;
  scene: string;
  category: string;
  strength: string;
  status: string;
  expires_at: string | null;
  sources?: { sid: string; quote: string }[];
};
type State = {
  version: number;
  enabled: boolean;
  decided: boolean;
  groups: Record<string, Item[]>;
};
const path = "/api/me/memory";
const explanation =
  "开启后自动整理你在选购中表达的长期偏好和经历，用于后续推荐。可在个人中心修改或关闭。";
const labels: Record<string, string> = {
  hard: "硬限制",
  soft: "偏好",
  experience: "使用经历",
};

export default function Memory({
  purchases,
}: {
  purchases?: { id: string; name: string }[];
}) {
  const [data, set] = useState<State>(),
    [editing, edit] = useState<Item | null>(),
    [busy, lock] = useState(false),
    [error, warn] = useState("");
  async function load() {
    try {
      set(await request<State>(purchases ? path : path + "/settings"));
    } catch (e) {
      warn((e as Error).message);
    }
  }
  useEffect(() => {
    void load();
  }, []);
  async function save(route: string, method: string, body: object) {
    if (!data || busy) return;
    lock(true);
    warn("");
    try {
      set(
        await request<State>(
          path + route,
          { ...body, version: data.version, request_id: crypto.randomUUID() },
          method,
        ),
      );
      edit(undefined);
    } catch (e) {
      warn((e as Error).message);
      if (e instanceof RequestError && e.status === 409) {
        edit(undefined);
        await load();
      }
    } finally {
      lock(false);
    }
  }
  async function detail(id: string) {
    try {
      edit(await request<Item>(path + "/items/" + id));
      warn("");
    } catch (e) {
      warn((e as Error).message);
    }
  }
  const toggle = (enabled: boolean) => save("/settings", "PUT", { enabled });
  if (!data) return error ? <small role="alert">{error}</small> : null;
  if (!purchases)
    return data.decided ? null : (
      <section className="memory-intro">
        <Brain size={19} />
        <div>
          <b>记住我的选购偏好</b>
          <p>{explanation}</p>
          <button
            className="minor"
            disabled={busy}
            onClick={() => toggle(true)}
          >
            启用记忆
          </button>
          <button disabled={busy} onClick={() => toggle(false)}>
            暂不开启
          </button>
          {error && <small role="alert">{error}</small>}
        </div>
      </section>
    );
  return (
    <section className="memory-panel">
      <div className="row">
        <h3>
          <Brain size={19} />
          我的记忆
        </h3>
        <button
          className="minor"
          disabled={busy}
          onClick={() => toggle(!data.enabled)}
        >
          {data.enabled ? "关闭记忆" : "启用记忆"}
        </button>
      </div>
      <small>
        {data.enabled
          ? "仅用于本人选购。关闭后保留记录，暂停读取和整理。"
          : explanation}
      </small>
      {Object.entries(data.groups).map(([category, items]) => (
        <details key={category} open>
          <summary>
            {category} · {items.length}
            <ChevronDown size={15} />
          </summary>
          {items.map((x) => (
            <button
              className="memory-item"
              key={x.id}
              onClick={() => detail(x.id)}
            >
              <span>{x.fact}</span>
              <small>
                {[
                  x.scope || "通用",
                  x.scene,
                  labels[x.strength],
                  x.status === "disabled"
                    ? "已停用"
                    : x.status === "conflict"
                      ? "冲突待核对"
                      : x.expires_at && Date.parse(x.expires_at) <= Date.now()
                        ? "已到期"
                        : "",
                ]
                  .filter(Boolean)
                  .join(" · ")}
                　查看与编辑
              </small>
            </button>
          ))}
        </details>
      ))}
      {data.enabled && (
        <button
          className="minor"
          onClick={() => {
            warn("");
            edit(null);
          }}
        >
          <Plus size={15} />
          添加记忆
        </button>
      )}
      {error && editing === undefined && <p role="alert">{error}</p>}
      {editing !== undefined && (
        <Modal
          title={editing ? "查看与编辑记忆" : "添加记忆"}
          close={() => edit(undefined)}
        >
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const fd = new FormData(e.currentTarget);
              const fields = Object.fromEntries(fd.entries());
              const until = String(fields.expires_at || "");
              const values = {
                ...fields,
                expires_at: until ? new Date(until).toISOString() : null,
              };
              if (editing)
                void save("/items/" + editing.id, "PATCH", {
                  ...values,
                  enabled: fields.status === "active",
                  status: undefined,
                });
              else if (fields.purchase_id)
                void save("/items", "POST", {
                  category: fields.category,
                  scope: fields.scope,
                  purchase_id: fields.purchase_id,
                  expires_at: values.expires_at,
                });
              else
                void save("/items", "POST", {
                  ...values,
                  purchase_id: undefined,
                });
            }}
          >
            {!editing && (
              <>
                <label>
                  商品大类
                  <select name="category">
                    {["电子类", "生活类", "其他", "个人画像"].map((x) => (
                      <option key={x}>{x}</option>
                    ))}
                  </select>
                </label>
                <label>
                  适用商品
                  <input
                    name="scope"
                    maxLength={24}
                    placeholder="例如背包，留空表示通用"
                  />
                </label>
                <label>
                  适用场景
                  <input
                    name="scene"
                    maxLength={24}
                    placeholder="例如通勤，可留空"
                  />
                </label>
                {purchases.length > 0 && (
                  <label>
                    从已购物品选入（仅保存名称，替代下方内容）
                    <select name="purchase_id">
                      <option value="">手动填写</option>
                      {purchases.map((x) => (
                        <option key={x.id} value={x.id}>
                          {x.name}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
              </>
            )}
            <label>
              记忆内容
              <input
                name="fact"
                maxLength={120}
                defaultValue={editing?.fact}
                placeholder="例如我买电子产品时很看重售后"
              />
            </label>
            <label>
              类型
              <select name="strength" defaultValue={editing?.strength}>
                {Object.entries(labels).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
            <label>
              有效期至（留空长期有效）
              <input
                type="datetime-local"
                name="expires_at"
                defaultValue={
                  editing?.expires_at ? localTime(editing.expires_at) : ""
                }
              />
            </label>
            {editing && (
              <>
                <label>
                  状态
                  <select
                    name="status"
                    defaultValue={
                      editing.status === "active" ? "active" : "disabled"
                    }
                  >
                    <option value="active">启用</option>
                    <option value="disabled">停用</option>
                  </select>
                </label>
                {editing.sources?.map((s, i) => (
                  <small key={i}>
                    来源　<a href={"/chat/" + s.sid}>{s.quote}</a>
                  </small>
                ))}
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    if (confirm("删除这条记忆？历史对话会保留。"))
                      void save("/items/" + editing.id, "DELETE", {});
                  }}
                >
                  删除记忆
                </button>
              </>
            )}
            {error && <small role="alert">{error}</small>}
            <button disabled={busy} className="major">
              保存记忆
            </button>
          </form>
        </Modal>
      )}
    </section>
  );
}
function localTime(value: string) {
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 16);
}
