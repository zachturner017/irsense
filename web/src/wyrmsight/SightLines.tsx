// The sight-lines pictogram for Climb Above It (2.3), shown in the debrief once the prediction is graded: two sight lines
// of the same length to the same low drake, one from a low patrol and one from a high patrol, over haze that thins
// steadily with height (the engine's haze and water vapour fall off smoothly with height; there is no layer top).
// The bold stretch of each line is where it runs through the thickest air near the ground. A schematic, not to
// scale, with no numbers on it: the reach numbers are in the reason notes, which the tests check against the engine.

/** Puzzles whose debrief shows the pictogram once the prediction's answer is shown. */
export const SIGHT_LINES = new Set(["ch2-p3-climb"]);

// drawing coordinates (viewBox 660 x 380): ground at y 360, the drake low at the left, both patrols the same
// distance from it (490.3); "thickest air" is drawn below y 292
const GROUND = 360;
const DRAKE = { x: 60, y: 340 };
const LOW = { x: 540, y: 240 };
const HIGH = { x: 460, y: 56.45 };
const R = Math.hypot(LOW.x - DRAKE.x, LOW.y - DRAKE.y);
const THICK = 292;

/** Where the line from the drake to `p` leaves the thickest air. */
function leavesThick(p: { x: number; y: number }) {
  const t = (DRAKE.y - THICK) / (DRAKE.y - p.y);
  return { x: DRAKE.x + t * (p.x - DRAKE.x), y: THICK };
}

// haze strength by height, fading smoothly upward (shape only: thickest at the ground, gone by the top)
const HAZE_STOPS: [number, number][] = [[0, 0], [0.3, 0.03], [0.5, 0.08], [0.65, 0.15], [0.76, 0.25], [0.86, 0.38], [1, 0.55]];

const INK = "#2b2116";
const LOW_INK = "#6b230c";     // dark rust
const HIGH_INK = "#0f4540";    // deep teal

function Patrol({ x, y }: { x: number; y: number }) {
  return (
    <g>
      <circle cx={x} cy={y} r={11} fill="#e8d3a6" stroke="#8a5f22" strokeWidth={4} />
      <circle cx={x} cy={y} r={4} fill={INK} />
    </g>
  );
}

function Drake({ x, y }: { x: number; y: number }) {
  // a small gliding silhouette: two swept wings and a body
  return (
    <path d={`M ${x - 34} ${y - 16} Q ${x - 14} ${y - 14} ${x} ${y - 2} Q ${x + 14} ${y - 14} ${x + 34} ${y - 16}
      Q ${x + 16} ${y - 2} ${x + 4} ${y + 10} L ${x} ${y + 16} L ${x - 4} ${y + 10} Q ${x - 16} ${y - 2} ${x - 34} ${y - 16} Z`}
      fill={INK} stroke="#e8d3a6" strokeWidth={1.5} />
  );
}

export function SightLines() {
  const lowOut = leavesThick(LOW);
  const highOut = leavesThick(HIGH);
  return (
    <figure className="ws-sightlines ws-paper" data-testid="ws-sightlines">
      <svg viewBox="0 0 660 380" role="img" aria-labelledby="ws-sightlines-t ws-sightlines-d" width="660" height="380">
        <title id="ws-sightlines-t">Two sight lines of the same length to a low drake</title>
        <desc id="ws-sightlines-d">
          A drake flies low near the ground, where the haze and wet air are thickest; they fade out steadily higher up.
          Two sight lines of the same length reach it. From the low patrol the line slants gently and runs through the
          thickest air for much of its length. From the high patrol the line drops steeply, so only the short stretch
          near the drake is in the thickest air. Not to scale.
        </desc>
        <defs>
          <linearGradient id="ws-haze" x1="0" y1="0" x2="0" y2="1">
            {HAZE_STOPS.map(([o, a]) => <stop key={o} offset={o} stopColor="#5b6f80" stopOpacity={a} />)}
          </linearGradient>
          {/* the haze fades out at the sides, so it reads as air rather than a box */}
          <linearGradient id="ws-haze-sides" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0" stopColor="#fff" stopOpacity={0} /><stop offset="0.06" stopColor="#fff" stopOpacity={1} />
            <stop offset="0.94" stopColor="#fff" stopOpacity={1} /><stop offset="1" stopColor="#fff" stopOpacity={0} />
          </linearGradient>
          <mask id="ws-haze-mask"><rect x="0" y="0" width="660" height={GROUND} fill="url(#ws-haze-sides)" /></mask>
        </defs>
        <rect x="0" y="0" width="660" height={GROUND} fill="url(#ws-haze)" mask="url(#ws-haze-mask)" />
        <line x1="0" y1={GROUND} x2="660" y2={GROUND} stroke={INK} strokeWidth={3} />
        {/* both lines are the same length: an arc around the drake joins the two patrols */}
        <path d={`M ${LOW.x} ${LOW.y} A ${R} ${R} 0 0 0 ${HIGH.x} ${HIGH.y}`} fill="none" stroke={INK} strokeWidth={2}
          strokeDasharray="3 7" strokeLinecap="round" opacity={0.7} data-testid="ws-sightlines-arc" />
        {/* the low patrol's line: solid; bold where it is in the thickest air */}
        <line x1={DRAKE.x} y1={DRAKE.y} x2={LOW.x} y2={LOW.y} stroke={LOW_INK} strokeWidth={3} />
        <line x1={DRAKE.x} y1={DRAKE.y} x2={lowOut.x} y2={lowOut.y} stroke={LOW_INK} strokeWidth={9} strokeLinecap="round"
          data-testid="ws-sightlines-low-thick" />
        {/* the high patrol's line: dashed; bold where it is in the thickest air */}
        <line x1={DRAKE.x} y1={DRAKE.y} x2={HIGH.x} y2={HIGH.y} stroke={HIGH_INK} strokeWidth={3} strokeDasharray="14 8" />
        <line x1={DRAKE.x} y1={DRAKE.y} x2={highOut.x} y2={highOut.y} stroke={HIGH_INK} strokeWidth={9} strokeLinecap="round"
          data-testid="ws-sightlines-high-thick" />
        <Drake x={DRAKE.x} y={DRAKE.y} />
        <Patrol x={LOW.x} y={LOW.y} />
        <Patrol x={HIGH.x} y={HIGH.y} />
        <g fontSize={28} fontFamily="Georgia, 'Times New Roman', serif" fill={INK}>
          <text x={HIGH.x + 22} y={HIGH.y + 8} fill={HIGH_INK} fontWeight={700}>high patrol</text>
          <text x={LOW.x + 18} y={LOW.y + 44} textAnchor="end" fill={LOW_INK} fontWeight={700}>low patrol</text>
          <text x={496} y={158} textAnchor="end" fontStyle="italic">same length</text>
          <text x={18} y={306}>drake</text>
          <text x={640} y={344} textAnchor="end" fontStyle="italic">thickest air, near the ground</text>
        </g>
      </svg>
      <figcaption>
        <strong>Same length, different air.</strong> Both lines are the same length and end at the same low drake. The
        haze and water vapour have no top; they thin out steadily with height. The low patrol&rsquo;s line slants gently,
        so much of it runs through the thickest air (drawn bold). The high patrol&rsquo;s line drops steeply, so only the
        stretch near the drake does. A longer line from the same height would be flatter too, and cross more of the
        thick air, not less. Not to scale.
      </figcaption>
    </figure>
  );
}
