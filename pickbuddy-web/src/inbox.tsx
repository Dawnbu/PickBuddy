import { useEffect, useState } from "react";
import { Mail } from "lucide-react";
import { Modal, request, RequestError } from "./account";
import { ticketStates, ticketTitle } from "./types";

const base = "/api/me/tickets";
type RequestItem = {
  id: string;
  topic: string;
  category: string;
  status: string;
  version: number;
  detail: string;
  updated_at: string;
  notices: {
    version: number;
    body: string;
    seen: boolean;
    withdrawn: boolean;
    created_at: string;
  }[];
};
const time = (v: string) =>
  new Date(v).toLocaleString("zh-CN", { hour12: false });
export default function Inbox({
  onUnread,
}: {
  onUnread: (unread: boolean) => void;
}) {
  const [rows, set] = useState<RequestItem[]>([]);
  const [modal, edit] = useState<{ ticket?: RequestItem; key: string }>();
  const [error, warn] = useState(""),
    [busy, block] = useState(false);
  async function load() {
    try {
      const data = await request<RequestItem[]>(base);
      set(data);
      onUnread(data.some((t) => t.notices.some((n) => !n.seen)));
    } catch (e) {
      warn((e as Error).message);
    }
  }
  useEffect(() => {
    void load();
    window.addEventListener("focus", load);
    return () => window.removeEventListener("focus", load);
  }, []);
  async function act(data: object, t?: RequestItem) {
    if (busy) return;
    warn("");
    block(true);
    try {
      await request(
        t ? base + "/" + t.id : base,
        t ? { ...data, version: t.version } : data,
      );
      edit(undefined);
      await load();
    } catch (e) {
      if (e instanceof RequestError && [409, 404].includes(e.status)) {
        edit(undefined);
        await load();
      }
      warn((e as Error).message);
    } finally {
      block(false);
    }
  }
  const unread = rows.filter((t) => t.notices.some((n) => !n.seen)).length;
  return (
    <section className="records inbox">
      <h3>
        <Mail size={19} />
        反馈与通知 {unread > 0 && <small>{unread} 条未读</small>}
      </h3>
      <div className="row">
        <button
          className="minor"
          onClick={() => {
            warn("");
            edit({ key: crypto.randomUUID() });
          }}
        >
          提交隐私请求
        </button>
        <button
          onClick={() => {
            warn("");
            void load();
          }}
        >
          刷新进度
        </button>
      </div>
      {error && !modal && <p role="alert">{error}</p>}
      {!rows.length && (
        <small>提交纠错或隐私请求后，在这里查看处理结果。</small>
      )}
      {rows.map((t) => (
        <details
          className="personal-entry"
          key={t.id}
          open={t.notices.some((n) => !n.seen) || undefined}
        >
          <summary>
            {ticketTitle(t.topic, t.category)} · {ticketStates[t.status]}{" "}
            {t.notices.some((n) => !n.seen) && " · 未读"}
          </summary>
          <p>{t.detail}</p>
          <small>
            工单 {t.id.slice(0, 10)} · {time(t.updated_at)}
          </small>
          {t.notices.map((n) => (
            <div key={n.version} className="notice-body">
              <small>
                {n.withdrawn ? "历史通知 · 原答复已失效" : "处理结果"} ·{" "}
                {time(n.created_at)}
              </small>
              <p>{n.body}</p>
            </div>
          ))}
          <div className="row">
            {t.notices.some((n) => !n.seen) && (
              <button
                disabled={busy}
                onClick={() => act({ action: "seen" }, t)}
              >
                标为已读
              </button>
            )}
            {t.status === "published" && (
              <button
                disabled={busy}
                onClick={() => {
                  warn("");
                  edit({ ticket: t, key: t.id });
                }}
              >
                提出申诉
              </button>
            )}
            {t.topic !== "correction" && (
              <button
                disabled={busy}
                onClick={() => {
                  if (confirm("撤回隐私请求并删除关联通知？"))
                    void act({ action: "withdraw" }, t);
                }}
              >
                撤回请求
              </button>
            )}
          </div>
        </details>
      ))}
      {modal && (
        <Modal
          title={modal.ticket ? "提出申诉" : "提交隐私请求"}
          close={() => !busy && edit(undefined)}
        >
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const data = Object.fromEntries(new FormData(e.currentTarget));
              void act(
                modal.ticket
                  ? { action: "appeal", ...data }
                  : { request_id: modal.key, ...data },
                modal.ticket,
              );
            }}
          >
            {!modal.ticket && (
              <label>
                请求类型
                <select name="topic">
                  <option value="access">数据查阅</option>
                  <option value="amendment">数据更正</option>
                  <option value="erasure">数据删除</option>
                </select>
              </label>
            )}
            <label>
              {modal.ticket ? "申诉原因" : "请求说明"}
              <textarea
                name={modal.ticket ? "reason" : "detail"}
                required
                maxLength={1000}
                placeholder="请说明需要核实的内容，不要填写密码、恢复码或私人笔记"
              />
            </label>
            <small>
              {modal.ticket
                ? "原答复将标记为失效，工单重新进入处理。"
                : "授权人员可查看脱敏说明并回复操作指引。提交请求不会自动删除数据。"}
            </small>
            {error && <p role="alert">{error}</p>}
            <button className="major" disabled={busy}>
              确认提交
            </button>
          </form>
        </Modal>
      )}
    </section>
  );
}
