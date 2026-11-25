import { ShareKnowledge } from "./share";
import {
  createContext,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import {
  ArrowLeft,
  ArrowUpRight,
  Bell,
  Bookmark,
  Check,
  Clock3,
  Heart,
  MessageCircle,
  PenLine,
  Search,
  Share2,
  ShoppingBag,
} from "lucide-react";
import { Modal, request } from "./account";

const base = "/api/community/";
const types = ["决策分享", "购物攻略", "商品推荐"];
const empty = {
  type: types[1],
  title: "",
  body: "",
  source: "个人体验",
  citation: "",
  relation: "无商业合作",
};
type Content = typeof empty & { photo?: string };
type Ref = { id: string; version: number };
export type Article = Ref & { title: string };
type Entry = Ref & {
  author: string;
  content: Content;
  published_at: string;
  mine: boolean;
};
type Post = Entry & {
  liked: boolean;
  saved: boolean;
  likes: number;
  comments: number;
  example: boolean;
  replies: Entry[];
};
type Owned = Ref & {
  status: string;
  content: Content;
  parent_id?: string;
  reason: string;
  appeal?: string;
};
type Source = Ref & { title: string; comparison: string; conclusion: string };
type EditorState = { mid?: string; item?: Owned };
function ref({ id, version }: Ref) {
  return { id, version };
}
const Space = createContext<{
  open: (id: string | null) => void;
  write: (options?: EditorState) => void;
  login: () => void;
  nickname?: string;
  refresh: number;
  mutate: (path: string, body: object, done?: () => void) => Promise<void>;
  confirm: (item: Ref, kind: "report" | "appeal" | "withdraw") => void;
  busy: boolean;
}>(null!);

function useData<T>(path: string): { data?: T; error?: string } {
  const { refresh } = useContext(Space);
  const [result, set] = useState<{ path: string; data?: T; error?: string }>();
  useEffect(() => {
    if (!path) return;
    let live = true;
    request<T>(base + path)
      .then((data) => {
        if (live) set({ path, data });
      })
      .catch((e) => {
        if (live) set({ path, error: e.message });
      });
    return () => {
      live = false;
    };
  }, [path, refresh]);
  return result?.path === path ? result : {};
}

export function CommunityProvider({
  nickname,
  open,
  children,
  login,
}: {
  nickname?: string;
  open: (id: string | null) => void;
  children: ReactNode;
  login: () => void;
}) {
  const [editor, edit] = useState<EditorState>();
  const [dialog, show] = useState<{
    target: Ref;
    kind: "report" | "appeal" | "withdraw";
  }>();
  const [notice, say] = useState("");
  const [busy, block] = useState(false);
  const [refresh, tick] = useState(0);
  useEffect(() => {
    if (notice) {
      const id = setTimeout(() => say(""), 3500);
      return () => clearTimeout(id);
    }
  }, [notice]);
  async function mutate(path: string, body: object, done?: () => void) {
    if (!nickname) return login();
    if (busy) return;
    block(true);
    say("");
    try {
      await request(base + path, body);
      tick((n) => n + 1);
      done?.();
    } catch (e) {
      say((e as Error).message);
    } finally {
      block(false);
    }
  }
  const write = (options: EditorState = {}) =>
    nickname ? edit(options) : login();
  const confirm = (target: Ref, kind: "report" | "appeal" | "withdraw") =>
    nickname ? show({ target, kind }) : login();
  return (
    <Space.Provider
      value={{ open, write, nickname, refresh, mutate, confirm, busy, login }}
    >
      {children}
      {editor && (
        <Editor
          {...editor}
          notice={notice}
          close={() => edit(undefined)}
          finish={(id) => {
            edit(undefined);
            if (id) open(id);
            else say("草稿已保存，可在个人中心继续编辑");
          }}
        />
      )}
      {dialog && (
        <Modal
          title={
            { withdraw: "确认撤回", report: "举报内容", appeal: "提交申诉" }[
              dialog.kind
            ]
          }
          close={() => show(undefined)}
        >
          <form
            className="share-form"
            onSubmit={(e) => {
              e.preventDefault();
              const withdraw = dialog.kind === "withdraw";
              const reason = new FormData(e.currentTarget).get("reason");
              mutate(
                withdraw ? "withdraw" : "cases",
                withdraw
                  ? ref(dialog.target)
                  : { ...ref(dialog.target), kind: dialog.kind, reason },
                () => {
                  show(undefined);
                  say(withdraw ? "已撤回" : "已提交审核");
                },
              );
            }}
          >
            {dialog.kind === "withdraw" ? (
              <p>撤回后无法恢复，原选购记录不受影响。</p>
            ) : (
              <label>
                说明理由
                <textarea name="reason" required maxLength={500} rows={4} />
              </label>
            )}
            {notice && <small role="alert">{notice}</small>}
            <button disabled={busy} className="major">
              {dialog.kind === "withdraw" ? "确认撤回" : "提交"}
            </button>
          </form>
        </Modal>
      )}
      {notice && !dialog && !editor && (
        <div className="share-notice" role="status">
          {notice}
        </div>
      )}
    </Space.Provider>
  );
}

function Disclosure({ content: c }: { content: Content }) {
  return (
    <small>
      {c.source} · {c.relation}
      {c.citation && (
        <span className="source-link">引用出处 · {c.citation}</span>
      )}
    </small>
  );
}

function Editor({
  item,
  mid,
  close,
  finish,
  notice,
}: EditorState & {
  close: () => void;
  finish: (id?: string) => void;
  notice: string;
}) {
  const { nickname, busy, mutate } = useContext(Space);
  const [id] = useState(() => item?.id || crypto.randomUUID());
  const [draft, set] = useState(
    item?.content || { ...empty, type: mid ? types[0] : types[1] },
  );
  const [preview, view] = useState(false);
  const [selected, select] = useState(mid || "");
  const [imported, mark] = useState(!!item?.content.source.includes("AI 辅助"));
  const { data: sources, error } = useData<Source[]>(
    draft.type === types[0] ? "sources" : "",
  );
  const current = sources?.find((x) => x.id === selected);
  const external = draft.source.includes("外部引用");
  function insert(text: string) {
    mark(true);
    set({
      ...draft,
      body: [draft.body, text].filter(Boolean).join("\n\n"),
      source: external ? "AI 辅助及外部引用" : "AI 辅助",
    });
  }
  function save(status: string) {
    mutate(
      "posts",
      { id, version: item?.version || 0, content: draft, status },
      () => finish(status === "published" ? id : undefined),
    );
  }
  const options = (values: string[]) =>
    values.map((v) => <option key={v}>{v}</option>);
  return (
    <Modal title={preview ? "预览分享" : "写分享"} close={close}>
      {notice && <small role="alert">{notice}</small>}
      {preview ? (
        <div className="share-copy">
          <h3>{draft.title}</h3>
          <small>
            {nickname} · {draft.type}
          </small>
          <p>{draft.body}</p>
          <Disclosure content={draft} />
          <p className="hint">
            请检查以上公开内容，移除个人信息。发布后读者可引用文章进行选购。
          </p>
          <div className="row">
            <button className="minor" onClick={() => view(false)}>
              继续编辑
            </button>
            <button
              className="major"
              disabled={busy}
              onClick={() => save("published")}
            >
              确认发布
            </button>
          </div>
        </div>
      ) : (
        <form
          className="share-form"
          onSubmit={(e) => {
            e.preventDefault();
            view(true);
          }}
        >
          <label>
            分享类型
            <select
              value={draft.type}
              onChange={(e) => set({ ...draft, type: e.target.value })}
            >
              {options(types)}
            </select>
          </label>
          {draft.type === types[0] && (
            <div className="source-picker">
              <label>
                从我的选购中选取片段（可选）
                <select
                  value={selected}
                  onChange={(e) => select(e.target.value)}
                >
                  <option value="">不带入选购内容</option>
                  {sources?.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.title} · 需求版本 {s.version}
                    </option>
                  ))}
                </select>
              </label>
              {current && (
                <div className="share-actions">
                  {current.comparison && (
                    <button
                      className="minor"
                      type="button"
                      onClick={() => insert(current.comparison)}
                    >
                      插入商品对比
                    </button>
                  )}
                  {current.conclusion && (
                    <button
                      className="minor"
                      type="button"
                      onClick={() => insert(current.conclusion)}
                    >
                      插入建议结论
                    </button>
                  )}
                </div>
              )}
              <small>
                {error ||
                  "只有插入正文的片段才会出现在预览中，原会话保持私密。"}
              </small>
            </div>
          )}
          <label>
            标题
            <input
              required
              maxLength={80}
              value={draft.title}
              placeholder="一句话说说你的经验"
              onChange={(e) => set({ ...draft, title: e.target.value })}
            />
          </label>
          <label>
            正文
            <textarea
              required
              rows={6}
              maxLength={8000}
              placeholder="比较了什么？哪些细节影响了你的选择？"
              value={draft.body}
              onChange={(e) => set({ ...draft, body: e.target.value })}
            />
          </label>
          <div className="share-fields">
            <label>
              内容来源
              <select
                value={draft.source}
                onChange={(e) =>
                  set({
                    ...draft,
                    source: e.target.value,
                    citation: e.target.value.includes("外部")
                      ? draft.citation
                      : "",
                  })
                }
              >
                {options(
                  imported
                    ? ["AI 辅助", "AI 辅助及外部引用"]
                    : ["个人体验", "AI 辅助", "外部引用", "AI 辅助及外部引用"],
                )}
              </select>
            </label>
            <label>
              利益关系
              <select
                value={draft.relation}
                onChange={(e) => set({ ...draft, relation: e.target.value })}
              >
                {options(["无商业合作", "自费购入", "获赠体验", "付费合作"])}
              </select>
            </label>
          </div>
          {external && (
            <label>
              引用出处
              <input
                required
                value={draft.citation}
                maxLength={400}
                onChange={(e) => set({ ...draft, citation: e.target.value })}
              />
            </label>
          )}
          <div className="row">
            {item?.status !== "published" && (
              <button
                className="minor"
                type="button"
                disabled={busy}
                onClick={() => save("draft")}
              >
                保存草稿
              </button>
            )}
            <button
              className="major"
              disabled={
                busy ||
                !draft.title.trim() ||
                !draft.body.trim() ||
                draft.body.length > 8000 ||
                (external && !draft.citation.trim())
              }
            >
              预览分享
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}

function Byline({ post }: { post: Post }) {
  return (
    <div className="byline">
      <span data-portrait={post.id}>{Array.from(post.author)[0]}</span>
      <b>{post.author}</b> ·{" "}
      {new Date(post.published_at).toLocaleDateString("zh-CN")} ·{" "}
      {post.content.type}
      {post.example && <small>示例</small>}
    </div>
  );
}
function Cover({ post }: { post: Post }) {
  return (
    <span
      role="img"
      aria-label={post.content.photo}
      className="post-cover"
      data-cover={post.id}
    />
  );
}
function Interactions({ post }: { post: Post }) {
  const { busy, mutate, open } = useContext(Space);
  function toggle(kind: string, active: boolean) {
    mutate("reaction", { ...ref(post), kind, active });
  }
  return (
    <>
      <button
        className="keep-post"
        disabled={busy}
        aria-pressed={post.liked}
        onClick={() => toggle("like", !post.liked)}
      >
        <Heart size={16} fill={post.liked ? "currentColor" : "none"} />
        点赞 {post.likes}
      </button>
      <button
        className="keep-post"
        disabled={busy}
        aria-pressed={post.saved}
        onClick={() => toggle("save", !post.saved)}
      >
        <Bookmark size={16} fill={post.saved ? "currentColor" : "none"} />
        {post.saved ? "已收藏" : "收藏"}
      </button>
      {!post.replies && (
        <button className="keep-post" onClick={() => open(post.id)}>
          <MessageCircle size={16} />
          评论 {post.comments}
        </button>
      )}
    </>
  );
}
function Feed({ items }: { items: Post[] }) {
  const { open } = useContext(Space);
  return items.map((p) => (
    <div key={p.id} className="post-row">
      <div>
        <Byline post={p} />
        <button className="post-title" onClick={() => open(p.id)}>
          {p.content.title}
        </button>
        <p>{p.content.body.slice(0, 180)}</p>
        <div className="share-actions">
          <Interactions post={p} />
        </div>
      </div>
      {p.content.photo && (
        <button
          className="post-image"
          aria-label={"阅读" + p.content.title}
          onClick={() => open(p.id)}
        >
          <Cover post={p} />
        </button>
      )}
    </div>
  ));
}
function Reader({
  id,
  analyse,
}: {
  id: string;
  analyse: (article: Article) => void;
}) {
  const { open, nickname, login, confirm, busy, mutate } = useContext(Space);
  const { data: p, error } = useData<Post>("posts/" + encodeURIComponent(id));
  const [comment, set] = useState("");
  const [key, renew] = useState(() => crypto.randomUUID());
  return (
    <main className="community reader">
      <button onClick={() => open(null)}>
        <ArrowLeft size={17} />
        返回社区
      </button>
      {!p ? (
        <p>{error ? "这篇分享暂时无法访问。" : "正在读取分享…"}</p>
      ) : (
        <>
          <h1>{p.content.title}</h1>
          <Byline post={p} />
          {p.content.photo && <Cover post={p} />}
          <p className="draft-label">{p.content.body}</p>
          <Disclosure content={p.content} />
          <div className="article-links">
            <Interactions post={p} />
            {!p.mine && (
              <button onClick={() => confirm(p, "report")}>举报</button>
            )}
            <button
              className="major"
              onClick={() => analyse({ ...ref(p), title: p.content.title })}
            >
              按我的需求分析
              <ArrowUpRight size={16} />
            </button>
          </div>
          <small>仅引用本文，选购条件由你填写。商品资料按当前选购模式查询。</small>
          <section className="discussion">
            <h3>评论 · {p.comments}</h3>
            {nickname ? (
              <form
                className="share-form"
                onSubmit={(e) => {
                  e.preventDefault();
                  mutate(
                    "comments",
                    { ...ref(p), comment_id: key, body: comment },
                    () => {
                      set("");
                      renew(crypto.randomUUID());
                    },
                  );
                }}
              >
                <textarea
                  rows={3}
                  maxLength={500}
                  aria-label="评论内容"
                  value={comment}
                  onChange={(e) => set(e.target.value)}
                  placeholder="说说你的经验或疑问…"
                />
                <button className="minor" disabled={busy || !comment.trim()}>
                  发表评论
                </button>
              </form>
            ) : (
              <button className="minor" onClick={login}>
                登录后评论
              </button>
            )}
            {p.replies.map((c) => (
              <div key={c.id} className="comment-entry">
                <div className="row">
                  <small>
                    {c.author} ·{" "}
                    {new Date(c.published_at).toLocaleString("zh-CN")}
                  </small>
                  <button
                    onClick={() => confirm(c, c.mine ? "withdraw" : "report")}
                  >
                    {c.mine ? "撤回" : "举报"}
                  </button>
                </div>
                <p className="draft-label">{c.content.body}</p>
              </div>
            ))}
          </section>
        </>
      )}
    </main>
  );
}

export function Community({
  post,
  analyse,
}: {
  post: string | null;
  analyse: (article: Article) => void;
}) {
  const { write } = useContext(Space);
  const [type, filter] = useState("全部"),
    [query, search] = useState(""),
    [offset, page] = useState(0);
  const params = new URLSearchParams({
    category: type === "全部" ? "" : type,
    q: query,
    offset: String(offset),
  });
  const { data: items, error } = useData<Post[]>(post ? "" : "posts?" + params);
  if (post) return <Reader key={post} id={post} analyse={analyse} />;
  return (
    <main className="community">
      <div className="community-head">
        <h1>社区</h1>
        <label className="find">
          <Search size={19} />
          <input
            type="search"
            placeholder="搜索社区"
            aria-label="搜索社区"
            value={query}
            maxLength={100}
            onChange={(e) => {
              page(0);
              search(e.target.value);
            }}
          />
        </label>
        <button className="major" onClick={() => write()}>
          <PenLine size={17} />
          写分享
        </button>
      </div>
      <div className="community-types">
        {["全部", ...types].map((t) => (
          <button
            key={t}
            aria-pressed={type === t}
            onClick={() => {
              page(0);
              filter(t);
            }}
          >
            {t}
          </button>
        ))}
      </div>
      {items ? (
        <>
          <Feed items={items} />
          {!items.length && (
            <div className="no-post">
              没有找到相关分享。
              <button
                className="minor"
                onClick={() => {
                  page(0);
                  search("");
                  filter("全部");
                }}
              >
                清空筛选
              </button>
            </div>
          )}
          <div className="share-actions">
            {offset > 0 && (
              <button className="minor" onClick={() => page(offset - 20)}>
                上一页
              </button>
            )}
            {items.length === 20 && (
              <button className="minor" onClick={() => page(offset + 20)}>
                下一页
              </button>
            )}
          </div>
        </>
      ) : (
        <p>{error || "正在读取分享…"}</p>
      )}
    </main>
  );
}

export function SavedPosts() {
  const { open } = useContext(Space);
  const { data, error } = useData<Post[]>("saved");
  return (
    <>
      {data?.length ? (
        <Feed items={data} />
      ) : (
        <p>{error || (data ? "还没有收藏的社区文章。" : "加载中…")}</p>
      )}
      <button className="minor" onClick={() => open(null)}>
        去社区看看
        <ArrowUpRight size={15} />
      </button>
    </>
  );
}
export function MyShares() {
  const { open, write, confirm } = useContext(Space);
  const { data, error } = useData<Owned[]>("mine");
  return (
    <section>
      <div className="row">
        <h3>
          <PenLine size={19} />
          我的分享
        </h3>
        <button className="minor" onClick={() => write()}>
          写分享
        </button>
      </div>
      {error && <p>{error}</p>}
      {data?.length === 0 && (
        <small>草稿、已发布的分享和评论会保存在这里。</small>
      )}
      {data?.map((x) => (
        <div key={x.id} className="comment-entry">
          <small>
            {x.content.type} ·{" "}
            {x.status === "draft"
              ? "草稿"
              : x.status === "removed"
                ? "已下架"
                : "已发布"}
          </small>
          <p className="draft-label">
            {x.content.title || x.content.body.slice(0, 100) || "未命名草稿"}
          </p>
          {x.status === "removed" && (
            <small>
              下架原因 · {x.reason}
              {x.appeal && "　申诉 · " + x.appeal}
            </small>
          )}
          {x.status === "published" && !x.parent_id && <ShareKnowledge post={x} />}
          <div className="share-actions">
            {x.status === "published" && (
              <button
                className="minor"
                onClick={() => open(x.parent_id || x.id)}
              >
                查看原文
              </button>
            )}
            {!x.parent_id && x.status !== "removed" && (
              <button className="minor" onClick={() => write({ item: x })}>
                {x.status === "draft" ? "继续编辑" : "编辑分享"}
              </button>
            )}
            {x.status === "removed" && !x.appeal && (
              <button className="minor" onClick={() => confirm(x, "appeal")}>
                申诉
              </button>
            )}
            <button className="minor" onClick={() => confirm(x, "withdraw")}>
              {x.status === "draft" ? "删除草稿" : "撤回"}
            </button>
          </div>
        </div>
      ))}
    </section>
  );
}
export function ShareDecision({ mid }: { mid: string }) {
  const { write } = useContext(Space);
  return (
    <button onClick={() => write({ mid })}>
      <Share2 />
      分享决策
    </button>
  );
}
export function Tracking() {
  return (
    <section className="tracking">
      <h3>
        <Bell size={18} />
        追踪与提醒 · 规划中
      </h3>
      <p>
        商品追踪　<small>目标到手价、补货和指定规格恢复可购</small>
      </p>
      <p>
        需求追踪　<small>符合预算的新候选、补充实测和口碑变化</small>
      </p>
      <p>
        市场关注　<small>新品发布、同档价格变化和使用风险</small>
      </p>
      <small>
        提醒条件、频率、截止时间和变化记录将在这里管理。当前不会启动追踪或发送通知。
      </small>
    </section>
  );
}
const future = {
  追踪这次需求:
    "有满足条件的新商品或关键实测时，可在「我的关注」查看变化。当前不会创建任务。",
  追踪商品: "可设置目标价、补货提醒、追踪期限与通知频率。当前不会发送提醒。",
  历史价格: "将按同一规格展示价格走势、采样区间和缺失日期。当前仅有模拟报价。",
  去购买: "跳转前将核验价格、库存、规格和商家链接。当前未接入真实交易平台。",
  深度研究: "将围绕复杂选购需求开展多轮查证。当前仍使用标准选购流程。",
};
export function Planned({
  label,
  icon,
}: {
  label: keyof typeof future;
  icon?: ReactNode;
}) {
  const [show, toggle] = useState(false);
  return (
    <>
      <button className="planned" onClick={() => toggle(true)}>
        {icon ??
          (label === "历史价格" ? (
            <Clock3 />
          ) : label === "去购买" ? (
            <ShoppingBag />
          ) : (
            <Bell />
          ))}
        {label}
        <small>规划中</small>
      </button>
      {show && (
        <Modal title={label + " · 规划中"} close={() => toggle(false)}>
          <p>{future[label]}</p>
          <button className="minor" onClick={() => toggle(false)}>
            <Check size={16} />
            知道了
          </button>
        </Modal>
      )}
    </>
  );
}
