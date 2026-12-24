import { useContext, useState, useEffect } from "react";
import { Access, api,labHome,labParams } from "./evaluationAccess";
import { tools } from "./toolHealth";

type Step = {
  question: string;
  recommend: string;
  forbid: string;
  fact: string;
  evidence: string;
  budget: number | null;
  tools: string[];
};
type Item = {
  id: string;
  kind: string;
  rid?: string;
  trial_source?: string;
  category: string;
  state: string;
  outcome?: string;
  report?: string;
  created_at: string;
  script?: { catalog: string; turns: Step[] };
};
type Cases = { items: Item[]; categories: string[] };
const states: Record<string, string> = {
  pending: "待复核",
  dismissed: "已排除",
  ready: "已入回归集",
  fixed: "已修复",
  regressed: "再次退化",
  failing: "待修复",
};
const sources: Record<string, string> = {
  feedback: "用户反馈",
  trace: "运行 Trace",
  trial: "评测失败",
};
const blank: Step = {
  question: "",
  recommend: "",
  forbid: "",
  fact: "",
  evidence: "",
  budget: null,
  tools: [],
};
const home = labHome+"?tab=";
const endpoint = "/bad-cases";

export function Collect({ id, sample }: { id: string; sample?: string }) {
  const user = useContext(Access);
  const [note, set] = useState("");
  if (!user.sensitive || !["operator", "owner"].includes(user.role))
    return null;
  async function add() {
    try {
      const result = await api<{ id: string }>(endpoint, {
        action: sample ? "trial" : "trace",
        key: id,
        sample: sample || "",
      });
      location.assign(home + "cases&case=" + result.id);
    } catch (e) {
      set((e as Error).message);
    }
  }
  return (
    <>
      <button className="accent" onClick={add}>
        加入失败案例
      </button>
      {note && <small role="alert">{note}</small>}
    </>
  );
}

function Editor({
  item,
  categories,
  onSaved,
}: {
  item: Item;
  categories: string[];
  onSaved: () => Promise<void>;
}) {
  const [category, choose] = useState(""),
    [catalog, scene] = useState("demo01"),
    [turns, set] = useState([blank]),
    [reviewed, check] = useState(false),
    [busy, block] = useState(false),
    [error, warn] = useState("");
  function update(i: number, patch: Partial<Step>) {
    set(turns.map((t, j) => (i === j ? { ...t, ...patch } : t)));
    check(false);
  }
  async function commit(action: string) {
    if (action === "dismiss" && !confirm("确认排除该线索？它将不参与回归。"))
      return;
    block(true);
    warn("");
    try {
      await api(endpoint, {
        action,
        key: item.id,
        ...(action === "approve"
          ? { category, reviewed, script: { catalog, turns } }
          : {}),
      });
      await onSaved();
    } catch (e) {
      warn((e as Error).message);
    } finally {
      block(false);
    }
  }
  return (
    <div className="case-editor">
      <p>
        请用模拟目录重写场景。每轮至少填一项检查条件，留空的项目跳过检查。只有模拟提问会传入模型。
      </p>
      <div className="agent-grid">
        <label>
          错误类型
          <select value={category} onChange={(e) => choose(e.target.value)}>
            <option value="">选择分类</option>
            {categories.map((k) => (
              <option key={k}>{k}</option>
            ))}
          </select>
        </label>
        <label>
          模拟环境
          <select
            value={catalog}
            onChange={(e) => {
              scene(e.target.value);
              check(false);
            }}
          >
            <option value="demo01">六品类模拟目录</option>
            <option value="legacy">甲乙耳机示例</option>
          </select>
        </label>
      </div>
      <button
        onClick={() => {
          scene("demo01");
          set([
            {
              ...blank,
              question:
                "比较青禾 1的两个版本，非会员，推荐含运费最低的一款。只回答到手价（整数元）。",
              fact: "999元",
              recommend: "demo01-phone-01-s1",
              tools: ["search_products", "calculate_offers"],
            },
            {
              ...blank,
              question: "只要256GB版本，只回答到手价（整数元）。",
              fact: "1299元",
              recommend: "demo01-phone-01-s2",
              forbid: "demo01-phone-01-s1",
              evidence: "demo01-phone-01-s2",
            },
          ]);
          check(false);
        }}
      >
        填入两轮比价示例
      </button>
      {turns.map((turn, i) => (
        <fieldset key={i} disabled={busy}>
          <div className="kbline">
            <span>第 {i + 1} 轮</span>
            {turns.length > 1 && (
              <button
                onClick={() => {
                  set(turns.filter((_, j) => i !== j));
                  check(false);
                }}
              >
                移除此轮
              </button>
            )}
          </div>
          <label>
            模拟提问
            <textarea
              rows={2}
              maxLength={600}
              value={turn.question}
              onChange={(e) => update(i, { question: e.target.value })}
            />
          </label>
          <div className="agent-grid">
            {(
              [
                ["recommend", "应推荐规格（填 - 表示不推荐）"],
                ["forbid", "禁止推荐规格"],
                ["fact", "回答须包含"],
                ["evidence", "须引用的规格"],
              ] as const
            ).map(([k, title]) => (
              <label key={k}>
                {title}
                <input
                  maxLength={100}
                  value={turn[k]}
                  onChange={(e) => update(i, { [k]: e.target.value })}
                />
              </label>
            ))}
            <label>
              应保留预算（元）
              <input
                type="number"
                min={0}
                max={10000000}
                value={turn.budget ?? ""}
                onChange={(e) =>
                  update(i, {
                    budget:
                      e.target.value === "" ? null : e.target.valueAsNumber,
                  })
                }
              />
            </label>
          </div>
          <small>必要工具</small>
          <br />
          {Object.entries(tools).map(([id, title]) => (
            <label className="agent-check" key={id}>
              <input
                type="checkbox"
                checked={turn.tools.includes(id)}
                onChange={(e) =>
                  update(i, {
                    tools: e.target.checked
                      ? [...turn.tools, id]
                      : turn.tools.filter((t) => t !== id),
                  })
                }
              />
              {title}
            </label>
          ))}
        </fieldset>
      ))}
      <button
        disabled={turns.length >= 12 || busy}
        onClick={() => {
          set([...turns, blank]);
          check(false);
        }}
      >
        添加下一轮
      </button>
      <div>
        <label className="agent-check">
          <input
            type="checkbox"
            checked={reviewed}
            onChange={(e) => check(e.target.checked)}
          />
          已复核模拟数据，不含用户原文、个人信息或密钥
        </label>
      </div>
      <div className="kbline">
        <button
          className="agent-primary"
          disabled={
            !category ||
            !reviewed ||
            busy ||
            turns.some(
              (t) =>
                !t.question.trim() ||
                !(
                  t.recommend ||
                  t.forbid ||
                  t.fact ||
                  t.evidence ||
                  t.budget !== null ||
                  t.tools.length
                ),
            )
          }
          onClick={() => commit("approve")}
        >
          纳入回归集
        </button>
        <button disabled={busy} onClick={() => commit("dismiss")}>
          排除线索
        </button>
      </div>
      {error && (
        <p role="alert" className="agent-error">
          {error}。请核对字段并清除敏感内容。
        </p>
      )}
    </div>
  );
}

export default function BadCases() {
  const [data, set] = useState<Cases>(),
    [error, warn] = useState(""),
    [filter, choose] = useState(""),
    [focus, pick] = useState(
      labParams().get("case") || "",
    );
  async function load() {
    set(await api<Cases>(endpoint));
  }
  useEffect(() => {
    void load().catch((e) => warn(e.message));
  }, []);
  if (!data) return <p>{error || "正在加载失败案例…"}</p>;
  const items = data.items
    .filter((c) => !filter || filter === c.state)
    .sort((a, b) => Number(b.id === focus) - Number(a.id === focus));
  const count = data.items.filter((x) => x.script).length;
  return (
    <div className="kbpage agent-page">
      <section>
        <h2>失败案例</h2>
        <p>
          从点踩、纠错、运行记录和失败评测题收集。模拟通过只用于调试，修复状态取自真实回归结果。
        </p>
        <div className="kbline">
          <label>
            案例状态
            <select value={filter} onChange={(e) => choose(e.target.value)}>
              <option value="">全部 {data.items.length} 条</option>
              {Object.entries(states).map(([id, name]) => (
                <option key={id} value={id}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          {count > 0 && (
            <a href={home + "agent&sample=regression"}>
              运行全部回归 · {count} 题 →
            </a>
          )}
        </div>
      </section>
      {!items.length && (
        <section>
          暂无符合条件的案例。可在已结束的 Trace 里点击「加入失败案例」。
        </section>
      )}
      {items.map((item) => (
        <section key={item.id}>
          <div className="kbline case-line">
            <span>
              <b>{item.category || sources[item.kind]}</b>　
              {item.id.slice(0, 7)}　{states[item.state]}
            </span>
            {item.rid && <a href={labHome.startsWith("#")?"#admin/runs?rid="+item.rid:"/admin/runs/" + item.rid}>来源 Trace ↗</a>}
            {item.trial_source && (
              <a
                href={home + "agent&report=" + item.trial_source.split(":")[0]}
              >
                来源报告 · {item.trial_source.split(":")[1]}
              </a>
            )}
            {item.state === "pending" && (
              <button onClick={() => pick(focus === item.id ? "" : item.id)}>
                {focus === item.id ? "收起" : "复核标注"}
              </button>
            )}
            {item.script && (
              <a href={home + "agent&sample=bc-" + item.id}>单题回归 →</a>
            )}
          </div>
          <p>
            <small>
              {sources[item.kind]} ·{" "}
              {new Date(item.created_at).toLocaleString("zh-CN")}　
            </small>
            {item.report && (
              <a href={home + "agent&report=" + item.report}>
                {item.outcome} · 查看报告
              </a>
            )}
          </p>
          {item.script && (
            <details>
              <summary>模拟脚本 · {item.script.turns.length} 轮</summary>
              <pre>{JSON.stringify(item.script, null, 2)}</pre>
            </details>
          )}
          {focus === item.id && item.state === "pending" && (
            <Editor item={item} categories={data.categories} onSaved={load} />
          )}
        </section>
      ))}
    </div>
  );
}
