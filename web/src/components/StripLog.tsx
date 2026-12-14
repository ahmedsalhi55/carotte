"use client";

import type { AssayRow, LithologyRow } from "@/lib/types";

/** Rock families recognised in English and French log descriptions. Colours follow the
 *  usual drafting conventions loosely (intrusives pinkish, volcanics green-grey, veins pale). */
const FAMILIES: [RegExp, string, string][] = [
  [/core lost|carotte perdue|perte/i, "#ffffff", "core lost"],
  [/casing|overburden|mort|tubage|ob\b/i, "#e8e2d4", "casing / overburden"],
  [/quartz|vein|veine|tourmaline|stringer/i, "#f1ecdf", "quartz / vein"],
  [/granodiorit|diorit|granit|tonalit|porphyr|intrusi|syenit|gabbro|felsite/i, "#d9b9a8", "intrusive"],
  [/tuff|tuf|agglomer|fragment|pyroclast/i, "#a9b8a3", "tuff / fragmental"],
  [/andesit|basalt|lava|volcan|amygd|pillow/i, "#7f9a86", "mafic–intermediate volcanic"],
  [/schist|shear|cisaill|mylonit|chlorit|sericit/i, "#8f989c", "schist / shear"],
  [/rhyolit|dacit|felsic/i, "#c7c2b0", "felsic volcanic"],
  [/sulph|sulfur|pyrit|pyrrhot|chalcop/i, "#c9a75a", "sulphide-rich"],
  [/fault|faille|gouge/i, "#6b6f73", "fault"],
];

export function rockColor(desc: string | null): { color: string; family: string } {
  for (const [re, color, family] of FAMILIES) {
    if (desc && re.test(desc)) return { color, family };
  }
  return { color: "#c4c6c3", family: "other" };
}

interface Props {
  lithology: LithologyRow[];
  assays: AssayRow[];
  lengthM: number | null;
  selected: string | null;
  onSelect: (table: "lithology" | "assays", rowId: string) => void;
}

const H = 560;

/** Downhole strip: lithology column (main units, nested sub-units drawn narrower) and gold
 *  as horizontal bars on a log scale. Depths in metres. */
export function StripLog({ lithology, assays, lengthM, selected, onSelect }: Props) {
  const depths = [
    ...lithology.flatMap((r) => [r.from_m, r.to_m]),
    ...assays.flatMap((r) => [r.from_m, r.to_m]),
    lengthM,
  ].filter((v): v is number => v !== null && v !== undefined);
  if (depths.length === 0) {
    return (
      <div className="flex h-40 items-center justify-center px-3 text-center text-[12px] text-ink-3">
        No depths in metres yet (depth unit unknown).
      </div>
    );
  }
  const top = Math.min(...depths, 0);
  const bottom = Math.max(...depths);
  const y = (d: number) => ((d - top) / Math.max(bottom - top, 1)) * H;
  const ticks = niceTicks(top, bottom, 8);
  const auMax = Math.max(1, ...assays.map((a) => a.au_gpt ?? 0));
  const ax = (v: number) => (Math.log10(1 + v) / Math.log10(1 + auMax)) * 46;

  // A row inside an earlier, longer unit is a logged sub-unit: draw it narrower, on the right.
  const nested = new Set<string>();
  for (const r of lithology) {
    if (r.from_m === null || r.to_m === null) continue;
    for (const o of lithology) {
      if (o.row_id === r.row_id || o.from_m === null || o.to_m === null) continue;
      if (o.from_m <= r.from_m && o.to_m >= r.to_m && o.to_m - o.from_m > r.to_m - r.from_m) {
        nested.add(r.row_id);
        break;
      }
    }
  }

  return (
    <svg viewBox={`0 0 150 ${H + 16}`} className="w-full" role="img" aria-label="Downhole strip log">
      <g transform="translate(0,8)">
        {ticks.map((d) => (
          <g key={d}>
            <line x1={30} x2={146} y1={y(d)} y2={y(d)} stroke="#ece9e2" />
            <text x={27} y={y(d) + 3} textAnchor="end" fontSize={8} fill="#7c838c" fontFamily="IBM Plex Mono">
              {d}
            </text>
          </g>
        ))}
        {lithology.map((r) => {
          if (r.from_m === null || r.to_m === null || r.to_m <= r.from_m) return null;
          const { color, family } = rockColor(r.description_raw ?? r.rock_code_raw);
          const isNested = nested.has(r.row_id);
          const x = isNested ? 58 : 32;
          const w = isNested ? 22 : 48;
          const sel = selected === r.row_id;
          return (
            <rect
              key={r.row_id}
              x={x}
              y={y(r.from_m)}
              width={w}
              height={Math.max(y(r.to_m) - y(r.from_m), 0.8)}
              fill={color}
              stroke={sel ? "#a4471e" : family === "core lost" ? "#b9b2a3" : "#5f656b"}
              strokeWidth={sel ? 1.6 : 0.3}
              strokeDasharray={family === "core lost" ? "1.5 1.5" : undefined}
              className="cursor-pointer"
              onClick={() => onSelect("lithology", r.row_id)}
            >
              <title>{`${r.from_m.toFixed(2)}–${r.to_m.toFixed(2)} m · ${family}\n${r.description_raw ?? ""}`}</title>
            </rect>
          );
        })}
        <line x1={92} x2={92} y1={0} y2={H} stroke="#dedad1" />
        {assays.map((a) => {
          if (a.from_m === null || a.to_m === null) return null;
          const mid = (y(a.from_m) + y(a.to_m)) / 2;
          const h = Math.max(y(a.to_m) - y(a.from_m), 1.2);
          const sel = selected === a.row_id;
          if (a.below_detection || a.au_gpt === null) {
            return (
              <rect
                key={a.row_id}
                x={92}
                y={mid - 0.6}
                width={2}
                height={1.2}
                fill="#b9b2a3"
                className="cursor-pointer"
                onClick={() => onSelect("assays", a.row_id)}
              >
                <title>{`${a.from_m.toFixed(2)}–${a.to_m.toFixed(2)} m · Au ${a.au_value_raw ?? "—"}`}</title>
              </rect>
            );
          }
          return (
            <rect
              key={a.row_id}
              x={92}
              y={mid - h / 2}
              width={Math.max(ax(a.au_gpt), 1.5)}
              height={h}
              fill={sel ? "#a4471e" : "#c9a75a"}
              className="cursor-pointer"
              onClick={() => onSelect("assays", a.row_id)}
            >
              <title>{`${a.from_m.toFixed(2)}–${a.to_m.toFixed(2)} m · Au ${a.au_gpt.toFixed(3)} g/t (${a.au_value_raw} ${a.au_unit_raw ?? ""})`}</title>
            </rect>
          );
        })}
        <text x={56} y={-1} textAnchor="middle" fontSize={7.5} fill="#7c838c">
          lithology
        </text>
        <text x={117} y={-1} textAnchor="middle" fontSize={7.5} fill="#7c838c">
          Au g/t (log)
        </text>
      </g>
    </svg>
  );
}

function niceTicks(a: number, b: number, n: number): number[] {
  const span = Math.max(b - a, 1);
  const raw = span / n;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const out: number[] = [];
  for (let v = Math.ceil(a / step) * step; v <= b + 1e-9; v += step) out.push(Math.round(v * 100) / 100);
  return out;
}
