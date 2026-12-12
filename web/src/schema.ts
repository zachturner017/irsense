// Config helpers: key paths, defaults from the control schema, diffs and the URL hash.
import type { Cfg, Control, Json, Schema } from "./api";

export function getPath(cfg: Cfg, key: string): Json | undefined {
  let cur: Json | undefined = cfg;
  for (const k of key.split(".")) {
    if (cur === null || typeof cur !== "object" || Array.isArray(cur)) return undefined;
    cur = (cur as Cfg)[k];
  }
  return cur;
}

export function clone<T extends Json>(v: T): T {
  return JSON.parse(JSON.stringify(v)) as T;
}

/** Return a copy of ``cfg`` with ``key`` set to ``value`` (intermediate objects created as needed). */
export function setPath(cfg: Cfg, key: string, value: Json): Cfg {
  const out = clone(cfg);
  const ks = key.split(".");
  let cur: Cfg = out;
  for (const k of ks.slice(0, -1)) {
    const nxt = cur[k];
    if (nxt === null || typeof nxt !== "object" || Array.isArray(nxt)) cur[k] = {};
    cur = cur[k] as Cfg;
  }
  cur[ks[ks.length - 1]] = value;
  return out;
}

/** Deep-merge ``over`` into a copy of ``base`` (objects merge, everything else replaces). */
export function merge(base: Cfg, over: Cfg): Cfg {
  const out = clone(base);
  for (const [k, v] of Object.entries(over)) {
    const b = out[k];
    if (v && typeof v === "object" && !Array.isArray(v) && b && typeof b === "object" && !Array.isArray(b))
      out[k] = merge(b as Cfg, v as Cfg);
    else out[k] = clone(v);
  }
  return out;
}

/** The complete default config, assembled from the schema's per-key defaults. */
export function defaultsFrom(schema: Schema): Cfg {
  let cfg: Cfg = {};
  for (const c of schema.controls) {
    if (c.key === "scenarios" || c.key === "scene.materials") continue;
    cfg = setPath(cfg, c.key, c.default);
  }
  return cfg;
}

/** Only the schema keys whose values differ from the defaults, as a nested partial config. */
export function diff(schema: Schema, cfg: Cfg, defaults: Cfg): Cfg {
  let out: Cfg = {};
  for (const c of schema.controls) {
    const v = getPath(cfg, c.key);
    if (v === undefined) continue;
    if (JSON.stringify(v) !== JSON.stringify(getPath(defaults, c.key))) out = setPath(out, c.key, v);
  }
  return out;
}

/** Keep only keys the schema knows; drops scenarios and server-side material files. */
export function sanitize(schema: Schema, raw: Cfg, defaults: Cfg): Cfg {
  let out = clone(defaults);
  for (const c of schema.controls) {
    if (c.key === "scenarios" || c.key === "scene.materials") continue;
    const v = getPath(raw, c.key);
    if (v !== undefined) out = setPath(out, c.key, v);
  }
  // this app models cooled photon imagers only
  return setPath(out, "detector.kind", "photon");
}

export function isVisible(c: Control, cfg: Cfg): boolean {
  if (!c.control || c.key === "detector.kind") return false;
  if (!c.when) return true;
  return Object.entries(c.when).every(([k, v]) => (Array.isArray(v) ? v.includes(getPath(cfg, k) as Json) : getPath(cfg, k) === v));
}

// ------------------------------------------------------------------------------------- URL hash
function b64urlEncode(s: string): string {
  const bytes = new TextEncoder().encode(s);
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function b64urlDecode(s: string): string {
  const pad = s.replace(/-/g, "+").replace(/_/g, "/");
  const bin = atob(pad + "===".slice((pad.length + 3) % 4));
  return new TextDecoder().decode(Uint8Array.from(bin, (ch) => ch.charCodeAt(0)));
}

export interface UrlState {
  diff: Cfg;
  /** A/B comparison: B's difference from the defaults (absent when A/B is off). */
  b?: Cfg | null;
  range_km: number | null;
  seed: number;
}

export function encodeHash(st: UrlState): string {
  const p = new URLSearchParams();
  if (Object.keys(st.diff).length) p.set("c", b64urlEncode(JSON.stringify(st.diff)));
  if (st.b) p.set("b", b64urlEncode(JSON.stringify(st.b)));
  if (st.range_km !== null) p.set("r", String(+st.range_km.toPrecision(5)));
  if (st.seed !== 1) p.set("s", String(st.seed));
  const s = p.toString();
  return s ? `#${s}` : "";
}

export function decodeHash(hash: string): UrlState | { error: string } {
  const p = new URLSearchParams(hash.replace(/^#/, ""));
  let d: Cfg = {};
  try {
    const c = p.get("c");
    if (c) {
      const parsed = JSON.parse(b64urlDecode(c)) as Json;
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("not an object");
      d = parsed as Cfg;
    }
  } catch (e) {
    return { error: `link config could not be read (${(e as Error).message})` };
  }
  let b: Cfg | null = null;
  try {
    const bv = p.get("b");
    if (bv) {
      const parsed = JSON.parse(b64urlDecode(bv)) as Json;
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("not an object");
      b = parsed as Cfg;
    }
  } catch (e) {
    return { error: `link config B could not be read (${(e as Error).message})` };
  }
  const r = p.get("r");
  const s = p.get("s");
  const rv = r === null ? null : Number(r);
  const sv = s === null ? 1 : Math.trunc(Number(s));
  return {
    diff: d,
    b,
    range_km: rv !== null && Number.isFinite(rv) && rv > 0 ? rv : null,
    seed: Number.isFinite(sv) && sv >= 0 ? sv : 1,
  };
}
