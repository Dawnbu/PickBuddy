import { useEffect, useRef, useState, type ReactNode } from "react";
import { X, ShieldCheck, UserRound, KeyRound, LogOut } from "lucide-react";

export type User = {
  id: string;
  username: string;
  nickname: string;
  avatar_id: number;
  consent: boolean;
  notice_version: number;
  unread: boolean;
};
export class RequestError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}
export let identity = "";
export function identify(uid: string) {
  identity = uid;
}
export async function request<T = any>(
  path: string,
  body?: object,
  method = body ? "POST" : "GET",
): Promise<T> {
  const expected = identity;
  const headers: Record<string, string> = {};
  if (body) headers["Content-Type"] = "application/json";
  if (expected) headers["X-PB-User"] = expected;
  const res = await fetch(path, {
    headers,
    method,
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
  });
  const value = res.status === 204 ? null : await res.json();
  if (expected !== identity) throw Error("账号已切换");
  if (!res.ok) {
    if (res.status === 401 && expected && !path.startsWith("/api/auth/"))
      window.dispatchEvent(new Event("expired"));
    throw new RequestError(res.status, value.detail || "请求失败，请重试");
  }
  return value;
}
const colors = [
  "#ec602c",
  "#107e76",
  "#5266a7",
  "#ae5272",
  "#8556ae",
  "#806041",
];
export function Avatar({ user }: { user: User }) {
  return (
    <span className="avatar" style={{ background: colors[user.avatar_id] }}>
      {Array.from(user.nickname)[0]}
    </span>
  );
}
export function Modal({
  title,
  close,
  children,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current!;
    el.showModal();
    return () => el.close();
  }, []);
  return (
    <dialog
      className="modal"
      ref={ref}
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
    >
      <div className="row">
        <h2>{title}</h2>
        <button aria-label="关闭" onClick={close}>
          <X size={20} />
        </button>
      </div>
      {children}
    </dialog>
  );
}
export function Privacy() {
  return (
    <p className="hint">
      对话保存在你的账号下，管理员可为排障按需查看脱敏记录。研究时，相关需求和证据会发送至云端模型。请勿输入隐私信息。对话不会自动用于长期记忆或共享知识库。撤回授权会停止所有未完成研究，已发送的请求无法撤回。
    </p>
  );
}
function Secret({ code, done }: { code: string; done: () => void }) {
  return (
    <Modal title="保存一次性恢复码" close={done}>
      <p>
        仅显示一次。忘记密码时，需用登录名和恢复码重设密码。请存放在安全位置。
      </p>
      <code className="secret">{code}</code>
      <button className="major" onClick={done}>
        已保存
      </button>
    </Modal>
  );
}
const labels = {
  login: "登录",
  register: "注册账号",
  recover: "找回密码",
  password: "修改密码",
  "recovery-code": "更换恢复码",
};
type Mode = keyof typeof labels;
export function Access({
  initial,
  close,
  enter,
  reset,
}: {
  initial: Mode;
  close: () => void;
  enter: (u: User) => void;
  reset: () => void;
}) {
  const [mode, set] = useState(initial),
    [code, show] = useState(""),
    [error, warn] = useState(""),
    [busy, wait] = useState(false);
  const pending = useRef<User | null>(null);
  const logged = mode === "password" || mode === "recovery-code";
  if (code)
    return (
      <Secret
        code={code}
        done={() => {
          if (pending.current) enter(pending.current);
          else if (mode === "recover") {
            show("");
            set("login");
          } else close();
        }}
      />
    );
  return (
    <Modal title={labels[mode]} close={() => !busy && close()}>
      <form
        key={mode}
        onSubmit={async (e) => {
          e.preventDefault();
          if (busy) return;
          wait(true);
          warn("");
          const body = Object.fromEntries(new FormData(e.currentTarget));
          if (body.username) body.username = String(body.username).trim();
          if (body.new_password && body.new_password === body.password) {
            warn("新密码需与当前密码不同");
            wait(false);
            return;
          }
          try {
            const { recovery_code, ...data } = await request(
              "/api/auth/" + mode,
              body,
            );
            if (mode === "password") {
              reset();
              return;
            }
            if (mode === "register") pending.current = data as User;
            if (recovery_code) show(recovery_code);
            else enter(data as User);
          } catch (e) {
            warn((e as Error).message);
          } finally {
            wait(false);
          }
        }}
      >
        {!logged && (
          <label>
            用户名
            <input
              name="username"
              autoComplete="username"
              pattern="[a-zA-Z0-9_]{3,32}"
              required
              placeholder="3–32 位字母、数字或下划线"
            />
          </label>
        )}
        {mode === "recover" ? (
          <label>
            恢复码
            <input name="recovery_code" required autoComplete="off" />
          </label>
        ) : (
          <label>
            {logged ? "当前密码" : "密码"}
            <input
              name="password"
              type="password"
              minLength={15}
              maxLength={128}
              required
              placeholder="至少 15 个字符，可使用短句"
              autoComplete={
                mode === "register" ? "new-password" : "current-password"
              }
            />
          </label>
        )}
        {(mode === "password" || mode === "recover") && (
          <label>
            新密码
            <input
              type="password"
              name="new_password"
              minLength={15}
              maxLength={128}
              required
              autoComplete="new-password"
              placeholder="15–128 个字符"
            />
          </label>
        )}
        {mode === "register" && (
          <small>
            请保存注册后生成的恢复码。若同时忘记密码并丢失恢复码，将无法自助找回账号。
          </small>
        )}
        {logged && (
          <small>
            {mode === "password"
              ? "修改后所有设备都需要重新登录。"
              : "生成新码后原恢复码立即失效。"}
          </small>
        )}
        {error && (
          <p role="alert" className="gap">
            {error}
          </p>
        )}
        <button className="major" disabled={busy}>
          {busy ? "处理中…" : labels[mode]}
        </button>
      </form>
      {!logged && (
        <div className="row">
          {(["login", "register", "recover"] as Mode[])
            .filter((x) => x !== mode)
            .map((x) => (
              <button
                key={x}
                disabled={busy}
                onClick={() => {
                  set(x);
                  warn("");
                }}
              >
                {labels[x]}
              </button>
            ))}
        </div>
      )}
    </Modal>
  );
}
export function Profile({
  children,
  user,
  update,
  exit,
  back,
}: {
  children: ReactNode;
  user: User;
  update: (u: User) => void;
  exit: () => void;
  back: () => void;
}) {
  const [avatar, choose] = useState(user.avatar_id),
    [msg, notify] = useState(""),
    [mode, security] = useState<Mode | null>(null);
  async function save(body: object, consent = false) {
    try {
      update(
        await request(
          consent ? "/api/me/consent" : "/api/me",
          body,
          consent ? "PUT" : "PATCH",
        ),
      );
      notify("设置已保存");
    } catch (e) {
      notify((e as Error).message);
    }
  }
  return (
    <main className="profile">
      <button className="minor" onClick={back}>
        ← 返回选购
      </button>
      <h2>个人中心</h2>
      {children}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void save({
            nickname: String(
              new FormData(e.currentTarget).get("nickname"),
            ).trim(),
            avatar_id: avatar,
          });
        }}
      >
        <h3>
          <UserRound /> 个人资料
        </h3>
        <small>登录名　{user.username}</small>
        <div className="palette">
          {colors.map((color, i) => (
            <button
              key={color}
              type="button"
              aria-label={"头像 " + (i + 1)}
              aria-pressed={avatar === i}
              onClick={() => choose(i)}
            >
              <Avatar user={{ ...user, avatar_id: i }} />
            </button>
          ))}
        </div>
        <label>
          昵称
          <input
            name="nickname"
            required
            maxLength={32}
            defaultValue={user.nickname}
          />
        </label>
        <button className="major">保存资料</button>
      </form>
      <section>
        <h3>
          <ShieldCheck /> 隐私与授权
        </h3>
        <Privacy />
        <button
          className="minor"
          onClick={() => {
            if (!user.consent || confirm("撤回授权并停止所有未完成的研究？"))
              void save(
                {
                  accepted: !user.consent,
                  notice_version: user.notice_version,
                },
                true,
              );
          }}
        >
          {user.consent ? "撤回云端处理授权" : "同意云端处理"}
        </button>
      </section>
      <section>
        <h3>
          <KeyRound /> 账号安全
        </h3>
        <div className="row">
          <button onClick={() => security("password")}>修改密码</button>
          <button onClick={() => security("recovery-code")}>更换恢复码</button>
        </div>
      </section>
      {msg && <p role="status">{msg}</p>}
      <button
        className="minor"
        onClick={async () => {
          try {
            await request("/api/auth/logout", {});
            exit();
          } catch (e) {
            notify((e as Error).message);
          }
        }}
      >
        <LogOut size={16} />
        退出登录
      </button>
      {mode && (
        <Access
          initial={mode}
          close={() => security(null)}
          enter={update}
          reset={exit}
        />
      )}
    </main>
  );
}
