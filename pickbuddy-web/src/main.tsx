import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowUp,
  Globe,
  PanelLeftClose,
  PanelLeftOpen,
  Ellipsis,
  Search,
  Plus,
  Square,
  ArrowUpRight,
  Telescope,
  Sparkles,
  Wallet,
  Scale,
  RefreshCw,
  Pencil,
  ChevronLeft,
  ChevronRight,
  LoaderCircle,
} from "lucide-react";
import Memory from "./memory";
import {
  Community,
  type Article,
  CommunityProvider,
  Planned,
  MyShares,
} from "./community";
import Inbox from "./inbox";
import { SourceConnections } from "./sources";
import { Profiles, useModelChoice } from "./profiles";
import { PersonalProvider, Library, MemoryLibrary, Saved } from "./personal";
import Result, { active } from "./result";
import {
  Access,
  Avatar,
  Privacy,
  Profile,
  Modal,
  request,
  RequestError,
  identify,
  identity,
  type User,
} from "./account";
import type { Run, Needs } from "./types";
import "./style.css";
import "./community.css";

const examples = [
  {
    icon: Wallet,
    title: "按预算选",
    text: "预算 800 元，地铁通勤想换副耳机。户外开会对方听不清我，戴眼镜，不能接受入耳式，也不开会员。",
  },
  {
    icon: Scale,
    title: "两款对比",
    text: "帮我对比 Pixel 7 和 Pixel 7 Pro 两款手机的屏幕和重量，哪一款更适合单手使用？",
  },
  {
    icon: RefreshCw,
    title: "值得换吗",
    text: "家里的扫地机器人用了两年，总卡在 2 厘米的门槛上。预算 2500 元，有必要换带自动集尘的新款吗？",
  },
];
function BagMark({ size }: { size: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 36 36" fill="none" aria-hidden>
      <path
        d="M11 13V10a7 7 0 0 1 14 0v3"
        stroke="currentColor"
        strokeWidth="2.8"
      />
      <path
        d="M5 12Q5 10 8 10H28Q31 10 31 12L33 29Q33 33 29 33H7Q3 33 3 29Z"
        fill="currentColor"
      />
      <path
        d="M12 21L16 25L24 17"
        stroke="white"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="3"
      />
    </svg>
  );
}

export function Brand() {
  return (
    <div className="brand">
      <BagMark size={34} />
      PickBuddy
    </div>
  );
}

function Home() {
  return (
    <>
      <div className="hero" aria-hidden="true">
        <div className="mark">
          <BagMark size={44} />
        </div>
        <Sparkles size={23} />
      </div>
      <h1>
        今天想<span>买点什么？</span>
      </h1>
      <p className="intro">
        说说你的需求和预算，我来查价格、看口碑，帮你做选择。
      </p>
    </>
  );
}
type Item = {
  id: string;
  version: number;
  title_version: number;
  title: string;
  last_message_at: string;
  status: string;
};
type Message = {
  id: string;
  ordinal: number;
  kind: string;
  version: number;
  body: string;
  view: Run | null;
  alternatives?: string[];
  prefix?: [string,string][];
};
type Action = {
  target?: string;
  article?: Pick<Article, "id" | "version">;
  ignore_memory?: boolean;
  kind: string;
  text?: string;
  changes?: Partial<Needs>;
  reply_to?: string;
};
type Submit = Action & { request_id: string; version: number };
type List = { items: Item[]; cursor: string | null };
const legacy = !!sessionStorage.getItem("buddy");
sessionStorage.removeItem("buddy");
const channel = new BroadcastChannel("pb-auth");
const pathSession = () =>
  location.pathname.match(/^\/chat\/([a-f0-9]{32})$/)?.[1] || "";
const narrow = () => window.innerWidth < 900;
function Sidebar({
  current,
  goto,
  refresh,
  changed,
  close,
  fail,
}: {
  current: string;
  goto: (id: string) => void;
  refresh: number;
  changed: (id?: string) => void;
  close: () => void;
  fail: (msg: string) => void;
}) {
  const [list, set] = useState<List>({ items: [], cursor: null });
  const [q, search] = useState(""),
    [selected, select] = useState<Item>(),
    [remove, deleting] = useState(false);
  const [error, warn] = useState(""),
    [more, loading] = useState(false);
  const generation = useRef(0);
  async function load(cursor = "") {
    const gen = ++generation.current;
    loading(true);
    try {
      const res = await request<List>(
        "/sessions?" + new URLSearchParams({ q, cursor }),
      );
      if (generation.current === gen)
        set((old) =>
          cursor ? { ...res, items: old.items.concat(res.items) } : res,
        );
    } catch (e) {
      fail((e as Error).message);
    } finally {
      if (gen === generation.current) loading(false);
    }
  }
  useEffect(() => {
    const t = setTimeout(() => void load(), q ? 200 : 0);
    return () => {
      clearTimeout(t);
      generation.current++;
    };
  }, [refresh, q]);
  return (
    <>
      <div className="shade" onClick={close} />
      <aside className="history">
        <div className="row">
          <b>选购记录</b>
          <button aria-label="收起会话" onClick={close}>
            <PanelLeftClose size={18} />
          </button>
        </div>
        <button className="start" onClick={() => goto("")}>
          <Plus size={17} />
          新建会话
        </button>
        <label className="find">
          <Search size={16} />
          <input
            value={q}
            maxLength={100}
            onChange={(e) => search(e.target.value)}
            placeholder="搜索标题和消息"
            aria-label="搜索会话"
          />
        </label>
        <div className="history-list">
          {list.items.map((x) => (
            <div
              key={x.id}
              className={"recent " + (current === x.id ? "selected" : "")}
            >
              <button onClick={() => goto(x.id)}>
                <span>{x.title}</span>
                <small>
                  {new Date(x.last_message_at).toLocaleDateString("zh-CN")} ·{" "}
                  {(
                    {
                      Completed: "已完成",
                      Failed: "未完成",
                      Cancelled: "已停止",
                      WaitingUser: "待补充",
                    } as Record<string, string>
                  )[x.status] || "研究中"}
                </small>
              </button>
              <button
                aria-label={"管理 " + x.title}
                onClick={() => {
                  warn("");
                  deleting(false);
                  select(x);
                }}
              >
                <Ellipsis size={16} />
              </button>
            </div>
          ))}
          {!list.items.length && !more && (
            <small>
              {q ? "没找到匹配的会话" : "发送消息后，会话会保存在这里"}
            </small>
          )}
          {q && (
            <button className="minor" onClick={() => search("")}>
              清空筛选
            </button>
          )}
          {list.cursor && (
            <button disabled={more} onClick={() => load(list.cursor!)}>
              加载更多
            </button>
          )}
        </div>
      </aside>
      {selected && (
        <Modal
          title={remove ? "永久删除会话？" : "管理会话"}
          close={() => select(undefined)}
        >
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              try {
                if (remove) {
                  await request(
                    "/sessions/" + selected.id,
                    { version: selected.version, confirm: true },
                    "DELETE",
                  );
                  changed(selected.id);
                  channel.postMessage({ deleted: selected.id });
                } else {
                  await request(
                    "/sessions/" + selected.id,
                    {
                      title: new FormData(e.currentTarget).get("title"),
                      title_version: selected.title_version,
                    },
                    "PATCH",
                  );
                  changed();
                }
                select(undefined);
              } catch (e) {
                warn((e as Error).message);
                void load();
              }
            }}
          >
            {remove ? (
              <p>
                将停止「{selected.title}
                」中的研究，清除问答、方案、决定历史、评价、纠错和执行记录，并移除仅来自本会话的记忆。独立收藏、已购和私人笔记会保留。此操作不可恢复。
              </p>
            ) : (
              <label>
                会话标题
                <input
                  name="title"
                  maxLength={40}
                  required
                  defaultValue={selected.title}
                />
              </label>
            )}
            {error && <p role="alert">{error}</p>}
            <div className="row">
              <button
                type="button"
                className="danger"
                onClick={() => (remove ? select(undefined) : deleting(true))}
              >
                {remove ? "取消" : "删除会话"}
              </button>
              <button className="major">
                {remove ? "确认永久删除" : "保存标题"}
              </button>
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}
const pages = {
  shopping: "AI 选购",
  community: "社区",
  saved: "我的关注",
  profile: "个人中心",
} as const;
type Page = keyof typeof pages;
function currentPage(): Page {
  const path = location.pathname.slice(1);
  return path === "community" || path === "saved" || path === "profile"
    ? path
    : "shopping";
}
function App() {
  const [localSources, setLocalSources] = useState(false);
  useEffect(() => {
    request<{ local_sources: boolean }>("/api/shopping-mode")
      .then(mode => setLocalSources(mode.local_sources))
      .catch(() => warn("无法读取当前数据来源，请刷新重试。"));
  }, []);
  const [user, setUser] = useState<User>(),
    [ready, init] = useState(false);
  const [sid, select] = useState(pathSession),
    [page, setPage] = useState(currentPage),
    [post, setPost] = useState(() =>
      new URLSearchParams(location.search).get("post"),
    );
  const shopping = page === "shopping",
    profile = page === "profile",
    saved = page === "saved";
  const [side, sidebar] = useState(!narrow()),
    [login, access] = useState(false),
    [privacy, consent] = useState(false);
  const [notice, warn] = useState(
    legacy ? "旧匿名记录仅由后台保留，登录后将创建新的个人历史。" : "",
  );
  const [reference, attach] = useState<Article>();
  const [refresh, tick] = useState(0),
    [drafts, setDrafts] = useState<Record<string, string>>({});
  const [busy, block] = useState(false);
  const last = useRef(pathSession()),
    pending = useRef(new Map<string, { body: Submit; created?: string; target: string }>());
  function navigate(to: Page, id = "", article: string | null = null) {
    if (busy) return;
    const path =
      to === "shopping"
        ? id
          ? "/chat/" + id
          : "/"
        : "/" + to + (article ? "?post=" + encodeURIComponent(article) : "");
    history.pushState(null, "", path);
    if (to === "shopping") last.current = id;
    select(id);
    setPage(to);
    setPost(article);
    if (!user && (to === "profile" || to === "saved")) access(true);
    warn("");
    if (narrow()) sidebar(false);
    window.scrollTo(0, 0);
  }
  function goto(id: string) {
    if (busy) return;
    if (!id && shopping) {
      attach(undefined);
      setDrafts((x) => ({ ...x, "": "" }));
      pending.current.delete("");
    }
    navigate("shopping", id);
  }
  function clear() {
    identify("");
    setUser(undefined);
    setDrafts({});
    attach(undefined);
    pending.current.clear();
    last.current = "";
    history.replaceState(null, "", "/");
    select("");
    setPage("shopping");
    setPost(null);
    consent(false);
    access(false);
    block(false);
    warn("");
  }
  function exit() {
    clear();
    channel.postMessage({ auth: true });
  }
  function enter(u: User) {
    identify(u.id);
    setUser(u);
    access(false);
    warn("");
    channel.postMessage({ auth: true });
  }
  function changed(id?: string) {
    if (id) {
      setDrafts((x) => ({ ...x, [id]: "" }));
      pending.current.delete(id);
      if (last.current === id) last.current = "";
      if (sid === id) goto("");
    }
    tick((x) => x + 1);
  }
  useEffect(() => {
    async function check() {
      try {
        const u = await request<User>("/api/me");
        if (identity && u.id !== identity) clear();
        identify(u.id);
        setUser(u);
        tick((x) => x + 1);
      } catch (e) {
        if (e instanceof RequestError && e.status === 401) {
          if (
            !identity &&
            (pathSession() || ["profile", "saved"].includes(currentPage()))
          )
            access(true);
        } else warn("账号状态未能同步，请刷新重试。");
      } finally {
        init(true);
      }
    }
    function pop() {
      select(pathSession());
      const target = currentPage();
      setPage(target);
      setPost(new URLSearchParams(location.search).get("post"));
      if (target === "shopping") last.current = pathSession();
      if (!identity && (target === "profile" || target === "saved"))
        access(true);
      if (narrow()) sidebar(false);
    }
    function expired() {
      clear();
      warn("登录已失效，请重新登录");
    }
    function sync() {
      if (!document.hidden && !document.querySelector("dialog[open]"))
        void check();
    }
    window.addEventListener("popstate", pop);
    window.addEventListener("expired", expired);
    window.addEventListener("pageshow", sync);
    window.addEventListener("focus", sync);
    document.addEventListener("visibilitychange", sync);
    void check();
    return () => {
      window.removeEventListener("popstate", pop);
      window.removeEventListener("expired", expired);
      window.removeEventListener("pageshow", sync);
      window.removeEventListener("focus", sync);
      document.removeEventListener("visibilitychange", sync);
    };
  }, []);
  useEffect(() => {
    channel.onmessage = (e) => {
      if (e.data.auth) location.reload();
      else if (e.data.deleted) changed(e.data.deleted);
    };
  }, [sid, busy]);
  const visible = user && shopping && side;
  return (
    <div className={"workspace " + (visible ? "split" : "")}>
      <header>
        <div className="headright">
          {user && shopping && !side && (
            <button aria-label="展开会话" onClick={() => sidebar(true)}>
              <PanelLeftOpen size={20} />
            </button>
          )}
          <Brand />
        </div>
        <nav className="site-nav" aria-label="主导航">
          {(Object.keys(pages) as Page[]).map((target) => (
            <button
              key={target}
              aria-current={target === page ? "page" : undefined}
              disabled={busy || !ready}
              onClick={() => {
                if (target === page && !post) return;
                navigate(target, target === "shopping" ? last.current : "");
              }}
            >
              {pages[target]}
            </button>
          ))}
        </nav>
        <div className="headright account-tools">
          {shopping && !visible && (
            <button
              className="new"
              aria-label="新建会话"
              disabled={busy}
              onClick={() => goto("")}
            >
              <Plus size={16} />
              <span>新建会话</span>
            </button>
          )}
          {user ? (
            <button
              className="personal"
              title={user.unread ? "有未读反馈通知" : "查看个人资料"}
              aria-label="查看个人资料"
              disabled={busy}
              onClick={() => navigate("profile")}
            >
              <Avatar user={user} />
              <span>{user.nickname}</span>
              {user.unread && <i className="unread" aria-label="有未读通知" />}
            </button>
          ) : (
            <button
              className="minor"
              disabled={!ready}
              onClick={() => access(true)}
            >
              登录
            </button>
          )}
          {page !== "community" && (
            <span className="badge">
              <Globe size={14} />
              {localSources ? "本地选购" : "联网选购"}
            </span>
          )}
        </div>
      </header>
      {visible && (
        <Sidebar
          current={sid}
          goto={goto}
          refresh={refresh}
          changed={changed}
          close={() => sidebar(false)}
          fail={warn}
        />
      )}
      <CommunityProvider
        key={user?.id || "guest"}
        nickname={user?.nickname}
        login={() => access(true)}
        open={(id) => navigate("community", "", id)}
      >
        <div className="stage">
          {notice && (
            <div role="status" className="notice">
              {notice}
            </div>
          )}
          <PersonalProvider
            key={(user?.id || "guest") + (shopping ? sid : page)}
            enabled={!!user && (profile || saved || !!sid)}
            sid={profile || saved ? undefined : sid}
            go={(id) => goto(id || last.current)}
          >
            {!ready ? null : page === "community" ? (
              <Community
                post={post}
                analyse={(a) => {
                  attach(a);
                  navigate("shopping");
                }}
              />
            ) : saved && user ? (
              <Saved />
            ) : profile && user ? (
              <Profile
                user={user}
                update={setUser}
                exit={exit}
                back={() => goto(last.current)}
              >
                <Profiles />
                <SourceConnections />
                <MemoryLibrary />
                <Library />
                <MyShares />
                <Inbox
                  onUnread={(unread) =>
                    setUser((u) => (u ? { ...u, unread } : u))
                  }
                />
              </Profile>
            ) : !shopping ? null : (
              <Chat
                localSources={localSources}
                reference={!sid ? reference : undefined}
                detach={() => attach(undefined)}
                key={(user?.id || "guest") + sid}
                sid={user ? sid : ""}
                user={user}
                busy={busy}
                block={block}
                draft={drafts[sid] || ""}
                setDraft={(text) => setDrafts((x) => ({ ...x, [sid]: text }))}
                pending={pending.current}
                authorize={() => {
                  if (!user) access(true);
                  else consent(true);
                }}
                refreshList={() => tick((x) => x + 1)}
                opened={(id) => {
                  attach(undefined);
                  last.current = id;
                  history.replaceState(null, "", "/chat/" + id);
                  select(id);
                }}
                missing={() => {
                  goto("");
                  warn("会话已删除或不可访问");
                }}
              />
            )}
          </PersonalProvider>
        </div>
      </CommunityProvider>
      {login && (
        <Access
          initial="login"
          enter={enter}
          close={() => {
            access(false);
            if (sid || profile || saved) navigate("shopping", last.current);
          }}
          reset={exit}
        />
      )}
      {privacy && user && (
        <Modal title="允许云端模型处理本次需求？" close={() => consent(false)}>
          <Privacy />
          <small>授权持续有效，随时可在个人中心撤回。同意后请再次发送。</small>
          <button
            className="major"
            onClick={async () => {
              try {
                setUser(
                  await request(
                    "/api/me/consent",
                    { accepted: true, notice_version: user.notice_version },
                    "PUT",
                  ),
                );
                consent(false);
              } catch (e) {
                warn((e as Error).message);
                consent(false);
              }
            }}
          >
            同意云端处理
          </button>
        </Modal>
      )}
    </div>
  );
}
function EarlierAnswers({ ids }: { ids: string[] }) {
  const [run, show] = useState<Run>(),
    [error, warn] = useState("");
  async function inspect(id: string) {
    try {
      warn("");
      show(await request<Run>("/runs/" + id));
    } catch (e) {
      warn((e as Error).message);
    }
  }
  return (
    <details className="past-answers">
      <summary>查看其他回答（{ids.length}）</summary>
      <div className="answer-actions">
        {ids.map((id, i) => (
          <button
            key={id}
            aria-pressed={run?.run_id === id}
            onClick={() => inspect(id)}
          >
            备选 {i + 1}
          </button>
        ))}
        <small>仅供回看，不改变后续对话</small>
      </div>
      {error && <p role="alert">{error}</p>}
      {run && (
        <>
          <div className="user">{run.input}</div>
          <Result key={run.run_id} run={run} />
        </>
      )}
    </details>
  );
}

function Chat({
  localSources,
  reference,
  detach,
  sid,
  user,
  draft,
  setDraft,
  busy: sending,
  block,
  authorize,
  opened,
  missing,
  pending,
  refreshList,
}: {
  sid: string;
  user?: User;
  localSources: boolean;
  reference?: Article;
  detach: () => void;
  draft: string;
  setDraft: (s: string) => void;
  busy: boolean;
  block: (v: boolean) => void;
  authorize: () => void;
  opened: (id: string) => void;
  missing: () => void;
  pending: Map<string, { body: Submit; created?: string; target: string }>;
  refreshList: () => void;
}) {
  const [fallback, allowSearch] = useState(true);
  const [unsaved, keepEdit] = useState<Partial<Needs>>();
  const [variants, setVariants] = useState<string[]>([]);
  const [canRevise, allowRevise] = useState(false);
  const [editQuestion, revise] = useState<{id:string; text:string}>();
  const [messages, update] = useState<Message[]>([]),
    [current, snapshot] = useState<Run>();
  const [loading, load] = useState(!!sid),
    [error, warn] = useState(""),
    [replace, change] = useState(false);
  const [more, older] = useState(false),
    [progress, label] = useState("");
  const input = useRef<HTMLTextAreaElement>(null);
  const generation = useRef(0),
    alive = useRef(true);
  const busy = current && active(current),
    waiting = current?.status === "WaitingUser";
  const model = useModelChoice(sid, !!user, !!busy || waiting || sending || loading, warn);
  const latest = messages.at(-1);
  const question = messages.at(-2);
  const index = variants.indexOf(current?.run_id || "");
  const ended = !!current && !busy && !waiting && !!latest?.view;
  async function switchAnswer(rid: string) {
    if (!current || !ended || sending || !rid) return;
    block(true);
    warn("");
    try {
      await request(root + "/answer", { rid, version: current.version });
      revise(undefined);
    } catch (e) {
      warn((e as Error).message);
    } finally {
      await refresh();
      block(false);
    }
  }
  const first = messages.at(0)?.ordinal;
  const root = "/sessions/" + sid;
  async function refresh(scroll = false) {
    if (!sid) return;
    const gen = ++generation.current;
    try {
      const meta = await request(root);
      if (gen !== generation.current) return;
      model.sync(meta);
      if (!meta.current_run) {
        missing();
        return;
      }
      const run = await request<Run>("/runs/" + meta.current_run);
      const data = await request<{ items: Message[]; has_more: boolean; variants: string[]; can_revise: boolean }>(
        root + "/messages",
      );
      if (gen !== generation.current) return;
      const last = data.items.at(-1);
      if (last && (last.version > run.version || (last.view && last.view.run_id !== run.run_id))) {
        void refresh(scroll);
        return;
      }
      const view = last?.view || run;
      snapshot({...view, version: meta.version});
      setVariants(data.variants);
      allowRevise(data.can_revise);
      label("");
      load(false);
      update((old) => {
        if (data.variants.length > 1 || !old.length || old.at(-1)!.ordinal + 1 < data.items[0]?.ordinal)
          return data.items;
        return [
          ...old.filter((x) => x.ordinal < data.items[0]?.ordinal),
          ...data.items,
        ];
      });
      if (!first || data.variants.length > 1) older(data.has_more);
      if (scroll)
        requestAnimationFrame(() =>
          window.scrollTo(0, document.body.scrollHeight),
        );
      refreshList();
    } catch (e) {
      if (gen !== generation.current) return;
      if (e instanceof RequestError && e.status === 404) missing();
      else {
        warn("未能同步会话，请检查连接后重试。");
        load(false);
      }
    }
  }
  useEffect(() => {
    alive.current = true;
    void refresh(true);
    const focus = () => {
      if (!document.hidden) void refresh();
    };
    window.addEventListener("focus", focus);
    window.addEventListener("online", focus);
    document.addEventListener("visibilitychange", focus);
    return () => {
      generation.current++;
      alive.current = false;
      window.removeEventListener("focus", focus);
      window.removeEventListener("online", focus);
      document.removeEventListener("visibilitychange", focus);
    };
  }, []);
  useEffect(() => {
    if (!current || !busy) return;
    let seq = current.seq,
      timer: number;
    const stream = new EventSource(
      "/runs/" + current.run_id + "/events?after=" + seq,
    );
    stream.onmessage = (e) => {
      const event = JSON.parse(e.data);
      if (event.seq <= seq) return;
      seq = event.seq;
      label(event.label);
      if (event.refresh)
        void refresh(
          ["Completed", "Failed", "Cancelled", "WaitingUser"].includes(
            event.status,
          ),
        );
    };
    stream.onerror = () => {
      label("正在恢复连接…");
      clearTimeout(timer);
      timer = window.setTimeout(() => void refresh(), 1000);
    };
    return () => {
      stream.close();
      clearTimeout(timer);
    };
  }, [busy, current?.run_id, current?.version]);
  useEffect(() => {
    const el = input.current;
    if (el) {
      el.style.height = "auto";
      el.style.height = Math.min(el.scrollHeight, 155) + "px";
    }
  }, [draft]);
  async function send(action?: Action) {
    if (sending || loading || (!action && !draft.trim())) return;
    if (!user?.consent) {
      if (action?.changes) keepEdit(action.changes);
      authorize();
      return;
    }
    if (sid && !current) return;
    if (!model.ready) return warn("请确认选购模型已加载且有效，配置变更后请重新选择。");
    block(true);
    warn("");
    const reply = waiting && !replace;
    const content = action || {
      text: draft.trim(),
      ...(reference
        ? { article: { id: reference.id, version: reference.version } }
        : {}),
      kind: reply ? "reply" : busy || waiting ? "replace" : "message",
      ...(reply ? { reply_to: current!.run_id } : {}),
    };
    const body = {
      ...content,
      version: current?.version || 0,
      selection: model.selection,
      allow_search: fallback,
      request_id: crypto.randomUUID(),
    };
    const target = sid ? sid : JSON.stringify(model.choice);
    let attempt = pending.get(sid);
    if (
      !attempt || attempt.target !== target ||
      JSON.stringify({ ...attempt.body, request_id: "" }) !==
        JSON.stringify({ ...body, request_id: "" })
    ) {
      attempt = { body, target };
      pending.set(sid, attempt);
    }
    try {
      if (!sid && !attempt.created)
        attempt.created = (
          await request("/sessions", { create_key: attempt.body.request_id, choice: model.choice })
        ).session_id;
      const id = sid || attempt.created!;
      await request("/sessions/" + id + "/messages", attempt.body);
      if (!alive.current) return;
      pending.delete(sid);
      if (!action) setDraft("");
      revise(undefined);
      keepEdit(undefined);
      change(false);
      if (sid) await refresh(true);
      else opened(id);
    } catch (e) {
      if (!alive.current) return;
      if (action?.changes) keepEdit(action.changes);
      if (e instanceof RequestError) {
        pending.delete(sid);
        if (e.status === 409 && sid) await refresh(true);
        if (e.status === 403) authorize();
      }
      warn((e as Error).message);
    } finally {
      block(false);
    }
  }
  async function stop() {
    if (!current || sending) return;
    block(true);
    try {
      await request("/runs/" + current.run_id + "/cancel", {
        version: current.version,
      });
    } catch (e) {
      warn((e as Error).message);
    } finally {
      await refresh();
      block(false);
    }
  }
  async function earlier() {
    if (!first) return;
    try {
      const page = await request(root + "/messages?before=" + first);
      const height = document.body.scrollHeight;
      update((old) => [
        ...page.items,
        ...old.filter((m) => m.ordinal >= first),
      ]);
      older(page.has_more);
      requestAnimationFrame(() =>
        window.scrollBy(0, document.body.scrollHeight - height),
      );
    } catch (e) {
      warn((e as Error).message);
    }
  }
  return (
    <main className={sid ? "chat" : "landing"}>
      {loading ? (
        <p>正在恢复会话…</p>
      ) : sid ? (
        <>
          {more && (
            <button className="minor" onClick={earlier}>
              加载更早消息
            </button>
          )}
          {messages.map((m) =>
            m.view ? (
              <div key={m.id}>
                <Result
                  run={m.view}
                  mid={m.id}
                  ignore={
                    latest === m && !sending && !waiting && !busy
                      ? () =>
                          send({
                            kind: "message",
                            text: "请按当前明确的需求重新选购，本次忽略长期记忆。",
                            ignore_memory: true,
                          })
                      : undefined
                  }
                  edit={
                    latest === m && !sending
                      ? (changes) => send({ kind: "edit_needs", changes })
                      : undefined
                  }
                />
                {latest !== m && !!m.alternatives?.length && (
                  <EarlierAnswers ids={m.alternatives} />
                )}
              </div>
            ) : (
              <div key={m.id}>
                {m.prefix?.map(([prompt, answer], i) => (
                  <div key={i}>
                    <div className="user">{prompt}</div>
                    <p>{answer}</p>
                  </div>
                ))}
                {ended && question === m && editQuestion?.id === m.id ? (
                  <div className="edit-question">
                    <textarea
                      autoFocus
                      aria-label="修改最后提问"
                      maxLength={1500}
                      value={editQuestion.text}
                      onChange={(e) =>
                        revise({ id: m.id, text: e.target.value })
                      }
                    />
                    <div className="answer-actions">
                      <small>使用当前模型重新研究，保留原回答。</small>
                      <button
                        disabled={sending}
                        onClick={() => revise(undefined)}
                      >
                        取消
                      </button>
                      <button
                        disabled={
                          sending ||
                          !editQuestion.text.trim() ||
                          editQuestion.text.trim() === m.body
                        }
                        onClick={() =>
                          send({
                            kind: "edit",
                            text: editQuestion.text.trim(),
                            target: current!.run_id,
                          })
                        }
                      >
                        保存并发送
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="user">
                    {m.body}
                    {ended &&
                      canRevise &&
                      question === m &&
                      !["edit_needs", "skip"].includes(m.kind) && (
                        <button
                          className="edit-last"
                          aria-label="编辑提问"
                          title="编辑提问"
                          disabled={sending}
                          onClick={() => revise({ id: m.id, text: m.body })}
                        >
                          <Pencil size={14} />
                        </button>
                      )}
                  </div>
                )}
              </div>
            ),
          )}
          {ended && (canRevise || variants.length > 1) && (
            <div className="answer-actions">
              {variants.length > 1 && (
                <>
                  <button
                    aria-label="上一个回答版本"
                    disabled={sending || index <= 0}
                    onClick={() => switchAnswer(variants[index - 1])}
                  >
                    <ChevronLeft size={16} />
                  </button>
                  <span aria-label="回答版本">
                    {index + 1} / {variants.length}
                  </span>
                  <button
                    aria-label="下一个回答版本"
                    disabled={
                      sending || index < 0 || index >= variants.length - 1
                    }
                    onClick={() => switchAnswer(variants[index + 1])}
                  >
                    <ChevronRight size={16} />
                  </button>
                </>
              )}
              {canRevise && (
                <button
                  disabled={sending}
                  onClick={() => {
                    if (
                      confirm(
                        "使用当前选择的模型重新研究，可能产生调用费用。原回答将保留。",
                      )
                    )
                      void send({
                        kind: "regenerate",
                        target: current!.run_id,
                      });
                  }}
                >
                  <RefreshCw size={14} /> 重新生成
                </button>
              )}
            </div>
          )}
          {busy && (
            <Result
              run={current!}
              edit={
                sending
                  ? undefined
                  : (changes) => send({ kind: "edit_needs", changes })
              }
            />
          )}
          {unsaved && (
            <div className="row">
              <small>有未保存的条件更改，请核对当前需求。</small>
              <button onClick={() => keepEdit(undefined)}>放弃</button>
              <button
                className="minor"
                onClick={() => send({ kind: "edit_needs", changes: unsaved })}
              >
                重新提交更改
              </button>
            </div>
          )}
        </>
      ) : (
        <Home />
      )}
      {user && <Memory />}
      <section className="dock">
        {(busy || waiting) && (
          <div className="live">
            {busy ? (
              <>
                <LoaderCircle size={16} />
                {progress || current!.progress} · 发送将替换本轮
              </>
            ) : (
              <>
                <button
                  onClick={() =>
                    void send({ kind: "skip", reply_to: current!.run_id })
                  }
                >
                  跳过
                </button>
                <button onClick={() => change(!replace)}>
                  {replace ? "返回回答" : "修改需求"}
                </button>
              </>
            )}
            <button onClick={stop} disabled={sending}>
              <Square size={12} fill="currentColor" />
              停止
            </button>
          </div>
        )}
        {current?.status === "Failed" && current.personal_model && !draft && (
          <div className="live">
            <button
              onClick={() => {
                setDraft(current.input);
                input.current?.focus();
              }}
            >
              恢复输入后重试
            </button>
            <small>可在下方切回系统默认</small>
          </div>
        )}
        {error && (
          <div role="alert" className="gap">
            {error}
            {sid && (
              <button
                onClick={() => {
                  warn("");
                  void refresh();
                }}
              >
                重新同步
              </button>
            )}
          </div>
        )}
        <div className="composer">
          {reference && (
            <button
              disabled={sending}
              className="reference-chip"
              aria-label="移除文章引用"
              onClick={detach}
            >
              <span>参考 · {reference.title}</span> ×
            </button>
          )}
          <textarea
            aria-label="选购需求"
            ref={input}
            value={draft}
            disabled={sending || loading}
            maxLength={1500}
            rows={1}
            onChange={(e) => {
              setDraft(e.target.value);
            }}
            onKeyDown={(e) => {
              if (
                e.key === "Enter" &&
                !e.shiftKey &&
                !e.nativeEvent.isComposing
              ) {
                e.preventDefault();
                void send();
              }
            }}
            placeholder={
              waiting
                ? replace
                  ? "输入新条件，发送后替换本轮…"
                  : "回答上面的问题…"
                : current
                  ? busy
                    ? "补充新条件，可替换本次研究…"
                    : "继续提问，或修改预算和偏好…"
                  : "想买什么？说说用途、预算，或直接输入想对比的型号…"
            }
          />
          <div className="controls">
            <span>
              <Sparkles size={16} />
              智能选购
            </span>
            {model.selector}
            {!localSources && <label className="web-fallback">
              <input type="checkbox" checked={fallback} disabled={!!busy || sending}
                onChange={e => allowSearch(e.target.checked)} /> 允许搜索兜底（Tavily）
            </label>}
            <Planned label="深度研究" icon={<Telescope size={16} />} />
            <button
              className="send"
              aria-label="发送"
              disabled={sending || !draft.trim() || loading}
              onClick={() => void send()}
            >
              <ArrowUp size={23} />
            </button>
          </div>
        </div>
        <small className="privacy">
          {localSources ? "已通过启动参数启用本地商品和内容库，仅供测试。" : <>默认联网查证，必要关键词或编号会发往站点及已配置的数据接口{fallback ? "、Tavily" : ""}，模型与查询可能计费。联网回答和来源仅在服务器内存保留 5 分钟。</>}
        </small>
      </section>
      {!sid && !loading && (
        <>
          <div className="samples">
            {examples.map((x) => (
              <button
                key={x.title}
                onClick={() => {
                  setDraft(x.text);
                  input.current?.focus();
                }}
              >
                <x.icon size={19} />
                {x.title}
                <ArrowUpRight size={15} />
              </button>
            ))}
          </div>
          <small className="privacy">
            需求由云端模型处理，请勿输入隐私信息。
          </small>
        </>
      )}
    </main>
  );
}
const root = createRoot(document.getElementById("root")!);
if (location.pathname.startsWith("/admin")) {
  document.title = "PickBuddy · 运行管理";
  import("./admin").then(({ default: Admin }) => root.render(<Admin />));
} else root.render(<App />);
