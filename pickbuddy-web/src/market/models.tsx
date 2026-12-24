import { useState } from "react";
import { Row, api, act, useMe, useData, Link, Form, flash, refresh } from "./shared";

const url = "/api/ai/profiles";

export function approveModel(ref: string, label: string) {
  if (!ref) return false;
  if (ref !== "system" && !ref.startsWith("personal:")) return true;
  const policy =
    ref === "system"
      ? "启用记忆后，系统模型还可整理偏好与对话摘要。"
      : "个人 Key 只用于选购和连接测试，已授权的记忆整理与摘要仍由系统服务处理。";
  return window.confirm(
    "确认使用 " +
      label +
      "？需求、近期对话、相关偏好、商品报价及授权资料片段将发送到该服务，可能产生费用。" +
      policy,
  );
}

export function ModelList({
  options,
  value,
  change,
  disabled = false,
}: {
  options: Row;
  value: string;
  change: (ref: string) => void;
  disabled?: boolean;
}) {
  return (
    <select
      aria-label="选购模型"
      disabled={disabled}
      value={options.labels?.[value] ? value : ""}
      onChange={(e) => change(e.target.value)}
    >
      <option disabled value="">
        {value ? "配置已变化，请重新选择" : "请选择模型"}
      </option>
      {(options.models || []).map((ref: string) => (
        <option value={ref} key={ref}>
          {options.labels[ref]}
        </option>
      ))}
    </select>
  );
}

export function Models() {
  const me = useMe();
  const o = useData<Row>(me.consent ? url : "", {});
  const [edit, set] = useState<Row>({});
  const [testing, test] = useState("");
  if (!me.consent) return <Link to="me/profile">请先开启站内 AI 研究</Link>;
  if (!o.models) return <p>正在读取配置…</p>;
  return (
    <>
      <section className="panel">
        <h3>新会话默认模型</h3>
        <div className="row">
          <ModelList
            options={o}
            value={o.model === "system" && !o.confirmed ? "" : o.model || ""}
            change={(ref) => {
              if (approveModel(ref, o.labels[ref]))
                act(url, { action: "save", model: ref, confirm: true, memory: o.memory });
            }}
          />
          <Link to="ask">前往选购助手</Link>
        </div>
        <p>
          首次使用系统模型需确认授权。修改默认模型仅影响新会话。切换后可沿用预算、规格和候选型号，不转发旧问答原文及旧摘要。模型服务可能按用量收费。
        </p>
      </section>
      {o.items?.map((p: Row) => (
        <section key={p.ref} className="panel">
          <strong>
            {p.name} · {p.model}
          </strong>
          <p>
            {p.base} · {p.tested || "未测试"}
          </p>
          <div className="row">
            <button onClick={() => set(p)}>编辑</button>
            <button
              disabled={!!testing}
              onClick={async () => {
                if (
                  !window.confirm(
                    p.base + " · " + p.model + "\n发送一条简短的连接测试请求，可能产生费用。继续吗？",
                  )
                )
                  return;
                test(p.ref);
                try {
                  const r = await api(url, { action: "test", ref: p.ref, confirm: true });
                  flash(r.status);
                  refresh();
                } finally {
                  test("");
                }
              }}
            >
              {testing === p.ref ? "测试中…" : "测试连接"}
            </button>
            <button
              onClick={async () => {
                if (window.confirm("删除后，使用这项配置的会话需要重新选择模型。确认删除？")) {
                  await act(url, { action: "delete", id: p.id, version: p.version }, "POST", "已删除");
                  set({});
                }
              }}
            >
              删除
            </button>
          </div>
        </section>
      ))}
      <section className="panel">
        <h3>{edit.id ? "修改个人模型" : "添加个人模型"}</h3>
        <p>使用兼容 OpenAI 的 HTTPS 服务。密钥加密保存，仅用于当前账号。更换地址时必须重新输入。</p>
        <Form
          key={edit.ref || "new"}
          run={async (values) => {
            if (
              edit.id &&
              (edit.base !== values.base || values.key || edit.model !== values.model) &&
              !window.confirm("保存后，使用旧凭据的会话需要重新选择模型。继续吗？")
            )
              return;
            await act(url, { action: "upsert", id: edit.id, version: edit.version, ...values });
            set({});
          }}
        >
          <label>
            配置名称
            <input name="name" required maxLength={48} defaultValue={edit.name} />
          </label>
          <label>
            API Base URL
            <input
              name="base"
              required
              type="url"
              placeholder="https://api.example.com/v1"
              defaultValue={edit.base}
            />
          </label>
          <label>
            模型 ID
            <input name="model" required maxLength={160} defaultValue={edit.model} />
          </label>
          <label>
            API Key
            <input
              name="key"
              required={!edit.id}
              autoComplete="new-password"
              type="password"
              placeholder={edit.id ? "留空保留现有密钥" : ""}
            />
          </label>
          {edit.id && (
            <button type="button" onClick={() => set({})}>
              取消编辑
            </button>
          )}
        </Form>
      </section>
    </>
  );
}
