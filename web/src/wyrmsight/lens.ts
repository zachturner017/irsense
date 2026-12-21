// The Lens toggle: guild words or real terms for the same thing (game design doc, "Lexicon"). Values sent to the API
// never change; only labels do. Pure functions, so they run under plain Node for the unit tests.
import type { Control, LexiconEntry } from "./api";

export type Lens = "guild" | "real";

// The lexicon's Glow-colour entry: Near / Middle / Far Glow = SWIR / MWIR / LWIR.
const GLOW: Record<string, string> = { SWIR: "Near Glow", eSWIR: "Near Glow", MWIR: "Middle Glow", LWIR: "Far Glow" };

export function bandLabel(name: string, lens: Lens): string {
  return lens === "guild" && GLOW[name] ? GLOW[name] : name;
}

/** A choice value: a band preset name gets its lens label; anything else is shown as written. */
/** A locked design written out: glow-colours by name, hours on the clock, other numbers with their unit. */
export function designText(design: Record<string, unknown>, units: Record<string, string | null> | undefined, lens: Lens): string {
  return Object.entries(design).map(([k, v]) => {
    if (typeof v !== "number") return choiceLabel(v, lens);
    const u = units?.[k];
    if (u === "h") return clock(v);
    if (u === "m" && k.startsWith("optics.")) return `${Number((v * 1000).toPrecision(4))} mm`;     // lens sizes in mm
    return `${Number(v.toPrecision(4))}${u ? ` ${u}` : ""}`;
  }).join(", ");
}

// Chapter 4's other choices: the crystal kind and how the crystal is read out, [guild words, real terms].
const CHOICE: Record<string, [string, string]> = {
  cooled: ["Cooled crystal (frost engine)", "Cooled photon detector"],
  uncooled: ["Warming lattice (no frost engine)", "Uncooled microbolometer"],
  itr: ["Drink, then read", "Integrate then read"],
  iwr: ["Read while drinking", "Integrate while read"],
};

export function choiceLabel(value: unknown, lens: Lens): string {
  const v = String(value);
  if (CHOICE[v]) return CHOICE[v][lens === "guild" ? 0 : 1];
  return GLOW[v] ? bandLabel(v, lens) : v;
}

export function keyLabel(key: string | null, preset: string | null, control: Control | undefined, lexicon: LexiconEntry[], lens: Lens): string {
  const entry = lexicon.find((e) => (key !== null && e.key === key) || (preset !== null && e.preset === preset));
  if (lens === "guild" && entry) return entry.term;
  if (control) return control.label;
  if (preset === "band") return "Spectral band";
  if (preset === "crystal") return "Detector type";
  return entry?.real ?? key ?? preset ?? "";
}

// The attribution's stages in guild words (real terms come from the engine's own labels).
const STAGE_GUILD: Record<string, string> = {
  surface: "the drake's heat-mark against the ground",
  source: "the drake's heat-mark",
  transmission: "sky-drink (the air drinking or scattering the glow on the way)",
  path: "sky-glow (the air's own glow)",
  background: "the sky behind the drake",
  blur: "blur and wingbeat shiver",
  sensor: "the crystal and its noise",
  clutter: "cloud-ghosts",
  threshold: "the sighting threshold",
};

export function stageLabel(stage: string, engineLabel: string, lens: Lens): string {
  return lens === "guild" && STAGE_GUILD[stage] ? STAGE_GUILD[stage] : engineLabel;
}

/** A reach as the engine states it: a crossing, a lower bound past the sweep, or never seen. */
export function reachText(r: { value_km: number; status: string } | null | undefined): string {
  if (!r) return "–";
  const km = `${r.value_km.toPrecision(3)} km`;
  return r.status === "beyond" ? `beyond ${km}` : r.status === "never" ? `not seen (under ${km})` : km;
}

/** Hours as hh:mm (local solar time). */
export function clock(h: number): string {
  const m = Math.round(h * 60);
  const hh = Math.floor(m / 60) % 24;
  return `${String(hh).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}
