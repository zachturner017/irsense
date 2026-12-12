// Types and transport for the irsense API.  All physics runs in the Python engine; this module only
// moves JSON.  The WebSocket client is latest-wins: every request carries an id, the server cancels
// older work, and replies for anything but the newest id are dropped here too.

export type Json = null | boolean | number | string | Json[] | { [k: string]: Json };
export type Cfg = { [k: string]: Json };

export interface Control {
  key: string;
  type: "float" | "int" | "bool" | "string" | "enum" | "list" | "mapping" | "int_pair" | "float_or_choice";
  nullable: boolean;
  default: Json;
  section: string;
  label: string;
  group: string;
  help: string;
  unit: string;
  min: number | null;
  max: number | null;
  exclusive_min: boolean;
  exclusive_max: boolean;
  step: number | null;
  typical: [number, number] | null;
  valid: string;
  log: boolean;
  control: boolean;
  when: Record<string, Json> | null;
  choices?: string[];
  item_schema?: Record<string, { type: string; unit?: string; min?: number; max?: number; required?: boolean; default?: number }>;
}

export interface Schema {
  version: number;
  groups: { id: string; label: string }[];
  controls: Control[];
}

export interface Preset {
  id: string;
  name: string;
  illustrative: boolean;
  config: Cfg;
}

export interface BandPreset {
  label: string;
  enabled: boolean;
  families: string;
  reason?: string;
  overrides: Cfg;
}

export interface Crossing {
  value_km: number | null;
  status: "within" | "beyond" | "never";
  level: number;
}

export type Series = (number | null)[];

export interface Result {
  name: string;
  range_km: number[];
  data: Record<string, Series>;
  units: Record<string, string>;
  fom: Record<string, number | null>;
  meta: Record<string, Json> & { threshold_sigma: number; fidelity: string };
  headline: { range_pd50: Crossing; range_pd90: Crossing };
  timing: Record<string, number>;
}

export interface Budget {
  t_int_ms: number;
  frames: number;
  peak_pixel_fraction: number;
  charge: { scene_background: number; path_radiance: number; optics_emission: number; dark: number; total: number; full_well: number };
  contrast: { no_atmosphere: number; atmospheric_loss: number; at_aperture: number };
  noise: { shot: number; dark_shot: number; read: number; quantisation: number; fpn: number; total: number };
  snr: number;
}

export interface Geometry {
  range_km: number;
  ground_range_m: number;
  sensor_alt_m: number;
  target_alt_m: number;
  background: "same" | "ground" | "sky";
  background_ground_range_m: number | null;
  depression_deg: number;
  look_azimuth_deg: number;
  aspect_deg: number;
  target: { length_m: number; width_m: number; height_m: number };
  fov_h_deg: number;
  fov_v_deg: number;
  top: { corners: [number, number][]; target_xy: [number, number] };
  footprint_m: { across: number; vertical_extent: number };
  faces: Record<string, number>;
  silhouette_m2: number;
  hotspot: { area_m2: number; face: string };
  fov: { frac_w: number; frac_h: number; pix_w: number; pix_h: number; nx: number; ny: number };
}

export interface Detail {
  range_km: number;
  valid: boolean;
  depression_deg?: number;
  spectra?: {
    lambda_um: number[];
    response: number[];
    transmittance: number[];
    target_W_m2_sr_um: number[];
    background_W_m2_sr_um: number[];
    path_W_m2_sr_um: number[];
    apparent_target_W_m2_sr_um: number[];
    apparent_background_W_m2_sr_um: number[];
    band: [number, number];
    target_faces?: { name: string; weight: number; W_m2_sr_um: number[] }[];
  };
  geometry?: Geometry;
  budget?: Budget | null;
  mtf?: {
    xi_cyc_mrad: number[];
    nyquist_cyc_mrad: number;
    lambda_center_um: number;
    components: Record<string, Series>;
    system: Series;
  };
  ensquared?: { width_px: number[]; fraction: number[]; in_one_pixel: number };
  image?: {
    pixels: number[][];
    unit: string;
    snr: number;
    background: number;
    sigma: number;
    t_int_ms?: number;
    pix: number;
    frac: number;
    range_km: number;
    seed: number;
    shape: [number, number];
  };
}

export interface Diurnal {
  hours: number[];
  T_bg_K: number[];
  T_tg_K: number[];
  T_air_K: number[];
  dT_K: number[];
  sun_el_deg: number[];
  crossover_hours: number[];
  sunrise_sunset_hours: number[];
  hour: number;
  target_mode: string;
}

export interface Provenance {
  model_version: string;
  config_hash: string;
  [k: string]: Json;
}

export interface Notice {
  level: "amber" | "red";
  label: string;
  keys: string[];
  module: string;
  reason: string;
}

export interface Payload {
  result: Result;
  provenance: Provenance;
  validity: Notice[];
  detail?: Detail;
  diurnal?: Diurnal;
}

export interface DetailReq {
  range_km: number | null;
  seed: number;
}

async function getJson<T>(url: string): Promise<T> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return (await r.json()) as T;
}

export const fetchSchema = () => getJson<Schema>("api/schema");
export const fetchPresets = () => getJson<{ presets: Preset[]; band_presets: Record<string, BandPreset> }>("api/presets");

export interface Equation {
  tex: string;
  note: string;
}
export interface Explainer {
  title: string;
  summary: string;
  equations: Equation[];
  keys: string[];
  functions: string[];
  confidence: string[];
}
export interface ConfidenceTag {
  label: string;
  level: "checked" | "unchecked";
  text: string;
}
export interface ExplainData {
  plots: Record<string, Explainer>;
  confidence: Record<string, ConfidenceTag>;
}
export const fetchExplain = () => getJson<ExplainData>("api/explain");

export interface GuidedScenario {
  id: string;
  title: string;
  question: string;
  claim: string;
  look: string;
  base: Cfg;
  steps: { label: string; overrides: Cfg }[];
}
export const fetchGuided = () => getJson<{ scenarios: GuidedScenario[] }>("api/guided");

export interface StageEffect {
  stage: string;
  label: string;
  effect: number;
  changed: boolean;
}
export interface HeadlineSpread {
  min_km: number | null;
  median_km: number | null;
  max_km: number | null;
  n_within: number;
  n_beyond: number;
  n_never: number;
}
export interface Ensemble {
  range_km: number[];
  pd_min: Series;
  pd_median: Series;
  pd_max: Series;
  pd_nominal: Series;
  headline: { range_pd50: HeadlineSpread; range_pd90: HeadlineSpread };
  n: number;
  spans: { dT_k: number; dT_tg_k: number; d_eps: number; vis_factor: number; cn2_factor: number; seed: number };
}

export interface Attribution {
  separable: boolean;
  reason?: string;
  metric: "range_pd90" | "snr_db";
  unit: string;
  old: number;
  new: number;
  total: number;
  stages: StageEffect[];
  interaction?: number;
  range_km: number;
}

/** POST a config and download the reply as a file. */
export async function downloadExport(kind: "csv" | "yaml", config: Cfg): Promise<void> {
  const r = await fetch(`api/export/${kind}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ config }),
  });
  if (!r.ok) throw new Error(((await r.json().catch(() => ({}))) as { detail?: string }).detail ?? `HTTP ${r.status}`);
  saveBlob(await r.blob(), kind === "csv" ? "irsense_results.csv" : "irsense_config.yaml");
}

/** Parse and validate a YAML config on the server (the browser has no YAML parser). */
export async function importYaml(text: string): Promise<Cfg> {
  const r = await fetch("api/import/yaml", { method: "POST", headers: { "Content-Type": "application/x-yaml" }, body: text });
  const body = (await r.json()) as { config?: Cfg; detail?: string };
  if (!r.ok || !body.config) throw new Error(body.detail ?? `HTTP ${r.status}`);
  return body.config;
}

export function saveBlob(blob: Blob, name: string): void {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

// ---------------------------------------------------------------------------------------- stream
export interface StreamEvents {
  onResult(p: Payload, fidelity: string, latencyMs: number, id: number): void;
  onError(detail: string, id: number | null): void;
  onStatus(s: "connecting" | "open" | "closed"): void;
  onAttribution?(a: Attribution, id: number): void;
  onEnsemble?(e: Ensemble, id: number): void;
}

export interface LatencySample {
  id: number;
  fidelity: string;
  ms: number;
  server_ms: number;
}

export class Stream {
  private ws: WebSocket | null = null;
  private nextId = 1;
  private latest = 0; // newest request made (sent or waiting)
  private sentLatest = 0; // newest request sent to the server
  private awaitingFirst = false; // has the newest sent request had any reply yet?
  private awaitingSince = 0;
  private pending: { id: number; msg: string } | null = null;
  private sentAt = new Map<number, number>();
  private closed = false;
  readonly latencies: LatencySample[] = [];

  /** Id of the newest request (replies to anything older are dropped). */
  get latestId(): number {
    return this.latest;
  }

  constructor(private ev: StreamEvents) {
    this.connect();
  }

  private connect() {
    if (this.closed) return;
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const base = location.pathname.replace(/[^/]*$/, "");
    const ws = new WebSocket(`${proto}//${location.host}${base}api/stream`);
    this.ws = ws;
    this.ev.onStatus("connecting");
    ws.onopen = () => {
      this.ev.onStatus("open");
      this.awaitingFirst = false;
      this.flush();
    };
    ws.onclose = () => {
      this.ev.onStatus("closed");
      // resend the newest request after reconnecting
      if (!this.pending && this.lastMsg) this.pending = this.lastMsg;
      if (!this.closed) setTimeout(() => this.connect(), 1000);
    };
    ws.onmessage = (m) => this.handle(JSON.parse(m.data as string));
  }

  private lastMsg: { id: number; msg: string } | null = null;

  /** Send the waiting request if the socket is open and nothing is awaiting its first reply. */
  private flush() {
    const p = this.pending;
    if (!p || !this.ws || this.ws.readyState !== WebSocket.OPEN) return;
    // flow control: one request at a time awaits its first (preview) reply; a stuck reply times out
    if (this.awaitingFirst && performance.now() - this.awaitingSince < 2000) return;
    this.pending = null;
    this.sentLatest = p.id;
    this.awaitingFirst = true;
    this.awaitingSince = performance.now();
    this.lastMsg = p;
    this.ws.send(p.msg);
  }

  private handle(msg: { type: string; id: number | null; fidelity?: string; detail?: string; attribution?: Attribution; ensemble?: Ensemble } & Partial<Payload>) {
    if (msg.id === this.sentLatest) {
      this.awaitingFirst = false;
      queueMicrotask(() => this.flush());
    }
    if (msg.type === "ensemble") {
      if (msg.id === this.latest && msg.ensemble) this.ev.onEnsemble?.(msg.ensemble, msg.id);
      return;
    }
    if (msg.type === "attribution") {
      if (msg.id === this.latest && msg.attribution) this.ev.onAttribution?.(msg.attribution, msg.id);
      return;
    }
    if (msg.type === "error") {
      if (msg.id === null || msg.id === this.latest) this.ev.onError(msg.detail ?? "error", msg.id);
      return;
    }
    // show the newest sent request's results, even while a newer edit waits to be sent
    if (msg.type !== "result" || msg.id !== this.sentLatest || !msg.result) return;
    const t0 = this.sentAt.get(msg.id) ?? performance.now();
    const ms = performance.now() - t0;
    const fid = msg.fidelity ?? "full";
    const tm = msg.result.timing ?? {};
    const server = (Number(tm.total_ms) || 0) + (Number(tm.detail_ms) || 0);
    this.latencies.push({ id: msg.id, fidelity: fid, ms, server_ms: server });
    if (this.latencies.length > 500) this.latencies.splice(0, this.latencies.length - 500);
    this.ev.onResult(msg as Payload, fid, ms, msg.id);
  }

  /** Queue a request; returns its id.  Older requests are superseded.  With ``attributeFrom`` the
   * server follows the full result with the change since that config, split by stage. */
  request(config: Cfg, detail: DetailReq, attributeFrom: Cfg | null = null, ensemble = 0, fidelities: string[] = ["preview", "full"]): number {
    const id = this.nextId++;
    this.latest = id;
    this.sentAt.set(id, performance.now());
    for (const k of this.sentAt.keys()) if (k < id - 200) this.sentAt.delete(k);
    const body: Record<string, Json> = { id, config, detail: detail as unknown as Json, fidelities };
    if (attributeFrom) body.attribute_from = attributeFrom;
    if (ensemble) body.ensemble = ensemble;
    this.pending = { id, msg: JSON.stringify(body) };
    this.flush();
    if (this.pending) setTimeout(() => this.flush(), 2050);
    return id;
  }

  close() {
    this.closed = true;
    this.ws?.close();
  }
}

// ------------------------------------------------------------------------------------- IRST page
export interface IrstCrossing {
  value_km: number | null;
  status: "within" | "beyond" | "never";
  level: number;
}
export interface IrstResult {
  ranges_km: number[];
  pd: Series;
  pd_far: { far_per_hour: number; pfa_look: number; threshold_sigma: number; pd: Series }[];
  range_vs_far: { far_per_hour: number; r50: IrstCrossing; r90: IrstCrossing }[];
  headline: {
    r50: IrstCrossing;
    r90: IrstCrossing;
    r90_cum: IrstCrossing;
    cumulative_scans: number;
    far_per_scan: number;
    pfa_look: number;
    threshold_sigma: number;
    looks_per_s: number;
    n_pixels: number;
    far_check_per_hour: number;
    snr_max: number | null;
    ifov_urad: number;
    fov_deg: [number, number];
    sun_el_deg: number;
    background: string[];
  };
  spectra: { range_km: number; lam_um: number[]; intensity_w_sr_per_um: number[]; tau: number[]; response: number[] } | null;
  confirm: { m: number; n: number; n_set: number };
  pd_cum: { scans: number; pd: Series }[];
  cum_detail: { range_km: number; scans: number[]; pd: Series; time_s: number[] };
  scan: {
    mode: string;
    fov_deg: [number, number];
    window_s: number;
    looks_available: number;
    n_eff: number;
    t_smear_s: number | null;
    n_az: number;
    n_el: number;
    dwell_s: number;
    revisit_s: number;
    for_az_deg: number;
    for_el_deg: number;
  };
  sun: { az_deg: number; el_deg: number; separation_deg: number; exclusion_deg: number; warn: boolean };
  fluctuation_sigma: number;
  sigma_edge: Series;
  notices: Notice[];
  elevation_deg: Series;
  tau_band: Series;
  irradiance_w_m2: Series;
  signal_e: Series;
  frac: Series;
  t_int_ms: Series;
  bg_e: Series;
  sigma_noise: Series;
  sigma_clutter: Series;
  snr: Series;
  scr: Series;
  sigma_shot: Series;
  sigma_dark: Series;
  sigma_read: Series;
  sigma_fpn: Series;
  sigma_quant: Series;
  provenance: Provenance;
}
export const fetchIrstSchema = () => getJson<Schema>("api/irst/schema");
export const fetchIrstPresets = () => getJson<{ presets: Preset[] }>("api/irst/presets");
export async function evaluateIrst(config: Cfg, detailRange: number | null, signal?: AbortSignal): Promise<IrstResult> {
  const r = await fetch("api/irst/evaluate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ config, detail_range_km: detailRange }),
    signal,
  });
  if (!r.ok) {
    let msg = `HTTP ${r.status}`;
    try {
      msg = ((await r.json()) as { detail?: string }).detail ?? msg;
    } catch {
      /* keep the status text */
    }
    throw new Error(msg);
  }
  return (await r.json()) as IrstResult;
}

export interface IrstShootout {
  bands: { band: string; label: string; error?: string; ranges_km?: number[]; pd?: Series; r50?: IrstCrossing; r90?: IrstCrossing; snr?: Series }[];
  note: string;
}
export async function irstShootout(config: Cfg, signal?: AbortSignal): Promise<IrstShootout> {
  const r = await fetch("api/irst/shootout", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ config }), signal });
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return (await r.json()) as IrstShootout;
}

export interface IrstImage {
  range_km: number;
  seed: number;
  size: number;
  ifov_urad: number;
  frame_e: number[][];
  z: number[][];
  threshold_sigma: number;
  peak_z: number;
  model_snr: number;
  source_peak_e: number;
  fluctuation_factor: number;
  sigma_total_e: number;
  bg_e: number;
  cloud_fraction: number;
  false_pixels: [number, number][];
  expected_false_pixels: number;
  notices: Notice[];
  source_pixel: [number, number];
  n_looks_note: string;
}
export async function irstImage(config: Cfg, range_km: number, seed: number, signal?: AbortSignal): Promise<IrstImage> {
  const r = await fetch("api/irst/image", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ config, range_km, seed, size: 64 }), signal });
  if (!r.ok) {
    let msg = `HTTP ${r.status}`;
    try {
      msg = ((await r.json()) as { detail?: string }).detail ?? msg;
    } catch {
      /* keep the status */
    }
    throw new Error(msg);
  }
  return (await r.json()) as IrstImage;
}
