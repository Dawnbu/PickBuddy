import { createContext, useContext, useState, type ReactNode } from "react";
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
import { Modal } from "./account";

const types = ["决策分享", "购物攻略", "商品推荐"];
const posts = [
  {
    id: "1",
    author: "晨风",
    date: "1 月 12 日",
    type: types[0],
    title: "通勤耳机试了三副，最后留下了最便宜的",
    photo: "银色头戴耳机",
    relation: "自费购入",
    body: [
      "为了找到一副适合通勤的耳机，我连续试用了三款不同价位的产品，最后却留下了价格最低的那一副。",
      "每天坐四十分钟地铁，出站后经常接电话。第一副隔音很好，戴着眼镜走十分钟就开始压耳朵。第二副最轻，走到路口却得反复跟对方说“你再听一下”。",
      "我带着第三副去同一个路口打了电话，又在回程戴了一路。它的隔音一般，但通话清楚，也不会压眼镜。对我来说，这两件事排在降噪前面。",
    ],
  },
  {
    id: "2",
    author: "林间徒步",
    date: "1 月 9 日",
    type: types[1],
    title: "第一次买徒步包，先量背长再选容量",
    photo: "山路上的徒步包",
    relation: "无商业合作",
    body: [
      "买徒步包时，合适的背长和背负系统跟容量一样重要。我把自己试背时最有用的几个步骤写了下来。",
      "请同伴帮忙量一下从颈后最突出的骨头到两侧髋骨上沿连线的距离，对照品牌自己的尺码表。身高一样，背长可能差不少。",
      "把水、外套和午餐放进去试背。先调腰带，再收紧肩带，走几级台阶看看包底是否来回碰腰。",
    ],
  },
  {
    id: "3",
    author: "禾子",
    date: "1 月 6 日",
    type: types[2],
    title: "这盏台灯，让我的小书桌空出了一半",
    photo: "小书桌上的台灯",
    relation: "自费购入",
    body: [
      "换上这盏台灯后，我的小书桌一下子清爽了很多。它的亮度够用，简洁的设计也更省空间。",
      "我的桌深只有 50 厘米。换成细杆圆底灯之后，底座能塞进显示器边上的空位，摊开一本书也不必先挪灯。买之前可以剪一张和底座一样大的纸，在桌上试摆。",
      "它的灯臂不能拉长。如果桌面很宽，或者需要照亮两块工作区，我会选长臂款。",
    ],
  },
];
type Post = (typeof posts)[number];
const emptyDraft = {
  type: types[1],
  title: "",
  body: "",
  relation: "无商业合作",
};
const Preview = createContext<{
  open: (id: string | null) => void;
  write: (decision?: boolean) => void;
  saved: string[];
  toggle: (id: string) => void;
  draft: string;
}>(null!);

export function CommunityPreview({
  children,
  open,
  nickname,
}: {
  children: ReactNode;
  open: (id: string | null) => void;
  nickname?: string;
}) {
  const [saved, setSaved] = useState<string[]>([]);
  const [draft, setDraft] = useState(emptyDraft);
  const [mode, setMode] = useState<"write" | "preview">();
  function write(decision = false) {
    if (decision) setDraft((d) => ({ ...d, type: types[0] }));
    setMode("write");
  }
  const toggle = (id: string) =>
    setSaved((ids) =>
      ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id],
    );
  return (
    <Preview.Provider
      value={{ open, write, saved, toggle, draft: draft.title || draft.body }}
    >
      {children}
      {mode && (
        <Modal
          title={mode === "preview" ? "预览分享" : "写分享"}
          close={() => setMode(undefined)}
        >
          {mode === "write" ? (
            <form
              className="share-form"
              onSubmit={(e) => {
                e.preventDefault();
                setMode("preview");
              }}
            >
              <small>
                社区预览 · 草稿仅在本页保留，刷新后清空。不会公开任何内容。
              </small>
              <label>
                分享类型
                <select
                  value={draft.type}
                  onChange={(e) => setDraft({ ...draft, type: e.target.value })}
                >
                  {types.map((t) => (
                    <option key={t}>{t}</option>
                  ))}
                </select>
              </label>
              {draft.type === types[0] && (
                <small>
                  关联决策 ·
                  规划中。请手动填写愿意分享的内容，私人对话不会自动带入。
                </small>
              )}
              <label>
                标题
                <input
                  required
                  maxLength={70}
                  placeholder="一句话说说你的经验"
                  value={draft.title}
                  onChange={(e) =>
                    setDraft({ ...draft, title: e.target.value })
                  }
                />
              </label>
              <label>
                正文
                <textarea
                  required
                  rows={5}
                  placeholder="比较了什么？哪些细节影响了你的选择？"
                  value={draft.body}
                  onChange={(e) => setDraft({ ...draft, body: e.target.value })}
                />
              </label>
              <label>
                利益关系
                <select
                  value={draft.relation}
                  onChange={(e) =>
                    setDraft({ ...draft, relation: e.target.value })
                  }
                >
                  {["无商业合作", "自费购入", "获赠体验", "付费合作"].map(
                    (v) => (
                      <option key={v}>{v}</option>
                    ),
                  )}
                </select>
              </label>
              <button
                className="major"
                disabled={!draft.title.trim() || !draft.body.trim()}
              >
                预览分享
              </button>
            </form>
          ) : (
            <div className="share-copy">
              <h3>{draft.title}</h3>
              <small>
                {nickname || "访客"} · {draft.type} · {draft.relation}
              </small>
              <p>{draft.body}</p>
              <div className="row">
                <button className="minor" onClick={() => setMode("write")}>
                  继续编辑
                </button>
                <button disabled>发布 · 规划中</button>
              </div>
            </div>
          )}
        </Modal>
      )}
    </Preview.Provider>
  );
}

function Byline({ post }: { post: Post }) {
  return (
    <div className="byline">
      <span data-portrait={post.id}>{post.author[0]}</span>
      <b>{post.author}</b> · {post.date} · {post.type}
    </div>
  );
}
function Cover({ post }: { post: Post }) {
  return (
    <span
      role="img"
      aria-label={post.photo}
      className="post-cover"
      data-cover={post.id}
    />
  );
}
function Save({ post }: { post: Post }) {
  const { saved, toggle } = useContext(Preview);
  const active = saved.includes(post.id);
  return (
    <button
      className="keep-post"
      aria-pressed={active}
      onClick={() => toggle(post.id)}
    >
      <Bookmark size={17} fill={active ? "currentColor" : "none"} />
      {active ? "已收藏" : "收藏"}
    </button>
  );
}
function Feed({ items }: { items: Post[] }) {
  const { open } = useContext(Preview);
  return items.map((post) => (
    <div key={post.id} className="post-row">
      <div>
        <Byline post={post} />
        <button className="post-title" onClick={() => open(post.id)}>
          {post.title}
        </button>
        <p>{post.body[0]}</p>
        <Save post={post} />
      </div>
      <button
        className="post-image"
        aria-label={"阅读" + post.title}
        onClick={() => open(post.id)}
      >
        <Cover post={post} />
      </button>
    </div>
  ));
}

export function Community({
  post,
  analyse,
}: {
  post: string | null;
  analyse: (title: string) => void;
}) {
  const { open, write } = useContext(Preview);
  const [type, filter] = useState("全部"),
    [query, search] = useState("");
  const current = posts.find((x) => x.id === post);
  const items = posts.filter(
    (p) =>
      (type === "全部" || p.type === type) &&
      [p.title, p.author, ...p.body].join(" ").includes(query.trim()),
  );
  if (current)
    return (
      <main className="community reader">
        <button onClick={() => open(null)}>
          <ArrowLeft size={17} />
          返回社区
        </button>
        <h1>{current.title}</h1>
        <Byline post={current} />
        <Cover post={current} />
        {current.body.map((line) => (
          <p key={line}>{line}</p>
        ))}
        <small>
          示例文章 · 个人体验 · {current.relation} · 收藏仅在本页保留
        </small>
        <div className="article-links">
          <Save post={current} />
          <button disabled>
            <Heart size={16} />
            点赞
          </button>
          <button disabled>
            <MessageCircle size={16} />
            评论 · 规划中
          </button>
          <button className="major" onClick={() => analyse(current.title)}>
            按我的需求分析
            <ArrowUpRight size={16} />
          </button>
        </div>
        <small>
          仅将文章标题带入输入框，由你补充需求。目前支持模拟耳机选购。
        </small>
      </main>
    );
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
            onChange={(e) => search(e.target.value)}
          />
        </label>
        <button className="major" onClick={() => write()}>
          <PenLine size={17} />
          写分享
        </button>
      </div>
      <div className="community-types">
        {["全部", ...types].map((t) => (
          <button key={t} aria-pressed={type === t} onClick={() => filter(t)}>
            {t}
          </button>
        ))}
      </div>
      <small className="preview-note">
        社区预览 · 示例文章，收藏与草稿仅在当前页面保留
      </small>
      <Feed items={items} />
      {!items.length && (
        <div className="no-post">
          没有找到相关分享。
          <button
            className="minor"
            onClick={() => {
              search("");
              filter("全部");
            }}
          >
            清空筛选
          </button>
        </div>
      )}
    </main>
  );
}

export function SavedPosts() {
  const { saved, open } = useContext(Preview);
  return (
    <>
      <small>社区预览 · 刷新后清空</small>
      {saved.length ? (
        <Feed items={posts.filter((p) => saved.includes(p.id))} />
      ) : (
        <p>还没有收藏的社区文章。</p>
      )}
      <button className="minor" onClick={() => open(null)}>
        去社区看看 <ArrowUpRight size={15} />
      </button>
    </>
  );
}
export function MyShares() {
  const { draft, write } = useContext(Preview);
  return (
    <section>
      <div className="row">
        <h3>
          <PenLine size={19} />
          我的分享
        </h3>
        <button className="minor" onClick={() => write()}>
          {draft ? "继续编辑" : "写分享"}
        </button>
      </div>
      {draft && <p className="draft-label">临时草稿 · {draft.slice(0, 70)}</p>}
      <small>发布与撤回 · 规划中。草稿仅在本页保留。</small>
    </section>
  );
}
export function ShareDecision() {
  const { write } = useContext(Preview);
  return (
    <button onClick={() => write(true)}>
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
