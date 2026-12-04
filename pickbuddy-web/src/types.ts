export type Attributes = Record<string, string | number | boolean>;
export function attribute(key: string, value: Attributes[string] | undefined) {
  if (value == null) return "未知";
  if (typeof value === "boolean") return value ? "支持" : "不支持";
  const unit = key.split("_")[1];
  return unit ? value + " " + unit : String(value);
}

export type Offer = {
  member_only?: boolean;
  id: string;
  platform: string;
  title: string;
  seller: string;
  price: number;
  ship: number;
  total: number;
  member_discount: number;
  applied_discount: number;
  day: string;
  valid_until: string;
};
export type Evidence = {
  id: string;
  spec: string;
  reused: boolean;
  excerpt?: string;
  citation?: string;
  kind: string;
  author: string;
  source: string;
  date: string;
  scene: string;
  commercial: boolean;
  repost_count: number;
};
export type Needs = {
  budget: number | null;
  member: boolean | null;
  no_in_ear: boolean | null;
  scene: string | null;
  wearer: string | null;
  deadline: string | null;
  owned: string | null;
  priority: string | null;
  flexible: string | null;
  required: string | null;
};
export type Run = {
  web?: import("./live").Answer;
  model_name?: string;
  personal_model?: boolean;
  article?: { id: string; version: number } | null;
  memory_used?: string[];
  ignore_memory?: boolean;
  decision_hint?: { outcome: string; reason: string } | null;
  pending: Partial<Needs>;
  comparison: {
    specs: string[];
    rows: { scene: string; refs: string[][] }[];
  } | null;
  category?: string;
  batch?: string;
  run_id: string;
  session_id: string;
  version: number;
  status: string;
  input: string;
  seq: number;
  progress: string;
  question: string | null;
  result: {
    text: string;
    refs: string[];
    recommend: string[];
    difference?: number | null;
  } | null;
  gaps: string[];
  evidence: Record<string, Evidence>;
  needs: Needs;
  cards: {
    spec: string;
    name: string;
    in_ear: boolean | null;
    category?: string;
    attrs?: Attributes;
    source_url?: string;
    checked_on?: string;
    product_ref?: string;
    offers: Offer[];
    reason: string;
    total: number | null;
  }[];
};
export const outcomes: Record<string, string> = {
  bought: "已购买",
  keep: "继续使用",
  defer: "暂缓",
  abandon: "放弃",
  unneeded: "无需购买",
};
export const categories: Record<string, string> = {
  price: "价格",
  spec: "规格",
  review: "口碑片段",
  reason: "推荐理由",
};

export const ticketStates: Record<string, string> = {
  open: "待分派",
  working: "处理中",
  review: "待复核",
  approved: "待发布",
  published: "已发布",
};
export const topics: Record<string, string> = {
  access: "数据查阅",
  amendment: "数据更正",
  erasure: "数据删除",
  correction: "纠错",
};
export const ticketTitle = (topic: string, category?: string) =>
  category ? categories[category] + "纠错" : topics[topic] + "请求";
