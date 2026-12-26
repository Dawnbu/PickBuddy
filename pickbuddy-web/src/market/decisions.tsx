import { Row, Form, act, yuan, Link } from "./shared";

const url = "/api/personal";

export function Purchase({ run, item }: { run?: Row; item?: Row }) {
  return (
    <details>
      <summary>{run ? "记为已购" : item ? "编辑记录" : "添加物品或私人笔记"}</summary>
      <Form
        key={item?.version}
        run={(v) =>
          act(url, {
            ...v,
            id: item?.id,
            version: item?.version,
            rid: run?.id,
            amount: v.amount ? Math.round(Number(v.amount) * 100) : null,
            link: !!v.link,
          })
        }
      >
        <select name="kind" aria-label="记录类型" defaultValue={item?.kind}>
          <option>物品</option>
          {!run && <option>私人笔记</option>}
        </select>
        {run ? (
          <select name="body" aria-label="已购规格">
            {run.answer.products.map((p: Row) => (
              <option key={p.id}>
                {p.brand} {p.model} · {p.spec}
              </option>
            ))}
          </select>
        ) : (
          <input name="body" placeholder="物品或笔记名称" required defaultValue={item?.body} />
        )}
        <input
          name="amount"
          type="number"
          min={0}
          step="0.01"
          placeholder="实付金额（元，选填）"
          defaultValue={item?.amount != null ? item.amount / 100 : ""}
        />
        <input
          name="purchased"
          type="date"
          aria-label="购买日期"
          defaultValue={item?.purchased?.slice(0, 10)}
        />
        <textarea name="note" placeholder="私人笔记" defaultValue={item?.note} />
        {run && (
          <label>
            <input name="link" type="checkbox" defaultChecked />
            同时记录本轮购买决定
          </label>
        )}
      </Form>
    </details>
  );
}

export function DecisionActions({ run: r }: { run: Row }) {
  const rid = r.id;
  return (
    <>
      <div className="row">
        <button onClick={() => act(url, { kind: "选购方案", rid })}>保存方案</button>
        {["有帮助", "无帮助"].map((body) => (
          <button
            key={body}
            aria-pressed={r.评价 === body}
            onClick={() => act(url, { kind: "评价", rid, body: r.评价 === body ? "撤销" : body })}
          >
            {r.评价 === body ? "撤销" : "↗ "}
            {body}
          </button>
        ))}
        <button
          onClick={() => {
            const detail = prompt("描述价格、规格、口碑或推荐理由的问题");
            if (detail)
              act(
                "/api/me/tickets",
                { kind: "选购纠错", rid, detail },
                "POST",
                "已提交，可在反馈与工单查看进度",
              );
          }}
        >
          纠错
        </button>
      </div>
      <details>
        <summary>记录决定 {r.决定 || r.answer.decisionHint || ""}</summary>
        <Form run={(v) => act(url, { kind: "决定", rid, ...v })}>
          <select name="decision" aria-label="选购决定" defaultValue={r.answer.decisionHint || ""}>
            <option>已购买</option>
            <option>继续使用</option>
            <option>暂缓</option>
            <option>放弃</option>
            <option>无需购买</option>
          </select>
          <input name="body" required placeholder="决定原因" />
          <input name="condition" placeholder="暂缓时填写等待条件" />
        </Form>
      </details>
      {!!r.answer.products?.length && <Purchase run={r} />}
    </>
  );
}

export function Saved({ row: x }: { row: Row }) {
  const a = x.snapshot?.answer;
  return (
    <>
      {x.decision && (
        <p>
          {x.decision}
          {x.current ? " · 当前决定" : " · 历史决定"}
        </p>
      )}
      {x.sid && <Link to={"ask/" + x.sid}>查看来源会话</Link>}
      {a && (
        <details>
          <summary>查看当时的建议与报价</summary>
          <p className="prose">{a.text}</p>
          {a.products?.map((p: Row) => (
            <p key={p.id}>
              {p.model} · {p.spec} · {p.shop_name} · {yuan(p.total)}
            </p>
          ))}
          {a.sources?.map((p: Row) => (
            p.url ? <a key={p.id} href={p.url} target="_blank" rel="noopener noreferrer">{p.title}</a> : <Link key={p.id} to={"post/" + p.postId}>
              {p.title}
            </Link>
          ))}
        </details>
      )}
      {["物品", "私人笔记"].includes(x.kind) && (
        <>
          <p>
            {x.amount != null ? yuan(x.amount) : ""} {x.purchased?.slice(0, 10)} {x.note}
          </p>
          <Purchase item={x} />
        </>
      )}
      <button onClick={() => act(url, { id: x.id, kind: "remove" })}>删除</button>
    </>
  );
}
