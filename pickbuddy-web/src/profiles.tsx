import { useEffect, useState } from "react";
import { KeyRound } from "lucide-react";
import { request } from "./account";
import "./agents.css";

const base = "/api/me/model-profiles";
type Profile = {
  id: string;
  base: string;
  model: string;
  version: number;
  name: string;
  tested: string;
};
type List = { items: Profile[]; default: string | null; system: string };
type Selection = {
  profile_id: string | null;
  profile_version: number | null;
  selection: number;
};
const system: Selection = {
  profile_id: null,
  profile_version: null,
  selection: 0,
};
function accept(p: Profile) {
  return confirm(
    "使用 " +
      p.name +
      " · " +
      p.model +
      "？\n" +
      p.base +
      "\n三个选购角色会向该服务发送必要对话、已授权偏好及商品资料，费用由你的 API 账号承担。记忆和向量服务仍由系统提供，个人接口不转发站内文章和共享知识正文。",
  );
}
function choice(p?: Profile) {
  return { id: p?.id ?? null, version: p?.version ?? null, confirm: true };
}

export function Profiles() {
  const [data, set] = useState<List>(),
    [editing, edit] = useState<Profile | null>(),
    [busy, block] = useState(false),
    [error, warn] = useState("");
  async function run(fn?: () => Promise<unknown>) {
    if (busy) return;
    block(true);
    warn("");
    try {
      await fn?.();
      set(await request<List>(base));
      edit(undefined);
    } catch (e) {
      warn((e as Error).message);
    } finally {
      block(false);
    }
  }
  useEffect(() => {
    void run();
  }, []);
  return (
    <section className="model-settings">
      <h3>
        <KeyRound /> 模型与 API
      </h3>
      <p>仅影响选购对话。默认配置用于新会话，已有会话可在输入框旁切换。</p>
      {data &&
        [null, ...data.items].map((p) => (
          <div className="profile-option" key={p?.id ?? "system"}>
            <div>
              <strong>{p?.name ?? "系统默认"}</strong>{" "}
              {data.default === (p?.id ?? null) && <em>新会话默认</em>}
              <small>
                {p
                  ? p.model + " · " + new URL(p.base).host + " · 密钥已设置"
                  : data.system}
              </small>
              {p?.tested && <small>{p.tested}</small>}
            </div>
            <div className="option-actions">
              {data.default !== (p?.id ?? null) && (
                <button
                  disabled={busy}
                  onClick={() => {
                    if (!p || accept(p))
                      void run(() =>
                        request(base + "/default", choice(p ?? undefined)),
                      );
                  }}
                >
                  设为默认
                </button>
              )}
              {p && (
                <>
                  <button
                    disabled={busy}
                    onClick={() => {
                      if (
                        confirm(
                          "向 " +
                            p.base +
                            " 的 " +
                            p.model +
                            " 发送固定测试内容？可能产生少量费用，不发送个人数据。",
                        )
                      )
                        void run(() =>
                          request(base + "/" + p.id + "/test", choice(p)),
                        );
                    }}
                  >
                    测试连接
                  </button>
                  <button disabled={busy} onClick={() => edit(p)}>
                    编辑
                  </button>
                  <button
                    disabled={busy}
                    onClick={() => {
                      if (
                        confirm(
                          "删除 " +
                            p.name +
                            "？将停止使用该配置的研究，相关会话需要重新选择模型。",
                        )
                      )
                        void run(() =>
                          request(
                            base + "/" + p.id,
                            { version: p.version },
                            "DELETE",
                          ),
                        );
                    }}
                  >
                    删除
                  </button>
                </>
              )}
            </div>
          </div>
        ))}
      {editing === undefined ? (
        <button className="minor" disabled={busy} onClick={() => edit(null)}>
          ＋ 添加个人 API
        </button>
      ) : (
        <form
          key={editing?.id ?? "new"}
          autoComplete="off"
          onSubmit={(e) => {
            e.preventDefault();
            const form = new FormData(e.currentTarget);
            const body = {
              ...Object.fromEntries(form),
              version: editing?.version ?? 0,
            };
            if (
              editing &&
              (form.get("key") ||
                form.get("base") !== editing.base ||
                form.get("model") !== editing.model) &&
              !confirm("修改后会停止该配置的研究并清除其默认设置，确定保存？")
            )
              return;
            void run(() =>
              editing
                ? request(base + "/" + editing.id, body, "PUT")
                : request(base, body),
            );
          }}
        >
          <b>{editing ? "编辑个人 API" : "添加个人 API"}</b>
          <label>
            配置名称
            <input
              name="name"
              maxLength={48}
              required
              defaultValue={editing?.name}
              placeholder="日常选购"
            />
          </label>
          <label>
            Base URL
            <input
              name="base"
              type="url"
              required
              defaultValue={editing?.base}
              placeholder="https://api.example.com/v1"
            />
          </label>
          <label>
            模型 ID
            <input
              name="model"
              required
              defaultValue={editing?.model}
              placeholder="填写服务商提供的模型名"
            />
          </label>
          <label>
            API Key
            <input
              name="key"
              required={!editing}
              type="password"
              autoComplete="new-password"
              placeholder={
                editing ? "留空保留密钥，换地址须重填" : "仅加密保存，不可回显"
              }
            />
          </label>
          <small>
            需支持 HTTPS、Chat Completions 和 JSON 动作。保存时不会调用模型。
          </small>
          <div className="row">
            <button className="major" disabled={busy}>
              保存配置
            </button>
            <button type="button" onClick={() => edit(undefined)}>
              取消
            </button>
          </div>
        </form>
      )}
      {busy && <p role="status">处理中…</p>}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}

export function useModelChoice(
  sid: string,
  enabled: boolean,
  disabled: boolean,
  warn: (s: string) => void,
) {
  const [list, set] = useState<List>(),
    [current, choose] = useState<Selection>(system),
    [saving, block] = useState(false);
  useEffect(() => {
    if (!enabled) return;
    let live = true;
    request<List>(base)
      .then((data) => {
        if (!live) return;
        set(data);
        const p = data.items.find((x) => x.id === data.default);
        if (!sid)
          choose(
            p
              ? { ...system, profile_id: p.id, profile_version: p.version }
              : system,
          );
      })
      .catch((e) => {
        if (live) warn(e.message);
      });
    return () => {
      live = false;
    };
  }, [enabled, sid]);
  function sync(meta: Selection) {
    choose({
      profile_id: meta.profile_id,
      profile_version: meta.profile_version,
      selection: meta.selection,
    });
  }
  const found = list?.items.find(
    (x) => x.id === current.profile_id && x.version === current.profile_version,
  );
  const invalid = !!current.profile_id && !found;
  async function change(id: string) {
    const p = list?.items.find((x) => x.id === id);
    if (p && !accept(p)) return;
    block(true);
    try {
      const value = sid
        ? await request(
            "/sessions/" + sid + "/model-profile",
            { ...choice(p), selection: current.selection },
            "PUT",
          )
        : system;
      choose({
        profile_id: p?.id ?? null,
        profile_version: p?.version ?? null,
        selection: value.selection,
      });
      warn("");
    } catch (e) {
      warn((e as Error).message);
    } finally {
      block(false);
    }
  }
  const selector = list && (
    <select
      className="profile-picker"
      aria-label="选购模型"
      disabled={disabled || saving}
      title={
        disabled ? "完成或停止研究后可切换" : (found?.model ?? list.system)
      }
      value={invalid ? "invalid" : (current.profile_id ?? "")}
      onChange={(e) => void change(e.target.value)}
    >
      {invalid && (
        <option disabled value="invalid">
          请重新选择
        </option>
      )}
      <option value="">系统默认 · {list.system}</option>
      {list.items.map((p) => (
        <option key={p.id} value={p.id}>
          {p.name} · {p.model}
        </option>
      ))}
    </select>
  );
  return {
    selector,
    sync,
    selection: current.selection,
    ready: list && !invalid && !saving,
    choice: choice(found),
  };
}
