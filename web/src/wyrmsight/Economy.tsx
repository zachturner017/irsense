// The Quartermaster's ledger (Chapter 3 on): what the design weighs, draws and costs, the drake's carry limit, and the
// guild's design rules that set parts of the glass before the simulator runs. Every number here comes from
// economy.yaml, the game's own rules of thumb, so each one carries a coin and never reads as a simulator result.
import { fmt } from "../format";
import type { Carry, Imposed, Swapc } from "./api";
import type { Lens } from "./lens";

/** The coin that marks a game-layer number (game design doc: "the UI marks every SWaP-C number with a coin icon"). */
export function Coin() {
  return <span className="ws-coin" role="img" aria-label="guild rule of thumb" title="A guild rule of thumb, not the simulator">¢</span>;
}

const PART_LABEL: Record<string, [string, string]> = {
  body: ["the case and mount", "Electronics and mount"],
  glass: ["the darkglass", "Lens elements"],
  barrel: ["the barrel", "Lens barrel"],
  gimbal: ["the gimbal", "Gimbal"],
  cooler: ["the frost engine", "Cryocooler and dewar"],
  fuel: ["the boiler's fuel", "Fuel for the patrol"],
};

const RULE_KEY_LABEL: Record<string, [string, string]> = {
  "optics.jitter_urad_rms": ["wingbeat shiver", "jitter"],
  "optics.aperture_diameter_m": ["working lens width", "working aperture"],
  "optics.transmission": ["light through the glass", "optics transmission"],
  "optics.wfe_rms_waves_at_band_center": ["grinding error", "wavefront error"],
  "optics.cold_shield_efficiency": ["frost hood", "cold-shield efficiency"],
};

function ruleValue(key: string, v: number): string {
  if (key === "optics.aperture_diameter_m") return `${fmt(v * 1000, 3)} mm`;
  if (key === "optics.jitter_urad_rms") return `${fmt(v, 3)} µrad`;
  if (key === "optics.wfe_rms_waves_at_band_center") return `${fmt(v, 2)} waves`;
  return `${fmt(v * 100, 3)} %`;
}

export function CoinLedger({ swapc, carry, imposed, lens, live = false }: {
  swapc: Swapc; carry: Carry | null | undefined; imposed?: Imposed[]; lens: Lens; live?: boolean;
}) {
  const g = lens === "guild";
  const share = carry ? Math.min(swapc.weight_kg / carry.limit_kg, 1.25) : 0;
  return (
    <section className={`ws-coins${carry && !carry.passed ? " over" : ""}`} aria-labelledby="ws-coins-h" data-testid="ws-coins">
      <h4 id="ws-coins-h"><Coin /> {g ? "The Quartermaster's ledger" : "SWaP-C (game rules of thumb)"}</h4>
      {carry ? (
        <div className="ws-carry" data-testid="ws-carry">
          <div className="ws-carry-text">
            <Coin /> {g ? "Weight on the saddle" : "Weight"}: <strong data-testid="ws-weight">{fmt(swapc.weight_kg, 3)} kg</strong>
            {" "}of the {g ? `${carry.drake.replace(/-/g, " ").toLowerCase()}'s` : ""} {fmt(carry.limit_kg, 3)} kg carry limit
            {" · "}<strong data-testid="ws-carry-result">{carry.passed ? "it can carry it" : "too heavy to fly"}</strong>
          </div>
          <div className="ws-carry-bar" aria-hidden="true">
            <span style={{ width: `${(share / 1.25) * 100}%` }} />
            <i style={{ left: `${100 / 1.25}%` }} />
          </div>
        </div>
      ) : null}
      <table className="ws-table ws-swapc" data-testid="ws-swapc">
        <caption>{live ? "Updates as you change the design. " : ""}Where the weight goes ({swapc.elements} lens elements, {swapc.gimbal} gimbal)</caption>
        <thead><tr><th scope="col">Part</th><th scope="col">Weight</th><th scope="col">Power</th><th scope="col">Silver</th></tr></thead>
        <tbody>
          {Object.entries(swapc.parts).map(([k, p]) => (
            <tr key={k}><td>{(PART_LABEL[k] ?? [k, k])[g ? 0 : 1]}</td><td>{fmt(p.weight_kg, 3)} kg</td><td>{fmt(p.power_w, 3)} W</td><td>{fmt(p.cost_silver, 3)}</td></tr>
          ))}
          <tr className="ws-total"><th scope="row">Total</th><td>{fmt(swapc.weight_kg, 3)} kg</td><td>{fmt(swapc.power_w, 3)} W</td><td>{fmt(swapc.cost_silver, 3)}</td></tr>
        </tbody>
      </table>
      <p className="ws-note">Size on the saddle: {fmt(swapc.size_l, 2)} litres. Every number with a coin is the guild's rule of thumb, not the simulator.</p>
      {imposed?.length ? <RulesImposed imposed={imposed} lens={lens} /> : null}
    </section>
  );
}

export function RulesImposed({ imposed, lens }: { imposed: Imposed[]; lens: Lens }) {
  const g = lens === "guild";
  const changed = imposed.filter((r) => Math.abs(r.value - r.was) > 1e-9);
  return (
    <details className="ws-rules" data-testid="ws-rules">
      <summary><Coin /> {g ? "What the guild's rules set before the test-fire" : "Design rules applied before the simulator ran"} ({changed.length})</summary>
      <ul>
        {imposed.map((r) => (
          <li key={`${r.rule}-${r.key}`}>
            <strong>{(RULE_KEY_LABEL[r.key] ?? [r.key, r.key])[g ? 0 : 1]}</strong>: {ruleValue(r.key, r.value)}
            {Math.abs(r.value - r.was) > 1e-9 ? <> (you had {ruleValue(r.key, r.was)})</> : null}. {r.text}
          </li>
        ))}
      </ul>
    </details>
  );
}

/** The glass's data sheet: the numbers an estimate works from (The Blur Spot). */
/** A data-sheet value: whole numbers written out in full with thin-space groups (10 000 000, as the equation card
    writes them), anything else to four figures. */
function sheetNumber(v: number): string {
  return Number.isInteger(v) && Math.abs(v) >= 1e4 ? v.toLocaleString("en-US").replace(/,/g, "\u2009") : fmt(v, 4);
}

export function SpecSheet({ rows, title }: { rows: { label: string; key: string; value: number; unit: string | null }[]; title?: string }) {
  return (
    <table className="ws-table" data-testid="ws-spec-sheet">
      <caption>{title ?? "The glass's data sheet"}</caption>
      <tbody>
        {rows.map((r) => (
          <tr key={r.key}><th scope="row">{r.label}</th><td data-testid={`ws-spec-${r.key}`}>{sheetNumber(r.value)}{r.unit ? ` ${r.unit}` : ""}</td></tr>
        ))}
      </tbody>
    </table>
  );
}

export function searchTime(s: number | null | undefined): string {
  if (s == null) return "—";
  return s < 1 ? `${fmt(s, 2)} s` : `${fmt(s, 3)} s`;
}
