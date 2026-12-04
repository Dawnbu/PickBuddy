import { useState, useEffect, useRef } from "react";
import { Sparkles, Plus } from "lucide-react";
import {
  Row,
  Card,
  api,
  act,
  Form,
  go,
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
  const options = useData<Row>(me.consent && !id ? "/api/ai/profiles" : "", {});
  const sessions = useData("/sessions?q=" + encodeURIComponent(q));
  const path = id ? "/sessions/" + id : "";
  const rows = useData(path ? path + "/messages" : "");
  const session = useData<Row>(path, {});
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
    const sid = id || (await api("/sessions", {})).session_id;
    await api("/sessions/" + sid + "/messages", {
      request_id: key(),
      kind,
      text: v,
      version: session.version ?? last?.version ?? 0,
      target: session.current_run || last?.id,
      ignore_memory: skip,
      listingId: Number(params.get("item")) || (kind === "regenerate" ? last?.params?.listingId : 0),
    });
    ignore(false);
    go("ask/" + sid);
    refresh();
  }
  useEffect(() => {
    if (!sent.current && text && !id && me.consent) {
      sent.current = true;
      send(text).catch((e) => flash(e.message));
    }
  }, [me.consent]);
  return (
    <div className="split">
      <aside>
        <a className="button primary" href="#ask">
          <Plus size={16} />
          发起选购
        </a>
        <input placeholder="查找对话" value={q} onChange={(e) => filter(e.target.value)} />
        {sessions.map((x) => (
          <a key={x.id} href={"#ask/" + x.id} className={x.id === id ? "chosen" : ""}>
            {x.title}
          </a>
        ))}
      </aside>
      <div className="chat">
        <Head title="选购助手" sub="只读站内商品和已授权资料 · 交易需你确认">
          {id && (
            <div className="row">
              <button
                onClick={() => {
                  let title = prompt("对话名称");
                  if (title) act(path, { title, version: session.version }, "PATCH");
                }}
              >
                重命名
              </button>
              <button
                onClick={() => confirm("删除对话与关联记忆？") && act(path, {}, "DELETE", "已删除", "ask")}
              >
                删除
              </button>
            </div>
          )}
        </Head>
        {!me.consent ? (
          <div className="panel">
            <p>开启后，助手可使用本次需求、近期对话和券包信息核价。可在个人中心撤回。</p>
            <button className="primary" onClick={() => act("/api/me/consent", { accepted: true }, "PUT")}>
              开启站内研究
            </button>
          </div>
        ) : (
          <>
            {!rows.length && (
              <div className="blank">
                <Sparkles />
                <h2>从一个具体的购买问题开始</h2>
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
                <button onClick={() => send("50 元内适合通勤读的科幻小说")}>50 元内有什么科幻小说？</button>
                <button onClick={() => send("200 元以内双人冬被 200×230")}>双人冬被怎么挑？</button>
                <button onClick={() => send("预算 800 元，地铁通勤想买降噪耳机")}>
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
                  {r.answer?.usedMemory && (
                    <Link to="me/memory"> · 已参考 {r.answer.memoryCount} 条记忆</Link>
                  )}
                  {r.answer?.hasSummary && <small> · 已使用早期对话摘要</small>}
                  <p className="prose">{r.answer?.text}</p>
                  {r.answer?.products?.length > 0 && (
                    <>
                      <div className="grid three">
                        {r.answer.products.map((p: Row) => (
                          <Card p={p} key={p.id} />
                        ))}
                      </div>
                      <details>
                        <summary>到手价明细</summary>
                        {r.answer.products.map((p: Row) => (
                          <p key={p.id}>
                            {p.model} · 标价 {yuan(p.price)} + 运费 {yuan(p.freight)} − 券 {yuan(p.discount)}{" "}
                            = {yuan(p.total)}
                          </p>
                        ))}
                      </details>
                    </>
                  )}
                  {r.answer?.sources?.map((s: Row, j: number) => (
                    <div key={j}>
                      <Link to={"post/" + s.postId}>
                        [{j + 1}] {s.title}
                      </Link>
                    </div>
                  ))}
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
                        <button onClick={() => act("/runs/" + r.id + "/cancel", { version: r.version })}>
                          停止
                        </button>
                      ) : (
                        <>
                          {r.state === "WaitingUser" && (
                            <button onClick={() => send("", "skip")}>跳过澄清</button>
                          )}
                          {!r.answer?.memoryAction && (
                            <button onClick={() => send("", "regenerate")}>重新研究</button>
                          )}
                          <button
                            onClick={() => {
                              const v = prompt(
                                "修改需求",
                                rows.find((x) => x.id === session.current_run)?.question || r.question,
                              );
                              if (v) send(v, "edit");
                            }}
                          >
                            编辑问题
                          </button>
                          {r.answer && (
                            <button
                              onClick={() =>
                                act("/api/personal", {
                                  kind: "选购方案",
                                  body: r.question + "\n" + r.answer.text,
                                })
                              }
                            >
                              保存方案
                            </button>
                          )}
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
                  send(v.text, running ? "replace" : last?.state === "WaitingUser" ? "reply" : "message")
                }
              >
                <input
                  name="text"
                  required
                  maxLength={1500}
                  placeholder="输入问题，或说「记住我喜欢轻量头戴耳机」"
                />
              </Form>
              <label className="row">
                <input type="checkbox" checked={skip} onChange={() => ignore(!skip)} /> 本次忽略偏好记忆
              </label>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
