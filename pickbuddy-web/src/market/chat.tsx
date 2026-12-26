import { OfferCard } from "./discovery";
import { DecisionActions } from "./decisions";
import { approveModel, ModelList } from "./models";
import { useState, useEffect, useRef } from "react";
import { Sparkles, Plus } from "lucide-react";
import {
  Row,
  Card,
  api,
  act,
  Form,
  go,
  isAdmin,
  useMe,
  useData,
  Head,
  refresh,
  flash,
  Link,
  key,
  yuan,
} from "./shared";

export function Chat({ id, params }: { id: string; params: URLSearchParams }) {
  const me = useMe(),
    [q, filter] = useState(""),
    [skip, ignore] = useState(false);
  const options = useData<Row>(me.consent ? "/api/ai/profiles" : "", {});
  const balance = useData<Row>(me.online ? "/api/credits" : "", {});
  const sessions = useData("/sessions?q=" + encodeURIComponent(q));
  const path = id ? "/sessions/" + id : "";
  const rows = useData(path ? path + "/messages" : "");
  const session = useData<Row>(path, {});
  const [selected, pick] = useState("");
  const model = id
    ? session.model_ref
    : selected ||
      (options.confirmed || options.model !== "system" ? options.model : "");
  const last = rows.at(-1),
    running = last && ["Running", "Pending"].includes(last.state);
  const sent = useRef(false);
  const text = params.get("text") || "";
  useEffect(() => {
    if (!running) return;
    const s = new EventSource("/runs/" + last.id + "/events");
    s.onmessage = (e) => {
      refresh();
      if (!["Running", "Pending"].includes(JSON.parse(e.data).state)) s.close();
    };
    const t = setInterval(refresh, 2000);
    return () => {
      s.close();
      clearInterval(t);
    };
  }, [running, last?.id]);
  async function send(v: string, kind = "message") {
    if (!options.labels?.[model]) {
      throw new Error("请先选择可用模型，或在个人中心添加 API Key");
    }
    const sid =
      id || (await api("/sessions", { model, confirm: true })).session_id;
    await api("/sessions/" + sid + "/messages", {
      request_id: key(),
      model,
      selection: session.selection ?? 0,
      kind,
      text: v,
      version: session.version ?? last?.version ?? 0,
      target: session.current_run || last?.id,
      ignore_memory: skip,
      article: params.get("article")
        ? {
            id: Number(params.get("article")),
            version: Number(params.get("edition")),
          }
        : ["reply", "skip", "regenerate"].includes(kind)
          ? last?.params?.article
          : undefined,
      listingId:
        Number(params.get("item")) ||
        (kind === "regenerate" ? last?.params?.listingId : 0),
    });
    ignore(false);
    go("ask/" + sid);
    refresh();
  }
  useEffect(() => {
    if (!me.online && !sent.current && text && !id && me.consent && options.labels?.[model]) {
      sent.current = true;
      send(text).catch((e) => flash(e.message));
    }
  }, [me.consent, model, !!options.labels]);
  return (
    <div className="split">
      <aside>
        <a className="button primary" href="#ask">
          <Plus size={16} />
          发起选购
        </a>
        <input
          placeholder="查找对话"
          value={q}
          onChange={(e) => filter(e.target.value)}
        />
        {sessions.map((x) => (
          <a
            key={x.id}
            href={"#ask/" + x.id}
            className={x.id === id ? "chosen" : ""}
          >
            {x.title}
          </a>
        ))}
      </aside>
      <div className="chat">
        <Head title="选购助手" sub={me.online ? "外部商品 · 站内口碑 · 按需核对专业资料" : "只读站内商品和已授权资料 · 交易需你确认"}>
          {id && (
            <div className="row">
              <button
                onClick={() => {
                  let title = prompt("对话名称");
                  if (title)
                    act(path, { title, version: session.version }, "PATCH");
                }}
              >
                重命名
              </button>
              <button
                onClick={() =>
                  confirm(
                    "删除对话、关联记忆、方案、决定、评价、纠错及相关通知？已购物品和私人笔记将保留。",
                  ) && act(path, {}, "DELETE", "已删除", "ask")
                }
              >
                删除
              </button>
            </div>
          )}
        </Head>
        {me.online && (
          <p>
            {(balance.unlimited ?? isAdmin(me.kind)) ? (
              <a href="#credits">决策额度不限次数</a>
            ) : (
              <>每次完整决策使用 1 次额度，澄清不重复计次。<a href="#credits">可用 {balance.available ?? "…"} 次 · 购买额度</a></>
            )}
          </p>
        )}
        {!me.consent ? (
          <div className="panel">
            <p>
              开启后，助手可使用本次需求和近期对话。联网模式会向商品检索服务和专业搜索服务提交检索词。可在个人中心撤回。
            </p>
            <button
              className="primary"
              onClick={() => act("/api/me/consent", { accepted: true }, "PUT")}
            >
              开启选购研究
            </button>
          </div>
        ) : (
          <>
            <div className="row">
              <ModelList
                options={options}
                value={model || ""}
                disabled={running || (!!id && !session.id)}
                change={async (ref) => {
                  if (!approveModel(ref, options.labels[ref])) return;
                  if (!id) {
                    pick(ref);
                    return;
                  }
                  await act(
                    path + "/model-profile",
                    {
                      model: ref,
                      confirm: true,
                      version: session.version,
                      selection: session.selection,
                    },
                    "PUT",
                    "已切换选购模型",
                  );
                }}
              />
              <Link to="me/models">模型设置</Link>
            </div>
            {!rows.length && (
              <div className="blank">
                <Sparkles />
                <h2>从一个具体的购买问题开始</h2>
                {!model && options.labels && (
                  <p>
                    先选择本次选购使用的模型，或前往「模型设置」添加个人 API
                    Key。
                  </p>
                )}
                {options.memory && options.automatic === undefined && (
                  <div className="panel">
                    <p>
                      允许助手从今后的对话中整理你的长期偏好和使用经历吗？可随时在个人中心查看、修改或关闭。
                    </p>
                    {[true, false].map((automatic) => (
                      <button
                        key={String(automatic)}
                        onClick={() =>
                          act("/api/ai/profiles", {
                            action: "save",
                            model: options.model,
                            memory: true,
                            automatic,
                          })
                        }
                      >
                        {automatic ? "开启自动记忆" : "暂不开启"}
                      </button>
                    ))}
                  </div>
                )}
                <button
                  disabled={!options.labels?.[model]}
                  onClick={() => send("50 元内适合通勤读的科幻小说")}
                >
                  50 元内有什么科幻小说？
                </button>
                <button
                  disabled={!options.labels?.[model]}
                  onClick={() => send("200 元以内双人冬被 200×230")}
                >
                  双人冬被怎么挑？
                </button>
                <button
                  disabled={!options.labels?.[model]}
                  onClick={() => send("预算 800 元，地铁通勤想买降噪耳机")}
                >
                  800 元内的降噪耳机怎么选？
                </button>
              </div>
            )}
            {rows.map((r, i) => (
              <div key={r.id}>
                <div className="bubble">{r.question}</div>
                <div className="panel answer">
                  <small>
                    PickBuddy ·{" "}
                    {r.answer?.engine ||
                      (
                        {
                          WaitingUser: "等待补充",
                          Cancelled: "已停止",
                          Failed: "执行中断",
                          Pending: "排队中",
                          Running: "正在核对价格与依据",
                        } as Row
                      )[r.state] ||
                      "选购记录"}
                  </small>
                  {!!r.answer?.model_usage?.calls?.length && (
                    <details>
                      <summary>
                        模型调用 {r.answer.model_usage.calls.length} 次 ·{" "}
                        {r.answer.model_usage.estimated ? "含估算 " : ""}
                        {r.answer.model_usage.tokens ??
                          (r.answer.model_usage.known_tokens != null
                            ? "已知 " + r.answer.model_usage.known_tokens
                            : "用量未知")}{" "}
                        tokens
                      </summary>
                      {Object.entries<Row>(r.answer.model_usage.roles).map(
                        ([role, usage]) => (
                          <p key={role}>
                            {role} · 输入 {usage.input_tokens ?? "—"} · 输出{" "}
                            {usage.output_tokens ?? "—"} · 工具{" "}
                            {r.answer.tool_usage?.[role]?.used || 0} 次
                          </p>
                        ),
                      )}
                      {r.answer.model_usage.calls.map((c: Row, i: number) => (
                        <p key={i}>
                          第 {i + 1} 次 · {c.role} · {c.model} · 第 {c.batch} 批
                          · 尝试 {c.attempt} ·{" "}
                          {c.estimated
                            ? "估算"
                            : c.tokens == null
                              ? "用量未知"
                              : "实报"}{" "}
                          {c.input_tokens ?? "—"} / {c.output_tokens ?? "—"} ·{" "}
                          {c.cost == null ? "费用未知" : "预估 ¥" + c.cost}
                        </p>
                      ))}
                      <small>
                        配置版本 {r.answer.revision} ·{" "}
                        {r.answer.model_usage.cost == null
                          ? "费用不完整，已知部分 " +
                            (r.answer.model_usage.known_cost ?? "—")
                          : "预估费用 " + r.answer.model_usage.cost}
                      </small>
                    </details>
                  )}
                  {r.answer?.usedMemory && (
                    <Link to="me/memory">
                      {" "}
                      · 已参考 {r.answer.memoryCount} 条记忆
                    </Link>
                  )}
                  {r.answer?.hasSummary && <small> · 已使用早期对话摘要</small>}
                  <p className="prose">{r.answer?.text}</p>
                  {r.answer?.products?.length > 0 && (
                    <>
                      <div className="grid three">
                        {r.answer.products.map((p: Row) => (
                          p.url ? <OfferCard p={p} key={p.id}/> : <Card p={p} key={p.id} />
                        ))}
                      </div>
                      {!r.answer.products[0]?.url && <details>
                        <summary>到手价明细</summary>
                        {r.answer.products.map((p: Row) => (
                          <p key={p.id}>
                            {p.model} · 标价 {yuan(p.price)} + 运费{" "}
                            {yuan(p.freight)} − 券 {yuan(p.discount)} ={" "}
                            {yuan(p.total)}
                          </p>
                        ))}
                      </details>}
                    </>
                  )}
                  {r.answer?.sources?.map((s: Row, j: number) => (
                    s.url ? <p key={j}><a href={s.url} target="_blank" rel="noopener noreferrer">[{j+1}] {s.title}</a> · {s.relation}</p> :
                    <div key={j}>
                      <Link to={"post/" + s.postId}>
                        [{j + 1}] {s.title}
                      </Link>
                      <details>
                        <summary>核对原文</summary>
                        <p className="prose">{s.excerpt}</p>
                        <small>
                          {s.relation} · 版本 {s.version} · 原文位置 {s.offset}{" "}
                          · {s.method}
                        </small>
                      </details>
                    </div>
                  ))}
                  {r.state === "Completed" && r.answer && (
                    <DecisionActions run={r} />
                  )}
                  {r.state === "Completed" &&
                    !running &&
                    last?.state !== "WaitingUser" &&
                    (r.id === session.current_run ? (
                      <small>当前回答</small>
                    ) : (
                      <button
                        onClick={() =>
                          act(
                            path + "/answer",
                            { rid: r.id, version: session.version },
                            "POST",
                            "已设为当前回答",
                          )
                        }
                      >
                        切换到这版回答
                      </button>
                    ))}
                  {i === rows.length - 1 && (
                    <div className="row actions">
                      {running ? (
                        <button
                          onClick={() =>
                            act("/runs/" + r.id + "/cancel", {
                              version: r.version,
                            })
                          }
                        >
                          停止
                        </button>
                      ) : (
                        <>
                          {r.state === "WaitingUser" && (
                            <>
                              <button onClick={() => send("", "skip")}>
                                跳过澄清
                              </button>
                              <button
                                onClick={() =>
                                  act("/runs/" + r.id + "/cancel", {
                                    version: r.version,
                                  })
                                }
                              >
                                停止澄清
                              </button>
                            </>
                          )}
                          {!r.answer?.memoryAction && (
                            <button
                              disabled={!options.labels?.[model]}
                              onClick={() => send("", "regenerate")}
                            >
                              重新研究
                            </button>
                          )}
                          <button
                            onClick={() => {
                              const v = prompt(
                                "修改需求",
                                rows.find((x) => x.id === session.current_run)
                                  ?.question || r.question,
                              );
                              if (v) send(v, "edit");
                            }}
                          >
                            编辑问题
                          </button>
                        </>
                      )}
                    </div>
                  )}
                </div>
              </div>
            ))}
            <div className="composer">
              <Form
                submit={running ? "替换需求" : "发送"}
                cls="row"
                run={(v) =>
                  send(
                    v.text,
                    running
                      ? "replace"
                      : last?.state === "WaitingUser"
                        ? "reply"
                        : "message",
                  )
                }
              >
                <input
                  name="text"
                  defaultValue={!id ? text : ""}
                  required
                  maxLength={1500}
                  placeholder="输入问题，或说「记住我喜欢轻量头戴耳机」"
                />
              </Form>
              <label className="row">
                <input
                  type="checkbox"
                  checked={skip}
                  onChange={() => ignore(!skip)}
                />{" "}
                本次忽略偏好记忆
              </label>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
