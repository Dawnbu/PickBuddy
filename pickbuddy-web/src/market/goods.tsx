import {
  Apple,
  Backpack,
  Coffee,
  CookingPot,
  Cookie,
  Dumbbell,
  Footprints,
  Gamepad2,
  Heart,
  Milk,
  Package,
  PawPrint,
  Pencil,
  Shirt,
  Sparkles,
  SprayCan,
  Wheat,
  ShoppingBag,
  type LucideIcon,
} from "lucide-react";
import type { Row } from "./shared";

const labels: Record<string, LucideIcon> = {
  厨房餐具: CookingPot,
  食品粮油: Wheat,
  家清日用: SprayCan,
  美妆个护: Sparkles,
  休闲零食: Cookie,
  饮品冲调: Coffee,
  鞋靴: Footprints,
  箱包: Backpack,
  文具办公: Pencil,
  运动户外: Dumbbell,
  玩具益智: Gamepad2,
  宠物用品: PawPrint,
  家居收纳: Package,
  母婴用品: Heart,
  服饰: Shirt,
  牛奶饮料: Milk,
  坚果: Apple,
};
const palettes = [
  ["#dce5f2", "#244b76", "#a1dbfc"],
  ["#f6e6d7", "#aa4934", "#ffb763"],
  ["#e7e5fa", "#645491", "#f7b5c9"],
  ["#d5eae1", "#206556", "#addeb0"],
  ["#f2eace", "#876035", "#f7cd75"],
  ["#f3dde3", "#873a53", "#f7b497"],
];
const cream = "#fffaf0";

function Tote() {
  return (
    <g>
      <path d="M93 69Q95 6 132 15Q159 19 154 71" stroke="#277757" strokeWidth="7" fill="none" />
      <g transform="rotate(-24 77 82)">
        <rect x="43" y="23" width="59" height="92" rx="4" fill="#273f69" />
        <rect x="46" y="26" width="54" height="9" rx="3" fill={cream} />
        <path d="M43 31H103V111H43Z" fill="#5a83ba" />
        <circle cx="73" cy="55" r="15" fill="#fac65d" />
        <path d="M49 31v71" stroke="#273f69" strokeWidth="3" />
      </g>
      <g transform="rotate(16 166 77)">
        <rect x="146" y="22" width="48" height="86" rx="12" fill="#fa965a" />
        <rect x="154" y="12" width="32" height="16" rx="5" fill="#2e4c47" />
        <path d="M146 50h48v31h-48z" fill={cream} />
        <path d="M154 35v17" stroke="#ffc28e" strokeWidth="5" strokeLinecap="round" />
      </g>
      <path d="M44 62H195L207 144Q207 153 198 153H43Q33 153 35 142Z" fill="#196252" />
      <path d="M56 62H194L182 144Q181 153 170 153H43Q33 153 35 142Z" fill="#3b9975" />
      <path
        d="M86 67Q83 124 122 113Q147 106 150 67"
        stroke={cream}
        strokeWidth="7"
        fill="none"
        strokeLinecap="round"
      />
      <path
        d="M61 99q8 0 10-12 2 12 11 12-9 1-11 13-2-11-10-13M141 124q13 0 15-17 2 17 15 17-13 2-15 16-2-14-15-16"
        fill="#ebff9f"
      />
    </g>
  );
}

function Drawing({ p, ink, tint }: { p: Row; ink: string; tint: string }) {
  const Icon = labels[p.subcategory] || labels[p.category] || ShoppingBag;
  switch (p.category) {
    case "综合商城":
      return <Tote />;
    case "图书":
      return (
        <g transform="rotate(-10 120 86)">
          <rect x="71" y="22" width="99" height="133" rx="5" fill="#21303f" />
          <rect x="74" y="26" width="94" height="125" rx="3" fill={cream} />
          <rect x="71" y="17" width="99" height="126" rx="4" fill={ink} />
          <path d="M80 17v126" stroke="#0002" strokeWidth="3" />
          <text
            x="124"
            y="44"
            fontWeight="700"
            fontSize={Math.min(16, 76 / p.model.length)}
            fill={cream}
            textAnchor="middle"
          >
            {p.model}
          </text>
          {p.subcategory === "科幻小说" ? (
            <>
              {" "}
              <circle cx="125" cy="93" r="25" fill={tint} />
              <circle cx="143" cy="79" r="12" fill="#ffefbc" />
              <path d="M89 108q69-41 71-24T89 108" stroke={cream} fill="none" strokeWidth="1.8" />
              <path d="M91 58h12m-6-6v12M142 125h8" stroke={cream} strokeWidth="2" />
            </>
          ) : p.subcategory === "推理悬疑" ? (
            <g stroke={tint} strokeWidth="6" fill="none">
              <circle cx="118" cy="82" r="21" />
              <path d="M131 98l23 26" />
              <path d="M112 78q4-8 13-5" stroke={cream} strokeWidth="3" />
            </g>
          ) : (
            <>
              <circle cx="139" cy="79" r="18" fill={tint} />
              <path d="M84 107l20-26 27 25 21-14 13 13v29H84Z" fill={cream} />
              <path d="M84 128l30-19 16 9 35-11v27H84Z" fill={tint} />
            </>
          )}
          <path d="M144 143v16l6-5 6 5v-16" fill="#f36d4c" />
        </g>
      );
    case "服饰":
      if (p.subcategory === "裤装")
        return (
          <g transform="rotate(8 120 90)">
            <path fill={ink} d="M80 18h80l16 134h-42L119 59l-13 93H64Z" />
            <path
              d="M79 30h82m-65 0q0 15-18 18M142 30q1 15 20 18M120 30v23"
              stroke={tint}
              strokeWidth="2"
              fill="none"
            />
          </g>
        );
      if (p.subcategory === "内衣袜子") break;
      return (
        <g transform="rotate(9 120 80)">
          <path
            fill={ink}
            d={`M99 25Q120 33 141 25L172 37L198 70L168 89L158 78L${p.subcategory === "连衣裙" ? "180 146H60L" : "161 146H79L"}82 78L72 89L42 70L68 37Z`}
          />
          <path d="M99 25Q120 33 141 25Q135 47 120 47Q104 47 99 25" fill={tint} />
          <path
            d="M94 27Q119 77 146 27M80 137H160M51 64L78 81M189 64L162 81"
            stroke="#fff5"
            strokeWidth="2"
            fill="none"
          />
          <path d="M127 63h22v16l-11 5-11-5Z" fill={tint} />
          {p.subcategory === "衬衫外套" && <path d="M120 50v96" stroke={tint} strokeWidth="3" />}
        </g>
      );
    case "床上用品":
      return (
        <g transform="rotate(-8 120 86)">
          {[0, 1, 2].map((i) => (
            <g transform={"translate(" + i * 4 + " " + (101 - 34 * i) + ")"} key={i}>
              <rect x="46" y="0" width="141" height="45" rx="21" fill={[ink, cream, tint][i]} />
              <path
                d="M166 23H75Q60 23 57 13"
                fill="none"
                stroke="#21352833"
                strokeWidth="3"
                strokeLinecap="round"
              />
              {[86, 105, 124].map((x) => (
                <path key={x} d={"M" + x + " 3l11 17-10 20"} stroke="#fff8" fill="none" strokeWidth="2" />
              ))}
              <path d="M155 0v45h9V0" fill="#0002" />
            </g>
          ))}
        </g>
      );
    case "纸品湿巾":
      if (p.subcategory === "抽纸" || p.subcategory === "湿巾")
        return (
          <g transform="rotate(-7 120 84)">
            <path fill={cream} d="M95 91Q106 73 82 37L135 24L162 46L139 92Z" />
            <rect x="42" y="74" width="156" height="67" rx="12" fill={ink} />
            <path d="M42 120q32-30 78 0t78-5v16q0 10-10 10H52q-10 0-10-10" fill={tint} />
            <text x="120" y="104" fontSize="13" fill={cream} textAnchor="middle">
              {p.brand}
            </text>
          </g>
        );
      return (
        <g transform="rotate(6 120 90)">
          {[
            [112, 36],
            [50, 71],
          ].map(([x, y], i) => (
            <g key={x} transform={"translate(" + x + " " + y + ")"}>
              <path d="M0 0v58a43 18 0 0 0 86 0V0" fill={i ? cream : tint} />
              <path d="M63 12v56q21-4 36 6V18Z" fill={i ? "#e0e6eb" : ink} />
              <ellipse rx="43" ry="18" cx="43" fill="white" />
              <ellipse rx="15" ry="6" cx="43" fill="#a09279" />
              <path
                d="M10 25q17 11 42 6m-42 7q17 11 42 6"
                stroke={ink}
                strokeOpacity=".25"
                fill="none"
                strokeDasharray="3 3"
                strokeWidth="3"
              />
            </g>
          ))}
        </g>
      );
    case "厨房餐具":
      if (p.subcategory !== "锅具") break;
      return (
        <g transform="rotate(-13 120 80)">
          <rect x="122" y="76" width="104" height="14" rx="7" fill="#27333c" />
          <path d="M21 73q12 67 64 67t64-67" fill={ink} />
          <ellipse cx="85" cy="73" rx="65" ry="22" fill="#2c3544" stroke={cream} strokeWidth="4" />
          <ellipse cx="85" cy="77" rx="44" ry="13" fill="#ffffff14" />
        </g>
      );
  }
  const bottle = ["家清日用", "美妆个护", "饮品冲调"].includes(p.category);
  return (
    <g transform="rotate(-9 120 90)">
      {bottle ? (
        <>
          <rect x="96" y="14" width="48" height="27" rx="6" fill={ink} />
          <rect x="74" y="34" width="92" height="122" rx="24" fill={tint} />
          <rect x="74" y="56" width="92" height="80" fill={ink} />
        </>
      ) : (
        <>
          <path d="M62 26h116l-6 16 6 98-8 12H61l6-15-6-95Z" fill={ink} />
          <path d="M65 36h108M65 142h108" stroke={tint} strokeWidth="4" strokeDasharray="2 2" />
          <path d="M66 42l12 10v78l-11 10" fill="#0002" />
        </>
      )}
      <circle cx="120" cy="82" r="29" fill={cream} />
      <Icon x="102" y="64" width="36" height="36" strokeWidth={1.7} color={ink} />
      <text x="120" y="128" textAnchor="middle" fill={cream} fontSize="11" fontWeight="600">
        {p.subcategory || p.category}
      </text>
    </g>
  );
}

export function Goods({ p }: { p: Row }) {
  const hash = Array.from(String(p.model || p.category)).reduce((h, c) => h + c.charCodeAt(0), 0);
  const [background, ink, tint] = palettes[hash % palettes.length];
  return (
    <div className="art" style={{ background }}>
      <svg viewBox="0 0 240 172" role="img" aria-label={(p.subcategory || p.category) + "示意图"}>
        <Drawing p={p} ink={ink} tint={tint} />
      </svg>
    </div>
  );
}
