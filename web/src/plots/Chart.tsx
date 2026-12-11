// Thin React wrapper around uPlot.  The chart is rebuilt only when ``signature`` changes (series set,
// axes, theme); ordinary updates go through setData so dragging stays at frame rate.
import { useEffect, useRef } from "react";
import uPlot from "uplot";

export interface ChartProps {
  signature: string;
  build: (width: number, height: number) => uPlot.Options;
  data: uPlot.AlignedData;
  height: number;
  /** Called after creation and after every data update. */
  onChart?: (u: uPlot) => void;
  ariaLabel: string;
  /** Changing this redraws the overlays (markers drawn in hooks) without new data. */
  redrawKey?: string | number;
}

export function Chart({ signature, build, data, height, onChart, ariaLabel, redrawKey }: ChartProps) {
  const host = useRef<HTMLDivElement>(null);
  const plot = useRef<uPlot | null>(null);
  const buildRef = useRef(build);
  buildRef.current = build;
  const dataRef = useRef(data);
  dataRef.current = data;
  const cb = useRef(onChart);
  cb.current = onChart;

  useEffect(() => {
    const el = host.current!;
    const width = Math.max(200, el.clientWidth);
    const u = new uPlot(buildRef.current(width, height), dataRef.current, el);
    plot.current = u;
    (el as HTMLDivElement & { __uplot?: uPlot }).__uplot = u;
    cb.current?.(u);
    const ro = new ResizeObserver(() => {
      const w = Math.max(200, el.clientWidth);
      if (Math.abs(w - u.width) > 1) u.setSize({ width: w, height });
    });
    ro.observe(el);
    return () => {
      ro.disconnect();
      u.destroy();
      plot.current = null;
    };
  }, [signature, height]);

  useEffect(() => {
    const u = plot.current;
    if (!u) return;
    u.setData(data);
    cb.current?.(u);
  }, [data]);

  useEffect(() => {
    plot.current?.redraw(false);
  }, [redrawKey]);

  return <div className="chart" ref={host} role="img" aria-label={ariaLabel} />;
}

/** Shared axis styling. */
export function axis(t: { ink2: string; grid: string; axis: string; font: string }, label: string, extra: Partial<uPlot.Axis> = {}): uPlot.Axis {
  return {
    label,
    stroke: t.ink2,
    font: t.font,
    labelFont: t.font,
    grid: { stroke: t.grid, width: 1 },
    ticks: { stroke: t.axis, width: 1, size: 4 },
    size: 48,
    labelSize: 18,
    ...extra,
  };
}

/** Draw a vertical marker line (and optional label) at x in data units. */
export function vline(u: uPlot, x: number, color: string, dash: number[] = [], label?: string, labelTop = 0) {
  if (!Number.isFinite(x)) return;
  const px = u.valToPos(x, "x", true);
  const { top, height, left, width } = u.bbox;
  if (px < left - 0.5 || px > left + width + 0.5) return;
  const ctx = u.ctx;
  ctx.save();
  ctx.strokeStyle = color;
  ctx.lineWidth = 1.5 * devicePixelRatio;
  ctx.setLineDash(dash.map((d) => d * devicePixelRatio));
  ctx.beginPath();
  ctx.moveTo(px, top);
  ctx.lineTo(px, top + height);
  ctx.stroke();
  if (label) {
    ctx.setLineDash([]);
    ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue("--text-primary");
    ctx.font = `${11 * devicePixelRatio}px ${getComputedStyle(document.documentElement).getPropertyValue("--font")}`;
    const tw = ctx.measureText(label).width;
    const right = px + 4 * devicePixelRatio + tw < left + width;
    ctx.textAlign = right ? "left" : "right";
    ctx.fillText(label, px + (right ? 4 : -4) * devicePixelRatio, top + (12 + labelTop) * devicePixelRatio);
  }
  ctx.restore();
}

/** Horizontal line at y on scale ``scale``. */
export function hline(u: uPlot, y: number, scale: string, color: string, dash: number[] = [], label?: string) {
  if (!Number.isFinite(y)) return;
  const py = u.valToPos(y, scale, true);
  const { top, height, left, width } = u.bbox;
  if (py < top || py > top + height) return;
  const ctx = u.ctx;
  ctx.save();
  ctx.strokeStyle = color;
  ctx.lineWidth = 1.5 * devicePixelRatio;
  ctx.setLineDash(dash.map((d) => d * devicePixelRatio));
  ctx.beginPath();
  ctx.moveTo(left, py);
  ctx.lineTo(left + width, py);
  ctx.stroke();
  if (label) {
    ctx.setLineDash([]);
    ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue("--text-secondary");
    ctx.font = `${11 * devicePixelRatio}px ${getComputedStyle(document.documentElement).getPropertyValue("--font")}`;
    ctx.textAlign = "right";
    ctx.fillText(label, left + width - 4 * devicePixelRatio, py - 4 * devicePixelRatio);
  }
  ctx.restore();
}
