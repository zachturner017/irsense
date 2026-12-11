// The left rail: one control per config key, generated from the schema.  Each control edits exactly
// one key.  Sliders span the typical range (widened to include the current value); the number box
// accepts any value inside the hard limits.
import { memo, useEffect, useId, useState } from "react";
import type { Cfg, Control, Json, Notice, Schema } from "./api";
import { fmt } from "./format";
import { getPath, isVisible } from "./schema";
import { type Curve, type Sens, Spark } from "./Sensitivity";

type OnChange = (key: string, value: Json) => void;

const POS = 400; // slider positions

function limits(c: Control, v: number | null): [number, number] {
  let lo: number, hi: number;
  if (c.typical) [lo, hi] = c.typical;
  else if (c.min !== null && c.max !== null) [lo, hi] = [c.min, c.max];
  else {
    const base = v && v !== 0 ? Math.abs(v) : 1;
    [lo, hi] = [c.min ?? -10 * base, c.max ?? 10 * base];
  }
  if (v !== null && Number.isFinite(v)) {
    lo = Math.min(lo, v);
    hi = Math.max(hi, v);
  }
  if (c.min !== null) lo = Math.max(lo, c.min);
  if (c.max !== null) hi = Math.min(hi, c.max);
  return [lo, hi];
}

function toPos(c: Control, v: number, lo: number, hi: number): number {
  if (hi <= lo) return 0;
  if (c.log && lo > 0) return Math.round((POS * Math.log(v / lo)) / Math.log(hi / lo));
  return Math.round((POS * (v - lo)) / (hi - lo));
}

function fromPos(c: Control, p: number, lo: number, hi: number): number {
  let v = c.log && lo > 0 ? lo * Math.pow(hi / lo, p / POS) : lo + ((hi - lo) * p) / POS;
  if (c.type === "int") return Math.round(v);
  if (c.step && !c.log) v = Math.round(v / c.step) * c.step;
  return +v.toPrecision(c.log ? 3 : 4);
}

export function checkNumber(c: Control, v: number): string | null {
  if (!Number.isFinite(v)) return "not a number";
  if (c.type === "int" && !Number.isInteger(v)) return "must be a whole number";
  if (c.min !== null && (c.exclusive_min ? v <= c.min : v < c.min)) return `must be ${c.exclusive_min ? ">" : "≥"} ${c.min}`;
  if (c.max !== null && (c.exclusive_max ? v >= c.max : v > c.max)) return `must be ${c.exclusive_max ? "<" : "≤"} ${c.max}`;
  return null;
}

/** Number box that keeps the user's text while it is invalid and reports why. */
function NumberBox({ c, value, onCommit, label, disabled }: { c: Control; value: number | null; onCommit: (v: number) => void; label: string; disabled?: boolean }) {
  const [text, setText] = useState(value === null ? "" : String(value));
  const [err, setErr] = useState<string | null>(null);
  // follow outside changes (slider, preset, file load) unless the box already shows that value;
  // an invalid entry being typed never changes ``value``, so it is left alone
  useEffect(() => {
    setText((t) => (value === null ? "" : t.trim() !== "" && Number(t) === value ? t : String(value)));
    setErr(null);
  }, [value]);
  const commit = (s: string) => {
    const v = Number(s.trim());
    const e = s.trim() === "" ? "required" : checkNumber(c, v);
    setErr(e);
    if (!e && v !== value) onCommit(v);
  };
  return (
    <>
      <input
        className={`num${err ? " invalid" : ""}`}
        type="text"
        inputMode="decimal"
        aria-label={label}
        aria-invalid={!!err}
        title={err ?? undefined}
        value={text}
        disabled={disabled}
        onBlur={(e) => commit(e.currentTarget.value)}
        onChange={(e) => {
          setText(e.currentTarget.value);
          const v = Number(e.currentTarget.value.trim());
          if (e.currentTarget.value.trim() !== "" && !checkNumber(c, v)) {
            setErr(null);
            if (v !== value) onCommit(v);
          } else setErr(e.currentTarget.value.trim() === "" ? "required" : checkNumber(c, v));
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter") commit(e.currentTarget.value);
        }}
      />
      {err && <span className="err" role="alert">{err}</span>}
    </>
  );
}

function NumericControl({ c, value, onChange, disabled, curve, fresh }: { c: Control; value: number | null; onChange: (v: number) => void; disabled?: boolean; curve?: Curve; fresh?: boolean }) {
  const v = value ?? (typeof c.default === "number" ? c.default : c.typical?.[0] ?? 0);
  const [lo, hi] = limits(c, v);
  return (
    <div className="numeric">
      <input
        type="range"
        min={0}
        max={POS}
        step={1}
        value={toPos(c, v, lo, hi)}
        aria-label={c.label}
        aria-valuetext={`${fmt(v, 4)} ${c.unit}`}
        disabled={disabled}
        onChange={(e) => onChange(fromPos(c, Number(e.currentTarget.value), lo, hi))}
      />
      <NumberBox c={c} value={value} onCommit={onChange} label={`${c.label} value`} disabled={disabled} />
      {curve && <Spark c={c} curve={curve} value={value} fresh={!!fresh} />}
    </div>
  );
}

function CloudLayers({ c, value, onChange }: { c: Control; value: Json; onChange: (v: Json) => void }) {
  const rows = (Array.isArray(value) ? value : []) as Record<string, number>[];
  const fields = Object.entries(c.item_schema ?? {});
  const set = (i: number, k: string, v: number) => onChange(rows.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  return (
    <div className="list-editor">
      {rows.map((r, i) => (
        <div className="list-row" key={i}>
          {fields.map(([k, f]) => (
            <label key={k}>
              <span>
                {k} {f.unit && <small>[{f.unit}]</small>}
              </span>
              <input
                type="number"
                value={r[k] ?? f.default ?? 0}
                min={f.min}
                max={f.max}
                aria-label={`layer ${i + 1} ${k}`}
                onChange={(e) => {
                  const n = Number(e.currentTarget.value);
                  if (Number.isFinite(n)) set(i, k, n);
                }}
              />
            </label>
          ))}
          <button type="button" className="small" aria-label={`remove layer ${i + 1}`} onClick={() => onChange(rows.filter((_, j) => j !== i))}>
            ✕
          </button>
        </div>
      ))}
      <button type="button" className="small" onClick={() => onChange([...rows, { base_m: 1500, top_m: 2000, ext_km1: 45 }])}>
        Add layer
      </button>
    </div>
  );
}

const ControlRow = memo(function ControlRow({ c, value, onChange, notices, curve, fresh }: { c: Control; value: Json | undefined; onChange: OnChange; notices?: Notice[]; curve?: Curve; fresh?: boolean }) {
  const id = useId();
  const changed = JSON.stringify(value) !== JSON.stringify(c.default);
  const set = (v: Json) => onChange(c.key, v);
  let body: React.ReactNode;
  switch (c.type) {
    case "float":
    case "int": {
      const num = typeof value === "number" ? value : null;
      if (c.nullable) {
        body = (
          <>
            <label className="inline">
              <input type="checkbox" checked={num !== null} onChange={(e) => set(e.currentTarget.checked ? (typeof c.default === "number" ? c.default : c.typical?.[0] ?? c.min ?? 1) : null)} />
              <span>{num === null ? "not set" : "set"}</span>
            </label>
            {num !== null && <NumericControl c={c} value={num} onChange={set} curve={curve} fresh={fresh} />}
          </>
        );
      } else body = <NumericControl c={c} value={num} onChange={set} curve={curve} fresh={fresh} />;
      break;
    }
    case "float_or_choice": {
      const auto = typeof value === "string";
      body = (
        <>
          {c.choices?.map((ch) => (
            <label className="inline" key={ch}>
              <input type="checkbox" checked={value === ch} onChange={(e) => set(e.currentTarget.checked ? ch : typeof c.default === "number" ? c.default : c.typical?.[0] ?? 1)} />
              <span>{ch}</span>
            </label>
          ))}
          {!auto && <NumericControl c={c} value={typeof value === "number" ? value : null} onChange={set} />}
        </>
      );
      break;
    }
    case "bool":
      body = (
        <label className="inline">
          <input type="checkbox" id={id} checked={value === true} onChange={(e) => set(e.currentTarget.checked)} />
          <span>{value ? "on" : "off"}</span>
        </label>
      );
      break;
    case "enum":
      body = (
        <select id={id} value={String(value)} onChange={(e) => set(e.currentTarget.value)}>
          {c.choices?.map((ch) => (
            <option key={ch} value={ch}>
              {ch.replace(/_/g, " ")}
            </option>
          ))}
        </select>
      );
      break;
    case "string":
      body = <input id={id} type="text" value={String(value ?? "")} maxLength={80} onChange={(e) => set(e.currentTarget.value)} />;
      break;
    case "int_pair": {
      const pair = (Array.isArray(value) ? value : [0, 0]) as number[];
      body = (
        <div className="pair">
          {[0, 1].map((i) => (
            <input
              key={i}
              type="number"
              min={1}
              max={16384}
              step={1}
              aria-label={`${c.label} ${i ? "rows" : "columns"}`}
              value={pair[i]}
              onChange={(e) => {
                const n = Math.round(Number(e.currentTarget.value));
                if (n >= 1 && n <= 16384) set(i ? [pair[0], n] : [n, pair[1]]);
              }}
            />
          ))}
          <span className="unit">px</span>
        </div>
      );
      break;
    }
    case "list":
      body = <CloudLayers c={c} value={value ?? []} onChange={set} />;
      break;
    default:
      return null;
  }
  return (
    <div className={`control${changed ? " changed" : ""}`} data-key={c.key}>
      <div className="control-head">
        <label htmlFor={id} title={c.help}>
          {c.label}
        </label>
        {c.unit && <span className="unit">{c.unit}</span>}
        {notices && (
          <span className="amber-badge" title={notices.map((n) => `${n.module}: ${n.reason}`).join("\n")} data-testid="amber-badge">
            <span aria-hidden>⚠</span> {[...new Set(notices.map((n) => n.label))].join(", ")}
          </span>
        )}
        {changed && (
          <button type="button" className="reset" title={`Reset to default (${JSON.stringify(c.default)})`} aria-label={`Reset ${c.label}`} onClick={() => set(c.default)}>
            ↺
          </button>
        )}
      </div>
      {body}
      <div className="control-help">
        {c.help}
        {c.typical && (
          <span className="typ">
            {" "}
            Typical {fmt(c.typical[0])}–{fmt(c.typical[1])}
            {c.unit ? ` ${c.unit}` : ""}.
          </span>
        )}
        {c.valid && <span className="valid"> {c.valid}</span>}
      </div>
      {notices?.map((n, i) => (
        <div className="amber-note" key={i}>
          {n.reason} <span className="hint">({n.module})</span>
        </div>
      ))}
    </div>
  );
});

export function Controls({ schema, cfg, onChange, defaults, notices, sens }: { schema: Schema; cfg: Cfg; onChange: OnChange; defaults: Cfg; notices?: Record<string, Notice[]>; sens?: Sens }) {
  const [filter, setFilter] = useState("");
  const f = filter.trim().toLowerCase();
  return (
    <nav className="rail" aria-label="Simulation inputs">
      <input className="filter" type="search" placeholder="Find a control…" aria-label="Find a control" value={filter} onChange={(e) => setFilter(e.currentTarget.value)} />
      {schema.groups.map((g) => {
        const cs = schema.controls.filter(
          (c) => c.group === g.id && isVisible(c, cfg) && (!f || c.label.toLowerCase().includes(f) || c.key.toLowerCase().includes(f) || c.help.toLowerCase().includes(f)),
        );
        if (!cs.length) return null;
        const nChanged = cs.filter((c) => JSON.stringify(getPath(cfg, c.key)) !== JSON.stringify(getPath(defaults, c.key))).length;
        return (
          <details key={g.id} open={g.id !== "meta" || !!f} className="group" data-group={g.id}>
            <summary>
              {g.label}
              {nChanged > 0 && <span className="badge" title="changed from default">{nChanged}</span>}
              {cs.some((c) => notices?.[c.key]) && (
                <span className="amber-dot" title="An input in this group has a validity notice" aria-label="validity notice">
                  ⚠
                </span>
              )}
            </summary>
            {cs.map((c) => (
              <ControlRow key={c.key} c={c} value={getPath(cfg, c.key)} onChange={onChange} notices={notices?.[c.key]} curve={sens?.curves[c.key]} fresh={sens?.fresh.has(c.key)} />
            ))}
          </details>
        );
      })}
    </nav>
  );
}
