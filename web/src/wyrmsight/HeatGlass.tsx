// The heat-glass view (art brief, section 1): what the instrument sees. Never painted: the game fills the drake's
// silhouette mask (art D1, pixel-aligned with the painting) with a brightness set by the simulator's numbers, inside
// the brass lens frame (art L1). White-hot, as real thermal displays are commonly shown: cold sky near-black, the
// hottest thing in view warm white, and every glass in one figure shares one scale so brighter means more heat-light.

const ART = "wyrmsight/art";
// the perched drake's heat mask (art D1 -heat): white body on transparency, same canvas as the painting
const MASK = `url(${ART}/drake/copper-drake-perched-heat-480.webp)`;
const COLD: [number, number, number] = [0x0b, 0x0b, 0x10];   // #0B0B10, cold sky
const HOT: [number, number, number] = [0xff, 0xf4, 0xdc];    // #FFF4DC, the hottest thing in view

/** White-hot grey for a level from 0 (cold sky) to 1 (hottest in view), linear in captured heat-light. */
export function whiteHot(level: number): string {
  const t = Math.min(1, Math.max(0, level));
  const c = COLD.map((lo, i) => Math.round(lo + (HOT[i] - lo) * t));
  return `rgb(${c[0]}, ${c[1]}, ${c[2]})`;
}

export interface Pane { label: string; value: number; note: string }

/** One glass per band, on a shared scale: the band that catches the most heat-light draws the drake warm white. */
export function HeatGlass({ panes, caption }: { panes: Pane[]; caption: string }) {
  const top = Math.max(...panes.map((p) => p.value), 0);
  return (
    <figure className="ws-heatglass" data-testid="ws-heatglass">
      <div className="ws-heatglass-row">
        {panes.map((p) => {
          const level = top > 0 ? p.value / top : 0;
          return (
            <div key={p.label} className="ws-heatglass-pane" data-testid="ws-heatglass-pane" data-level={level.toFixed(4)}>
              <div className="ws-glass">
                <span className="ws-glass-view">
                  <span className="ws-glass-drake" style={{ backgroundColor: whiteHot(level), maskImage: MASK, WebkitMaskImage: MASK }} />
                </span>
                <img className="ws-glass-frame" src={`${ART}/lens/heat-glass-round-640.webp`}
                  srcSet={`${ART}/lens/heat-glass-round-320.webp 320w, ${ART}/lens/heat-glass-round-640.webp 640w`}
                  sizes="(max-width: 600px) 44vw, 260px" width={640} height={640} alt="" decoding="async" />
              </div>
              <p className="ws-glass-label"><strong>{p.label}</strong><br />{p.note}</p>
            </div>
          );
        })}
      </div>
      <figcaption className="ws-note">{caption}</figcaption>
    </figure>
  );
}
