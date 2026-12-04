import { useState } from "react";
import { Row, act, Blank, Form, Link, useCategories, useData, date, useMe } from "./shared";

const url = "/api/ai/memory";
const strengths: Record<string, string> = { soft: "个人偏好", hard: "明确要求", experience: "使用经历" };

function Editor({ record, done }: { record?: Row; done?: () => void }) {
  const { cats } = useCategories();
  const until = record?.expires_at ? new Date(record.expires_at) : null;
  return (
    <Form
      cls="memory-form"
      submit={record ? "保存修改" : "保存记忆"}
      run={async (v) => {
        await act(url, {
          ...v,
          scope: v.scope === "auto" ? undefined : v.scope,
          strength: v.strength || undefined,
          expires_at: v.expires_at ? new Date(v.expires_at).toISOString() : null,
          action: record ? "edit" : "save",
          id: record?.id,
          version: record?.version,
        });
        done?.();
      }}
    >
      <label>
        偏好或经历
        <input
          name="body"
          required
          maxLength={240}
          placeholder="例如，通勤时我不接受入耳式耳机"
          defaultValue={record?.body}
        />
      </label>
      <div className="row">
        <label>
          适用品类
          <select name="scope" key={cats.length} defaultValue={record?.scope ?? "auto"}>
            <option value="auto">自动识别</option>
            <option value="">不限品类</option>
            <option>个人画像</option>
            <option>电子类</option>
            <option>生活类</option>
            {cats.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
        </label>
        <label>
          场景
          <input name="scene" defaultValue={record?.scene} maxLength={24} placeholder="留空不限场景" />
        </label>
        <label>
          类型
          <select name="strength" defaultValue={record?.strength ?? ""}>
            <option value="">自动识别</option>
            {Object.entries(strengths).map(([v, title]) => (
              <option key={v} value={v}>
                {title}
              </option>
            ))}
          </select>
        </label>
        <label>
          有效期至（可选）
          <input
            type="datetime-local"
            name="expires_at"
            defaultValue={
              until ? new Date(+until - until.getTimezoneOffset() * 60000).toISOString().slice(0, 16) : ""
            }
          />
        </label>
      </div>
    </Form>
  );
}

export function Memory() {
  const me = useMe();
  const options = useData<Row>("/api/ai/profiles", {});
  const rows = useData<Row[]>(url, [], 4500);
  const [edit, select] = useState(0);
  const [filter, show] = useState("");
  const settings = (values: Row) =>
    act("/api/ai/profiles", {
      action: "save",
      model: options.model,
      memory: options.memory,
      automatic: !!options.automatic,
      ...values,
    });
  if (!me.consent)
    return (
      <div className="panel">
        已关闭站内 AI 研究。<Link to="me/profile">管理授权</Link>
      </div>
    );
  if (!options.models) return <Blank>正在读取记忆设置…</Blank>;
  const scopes = [...new Set(rows.map((x) => x.scope || "不限品类"))];
  return (
    <>
      <section className="panel">
        <div className="row between">
          <b>长期记忆 · {options.memory ? "已开启" : "已停用"}</b>
          <button onClick={() => settings({ memory: !options.memory })}>
            {options.memory ? "停用偏好记忆" : "开启偏好记忆"}
          </button>
        </div>
        <p>在对话里说「记住我喜欢科幻小说」，也可以在这里手动添加。送礼和代购时不套用个人偏好。</p>
        <label className="row">
          <input
            type="checkbox"
            disabled={!options.memory}
            checked={!!options.automatic}
            onChange={(e) => settings({ automatic: e.target.checked })}
          />
          从日常对话中自动整理长期偏好和使用经历
        </label>
        <p>
          <small>停用后保留已有记录，暂停跨会话读取与自动写入。删除记忆不会删除历史对话。</small>
        </p>
        <label className="row">
          选购与记忆整理
          <select value={options.model} onChange={(e) => settings({ model: e.target.value })}>
            {options.models.map((x: string) => (
              <option key={x} value={x}>
                {x === "local-rules" ? "本地规则" : x}
              </option>
            ))}
          </select>
        </label>
      </section>
      <details className="panel">
        <summary>添加记忆</summary>
        <Editor />
      </details>
      <div className="row between">
        <select aria-label="按品类筛选记忆" value={filter} onChange={(e) => show(e.target.value)}>
          <option value="">全部记忆（{rows.length}）</option>
          {scopes.map((c) => (
            <option key={c}>{c}</option>
          ))}
        </select>
        {!!rows.length && (
          <button
            onClick={() => {
              if (confirm("清空全部长期记忆？此操作无法恢复。")) {
                show("");
                act(url, { action: "clear" });
              }
            }}
          >
            清空全部
          </button>
        )}
      </div>
      {!rows.length && <Blank>还没有保存偏好</Blank>}
      {rows
        .filter((x) => !filter || filter === (x.scope || "不限品类"))
        .map((x) => {
          const change = (action: string) => act(url, { action, id: x.id, version: x.version });
          return (
            <article key={x.id + "-" + x.version} className="panel">
              <small>
                {[
                  x.scope || "不限品类",
                  x.scene,
                  strengths[x.strength],
                  x.expired
                    ? "已过期"
                    : x.status === "conflict"
                      ? "有冲突，待确认"
                      : x.status === "disabled"
                        ? "已停用"
                        : "生效中",
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </small>
              <p className="prose">{x.body}</p>
              {x.previous && <p>原有记录「{x.previous}」。确认或修改前，两条都不会用于推荐。</p>}
              {x.expires_at && <p>有效期至 {date(x.expires_at)}</p>}
              {!!x.sources.length && (
                <details>
                  <summary>查看来源（{x.sources.length}）</summary>
                  {x.sources.map((s: Row, i: number) => (
                    <p key={i}>
                      「{s.quote}」 <Link to={"ask/" + s.sid}>原对话</Link>
                    </p>
                  ))}
                </details>
              )}
              {edit === x.id && <Editor record={x} done={() => select(0)} />}
              <div className="row">
                <button onClick={() => select(edit === x.id ? 0 : x.id)}>
                  {edit === x.id ? "取消编辑" : "编辑"}
                </button>
                {!x.expired && (
                  <button onClick={() => change(x.status === "active" ? "disable" : "enable")}>
                    {x.status === "conflict" ? "采用新偏好" : x.status === "active" ? "停用" : "启用"}
                  </button>
                )}
                <button
                  onClick={() => {
                    if (confirm("删除这条记忆？")) change("remove");
                  }}
                >
                  删除
                </button>
              </div>
            </article>
          );
        })}
    </>
  );
}
