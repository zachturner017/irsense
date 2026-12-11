// Sensitivity sparklines: beside each numeric control, the range at Pd 0.9 as that one control sweeps its
// typical range with everything else held.  Computed by the server as a background job (preview fidelity)
// after the user has paused; any edit cancels it and starts again.  Old curves stay visible, dimmed,
// until their replacement arrives.
import { useEffect, useState } from "react";
import type { Cfg, Control, Json, Schema } from "./api";
import { fmt } from "./format";
import { isVisible } from "./schema";

export interface Curve {
  key: string;
  points: { value: number; km: number | null; status: string }[];
}
export interface Sens {
  curves: Record<string, Curve>;
  fresh: Set<string>;
  running: boolean;
  done: number;
  total: number;
}

const IDLE_MS = 1500;
const POLL_MS = 700;

export const sweepable = (c: Control) => (c.type === "float" || c.type === "int") && !!c.typical && c.control;

export function useSensitivity(schema: Schema, cfg: Cfg, enabled: boolean): Sens {
  const [state, setState] = useState<Sens>({ curves: {}, fresh: new Set(), running: false, done: 0, total: 0 });
  const cfgKey = JSON.stringify(cfg);
  useEffect(() => {
    if (!enabled) return;
    let dead = false;
    let jobId: string | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const keys = schema.controls.filter((c) => sweepable(c) && isVisible(c, cfg)).map((c) => c.key);
    setState((s) => ({ ...s, fresh: new Set(), running: false }));
    const poll = async () => {
      if (dead || !jobId) return;
      try {
        const r = await fetch(`api/sweep/${jobId}`);
        const j = (await r.json()) as { status: string; result?: { curves: Curve[] } };
        if (dead) return;
        const cs = j.result?.curves ?? [];
        setState((s) => {
          const curves = { ...s.curves };
          for (const c of cs) curves[c.key] = c;
          return { curves, fresh: new Set(cs.map((c) => c.key)), running: j.status === "queued" || j.status === "running", done: cs.length, total: keys.length };
        });
        if (j.status === "queued" || j.status === "running") timer = setTimeout(() => void poll(), POLL_MS);
      } catch {
        /* the next edit restarts it */
      }
    };
    timer = setTimeout(async () => {
      try {
        const r = await fetch("api/sensitivity", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ config: cfg as Json, keys }) });
        if (!r.ok) return;
        jobId = ((await r.json()) as { job_id: string }).job_id;
        if (dead) void fetch(`api/sweep/${jobId}`, { method: "DELETE" });
        else {
          setState((s) => ({ ...s, running: true, done: 0, total: keys.length }));
          void poll();
        }
      } catch {
        /* server unreachable: the status light shows it */
      }
    }, IDLE_MS);
    return () => {
      dead = true;
      clearTimeout(timer);
      if (jobId) void fetch(`api/sweep/${jobId}`, { method: "DELETE" });
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cfgKey, enabled, schema]);
  return state;
}

/** Tiny line of range at Pd 0.9 against the control's value, with a tick at the current value. */
export function Spark({ c, curve, value, fresh }: { c: Control; curve: Curve; value: number | null; fresh: boolean }) {
  const pts = curve.points.filter((p) => p.km !== null) as { value: number; km: number; status: string }[];
  if (pts.length < 2) return null;
  const W = 90, H = 22;
  const xs = pts.map((p) => (c.log ? Math.log(p.value) : p.value));
  const x0 = Math.min(...xs), x1 = Math.max(...xs);
  const ys = pts.map((p) => p.km);
  const y0 = Math.min(...ys), y1 = Math.max(...ys);
  const px = (x: number) => 2 + ((x - x0) / (x1 - x0 || 1)) * (W - 4);
  const py = (y: number) => H - 2 - ((y - y0) / (y1 - y0 || 1)) * (H - 4);
  const d = pts.map((p, i) => `${i ? "L" : "M"}${px(xs[i]).toFixed(1)},${py(p.km).toFixed(1)}`).join(" ");
  const flat = y1 - y0 < 0.02 * Math.max(y1, 1e-9);
  const cx = value !== null && value > 0 ? (c.log ? Math.log(value) : value) : null;
  const first = pts[0], last = pts[pts.length - 1];
  const unit = c.unit ? ` ${c.unit}` : "";
  const text = `Range at Pd 0.9 (preview fidelity): ${fmt(first.km, 3)} km at ${fmt(first.value, 3)}${unit} to ${fmt(last.km, 3)} km at ${fmt(last.value, 3)}${unit}${pts.some((p) => p.status === "beyond") ? "; the longest values are lower bounds" : ""}`;
  return (
    <span className={`spark${fresh ? "" : " stale"}`} title={text} data-testid="spark" data-key={c.key}>
      <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} role="img" aria-label={text}>
        {cx !== null && cx >= x0 && cx <= x1 && <line x1={px(cx)} x2={px(cx)} y1={0} y2={H} className="now" />}
        <path d={d} className="line" />
      </svg>
      <span className="range">{flat ? "no effect" : `${fmt(y0, 2)}–${fmt(y1, 2)} km`}</span>
    </span>
  );
}
