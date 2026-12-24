import { useContext, useEffect, useState } from "react";
import { Access, api } from "./evaluationAccess";
import { Models, statusName } from "./share";
import "./knowledge.css";

function usePage<T>(url: string) {
  const [data, set] = useState<T>(),
    [error, warn] = useState(""),
    [busy, setBusy] = useState(false);
  const actor = useContext(Access);
  const can = (role: string) =>
    actor.sensitive && (actor.role === "owner" || actor.role === role);
  async function run(action?: () => Promise<unknown>) {
    if (busy) return;
    setBusy(true);
    warn("");
    try {
      await action?.();
      set(await api<T>(url));
    } catch (e) {
      warn(String(e));
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    void run();
  }, [url]);
  const toolbar = (
    <div className="kbline">
      <span>{busy ? "正在读取…" : error || "按当前账号权限展示"}</span>
      <button disabled={busy} onClick={() => run()}>
        刷新
      </button>
    </div>
  );
  return { data, run, can, toolbar, busy };
}

type Doc = {
  id: string;
  version: number;
  state: string;
  title: string;
  spec: string;
  kind: string;
  scene: string;
  job: string;
  error: string;
  chunks: number;
  attempt: number;
};
type List = {
  products: { id: string; name: string; category: string }[];
  items: Doc[];
};
const actions: Record<string, string> = {
  rollback: "回滚到此版本",
  approve: "通过",
  return: "退回",
  publish: "构建并发布",
  withdraw: "下架",
  retry: "重试任务",
};
export function Knowledge() {
  const { data, run, can, toolbar, busy } = usePage<List>(
    "/knowledge/documents",
  );
  const [query, filter] = useState(""),
    [detail, show] = useState(""),
    [results, debug] = useState("");
  const [state, setState] = useState("");
  const products = data?.products || [];
  const items = data?.items || [];
  const name = (id: string) => products.find((p) => p.id === id)?.name || id;
  function change(d: Doc, action: string) {
    const reason = prompt("请填写" + actions[action] + "的原因");
    if (reason)
      void run(async () => {
        await api("/knowledge/documents/" + d.id, {
          version: d.version,
          action,
          reason,
        });
        show("");
        debug("");
      });
  }
  return (
    <div className="kbpage">
      <div className="kbheading">
        <h2>知识库</h2>
        <p>
          已发布 {items.filter((x) => x.state === "live").length} 篇　待审核{" "}
          {items.filter((x) => x.state === "pending").length} 篇　失败任务{" "}
          {items.filter((x) => x.job === "failed").length} 个
        </p>
        <small>
          真实型号 · 父子文档检索 ·{" "}
          BM25 + 向量检索 · RRF 融合
        </small>
        {toolbar}
      </div>
      {can("operator") && (
        <>
          <details>
            <summary>登记已获授权的测评或选购指南</summary>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                const form = e.currentTarget;
                const f = Object.fromEntries(new FormData(form));
                void run(async () => {
                  await api("/knowledge/imports", {
                    ...f,
                    consent: true,
                    revision: Number(f.revision),
                    request_id: crypto.randomUUID(),
                  });
                  form.reset();
                });
              }}
            >
              <Models products={products} />
              <select aria-label="材料类型" name="kind">
                <option>测评</option>
                <option>选购指南</option>
              </select>
              {["标题", "场景", "原文链接", "作者", "商业关系", "授权依据"].map(
                (p, i) => (
                  <input
                    key={p}
                    type={i === 2 ? "url" : "text"}
                    placeholder={p}
                    required
                    name={
                      ["title", "scene", "url", "byline", "relation", "rights"][
                        i
                      ]
                    }
                  />
                ),
              )}
              <label>
                原文发布日期
                <input type="date" required name="published_on" />
              </label>
              <label>
                来源版本
                <input type="number" min={1} name="revision" defaultValue={1} />
              </label>
              <textarea
                name="body"
                required
                rows={6}
                maxLength={8000}
                placeholder="录入对应型号的原文段落，可使用章节标题"
              />
              <label>
                <input type="checkbox" required />{" "}
                已核实可用于展示、云端索引及生成回答
              </label>
              <button disabled={busy}>交由其他审核员复核</button>
            </form>
          </details>
          <details>
            <summary>检索调试</summary>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                const f = new FormData(e.currentTarget);
                debug("");
                void run(async () => {
                  const result = await api("/knowledge/search", {
                    query: f.get("query"),
                    specs: [f.get("spec")],
                  });
                  debug(JSON.stringify(result, null, 2));
                });
              }}
            >
              <Models products={products} />
              <input
                name="query"
                required
                maxLength={150}
                placeholder="体验问题"
              />
              <button disabled={busy}>检索已发布知识</button>
            </form>
            {results && <pre>{results}</pre>}
          </details>
        </>
      )}
      <section>
        <h3>来源与索引任务</h3>
        <div className="kbline">
          <span>
            <input
              placeholder="按标题、型号或场景筛选"
              value={query}
              onChange={(e) => filter(e.target.value)}
            />
          </span>
          <label>
            <select value={state} onChange={(e) => setState(e.target.value)}>
              <option value="">所有状态</option>
              {[
                "pending",
                "approved",
                "building",
                "live",
                "returned",
                "archived",
                "withdrawn",
              ].map((s) => (
                <option key={s} value={s}>
                  {statusName(s)}
                </option>
              ))}
            </select>
          </label>
        </div>
        {!items.length && (
          <p>
            暂无获准资料。用户可以从个人中心提交体验，或授权自己的社区文章。
          </p>
        )}
        {items
          .filter(
            (d) =>
              (!state || state === d.state) &&
              [d.title, name(d.spec), d.scene]
                .join(" ")
                .toLowerCase()
                .includes(query.toLowerCase()),
          )
          .map((d) => (
            <div className="kbline" key={d.id}>
              <span>
                <b>{d.title || d.kind}</b>
                <br />
                <small>
                  {name(d.spec)} · {d.scene} · {d.chunks} 个子块
                </small>
              </span>
              <small>
                {statusName(d.state)}{" "}
                {d.job && " · " + d.job + " × " + d.attempt} {d.error}
              </small>
              {d.title && d.state !== "withdrawn" && (
                <button
                  onClick={() =>
                    run(async () =>
                      show(
                        JSON.stringify(
                          await api("/knowledge/documents/" + d.id),
                          null,
                          2,
                        ),
                      ),
                    )
                  }
                >
                  原文与切分
                </button>
              )}
              {Object.keys(actions)
                .filter((a) =>
                  a === "retry"
                    ? d.job === "failed" && can("operator")
                    : a === "rollback"
                      ? d.state === "archived" && can("publisher")
                      : a === "publish"
                        ? d.state === "approved" && can("publisher")
                        : can("reviewer") &&
                          (a === "withdraw"
                            ? d.state !== "withdrawn"
                            : d.state === "pending"),
                )
                .map((a) => (
                  <button key={a} disabled={busy} onClick={() => change(d, a)}>
                    {actions[a]}
                  </button>
                ))}
            </div>
          ))}
        {detail && (
          <>
            <button onClick={() => show("")}>关闭详情</button>
            <pre>{detail}</pre>
          </>
        )}
      </section>
    </div>
  );
}

type Run = {
  id: string;
  dataset: string;
  config: {
    algorithm: number;
    rrf?: { k: number; sparse: number } | null;
    split: string;
    total: number;
    mode?: string;
    precompute?: boolean;
    cost: string;
    sample_by_kind?: boolean;
    call_limit: number;
  };
  state: string;
  error: string;
  done: number;
  failed: number;
  reserved: number;
};
type Experiments = {
  sets: { name: string; id: string; size: number; frozen: boolean }[];
  runs: Run[];
};
type Report = {
  grades: Record<
    string,
    Record<string, { value: number | null; count: number }>
  >;
  blockers: string[];
  exportable: boolean;
  generation_tokens: number;
  done: number;
  total: number;
  p95: number | null;
  metrics: Record<string, { value: number | null; count: number }>;
  items: {
    sample: string;
    violations: string[];
    case: { question: string; kind: string; category: string };
    status: string;
    sources: string[];
  }[];
};
const states: Record<string, string> = {
  queued: "排队中",
  running: "运行中",
  partial: "部分完成",
  done: "已完成",
  cancelled: "已停止",
  failed: "失败",
  paused: "已暂停",
};
const names: Record<string, string> = {
  grounded: "有原文定位且判为支持",
  refused_empty: "无答案或权限题拒答率",
  over_refused: "有参考答案题拒答率",
  faithfulness: "忠实度",
  context_precision: "上下文精确率",
  context_recall: "上下文召回率",
  factual_correctness: "事实正确性 F1",
  key_complete: "要点完整率",
  key_partial: "要点部分覆盖率",
  key_wrong: "要点错误率",
  key_refused: "有答案拒答率",
  key_abstain: "无答案拒答率",
  empty_no_answer: "无答案题空结果率",
  permission_leak: "权限题违规率",
  reference_match: "引用集合匹配率",
  invalid_reference: "无效引用率",
  hit1: "Hit@1",
  recall3: "Recall@3",
  mrr5: "MRR@5",
  complete5: "前五证据找全率",
  multi_complete5: "多证据题前五找全率",
  target_share5: "前五中目标规格文章占比",
  recall: "Recall@5",
  precision: "Precision@5",
  ndcg: "NDCG@5",
  hit: "Hit@5",
  mrr: "MRR",
  abstain: "无答案及权限题合计空结果率",
};
const versions = [
  "字符匹配",
  "BM25",
  "向量",
  "混合检索 + RRF",
];
export function Evaluations() {
  const [mode, setMode] = useState("retrieval");
  const [version, setVersion] = useState(0);
  const { data, run, toolbar, can, busy } =
    usePage<Experiments>("/rag/experiments");
  const [reports, update] = useState<Record<string, Report>>({}),
    [labels, show] = useState("");
  const [filter, setFilter] = useState("");
  const sets = [...(data?.sets || [])].sort((a, b) => b.size - a.size);
  const [datasetId, setDatasetId] = useState("");
  const dataset = sets.find((x) => x.id === datasetId)
    ?? sets.find((x) => x.name.startsWith("Gold80 · 同品类口语"))
    ?? sets[0];
  const splits = dataset?.name.startsWith("回归 · ")
    ? ["回归"]
    : dataset?.frozen && !dataset.name.startsWith("Gold80")
      ? ["开发", "验证", "封存"]
      : ["开发"];
  const [split, setSplit] = useState("开发");
  const selectedSplit = splits.includes(split) ? split : splits[0];
  function control(r: Run) {
    const stop = ["running", "queued"].includes(r.state);
    let extra = 0;
    if (
      !stop &&
      r.config.call_limit &&
      (r.reserved >= r.config.call_limit || r.state === "paused")
    ) {
      const n = prompt(
        "剩余额度可能不足。若要追加付费请求，请填写次数。输入 0 仅用原额度继续。",
        "0",
      );
      if (n === null) return;
      extra = Number(n);
      if (
        !Number.isSafeInteger(extra) ||
        extra < 0 ||
        (extra &&
          !confirm(
            "确认追加最多 " + extra + " 次付费请求？实际金额以服务商账单为准。",
          ))
      )
        return;
    }
    void run(() =>
      api("/rag/experiments/" + r.id + (stop ? "/cancel" : "/resume"), {
        extra_calls: extra,
        confirm: extra > 0,
      }),
    );
  }
  function open(id: string) {
    void run(async () =>
      update({ ...reports, [id]: await api<Report>("/rag/experiments/" + id) }),
    );
  }
  return (
    <div className="kbpage">
      <div className="kbheading">
        <h2>RAG 评测中心</h2>
        <p>模拟口碑 · 检索、检索回答、固定证据回答与端到端选购 · V0–V3 对照</p>
        <p>Gold80 主场景使用口语查询，在同品类 360 篇文章中检索。历史题集仍按指定规格筛选。Recall@5 和 NDCG@5 只统计有标注原文的题目，不衡量回答正确率。事实正确性 F1 受参考文本详略影响，请与要点核对结果分开阅读。</p>
        {toolbar}
      </div>
      <section>
        <h3>数据集</h3>
        <p>自动生成的标注需要复核。未冻结时只开放开发和单独回归。</p>
        {can("operator") && (
          <button
            disabled={busy}
            onClick={() => run(() => api("/rag/datasets", {}))}
          >
            生成 300 题多条件草案
          </button>
        )}
        {can("operator") && (
          <button
            disabled={busy}
            onClick={() => run(async () => {
              const gold = await api<{id:string}>("/rag/datasets?gold80=true", {});
              setDatasetId(gold.id);
              setSplit("开发");
            })}
          >
            加载 Gold80 · 同品类口语 360 篇
          </button>
        )}
        {sets.map((d) => (
          <div className="kbline" key={d.id}>
            <span>
              {d.name} · {d.size} 题
            </span>
            {can("reviewer") && (
              <button
                onClick={() =>
                  run(async () =>
                    show(
                      JSON.stringify(
                        await api("/rag/datasets/" + d.id),
                        null,
                        2,
                      ),
                    ),
                  )
                }
              >
                检查题目与语料
              </button>
            )}
            {d.frozen
              ? "已冻结"
              : can("reviewer") && (
                  <button
                    onClick={() =>
                      confirm("已独立核对全部题目、标注与分组？") &&
                      run(() => api("/rag/datasets/" + d.id + "/freeze", {}))
                    }
                  >
                    确认冻结
                  </button>
                )}
          </div>
        ))}
        {labels && (
          <>
            <button onClick={() => show("")}>收起题目</button>
            <pre>{labels}</pre>
          </>
        )}
      </section>
      {can("operator") && sets.length > 0 && (
        <section>
          <h3>新建实验</h3>
          <form
            className="kbrun"
            onSubmit={(e) => {
              e.preventDefault();
              const f = Object.fromEntries(new FormData(e.currentTarget));
              const cmd = {
                ...f,
                algorithm: Number(f.algorithm),
                precompute: f.precompute === "true",
                sample_by_kind: f.sample_by_kind === "true",
              };
              void run(async () => {
                const cost = await api<{
                  total: number;
                  max_calls: number;
                  cost: string;
                }>("/rag/estimates", cmd);
                if (
                  !confirm(
                    cost.total +
                      " 道题，最多 " +
                      cost.max_calls +
                      " 次模型请求。" +
                      cost.cost +
                      "。" +
                      (cost.max_calls
                        ? "请先核实单价与账户额度。确认按此上限执行付费任务？"
                        : "确认开始？"),
                  )
                )
                  return;
                await api("/rag/experiments", {
                  ...cmd,
                  confirm: true,
                  call_limit: cost.max_calls,
                });
              });
            }}
          >
            <select
              name="dataset"
              value={dataset?.id || ""}
              onChange={(e) => setDatasetId(e.target.value)}
            >
              {sets.map((x) => (
                <option value={x.id} key={x.id}>
                  {x.name}
                </option>
              ))}
            </select>
            <select
              name="split"
              value={selectedSplit}
              onChange={(e) => setSplit(e.target.value)}
            >
              {splits.map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
            <select
              name="mode"
              value={mode}
              onChange={(e) => setMode(e.target.value)}
            >
              <option value="retrieval">仅测检索</option>
              <option value="rag">检索前五篇并回答</option>
              <option value="fixed">固定证据测回答</option>
              <option value="runtime">端到端选购</option>
            </select>
            {mode === "fixed" ? (
              <input type="hidden" name="algorithm" value="0" />
            ) : (
              <select
                name="algorithm"
                value={version}
                onChange={(e) => setVersion(Number(e.target.value))}
              >
                {versions.map((x, i) => (
                  <option value={i} key={x}>
                    V{i} · {x}
                  </option>
                ))}
              </select>
            )}
            {(mode === "retrieval" || mode === "rag") && version >= 2 && (
              <label>
                <input type="checkbox" name="precompute" value="true" defaultChecked />
                复用预计算查询向量（推荐用于对照，耗时不计入 P95）
              </label>
            )}
            {selectedSplit === "开发" && (
              <label>
                <input type="checkbox" name="sample_by_kind" value="true" />
                开发集每种题型取首题
              </label>
            )}
            <button disabled={busy}>估算并确认</button>
          </form>
        </section>
      )}
      <section>
        <h3>实验对比</h3>
        {can("reviewer") && (
          <label>
            导入独立评审结果（JSONL）
            <input
              type="file"
              accept=".jsonl"
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (!file) return;
                void run(async () => {
                  const items = (await file.text())
                    .split(/\r?\n/)
                    .filter((x) => x.trim())
                    .map((x) => JSON.parse(x));
                  await api("/rag/scores", { items });
                  update({});
                  alert(
                    "已导入 " + items.length + " 条评审记录，请重新查看报告",
                  );
                });
              }}
            />
          </label>
        )}
        <small>
          选择报告后可在下方比较指标。空结果率只统计预期无证据的题目，括号内为有效样本数，目标规格占比按文章计，其他检索指标按题计。
        </small>
        {data?.runs.map((r) => (
          <div key={r.id} className="kbline">
            <span>
              <b>
                {r.config.mode === "fixed"
                  ? "固定证据"
                  : (r.config.mode === "runtime" ? "端到端 · " : r.config.mode === "rag" ? "检索回答 · " : "") +
                    "V" +
                    r.config.algorithm +
                    " · " +
                    versions[r.config.algorithm]}{" "}
                · {r.config.split}集{" "}
                {r.config.algorithm === 3 &&
                  (r.config.rrf
                    ? ` · RRF k=${r.config.rrf.k}，BM25 权重 ${r.config.rrf.sparse}`
                    : " · 历史等权 RRF k=60")}
                {r.config.precompute && " · 查询向量已预计算"}
                {r.config.sample_by_kind && " · 按题型抽样"}
              </b>
              <br />
              <small>
                {r.id.slice(0, 8)} · 题集 {r.dataset.slice(0, 8)} · {r.done}/
                {r.config.total} 成功 · {r.failed} 失败 · 已预留 {r.reserved}/
                {r.config.call_limit} 次调用 · 启动估算 {r.config.cost}
              </small>
            </span>
            {states[r.state] || r.state} {r.error}
            <button onClick={() => open(r.id)}>查看报告</button>
            {can("operator") && r.state !== "done" && (
              <button onClick={() => control(r)}>
                {["running", "queued"].includes(r.state) ? "停止" : "继续"}
              </button>
            )}
          </div>
        ))}
      </section>
      {Object.keys(reports).length > 0 && (
        <input
          placeholder="按品类、题型、问题、编号或失败原因筛选"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
      )}
      {Object.entries(reports).map(([key, r]) => (
        <section key={key}>
          <h3>
            {key.slice(0, 8)} · 完成 {r.done}/{r.total} · P95 {r.p95 ?? "—"} ms
            {r.generation_tokens > 0 && " · 生成 Token " + r.generation_tokens}
          </h3>
          <small>
            {r.blockers.length
              ? "暂不可发布 · " + r.blockers.join(" · ")
              : "待审核质量指标与安全用例"}
          </small>
          {r.exportable && can("reviewer") && (
            <a
              className="accent"
              href={"/api/admin/rag/experiments/" + key + "/export"}
              download={"rag-" + key + ".json"}
            >
              导出 RAGAS 样本
            </a>
          )}
          <div className="kbline">
            {Object.entries(r.metrics).map(([k, m]) => (
              <span key={k}>
                {names[k] || k} {m.value?.toFixed(3) ?? "—"}{" "}
                <small>({m.count})</small>
              </span>
            ))}
          </div>
          {Object.entries(r.grades).map(([judge, scores]) => (
            <div className="kbline" key={judge}>
              <b>独立评审 · {judge}</b>
              {Object.entries(scores).map(([k, m]) => (
                <span key={k}>
                  {names[k] || k} {m.value?.toFixed(3) ?? "—"}{" "}
                  <small>
                    {judge.endsWith(" · 断言")
                      ? `（${m.count} ${k === "grounded" ? "项断言" : "题"}）`
                      : `(${m.count}/${r.total})`}
                  </small>
                </span>
              ))}
            </div>
          ))}
          {!!Object.keys(r.grades).length && (
            <small>
              评审仅依据导出的口碑材料。核价、参数等商品工具结论需单独核对。断言评分需人工复核。
            </small>
          )}
          {r.items
            .filter((x) => JSON.stringify(x).includes(filter))
            .map((x) => (
              <details key={x.sample}>
                <summary>
                  {x.sample} · {x.case.kind} · {x.case.question} ·{" "}
                  {x.violations.length
                    ? "阻断 · " + x.violations.join("、")
                    : x.status === "ok"
                      ? "已执行"
                      : "失败"}
                </summary>
                <pre>{JSON.stringify(x, null, 2)}</pre>
                {can("reviewer") &&
                  data?.runs.find((run) => run.id === key)?.config.split !==
                    "封存" && (
                    <button
                      onClick={() => {
                        const reason = prompt("复核原因");
                        if (reason)
                          void run(() =>
                            api(
                              "/rag/results/" +
                                key +
                                "/" +
                                x.sample +
                                "/reviews",
                              { reason },
                            ),
                          );
                      }}
                    >
                      复核并加入回归集
                    </button>
                  )}
              </details>
            ))}
        </section>
      ))}
    </div>
  );
}
