import { HotProducts } from "./discovery";
import { Purchase, Saved } from "./decisions";
import { Models } from "./models";
import { Memory } from "./memory";
import { useState } from "react";
import {
  Row,
  useData,
  Form,
  Fields,
  Head,
  Blank,
  act,
  api,
  go,
  refresh,
  useMe,
  RoleBadge,
  isAdmin,
  Toggle,
  Link,
  useCategories,
  date,
  yuan,
  Art,
} from "./shared";
import { label } from "./commerce";

export function Community() {
  const me = useMe();
  const { cats } = useCategories();
  const [cat, set] = useState(""),
    [sort, change] = useState("latest"),
    [q, query] = useState(""),
    [cursor, page] = useState<number[]>([]);
  const rows = useData(
    "/api/community/feed?" +
      new URLSearchParams({
        q,
        author: new URLSearchParams(location.hash.split("?")[1]).get("author") || "0",
        category: cat,
        sort,
        before: String(cursor.at(-1) || 0),
      }),
  );
  return (
    <>
      <Head title="选购社区" sub="分享你的选择过程，也看看别人的使用经验。">
        <a href="#write" className="button primary">
          写一篇笔记
        </a>
      </Head>
      {me.online && <HotProducts/>}
      <div className="row between filters">
        <div className="tabs categories community-categories">
          {["", ...cats].map((x) => (
            <button
              className={cat === x ? "chosen" : ""}
              key={x}
              onClick={() => {
                set(x);
                page([]);
              }}
            >
              {x || "全部"}
            </button>
          ))}
        </div>
        <div className="row">
          <input
            placeholder="搜索笔记"
            value={q}
            onChange={(e) => {
              query(e.target.value);
              page([]);
            }}
          />
          <select
            onChange={(e) => {
              change(e.target.value);
              page([]);
            }}
          >
            <option value="latest">最新发布</option>
            <option value="hot">近期热门</option>
            <option value="following">我的关注</option>
          </select>
        </div>
      </div>
      <div className="grid three">
        {rows.map((p) => (
          <a href={"#post/" + p.id} className="panel story" key={p.id}>
            <small>
              {p.nickname} <RoleBadge kind={p.author_role} /> · {p.verified ? "购后评价" : p.relation}
            </small>
            <h3>{p.title}</h3>
            <p>{p.body}</p>
            <small>
              {p.category}　{p.likes} 喜欢 · {p.comments} 评论
            </small>
          </a>
        ))}
      </div>
      {!rows.length && <Blank>暂无相关笔记</Blank>}
      <div className="center">
        <button disabled={!cursor.length} onClick={() => page(cursor.slice(0, -1))}>
          上一页
        </button>
        <button disabled={rows.length < 30} onClick={() => page([...cursor, rows.at(-1)!.id])}>
          下一页
        </button>
      </div>
    </>
  );
}
export function Post({ id }: { id: string }) {
  const p = useData<Row>("/api/community/posts/" + id, {}),
    me = useMe();
  if (!p.id) return <Blank>笔记暂不可用</Blank>;
  return (
    <article className="narrow panel">
      <small>
        {p.verified ? "购后评价 · " + label(p.order_state) : p.relation} · {date(p.created_at)}
      </small>
      <h2>{p.title}</h2>
      <div className="row">
        <b>{p.nickname}</b><RoleBadge kind={p.author_role} />
        <Toggle type="author" label="关注作者" id={p.uid} />
      </div>
      <p className="prose">{p.body}</p>
      {p.listing_id && !me.online && (
        <div className="line">
          <Link to={"item/" + p.listing_id}>
            {p.brand} {p.model} · {p.spec}
          </Link>
          <Link to={"ask?item=" + p.listing_id + "&text=" + encodeURIComponent("帮我研究 " + p.model)}>
            研究这款商品
          </Link>
        </div>
      )}
      <div className="row actions">
        <Toggle type="like" label="喜欢" id={p.id} />
        <Toggle type="save" label="保存笔记" id={p.id} />
        {p.granted && (
          <Link
            to={
              "ask?article=" +
              p.id +
              "&edition=" +
              p.version +
              "&text=" +
              encodeURIComponent(
                "请结合这篇笔记分析" + (p.model || p.category || "文中的选购建议") + "的适用条件和局限",
              )
            }
          >
            让助手参考这篇笔记
          </Link>
        )}
        <button
          onClick={() => {
            const detail = prompt("举报原因");
            if (detail) act("/api/me/tickets", { kind: "内容举报", ref: id, detail });
          }}
        >
          举报
        </button>
        {isAdmin(me.kind) && (
          <button
            onClick={() => {
              const reason = prompt("屏蔽原因");
              if (reason)
                act(
                  "/api/admin/posts/" + id + "/review",
                  { version: p.version, approve: false, reason },
                  "POST",
                  "已处理",
                  "community",
                );
            }}
          >
            屏蔽
          </button>
        )}
      </div>
      <h3>讨论 · {p.comments}</h3>
      {p.replies.map((x: Row) => (
        <p key={x.id}>
          <b>{x.nickname}</b> <RoleBadge kind={x.author_role} />　{x.body}
        </p>
      ))}
      <Form cls="row" run={(v) => act("/api/community/posts/" + id + "/comments", v)} submit="发布评论">
        <input name="body" maxLength={1000} placeholder="说说你的想法" required />
      </Form>
    </article>
  );
}
export function Write({ id, params }: { id: string; params: URLSearchParams }) {
  const me = useMe();
  const rows = useData(id ? "/api/community/mine" : ""),
    p = rows.find((x) => x.id === +id);
  const order = params.get("order"),
    item = params.get("item");
  if (id && !p) return <Blank>读取笔记中</Blank>;
  return (
    <div className="panel narrow">
      <Head
        title={order ? "购后评价" : "写一篇选购笔记"}
        sub="请说明与商家的关系。文章发布后，须单独授权才会进入知识审核。"
      />
      <Form
        submit="提交"
        run={(v) =>
          order
            ? act(
                "/api/order-lines/" + item + "/reviews",
                { ...v, orderId: order },
                "POST",
                "已提交评价",
                "me/posts",
              )
            : act(
                "/api/community/posts",
                {
                  ...v,
                  listingId: me.online ? p?.listing_id || 0 : +v.listingId,
                  draft: v.status === "draft",
                  id: p?.id,
                  version: p?.version,
                },
                "POST",
                "已保存",
                "me/posts",
              )
        }
      >
        <input name="title" placeholder="标题" defaultValue={p?.title} required />
        <textarea
          name="body"
          rows={12}
          placeholder="你为什么考虑它？有哪些比较和使用心得？"
          defaultValue={p?.body}
          required
        />
        {!order && (
          <>
            {!me.online && <label>
              关联商品编号（选填）
              <input type="number" name="listingId" defaultValue={p?.listing_id || item || ""} />
            </label>}
            <select name="relation" defaultValue={p?.relation}>
              <option>无利益关系</option>
              <option>自费购入</option>
              <option>商家提供</option>
              <option>品牌合作</option>
            </select>
            <select name="status">
              <option value="publish">公开发布</option>
              <option value="draft">存为草稿</option>
            </select>
          </>
        )}
      </Form>
    </div>
  );
}
export function Login({ admin = false }: { admin?: boolean }) {
  const [mode, set] = useState("login");
  return (
    <div className="panel login">
      <Head
        title={admin ? "平台管理登录" : mode === "login" ? "登录 PickBuddy" : mode === "register" ? "创建账号" : "重置密码"}
        sub={admin ? "仅限管理员和超级管理员" : undefined}
      />
      <Form
        key={mode}
        submit={mode === "login" ? "登录" : mode === "register" ? "注册并登录" : "恢复访问"}
        run={async (v) => {
          const result = await api("/api/auth/" + (admin ? "admin-login" : mode), { ...v, consent: v.consent === "on" });
          if (result.recovery) alert("请单独保存一次性恢复码，重置密码时需要它。\n" + result.recovery);
          if (mode === "recover") {
            set("login");
            return;
          }
          const dest = admin ? location.hash : sessionStorage.next || "#home";
          delete sessionStorage.next;
          location.replace(dest);
          refresh();
        }}
      >
        <Fields
          items={
            {
              username: "用户名",
              ...(mode === "recover"
                ? { recovery: "恢复码", newPassword: "新密码" }
                : { password: "密码（至少 8 位）" }),
              ...(mode === "register" ? { nickname: "昵称" } : {}),
            } as Record<string, string>
          }
        />
        {mode === "register" && (
          <label className="row">
            <input name="consent" type="checkbox" />
            允许助手使用对话进行选购研究，联网模式会向商品检索服务和专业搜索服务提交检索词
          </label>
        )}
      </Form>
      {admin ? <a href="#home">返回首页</a> : <div className="row actions">
        {Object.entries({ login: "返回登录", register: "注册账号", recover: "忘记密码" })
          .filter(([k]) => k !== mode)
          .map(([k, v]) => (
            <button key={k} onClick={() => set(k)}>
              {v}
            </button>
          ))}
      </div>}
    </div>
  );
}
const tabs: Row = {
  profile: "个人设置",
  coupons: "我的券包",
  tracking: "价格追踪",
  notices: "消息通知",
  posts: "我的文章",
  reactions: "收藏与关注",
  personal: "选购方案与物品",
  models: "模型设置",
  memory: "助手记忆",
  tickets: "反馈与工单",
};
export function Account({ tab = "profile" }: { tab?: string }) {
  const me = useMe();
  const url =
    (
      {
        profile: "",
        posts: "/api/community/mine",
        memory: "",
        models: "",
        personal: "/api/personal",
      } as Row
    )[tab] ?? "/api/me/" + tab;
  const data = useData(url);
  const rows = tab === "coupons" ? data.filter(c => (c.category === "AI决策套餐") === !!me.online)
    : tab === "reactions" && me.online ? data.filter(x => !["favorite", "shop"].includes(x.kind)) : data;
  return (
    <div className="split">
      <aside>
        {Object.entries(tabs).filter(([k]) => !me.online || k !== "tracking").map(([k, v]) => (
          <a href={"#me/" + k} className={tab === k ? "chosen" : ""} key={k}>
            {v}
          </a>
        ))}
        {me.online ? <a href="#credits">决策额度与订单</a> : <a href="#merchant">商家工作台</a>}
        {isAdmin(me.kind) && <a href="#admin">平台管理</a>}
      </aside>
      <div>
        <Head title={tabs[tab]} sub={me.nickname + " · 用户编号 " + me.id}>
          <RoleBadge kind={me.kind} />
        </Head>
        {tab === "profile" && (
          <div className="panel">
            <Form cls="row" submit="修改昵称" run={(v) => act("/api/me", v, "PATCH")}>
              <input name="nickname" defaultValue={me.nickname} required />
            </Form>
            <p>选购研究授权 · {me.consent ? "已开启" : "未开启"}</p>
            <button
              onClick={() => {
                if (
                  !me.consent ||
                  confirm("撤回将停止研究并异步清除助手偏好、个人模型配置、API Key 和轨迹。")
                )
                  act("/api/me/consent", { accepted: !me.consent }, "PUT");
              }}
            >
              {me.consent ? "撤回授权" : "开启授权"}
            </button>
            <details>
              <summary>修改密码</summary>
              <Form
                run={async (v) => {
                  const r = await api("/api/auth/password", v);
                  alert("新恢复码 " + r.recovery);
                  location.replace("#login");
                  refresh();
                }}
              >
                <Fields items={{ password: "当前密码", newPassword: "新密码" }} />
              </Form>
            </details>
            <button
              onClick={() => {
                sessionStorage.clear();
                act("/api/auth/logout", {}, "POST", "已退出登录", "home");
              }}
            >
              退出登录
            </button>
          </div>
        )}
        {tab === "models" && <Models />}
        {tab === "memory" && <Memory />}
        {tab === "tickets" && (
          <Form cls="panel" submit="提交工单" run={(v) => act(url, v)}>
            <select name="kind">
              <option>售后咨询</option>
              <option>活动问题</option>
              <option>建议反馈</option>
              <option>隐私查阅</option>
              <option>隐私更正</option>
              <option>隐私删除</option>
            </select>
            <input name="ref" placeholder="关联单号（选填）" />
            <textarea name="detail" placeholder="请描述问题" required />
          </Form>
        )}
        {tab === "personal" && (
          <>
            <Purchase />
            <Form cls="row" run={(v) => act(url, { kind: "决定", ...v })}>
              <input name="body" required placeholder="记录选购决定或原因" />
            </Form>
          </>
        )}
        {tab === "notices" && <button onClick={() => act(url + "/read")}>全部已读</button>}
        {tab === "coupons" && <Link to="offers">前往领券中心</Link>}
        {url && !rows.length && <Blank>暂无记录</Blank>}
        {rows.map((x, i) => (
          <div key={i} className="panel">
            <b>{x.title || x.model || x.kind}</b> {x.state && label(x.state)}
            <p className="prose">{x.body || x.detail}</p>
            {x.answer && <p className="prose">回复 · {x.answer}</p>}
            {tab === "tickets" && (
              <div className="row">
                <button
                  onClick={() => {
                    const detail = prompt("修改内容后将重新处理", x.detail);
                    if (detail) act(url + "/" + x.id, { action: "edit", version: x.version, detail });
                  }}
                >
                  修改
                </button>
                {x.state === "ANSWERED" && (
                  <button
                    onClick={() => {
                      const detail = prompt("申诉理由");
                      if (detail) act(url + "/" + x.id, { action: "appeal", version: x.version, detail });
                    }}
                  >
                    申诉
                  </button>
                )}
                <button
                  onClick={() =>
                    confirm("撤回后关联记录和通知将删除。") &&
                    act(url + "/" + x.id, { action: "withdraw", version: x.version })
                  }
                >
                  撤回工单
                </button>
              </div>
            )}
            {tab === "tracking" && (
              <div className="row">
                <Link to={"item/" + x.listing_id}>
                  {x.signal_name} · {x.target ? yuan(x.target) : x.keyword || x.scope_name} · {x.last_result}
                </Link>
                {x.state === "ACTIVE" && (
                  <button
                    onClick={() =>
                      act(
                        url + "/" + x.id,
                        { state: "ADVANCE", seconds: x.period_seconds },
                        "PATCH",
                        "已推进一个检查周期",
                      )
                    }
                  >
                    模拟下一轮
                  </button>
                )}
                {x.state !== "STOPPED" &&
                  [x.state === "ACTIVE" ? "PAUSED" : "ACTIVE", "STOPPED"].map((state) => (
                    <button key={state} onClick={() => act(url + "/" + x.id, { state }, "PATCH")}>
                      {state === "PAUSED" ? "暂停" : state === "ACTIVE" ? "恢复" : "停止"}
                    </button>
                  ))}
              </div>
            )}
            {tab === "posts" && (
              <div className="row">
                {x.kind === "ARTICLE" && x.state !== "BLOCKED" && <Link to={"write/" + x.id}>编辑</Link>}
                {x.state === "PUBLISHED" && (
                  <>
                    <Link to={"post/" + x.id}>查看</Link>
                    {[x.granted ? "revoke" : "grant", "withdraw"].map((k) => (
                      <button
                        key={k}
                        onClick={() => act("/api/community/posts/" + x.id + "/" + k, { version: x.version })}
                      >
                        {k === "grant" ? "允许用于选购知识" : k === "revoke" ? "撤销知识授权" : "撤回文章"}
                      </button>
                    ))}
                  </>
                )}
              </div>
            )}
            {tab === "reactions" && (
              <div className="row">
                <Link
                  to={
                    (
                      {
                        favorite: "item/",
                        shop: "shop/",
                        author: "community?author=",
                        like: "post/",
                        save: "post/",
                      } as Row
                    )[x.kind] + x.target
                  }
                >
                  查看 #{x.target}
                </Link>
                <Toggle type={x.kind} id={x.target} label="关注 / 收藏" />
              </div>
            )}
            {tab === "personal" && <Saved row={x} />}
          </div>
        ))}
      </div>
    </div>
  );
}
