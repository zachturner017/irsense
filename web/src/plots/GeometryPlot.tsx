// Camera and target geometry at the selected range: side view, plan view of the target's orientation, and the field of view.
import type { Detail } from "../api";
import { fmt } from "../format";
import { Panel } from "./Panel";

const INK = "var(--text-primary)";
const MUTED = "var(--text-secondary)";
const ACCENT = "var(--series-1)";
const HOT = "var(--series-2)";

function Side({ g }: { g: NonNullable<Detail["geometry"]> }) {
  const W = 300, H = 190, pad = 28;
  const airborne = g.background !== "same";
  const xFar = g.background === "ground" && g.background_ground_range_m ? g.background_ground_range_m : g.ground_range_m;
  const xmax = Math.max(xFar, g.ground_range_m, 1) * 1.06;
  const ymax = Math.max(g.sensor_alt_m, g.target_alt_m, 1) * 1.2;
  const sx = (W - 2 * pad) / xmax, sy = (H - 2 * pad) / ymax;
  const X = (m: number) => pad + m * sx, Y = (m: number) => H - pad - m * sy;
  const half = (g.fov_v_deg / 2) * (Math.PI / 180), d = (g.depression_deg * Math.PI) / 180;
  const R = Math.hypot(g.ground_range_m, g.sensor_alt_m - g.target_alt_m);
  const ray = (ang: number) => [X(R * Math.cos(ang)), Y(g.sensor_alt_m - R * Math.sin(ang))] as const;
  const a1 = ray(d - half), a2 = ray(d + half);
  const tx = X(g.ground_range_m), ty = Y(g.target_alt_m), gy = Y(0);
  const sxp = X(0), syp = Y(g.sensor_alt_m);
  // continuation behind the target: to the ground point, or a short arrow toward the sky
  const bx = g.background === "ground" && g.background_ground_range_m ? X(g.background_ground_range_m) : null;
  const len = Math.hypot(tx - sxp, ty - syp) || 1;
  const ux = (tx - sxp) / len, uy = (ty - syp) / len;               // screen-space direction of the line of sight
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Side view of sensor, line of sight and target" className="geo">
      <title>Side view</title>
      <line x1={pad} y1={gy} x2={W - pad / 2} y2={gy} stroke={MUTED} />
      <polygon points={`${sxp},${syp} ${a1[0]},${a1[1]} ${a2[0]},${a2[1]}`} fill={ACCENT} opacity={0.12} />
      <line x1={sxp} y1={syp} x2={tx} y2={ty} stroke={ACCENT} strokeWidth={1.5} />
      {bx !== null && <line x1={tx} y1={ty} x2={bx} y2={gy} stroke={ACCENT} strokeWidth={1.2} strokeDasharray="4 3" />}
      {g.background === "sky" && <line x1={tx} y1={ty} x2={tx + 26 * ux} y2={ty + 26 * uy} stroke={ACCENT} strokeWidth={1.2} strokeDasharray="4 3" />}
      <line x1={sxp} y1={syp} x2={sxp} y2={gy} stroke={MUTED} strokeDasharray="3 3" />
      <line x1={sxp} y1={gy + 10} x2={tx} y2={gy + 10} stroke={MUTED} />
      {airborne && <line x1={tx} y1={ty} x2={tx} y2={gy} stroke={MUTED} strokeDasharray="2 3" />}
      <circle cx={sxp} cy={syp} r={4} fill={INK} />
      <rect x={tx - 3} y={ty - 3} width={6} height={6} fill={HOT} />
      <text x={sxp + 5} y={(syp + gy) / 2} fontSize={10} fill={INK}>{fmt(g.sensor_alt_m, 4)} m</text>
      <text x={(sxp + tx) / 2} y={gy + 22} fontSize={10} fill={INK} textAnchor="middle">ground range {fmt(g.ground_range_m / 1000, 3)} km</text>
      <text x={(sxp + tx) / 2 + 6} y={(syp + ty) / 2 - 6} fontSize={10} fill={ACCENT}>slant {fmt(g.range_km, 3)} km</text>
      <text x={W - pad} y={16} fontSize={10} fill={INK} textAnchor="end">{g.depression_deg >= 0 ? "depression" : "elevation"} {fmt(Math.abs(g.depression_deg), 3)}°, vertical FOV {fmt(g.fov_v_deg, 3)}°</text>
      {airborne && <text x={tx + 4} y={(ty + gy) / 2 + 3} fontSize={9} fill={MUTED}>{fmt(g.target_alt_m, 4)} m</text>}
      {airborne && (
        <text x={Math.min(tx + 6, W - 70)} y={ty + (g.background === "sky" ? -22 : 24)} fontSize={9} fill={MUTED}>behind target: {g.background}</text>
      )}
      {!airborne && <text x={tx - 8} y={ty - 12} fontSize={9} fill={MUTED} textAnchor="end">target (marker, not to scale)</text>}
    </svg>
  );
}

function Plan({ g }: { g: NonNullable<Detail["geometry"]> }) {
  const W = 220, H = 190, cx = W / 2, cy = 82;
  const ext = Math.max(g.target.length_m, g.target.width_m, 1);
  const s = 70 / ext;
  const pts = g.top.corners.map(([x, y]) => [cx + (x - g.top.target_xy[0]) * s, cy - (y - g.top.target_xy[1]) * s] as const);
  const a = (-g.look_azimuth_deg * Math.PI) / 180;
  const nx = 22 + 14 * Math.sin(a), ny = 30 - 14 * Math.cos(a);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Plan view of target orientation" className="geo">
      <title>Plan view</title>
      <polygon points={pts.map((p) => p.join(",")).join(" ")} fill={HOT} opacity={0.35} stroke={HOT} />
      {(() => {
        const mid = (i: number, j: number) => [(pts[i][0] + pts[j][0]) / 2, (pts[i][1] + pts[j][1]) / 2] as const;
        const n = mid(0, 3), t = mid(1, 2);
        const hot = g.hotspot.area_m2 > 0 ? (g.hotspot.face === "nose" ? n : t) : null;
        return (
          <>
            <text x={n[0]} y={n[1]} fontSize={9} fill={MUTED} textAnchor="middle" dy={n[1] > cy ? 12 : -4}>nose</text>
            <text x={t[0]} y={t[1]} fontSize={9} fill={MUTED} textAnchor="middle" dy={t[1] > cy ? 12 : -4}>tail</text>
            {hot && <circle cx={hot[0]} cy={hot[1]} r={4} fill="var(--error)" />}
          </>
        );
      })()}
      <line x1={cx} y1={H - 12} x2={cx} y2={cy + 66} stroke={ACCENT} strokeWidth={1.5} />
      <polygon points={`${cx - 4},${cy + 66} ${cx + 4},${cy + 66} ${cx},${cy + 56}`} fill={ACCENT} />
      <text x={cx + 8} y={H - 16} fontSize={10} fill={ACCENT}>to the target</text>
      <text x={cx} y={14} fontSize={10} fill={INK} textAnchor="middle">aspect {fmt(g.aspect_deg, 3)}° · {fmt(g.target.length_m, 3)} × {fmt(g.target.width_m, 3)} m</text>
      <circle cx={22} cy={30} r={14} fill="none" stroke={MUTED} />
      <line x1={22} y1={30} x2={nx} y2={ny} stroke={INK} strokeWidth={1.5} />
      <text x={nx + (nx > 22 ? 3 : -9)} y={ny + (ny < 30 ? -2 : 8)} fontSize={9} fill={INK}>N</text>
    </svg>
  );
}

function Fov({ g }: { g: NonNullable<Detail["geometry"]> }) {
  const W = 220, H = 190, pad = 14;
  const aspect = g.fov.nx / g.fov.ny;
  const fw = Math.min(W - 2 * pad, (H - 2 * pad - 20) * aspect), fh = fw / aspect;
  const x0 = (W - fw) / 2, y0 = 12;
  const bw = Math.max(g.fov.frac_w * fw, 3), bh = Math.max(g.fov.frac_h * fh, 3);
  const small = g.fov.frac_w * fw < 3 || g.fov.frac_h * fh < 3;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Target in the sensor field of view" className="geo">
      <title>Field of view</title>
      <rect x={x0} y={y0} width={fw} height={fh} fill="none" stroke={INK} />
      <rect x={x0 + fw / 2 - bw / 2} y={y0 + fh / 2 - bh / 2} width={bw} height={bh} fill={HOT} opacity={0.6} />
      {small && <circle cx={x0 + fw / 2} cy={y0 + fh / 2} r={9} fill="none" stroke={HOT} />}
      <text x={x0 + fw / 2} y={y0 + fh + 14} fontSize={10} fill={INK} textAnchor="middle">{fmt(g.fov_h_deg, 3)}° × {fmt(g.fov_v_deg, 3)}° ({g.fov.nx} × {g.fov.ny} px)</text>
      <text x={x0 + fw / 2} y={y0 + fh + 28} fontSize={10} fill={HOT} textAnchor="middle" data-testid="geo-pixels">target {fmt(g.fov.pix_w, 3)} × {fmt(g.fov.pix_h, 3)} px</text>
    </svg>
  );
}

export function GeometryPlot({ detail }: { detail: Detail | undefined }) {
  const g = detail?.geometry;
  return (
    <Panel
      id="geometry"
      title={`8 · Camera and target geometry at ${g ? fmt(g.range_km, 3) : "–"} km`}
      note={
        g ? (
          <>
            Top: side view to scale (flat-earth drawing; the target is a marker; dashed: what lies behind the target, the ground or the sky). Bottom left: the target seen from above at its aspect angle (line of sight points up; the N dial shows the look azimuth {fmt(g.look_azimuth_deg, 3)}°).
            Visible faces (share of the silhouette): {Object.entries(g.faces).filter(([, v]) => v > 0.0005).map(([k, v]) => `${k.replace("hotspot", "hot spot")} ${fmt(100 * v, 3)} %`).join(", ")}. Bottom right: the field of view with the target silhouette to scale ({fmt(g.footprint_m.across, 3)} m across by {fmt(g.footprint_m.vertical_extent, 3)} m in the image).
          </>
        ) : (
          "Waiting for a result…"
        )
      }
    >
      {g ? (
        <div className="geo-row">
          <Side g={g} />
          <Plan g={g} />
          <Fov g={g} />
        </div>
      ) : (
        <p className="empty">No geometry.</p>
      )}
    </Panel>
  );
}
