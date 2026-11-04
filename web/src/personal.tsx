import { ShareKnowledge } from "./share";
import Memory from "./memory";
import { SavedPosts, Tracking, ShareDecision, Planned } from "./community";
import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  Bookmark,
  BookmarkCheck,
  ThumbsUp,
  ThumbsDown,
  Flag,
  Check,
  Heart,
  Plus,
  ChevronRight,
  NotebookPen,
  ShoppingBag,
} from "lucide-react";
import { Modal, request, RequestError } from "./account";
import type { Run, Evidence } from "./types";
import Result from "./result";
import "./personal.css";

import { outcomes, categories } from "./types";
type Link = {
  message_id: string;
  sid: string;
  version: number;
  title: string;
  created_at: string;
};
type Purchase = {
  id: string;
  name: string;
  paid_cents: number | null;
  purchased_on: string | null;
  private_note: string;
  sid: string | null;
};
type Decision = Link & { revision: number; outcome: string; reason: string };
type Correction = Link & {
  id: string;
  detail: string;
  category: string;
  target: string;
};
type Favorite = {
  id: string;
  category: string;
  target: string;
  sid: string | null;
  item: Evidence & { name: string; category?: string; in_ear: boolean | null };
};
type Records = {
  version: number;
  favorites: Favorite[];
  plans: (Link & { id: string })[];
  purchases: Purchase[];
  decisions: Decision[];
  ratings: (Link & { helpful: boolean })[];
  corrections: Correction[];
};
type Editor =
  | {
      kind: "purchase";
      item?: Purchase;
      card?: Run["cards"][number];
      mid?: string;
    }
  | { kind: "decision"; mid: string; hint?: Run["decision_hint"] }
  | { kind: "correction"; mid: string; run?: Run; prior?: Correction };
type Store = {
  data: Records;
  save: (body: object) => Promise<void>;
  edit: (editor: Editor) => void;
  go: (sid: string) => void;
  busy: boolean;
};
const Personal = createContext<Store | null>(null);
const amount = (cents: number) =>
  "¥" + (cents / 100).toLocaleString("zh-CN", { maximumFractionDigits: 2 });
const day = (s: string) => new Date(s).toLocaleDateString("zh-CN");
const updated = "个人记录已更新，请核对后重试。";
export function PersonalProvider({
  sid,
  go,
  children,
  enabled,
}: {
  enabled: boolean;
  sid?: string;
  go: (sid: string) => void;
  children: ReactNode;
}) {
  const [data, set] = useState<Records>(),
    [editor, open] = useState<Editor>(),
    [error, warn] = useState(""),
    [busy, block] = useState(false);
  const pending = useRef<{ digest: string; id: string } | null>(null);
  const generation = useRef(0);
  async function load() {
    const id = ++generation.current;
    try {
      const rows = await request<Records>(
        "/api/personal" + (sid ? "?sid=" + encodeURIComponent(sid) : ""),
      );
      if (generation.current === id) set(rows);
    } catch (e) {
      if (id === generation.current) warn((e as Error).message);
    }
  }
  useEffect(() => {
    if (!enabled) return;
    void load();
    const sync = () => {
      if (!document.hidden && !document.querySelector("dialog[open]"))
        void load();
    };
    window.addEventListener("focus", sync);
    document.addEventListener("visibilitychange", sync);
    return () => {
      generation.current++;
      window.removeEventListener("focus", sync);
      document.removeEventListener("visibilitychange", sync);
    };
  }, [sid, enabled]);
  async function save(body: object) {
    if (!data || busy) return;
    const entry = { ...body, version: data.version };
    const digest = JSON.stringify(entry);
    if (pending.current?.digest !== digest)
      pending.current = { digest, id: crypto.randomUUID() };
    block(true);
    warn("");
    try {
      await request("/api/personal", {
        ...entry,
        request_id: pending.current.id,
      });
      pending.current = null;
      open(undefined);
      await load();
    } catch (e) {
      if (e instanceof RequestError) {
        pending.current = null;
        if (e.status === 409 || e.status === 404) await load();
      }
      warn(
        e instanceof RequestError && e.status === 409
          ? updated
          : (e as Error).message,
      );
    } finally {
      block(false);
    }
  }
  return (
    <Personal.Provider
      value={
        data
          ? {
              data,
              save,
              go,
              edit: (e) => {
                warn("");
                open(e);
              },
              busy,
            }
          : null
      }
    >
      {error && !editor && (
        <div className="record-error" role="alert">
          {error}
          <button
            onClick={() => {
              warn("");
              void load();
            }}
          >
            刷新记录
          </button>
        </div>
      )}
      {children}
      {editor && (
        <RecordDialog
          editor={editor}
          close={() => {
            open(undefined);
            warn("");
          }}
          error={error}
        />
      )}
    </Personal.Provider>
  );
}

function RecordDialog({
  editor: e,
  close,
  error,
}: {
  editor: Editor;
  close: () => void;
  error: string;
}) {
  const { save, busy } = useContext(Personal)!;
  const [outcome, choose] = useState(
    e.kind === "decision" ? e.hint?.outcome || "" : "",
  );
  const [category, pick] = useState(
    e.kind === "correction" ? e.prior?.category || "reason" : "reason",
  );
  const run = e.kind === "correction" ? e.run : undefined;
  const options: { value: string; label: string }[] = [];
  if (run) {
    for (const c of run.cards) {
      if (category === "price")
        for (const o of c.offers)
          options.push({
            value: o.id,
            label: c.name + " · " + o.platform + " · " + amount(o.total),
          });
      if (category === "spec") options.push({ value: c.spec, label: c.name });
    }
    if (category === "review")
      for (const ev of Object.values(run.evidence))
        if (ev.excerpt)
          options.push({
            value: ev.id,
            label:
              "〔" + ev.id + "〕" + ev.scene + " · " + ev.excerpt.slice(0, 22),
          });
  }
  const title =
    e.kind === "purchase"
      ? e.item
        ? "编辑已购"
        : e.card
          ? "记为已购"
          : "添加物品"
      : e.kind === "decision"
        ? "记录决定"
        : e.prior
          ? "更正反馈"
          : "提交纠错";
  return (
    <Modal title={title} close={() => !busy && close()}>
      <form
        onSubmit={(ev) => {
          ev.preventDefault();
          const f = new FormData(ev.currentTarget);
          const val = (k: string) => String(f.get(k) || "").trim();
          if (e.kind === "purchase")
            void save({
              kind: e.kind,
              id: e.item?.id,
              name: val("name"),
              private_note: val("note"),
              paid_cents: val("price")
                ? Math.round(Number(val("price")) * 100)
                : null,
              purchased_on: val("day") || null,
              message_id: e.mid,
              spec: e.card?.spec,
              record_decision: f.has("link"),
            });
          if (e.kind === "decision")
            void save({
              kind: e.kind,
              message_id: e.mid,
              outcome,
              reason: val("reason"),
            });
          if (e.kind === "correction")
            void save({
              kind: e.kind,
              id: e.prior?.id,
              message_id: e.mid,
              detail: val("detail"),
              category,
              target: e.prior?.target || val("target"),
            });
        }}
      >
        {e.kind === "purchase" ? (
          <>
            <label>
              物品名称
              <input
                name="name"
                required
                readOnly={!!e.card}
                defaultValue={e.item?.name || e.card?.name}
                maxLength={100}
                placeholder="例如，通勤背包"
              />
            </label>
            <div className="pair">
              <label>
                实付金额（元）
                <input
                  type="number"
                  name="price"
                  step="0.01"
                  min="0"
                  max="999999999.99"
                  placeholder="可留空"
                  defaultValue={
                    e.item?.paid_cents == null ? "" : e.item.paid_cents / 100
                  }
                />
              </label>
              <label>
                购买日期
                <input
                  type="date"
                  name="day"
                  defaultValue={e.item?.purchased_on || ""}
                />
              </label>
            </div>
            <label>
              私人使用笔记
              <textarea
                name="note"
                maxLength={3000}
                defaultValue={e.item?.private_note}
                placeholder="仅自己可见，不会发送给 AI"
              />
            </label>
            {e.card && (
              <label className="link-purchase">
                <input name="link" type="checkbox" defaultChecked />
                同时把本次决定更新为「已购买」
              </label>
            )}
          </>
        ) : e.kind === "decision" ? (
          <>
            <label>
              这次的决定
              <select
                value={outcome}
                required
                onChange={(ev) => choose(ev.target.value)}
              >
                <option value="">请选择</option>
                {Object.entries(outcomes).map(([v, k]) => (
                  <option key={v} value={v}>
                    {k}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {outcome === "defer" ? "等待条件" : "原因或说明"}
              <textarea
                key={outcome === "defer" ? "condition" : "reason"}
                name="reason"
                required={outcome === "defer"}
                maxLength={500}
                defaultValue={outcome === e.hint?.outcome ? e.hint.reason : ""}
                placeholder={
                  outcome === "defer"
                    ? "例如，等到价格低于 500 元"
                    : "可选，仅自己可见"
                }
              />
            </label>
            <small>
              确认后更新本次选购决定，之前的决定仍可查阅。实际支出请在已购物品中单独记录。
            </small>
          </>
        ) : (
          <>
            <label>
              纠错类型
              <select
                value={category}
                disabled={!!e.prior}
                onChange={(ev) => pick(ev.target.value)}
              >
                {Object.entries(categories).map(([v, k]) => (
                  <option key={v} value={v}>
                    {k}
                  </option>
                ))}
              </select>
            </label>
            {category !== "reason" && !e.prior && (
              <label>
                对应记录
                <select name="target" required key={category}>
                  <option value="">
                    {options.length ? "请选择" : "本轮没有该类依据"}
                  </option>
                  {options.map((x) => (
                    <option key={x.value} value={x.value}>
                      {x.label}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <label>
              问题说明
              <textarea
                name="detail"
                required
                maxLength={1000}
                defaultValue={e.prior?.detail}
                placeholder="请说明哪里有误，不要填写隐私信息"
              />
            </label>
            <small>
              平台可查看脱敏后的纠错与当时依据。你可以在个人中心撤回。
            </small>
          </>
        )}
        {error && (
          <p role="alert" className="gap">
            {error}
          </p>
        )}
        <div className="row">
          <button type="button" disabled={busy} onClick={close}>
            取消
          </button>
          <button className="major" disabled={busy}>
            {e.kind === "correction" ? "确认提交" : "确认保存"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

export function ReplyActions({ r, mid }: { r: Run; mid: string }) {
  const store = useContext(Personal);
  if (!store) return null;
  const { data, edit, save, busy } = store;
  const value = data.ratings.find((x) => x.message_id === mid)?.helpful;
  const plan = data.plans.find((x) => x.message_id === mid);
  const current = data.decisions.find((x) => x.sid === r.session_id);
  const chosen = current?.message_id === mid ? current : null;
  const hint =
    chosen ||
    (!data.decisions.some((x) => x.message_id === mid)
      ? r.decision_hint
      : null);
  return (
    <div className="reply-actions">
      {[true, false].map((v) => (
        <button
          key={String(v)}
          aria-label={v ? "有帮助" : "无帮助"}
          title={v ? "有帮助" : "无帮助"}
          aria-pressed={value === v}
          disabled={busy}
          onClick={() =>
            save({
              kind: "rating",
              message_id: mid,
              helpful: value === v ? null : v,
            })
          }
        >
          {v ? <ThumbsUp /> : <ThumbsDown />}
        </button>
      ))}
      {r.result && (
        <button
          aria-pressed={!!plan}
          disabled={busy}
          onClick={() =>
            save(
              plan
                ? { kind: "remove", resource: "plan", id: plan.id }
                : { kind: "plan", message_id: mid },
            )
          }
        >
          {plan ? <BookmarkCheck /> : <Bookmark />}
          {plan ? "已存方案" : "保存方案"}
        </button>
      )}
      {r.result && (
        <>
          <ShareDecision mid={mid} />
          <Planned label="追踪这次需求" />
        </>
      )}
      <button
        disabled={busy}
        onClick={() => edit({ kind: "correction", mid, run: r })}
      >
        <Flag />
        纠错
      </button>
      <button
        className={hint ? "proposal" : ""}
        disabled={busy}
        onClick={() => edit({ kind: "decision", mid, hint })}
      >
        {chosen ? <Check /> : <NotebookPen />}
        {chosen
          ? "已记录 · " + outcomes[chosen.outcome]
          : hint
            ? "确认决定 · " + outcomes[hint.outcome]
            : "记录决定"}
      </button>
    </div>
  );
}

export function ItemActions({
  mid,
  card,
  review,
}: {
  mid: string;
  card?: Run["cards"][number];
  review?: Evidence;
}) {
  const store = useContext(Personal);
  if (!store) return null;
  const { data, save, edit, busy } = store;
  const selected = data.favorites.find((f) =>
    card
      ? f.category === "product" && f.target === card.spec
      : f.category === "review" &&
        f.item.spec === review?.spec &&
        f.item.excerpt === review.excerpt &&
        f.item.source === review.source,
  );
  return (
    <div className="reply-actions">
      <button
        disabled={busy}
        aria-pressed={!!selected}
        onClick={() =>
          save(
            selected
              ? { kind: "remove", resource: "favorite", id: selected.id }
              : {
                  kind: "favorite",
                  category: card ? "product" : "review",
                  message_id: mid,
                  target: card?.spec || review?.id,
                },
          )
        }
      >
        <Heart fill={selected ? "currentColor" : "none"} />
        {selected ? "已收藏" : card ? "收藏商品" : "收藏内容"}
      </button>
      {card && (
        <button
          disabled={busy}
          onClick={() => edit({ kind: "purchase", card, mid })}
        >
          <ShoppingBag />
          记为已购
        </button>
      )}
      {card && (
        <>
          <Planned label="历史价格" />
          <Planned label="追踪商品" />
          <Planned label="去购买" />
        </>
      )}
    </div>
  );
}

function Empty({ text }: { text: string }) {
  return <p className="records-empty">{text}</p>;
}
export function Saved() {
  const store = useContext(Personal);
  const [filter, choose] = useState("product");
  if (!store) return <main>正在加载收藏…</main>;
  const items = store.data.favorites.filter((x) => x.category === filter);
  return (
    <main className="profile records">
      <button className="minor" onClick={() => store.go("")}>
        ← 返回选购
      </button>
      <h2>我的关注</h2>
      <div className="record-tabs">
        {["product", "review"].map((k) => (
          <button key={k} aria-pressed={filter === k} onClick={() => choose(k)}>
            {k === "product" ? "商品" : "内容"} ·{" "}
            {store.data.favorites.filter((x) => x.category === k).length}
          </button>
        ))}
        <button
          aria-pressed={filter === "posts"}
          onClick={() => choose("posts")}
        >
          社区收藏
        </button>
        <button
          aria-pressed={filter === "tracking"}
          onClick={() => choose("tracking")}
        >
          追踪与提醒
        </button>
      </div>
      {filter === "posts" ? (
        <SavedPosts />
      ) : filter === "tracking" ? (
        <Tracking />
      ) : (
        !items.length && (
          <Empty
            text={
              filter === "product"
                ? "在商品详情中收藏感兴趣的规格"
                : "在口碑片段下收藏使用经验"
            }
          />
        )
      )}
      {items.map((x) => (
        <section key={x.id}>
          {filter === "product" ? (
            <>
              <h3>{x.item.name}</h3>
              <small>{x.item.category || (x.item.in_ear ? "入耳式" : "非入耳式")} · 商品资料</small>
            </>
          ) : (
            <>
              <h3>
                {x.item.scene} · {x.item.source}
              </h3>
              <p>{x.item.excerpt}</p>
              <small>
                {x.item.author} · {x.item.date} ·{" "}
                {x.item.commercial ? "付费合作" : x.item.kind}
              </small>
            </>
          )}
          <div className="row">
            <button disabled={!x.sid} onClick={() => store.go(x.sid!)}>
              {x.sid ? "回到会话" : "原会话已删除"}
            </button>
            <button
              disabled={store.busy}
              onClick={() =>
                store.save({ kind: "remove", resource: "favorite", id: x.id })
              }
            >
              取消收藏
            </button>
          </div>
        </section>
      ))}
    </main>
  );
}

const tabs = {
  plans: "选购方案",
  decisions: "我的决定",
  purchases: "已购物品",
  ratings: "建议评价",
  corrections: "我的纠错",
};
type Tab = keyof typeof tabs;
export function MemoryLibrary() {
  const store = useContext(Personal);
  return store ? <Memory purchases={store.data.purchases} /> : null;
}

export function Library() {
  const store = useContext(Personal);
  const [tab, choose] = useState<Tab>(),
    [plan, show] = useState<Run>(),
    [error, warn] = useState("");
  if (!store) return <small>正在读取个人记录…</small>;
  const { data, save, edit, go, busy } = store;
  const groups = Array.from(new Set(data.decisions.map((d) => d.sid))).map(
    (id) => data.decisions.filter((d) => d.sid === id),
  );
  function remove(resource: string, id: string, description: string) {
    if (window.confirm(description))
      void save({ kind: "remove", resource, id });
  }
  function source(x: Link) {
    return (
      <button onClick={() => go(x.sid)}>
        {x.title} · 第 {x.version} 版<ChevronRight size={14} />
      </button>
    );
  }
  return (
    <section className="records">
      <h3>
        <ShoppingBag size={19} />
        我的消费
      </h3>
      <ShareKnowledge />
      <div className="record-tabs">
        {(Object.keys(tabs) as Tab[]).map((k) => (
          <button
            key={k}
            aria-pressed={tab === k}
            onClick={() => choose(tab === k ? undefined : k)}
          >
            {tabs[k]}{" "}
            <span>{k === "decisions" ? groups.length : data[k].length}</span>
          </button>
        ))}
      </div>
      {tab === "purchases" && (
        <>
          <button className="minor" onClick={() => edit({ kind: "purchase" })}>
            <Plus size={16} />
            添加物品
          </button>
          <small>
            已记录支出{" "}
            {amount(
              data.purchases.reduce((a, x) => a + (x.paid_cents || 0), 0),
            )}{" "}
            · 未填写金额的物品不计入
          </small>
        </>
      )}
      {tab && data[tab].length === 0 && <Empty text={"暂无" + tabs[tab]} />}
      {tab === "purchases" &&
        data.purchases.map((x) => (
          <div className="personal-entry" key={x.id}>
            <div className="row">
              <b>{x.name}</b>
              <b>
                {x.paid_cents == null ? "金额未记录" : amount(x.paid_cents)}
              </b>
            </div>
            <small>{x.purchased_on || "日期未记录"}</small>
            {x.private_note && <p>{x.private_note}</p>}
            <div className="row">
              {x.sid && <button onClick={() => go(x.sid!)}>回到会话</button>}
              <button onClick={() => edit({ kind: "purchase", item: x })}>
                编辑物品
              </button>
              <button
                disabled={busy}
                onClick={() =>
                  remove(
                    "purchase",
                    x.id,
                    "删除这件物品和私人笔记？已确认的决定会保留。",
                  )
                }
              >
                删除
              </button>
            </div>
          </div>
        ))}
      {tab === "plans" &&
        data.plans.map((x) => (
          <div className="personal-entry" key={x.id}>
            {source(x)}
            <div className="row">
              <button
                onClick={async () => {
                  try {
                    show((await request("/api/personal/plans/" + x.id)).view);
                    warn("");
                  } catch (e) {
                    warn((e as Error).message);
                  }
                }}
              >
                查看方案
              </button>
              <small>{day(x.created_at)}</small>
              <button
                onClick={() =>
                  remove("plan", x.id, "移除方案？原会话不受影响。")
                }
              >
                移除
              </button>
            </div>
          </div>
        ))}
      {tab === "decisions" &&
        groups.map((group) => {
          const x = group[0];
          return (
            <div className="personal-entry" key={x.sid}>
              <div className="row">
                <b>{outcomes[x.outcome]}</b>
                {source(x)}
              </div>
              <p>{x.reason}</p>
              {group.length > 1 && (
                <details>
                  <summary>变更历史 · {group.length - 1}</summary>
                  {group.slice(1).map((d) => (
                    <p key={d.revision}>
                      {day(d.created_at)} · 第 {d.version} 版 ·{" "}
                      {outcomes[d.outcome]}　{d.reason}
                    </p>
                  ))}
                </details>
              )}
              <div className="row">
                <button
                  onClick={() =>
                    edit({ kind: "decision", mid: x.message_id, hint: x })
                  }
                >
                  更新决定
                </button>
                <button
                  onClick={() =>
                    remove(
                      "decisions",
                      x.sid,
                      "清除该会话的全部决定和变更历史？已购物品会保留。",
                    )
                  }
                >
                  清除历史
                </button>
              </div>
            </div>
          );
        })}
      {tab === "ratings" &&
        data.ratings.map((x) => (
          <div className="personal-entry" key={x.message_id}>
            {source(x)}
            <div className="row">
              <b>{x.helpful ? "有帮助" : "无帮助"}</b>
              <button
                onClick={() =>
                  save({
                    kind: "rating",
                    message_id: x.message_id,
                    helpful: null,
                  })
                }
              >
                撤销评价
              </button>
            </div>
          </div>
        ))}
      {tab === "corrections" &&
        data.corrections.map((x) => (
          <div className="personal-entry" key={x.id}>
            {source(x)}
            <p>
              {categories[x.category]} · {x.detail}
            </p>
            <div className="row">
              <button
                onClick={() =>
                  edit({ kind: "correction", mid: x.message_id, prior: x })
                }
              >
                更正反馈
              </button>
              <button
                onClick={() =>
                  remove(
                    "correction",
                    x.id,
                    "撤回这条纠错？后台将无法继续查看。",
                  )
                }
              >
                撤回
              </button>
            </div>
          </div>
        ))}
      {error && <small>{error}</small>}
      {plan && (
        <Modal title="选购方案 · 历史快照" close={() => show(undefined)}>
          <Result run={plan} />
          <button className="major" onClick={() => go(plan.session_id)}>
            回到原会话
          </button>
        </Modal>
      )}
    </section>
  );
}
