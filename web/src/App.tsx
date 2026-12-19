import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { downloadExport, fetchExplain, fetchGuided, fetchPresets, fetchSchema, importYaml, Stream } from "./api";
import type { BandPreset, Cfg, DetailReq, Ensemble, ExplainData, GuidedScenario, HeadlineSpread, Json, Notice, Payload, Preset, Schema } from "./api";
import { Controls } from "./Controls";
import { Drawer, type DrawerView, ExplainContext } from "./Explain";
import { type Change, WhatChanged } from "./WhatChanged";
import { useSensitivity } from "./Sensitivity";
import { GuidedMenu, GuidedPanel, type GuidedRun } from "./Guided";
import { fmt, fmtKm } from "./format";
import { GeometryPlot } from "./plots/GeometryPlot";
import { DiurnalPlot, ImagePlot, MtfPlot, SpectraPlot } from "./plots/DetailPlots";
import { crossingText, NoisePlot, PdPlot } from "./plots/RangePlots";
import { WaterfallPlot } from "./plots/Waterfall";
import { IrstApp } from "./Irst";
import { decodeHash, defaultsFrom, diff, encodeHash, getPath, merge, sanitize, setPath } from "./schema";

interface Pinned {
  payload: Payload;
  label: string;
  /** true when this is the other side of an A/B comparison, not a pinned snapshot */
  ab?: boolean;
}

interface Hook {
  streamB?: Stream;
  stream?: Stream;
  /** One entry per result shown: request→receipt (recv_ms), receipt→all charts updated (work_ms), paint time t. */
  renders: { id: number; fidelity: string; t: number; recv_ms: number; work_ms: number }[];
  state?: () => { cfg: Cfg; payload: Payload | null; detail: DetailReq };
}

declare global {
  interface Window {
    __irsense: Hook;
  }
}
window.__irsense = window.__irsense ?? { renders: [] };

/** Members of the uncertainty ensemble (the server caps it at 32). */
const ENSEMBLE_SIZE = 12;

function useThemeKey(): string {
  const mq = useMemo(() => matchMedia("(prefers-color-scheme: dark)"), []);
  const [dark, setDark] = useState(mq.matches);
  useEffect(() => {
    const f = () => setDark(mq.matches);
    mq.addEventListener("change", f);
    return () => mq.removeEventListener("change", f);
  }, [mq]);
  return dark ? "dark" : "light";
}

// The Wyrmsight game is its own chunk, loaded only on /?view=wyrmsight.
const WyrmsightApp = lazy(() => import("./wyrmsight/WyrmsightApp").then((m) => ({ default: m.WyrmsightApp })));

export function App() {
  const view = new URLSearchParams(location.search).get("view");
  if (view === "irst") return <IrstApp />;
  if (view === "wyrmsight") return <Suspense fallback={<p role="status">Loading…</p>}><WyrmsightApp /></Suspense>;
  if (view === "imager") return <ImagerApp />;
  // an old imager share link (/#c=...) still opens the imager; a bare / is the landing page (UX item 6)
  if (location.hash.length > 1) return <ImagerApp />;
  return <Landing />;
}

/** Where a returning Wyrmsight player left off (the game writes wyrmsight.continue.v1, see wyrmsight/api.ts), or null
 * for a newcomer. Read here directly so the landing page does not load the game's code. */
function continueWhere(): string | null {
  try {
    const v = JSON.parse(localStorage.getItem("wyrmsight.continue.v1") ?? "null") as { where?: unknown } | null;
    return v && typeof v.where === "string" && v.where ? v.where : null;
  } catch {
    return null;
  }
}

/** The game's hero (art D6): the copper drake, wings spread, cut out from its grey ground. Decoration, so an empty alt;
 * a plain image here so the landing page still loads none of the game's code. It fades in once loaded. */
function LandingDrake() {
  const ref = useRef<HTMLImageElement>(null);
  const [loaded, setLoaded] = useState(false);
  useEffect(() => { if (ref.current?.complete && ref.current.naturalWidth > 0) setLoaded(true); }, []);
  const art = "wyrmsight/art/drake/copper-drake-wings-spread";
  return (
    <img ref={ref} onLoad={() => setLoaded(true)} data-loaded={loaded} className="landing-drake" src={`${art}-1120.webp`}
      srcSet={`${art}-560.webp 560w, ${art}-1120.webp 1120w`} sizes="(max-width: 700px) 80vw, 360px"
      width={1162} height={873} alt="" decoding="async" data-testid="landing-drake" />
  );
}

/** The landing page: learn with the game (the default), or explore the engine's own pages (UX item 6). */
function Landing() {
  const learn = useRef<HTMLAnchorElement>(null);
  useEffect(() => { learn.current?.focus(); }, []);
  const where = continueWhere();
  return (
    <main className="landing" data-testid="landing">
      <div className="landing-head">
        <div>
          <h1>irsense</h1>
          <p className="landing-lead">A model of how infrared sensors see heat, and a game that teaches it.</p>
        </div>
        <LandingDrake />
      </div>
      <div className="landing-choices">
        <a href="?view=wyrmsight" ref={learn} className="landing-choice primary-choice" data-testid="landing-learn">
          {where ? (
            <>
              <span className="landing-title">Continue Wyrmsight</span>
              <span className="landing-sub" data-testid="landing-continue">Pick up where you left off: {where}.</span>
            </>
          ) : (
            <>
              <span className="landing-title">Learn it: Wyrmsight</span>
              <span className="landing-sub">A puzzle game about seeing dragons by their heat. It teaches infrared system design one decision at a
                time, from the first idea. Start here if you are new.</span>
            </>
          )}
        </a>
        <div className="landing-choice" data-testid="landing-explore">
          <span className="landing-title">Explore the simulator</span>
          <span className="landing-sub">The full sensor simulator, with every control and no story.</span>
          <span className="landing-links">
            <a href="?view=imager" data-testid="landing-imager">Imager</a>
            <a href="?view=irst" data-testid="landing-irst">IRST</a>
          </span>
        </div>
      </div>
    </main>
  );
}

function ImagerApp() {
  const [schema, setSchema] = useState<Schema | null>(null);
  const [presets, setPresets] = useState<Preset[]>([]);
  const [bands, setBands] = useState<Record<string, BandPreset>>({});
  const [loadError, setLoadError] = useState<string | null>(null);
  useEffect(() => {
    Promise.all([fetchSchema(), fetchPresets()])
      .then(([s, p]) => {
        setSchema(s);
        setPresets(p.presets.filter((x) => (x.config.detector as Cfg | undefined)?.kind === "photon"));
        setBands(p.band_presets);
      })
      .catch((e: Error) => setLoadError(e.message));
  }, []);
  if (loadError) return <div className="fatal">Could not reach the irsense server: {loadError}</div>;
  if (!schema) return <div className="fatal">Loading…</div>;
  return <Explorer schema={schema} presets={presets} bands={bands} />;
}

function Explorer({ schema, presets, bands }: { schema: Schema; presets: Preset[]; bands: Record<string, BandPreset> }) {
  const defaults = useMemo(() => setPath(defaultsFrom(schema), "detector.kind", "photon"), [schema]);
  const initial = useMemo(() => {
    const h = decodeHash(location.hash);
    if ("error" in h) return { cfg: defaults, cfgB: null as Cfg | null, detail: { range_km: null, seed: 1 } as DetailReq, error: h.error };
    return {
      cfg: sanitize(schema, merge(defaults, h.diff), defaults),
      cfgB: h.b ? sanitize(schema, merge(defaults, h.b), defaults) : null,
      detail: { range_km: h.range_km, seed: h.seed },
      error: null,
    };
  }, [schema, defaults]);
  const [cfg, setCfg] = useState<Cfg>(initial.cfg);
  // A/B comparison: a second live configuration streamed on its own socket; `editing` says which one the controls change
  const [cfgB, setCfgB] = useState<Cfg | null>(initial.cfgB);
  const [editing, setEditing] = useState<"A" | "B">(initial.cfgB ? "B" : "A");
  const [payloadB, setPayloadB] = useState<Payload | null>(null);
  const streamB = useRef<Stream | null>(null);
  const ab = cfgB !== null;
  const [detailReq, setDetailReq] = useState<DetailReq>(initial.detail);
  const [payload, setPayload] = useState<Payload | null>(null);
  const [fidelity, setFidelity] = useState("");
  const [latency, setLatency] = useState<{ preview?: number; full?: number }>({});
  const [error, setError] = useState<string | null>(initial.error);
  const [notice, setNotice] = useState<string | null>(null);
  const [conn, setConn] = useState("connecting");
  const [pinned, setPinned] = useState<Pinned | null>(null);
  const [presetId, setPresetId] = useState("");
  const themeKey = useThemeKey();
  const [explain, setExplain] = useState<ExplainData | null>(null);
  const [view, setView] = useState<DrawerView>(null);
  useEffect(() => {
    // the confidence tags need the held-out validation comparison (about a second, once per server); never blocks the plots
    fetchExplain().then(setExplain).catch(() => setExplain(null));
  }, []);
  const [guidedList, setGuidedList] = useState<GuidedScenario[]>([]);
  const [guide, setGuide] = useState<GuidedRun | null>(null);
  const guidedPending = useRef<{ step: number; cfg: Cfg; pinLabel: string | null } | null>(null);
  useEffect(() => {
    fetchGuided()
      .then((g) => setGuidedList(g.scenarios))
      .catch(() => setGuidedList([]));
  }, []);
  const explainCtx = useMemo(() => ({ data: explain, view, open: setView }), [explain, view]);
  const stream = useRef<Stream | null>(null);
  const [change, setChange] = useState<Change | null>(null);
  const [uncertainty, setUncertainty] = useState(false);
  const [sensOn, setSensOn] = useState(true);
  const sens = useSensitivity(schema, cfg, sensOn);
  const [ensemble, setEnsemble] = useState<{ id: number; e: Ensemble } | null>(null);
  const [payloadId, setPayloadId] = useState(0);
  const sentCfg = useRef(new Map<number, Cfg>());
  const lastFull = useRef<Cfg | null>(null);
  const attrFrom = useRef(new Map<number, { from: Cfg; to: Cfg }>());
  const schemaRef = useRef(schema);
  const changedLabels = (a: Cfg, b: Cfg) =>
    schemaRef.current.controls.filter((c) => c.key !== "name" && JSON.stringify(getPath(a, c.key)) !== JSON.stringify(getPath(b, c.key))).map((c) => c.label);
  const lastRecv = useRef<{ id: number; fidelity: string; recv_ms: number; at: number } | null>(null);

  useEffect(() => {
    const s = new Stream({
      onResult: (p, fid, ms, id) => {
        lastRecv.current = { id, fidelity: fid, recv_ms: ms, at: performance.now() };
        if (fid === "full" && sentCfg.current.has(id)) {
          lastFull.current = sentCfg.current.get(id)!;
          // a guided step: record its range and pin the first step as the reference
          const g = guidedPending.current;
          if (g && id === stream.current?.latestId && JSON.stringify(g.cfg) === JSON.stringify(lastFull.current)) {
            guidedPending.current = null;
            setGuide((r) => r && { ...r, seen: { ...r.seen, [g.step]: { pd90: p.result.headline.range_pd90, res: p.result } } });
            if (g.pinLabel) setPinned({ payload: p, label: g.pinLabel });
          }
        }
        setPayload(p);
        setPayloadId(id);
        setFidelity(fid);
        setLatency((l) => ({ ...l, [fid]: ms }));
        setError(null);
      },
      onError: (d) => setError(d),
      onStatus: setConn,
      onEnsemble: (e, id) => setEnsemble({ id, e }),
      onAttribution: (a, id) => {
        const req = attrFrom.current.get(id);
        if (req) setChange({ a, edits: changedLabels(req.from, req.to) });
      },
    });
    stream.current = s;
    window.__irsense.stream = s;
    return () => s.close();
  }, []);

  // after each result is committed, note when the frame that shows it is painted
  useEffect(() => {
    const r = lastRecv.current;
    if (!r) return;
    // child effects (chart setData + redraw) have run by now
    const work = performance.now() - r.at;
    requestAnimationFrame(() => window.__irsense.renders.push({ id: r.id, fidelity: r.fidelity, recv_ms: r.recv_ms, work_ms: work, t: performance.now() }));
  }, [payload]);

  useEffect(() => {
    window.__irsense.state = () => ({ cfg, payload, detail: detailReq });
  });

  useEffect(() => {
    if (!ab) {
      streamB.current?.close();
      streamB.current = null;
      setPayloadB(null);
      return;
    }
    if (streamB.current) return;
    streamB.current = new Stream({ onResult: (p) => setPayloadB(p), onError: (d) => setError(`B: ${d}`), onStatus: () => undefined });
    window.__irsense.streamB = streamB.current;
  }, [ab]);
  useEffect(() => () => streamB.current?.close(), []);
  useEffect(() => {
    if (cfgB && streamB.current) streamB.current.request(cfgB, detailReq);
  }, [cfgB, detailReq, ab]);

  // every change: request preview then full (the server cancels superseded work) and update the URL
  useEffect(() => {
    // ask for the change since the result on screen, split by stage, unless only the detail range or seed moved
    const from = lastFull.current && changedLabels(lastFull.current, cfg).length ? lastFull.current : null;
    const id = stream.current?.request(cfg, detailReq, from, uncertainty ? ENSEMBLE_SIZE : 0);
    if (id !== undefined) {
      sentCfg.current.set(id, cfg);
      if (from) attrFrom.current.set(id, { from, to: cfg });
      for (const m of [sentCfg.current, attrFrom.current]) for (const k of m.keys()) if (k < id - 50) m.delete(k);
    }
  }, [cfg, detailReq, schema, defaults, uncertainty]);
  useEffect(() => {
    const h = encodeHash({ diff: diff(schema, cfg, defaults), b: cfgB ? diff(schema, cfgB, defaults) : null, range_km: detailReq.range_km, seed: detailReq.seed });
    history.replaceState(null, "", h || location.pathname + location.search);
  }, [cfg, cfgB, detailReq, schema, defaults]);

  useEffect(() => {
    const f = () => {
      const h = decodeHash(location.hash);
      if ("error" in h) return setError(h.error);
      setCfg(sanitize(schema, merge(defaults, h.diff), defaults));
      setCfgB(h.b ? sanitize(schema, merge(defaults, h.b), defaults) : null);
      setEditing(h.b ? "B" : "A");
      setDetailReq({ range_km: h.range_km, seed: h.seed });
    };
    window.addEventListener("hashchange", f);
    return () => window.removeEventListener("hashchange", f);
  }, [schema, defaults]);

  const onChange = useCallback(
    (key: string, value: Json) => {
      guidedPending.current = null;
      if (ab && editing === "B") setCfgB((c) => (c ? setPath(c, key, value) : c));
      else setCfg((c) => setPath(c, key, value));
      setPresetId("");
    },
    [ab, editing],
  );
  const toggleAB = () => {
    if (ab) {
      setCfgB(null);
      setEditing("A");
    } else {
      setPinned(null);
      setGuide(null);
      setCfgB(cfg);
      setEditing("B");
    }
  };
  const editingB = ab && editing === "B";
  const cfgNow = editingB ? cfgB! : cfg;

  const shown = editingB ? payloadB ?? payload : payload;           // the edited configuration's result
  const other = ab ? (editingB ? payload : payloadB) : null;          // the other one, drawn dashed
  const otherName = editingB ? "A" : "B";
  const overlay: Pinned | null = ab ? (other ? { payload: other, label: otherName, ab: true } : null) : pinned;
  const notices: Notice[] = useMemo(() => shown?.validity ?? [], [shown]);
  const noticeByKey = useMemo(() => {
    const m: Record<string, Notice[]> = {};
    for (const n of notices) for (const k of n.keys) (m[k] ??= []).push(n);
    return m;
  }, [notices]);
  const ens = !editingB && uncertainty && ensemble && ensemble.id === payloadId ? ensemble.e : null;
  const res = shown?.result;
  const detail = shown?.detail;
  const detailRange = detail?.range_km ?? detailReq.range_km ?? 0;
  const band: [number, number] = [Number(getPath(cfgNow, "band.lambda_min_um")), Number(getPath(cfgNow, "band.lambda_max_um"))];
  const bandCtl = schema.controls.find((c) => c.key === "band.lambda_min_um");
  const bandLimits: [number, number] = [bandCtl?.min ?? 1.9, schema.controls.find((c) => c.key === "band.lambda_max_um")?.max ?? 14];

  const setActive = (f: (c: Cfg) => Cfg) => (editingB ? setCfgB((c) => (c ? f(c) : c)) : setCfg(f));
  const applyBand = (name: string) => {
    const b = bands[name];
    if (!b?.enabled) return;
    setActive((c) => sanitize(schema, merge(c, b.overrides), defaults));
    setPresetId("");
  };
  const applyPreset = (id: string) => {
    setPresetId(id);
    if (id === "") return;
    if (id === "__defaults") setActive(() => defaults);
    else {
      const p = presets.find((x) => x.id === id);
      if (p) setActive(() => sanitize(schema, p.config, defaults));
    }
    setDetailReq((d) => ({ ...d, range_km: null }));
  };
  const scenario = guide ? guidedList.find((g) => g.id === guide.id) ?? null : null;
  const applyStep = (sc: GuidedScenario, i: number, pin: boolean) => {
    const c = sanitize(schema, merge(defaults, merge(sc.base, sc.steps[i].overrides)), defaults);
    guidedPending.current = { step: i, cfg: c, pinLabel: pin ? `${sc.title}: ${sc.steps[i].label}` : null };
    setCfg(c);
    setPresetId("");
    setDetailReq((d) => ({ ...d, range_km: null }));
    setGuide((r) => r && { ...r, step: i });
  };
  const pickGuided = (id: string) => {
    const sc = guidedList.find((g) => g.id === id);
    if (!sc) return setGuide(null);
    setPinned(null);
    setCfgB(null);
    setEditing("A");
    setView(null);
    setGuide({ id, step: 0, seen: {}, reveal: false });
    applyStep(sc, 0, true);
  };
  const share = async () => {
    try {
      await navigator.clipboard.writeText(location.href);
      setNotice("Link copied to the clipboard.");
    } catch {
      setNotice(`Copy this link: ${location.href}`);
    }
  };
  const fileRef = useRef<HTMLInputElement>(null);
  const menuRef = useRef<HTMLDetailsElement>(null);
  const loadYaml = async (f: File) => {
    if (f.size > 1_000_000) return setError("YAML file is over 1 MB");
    try {
      const c = await importYaml(await f.text());
      setActive(() => sanitize(schema, c, defaults));
      setPresetId("");
      const thermal = (c.detector as Cfg | undefined)?.kind === "thermal";
      setNotice(`Loaded ${f.name}.${thermal ? " This app models photon detectors only, so detector kind was set to photon." : ""}`);
    } catch (e) {
      setError(`Could not load ${f.name}: ${(e as Error).message}`);
    }
  };
  const run = (p: Promise<void>) => p.catch((e: Error) => setError(e.message));

  return (
    <ExplainContext.Provider value={explainCtx}>
    <div className={view || scenario ? "app with-drawer" : "app"}>
      <header className="topbar">
        <h1>irsense</h1>
        <nav className="segmented" aria-label="Page">
          <a href="?view=imager" className="seg-link active" aria-current="page" data-testid="page-imager">Imager</a>
          <a href="?view=irst" className="seg-link" data-testid="page-irst">IRST</a>
        </nav>
        <label className="preset">
          <span>Preset</span>
          <select value={presetId} onChange={(e) => applyPreset(e.currentTarget.value)} aria-label="Preset">
            <option value="">(custom)</option>
            <option value="__defaults">Defaults</option>
            {presets.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
                {p.illustrative ? " (illustrative)" : ""}
              </option>
            ))}
          </select>
        </label>
        <GuidedMenu scenarios={guidedList} value={guide?.id ?? ""} onPick={pickGuided} />
        <div className="segmented" role="group" aria-label="Band">
          {Object.entries(bands).map(([name, b]) => (
            <button
              key={name}
              type="button"
              aria-pressed={getPath(cfg, "band.name") === name}
              aria-disabled={!b.enabled}
              disabled={!b.enabled}
              title={b.enabled ? `${b.label}: ${b.families}. Sets band and detector to illustrative ${name} values.` : `${b.label}: not available. ${b.reason ?? ""}`}
              onClick={() => applyBand(name)}
            >
              {name}
            </button>
          ))}
        </div>
        <button type="button" onClick={() => (pinned ? setPinned(null) : payload && setPinned({ payload, label: String(getPath(cfg, "name")) }))} disabled={!payload || ab} aria-pressed={!!pinned}>
          {pinned ? "Unpin reference" : "Pin reference"}
        </button>
        <button
          type="button"
          aria-pressed={ab}
          data-testid="ab-toggle"
          title="Compare two configurations: B starts as a copy of A. The controls edit the one selected; the other is drawn dashed."
          onClick={toggleAB}
        >
          A/B compare
        </button>
        {ab && (
          <div className="segmented" role="group" aria-label="Editing">
            {(["A", "B"] as const).map((k) => (
              <button key={k} type="button" aria-pressed={editing === k} data-testid={`edit-${k}`} onClick={() => setEditing(k)}>
                Edit {k}
              </button>
            ))}
          </div>
        )}
        <button
          type="button"
          aria-pressed={uncertainty}
          data-testid="uncertainty"
          title="Shade the spread of Pd over a small ensemble varying surface temperatures, emissivity, visibility and turbulence (computed after each full result)."
          onClick={() => setUncertainty((u) => !u)}
        >
          Uncertainty
        </button>
        <label className="inline" title="Beside each numeric control: range at Pd 0.9 as that control sweeps its typical range, computed in the background after you pause (preview fidelity).">
          <input type="checkbox" checked={sensOn} data-testid="sens-toggle" onChange={(e) => setSensOn(e.currentTarget.checked)} />
          <span>
            Sensitivity
            {sensOn && sens.running && (
              <span className="hint" data-testid="sens-progress">
                {" "}
                {sens.done}/{sens.total}
              </span>
            )}
          </span>
        </label>
        <button type="button" onClick={() => void share()}>
          Share link
        </button>
        <details className="menu" ref={menuRef}>
          <summary>Export</summary>
          <div className="menu-items" onClick={() => menuRef.current?.removeAttribute("open")}>
            <button type="button" onClick={() => void run(downloadExport("csv", cfgNow))}>
              Results CSV (full fidelity)
            </button>
            <button type="button" onClick={() => void run(downloadExport("yaml", cfgNow))}>
              Save config (YAML)
            </button>
            <button type="button" onClick={() => fileRef.current?.click()}>
              Load config (YAML)…
            </button>
            <p className="hint">Each plot has its own PNG and CSV buttons.</p>
          </div>
        </details>
        <input
          ref={fileRef}
          type="file"
          accept=".yaml,.yml,text/yaml"
          hidden
          data-testid="yaml-input"
          onChange={(e) => {
            const f = e.currentTarget.files?.[0];
            if (f) void loadYaml(f);
            e.currentTarget.value = "";
          }}
        />
        <button
          type="button"
          className={notices.length ? "validity amber" : "validity ok"}
          data-testid="validity"
          aria-pressed={view?.kind === "validity"}
          title={notices.length ? notices.map((n) => n.reason).join("\n") : "All inputs are inside the fitted and checked envelope"}
          onClick={() => setView(view?.kind === "validity" ? null : { kind: "validity" })}
        >
          {notices.length ? (
            <>
              <span aria-hidden>⚠</span> {notices.length} validity {notices.length === 1 ? "notice" : "notices"}
            </>
          ) : (
            <>
              <span aria-hidden>✓</span> In validated range
            </>
          )}
        </button>
        <span className={`status ${conn}`} data-testid="status" data-fidelity={fidelity} role="status">
          <span className="dot" aria-hidden />
          {conn !== "open" ? conn : fidelity ? `${fidelity} · ${fmt(latency[fidelity as "preview" | "full"] ?? null, 3)} ms` : "waiting"}
        </span>
      </header>
      {(error || notice) && (
        <div className={error ? "banner error" : "banner"} role={error ? "alert" : "status"}>
          {error ?? notice}
          <button type="button" className="small" aria-label="Dismiss" onClick={() => (error ? setError(null) : setNotice(null))}>
            ✕
          </button>
        </div>
      )}
      <Controls schema={schema} cfg={cfgNow} onChange={onChange} defaults={defaults} notices={noticeByKey} sens={sensOn && !editingB ? sens : undefined} />
      <main className="plots">
        {!res ? (
          <p className="empty">Computing…</p>
        ) : (
          <>
            {ab && cfgB && <ABSummary a={payload} b={payloadB} diffLabels={changedLabels(cfg, cfgB)} editing={editing} />}
            <Headline payload={shown!} pinned={overlay} ensemble={ens} pending={!editingB && uncertainty && !ens} />
            {change && !ab && <WhatChanged change={change} onClose={() => setChange(null)} />}
            <div className="grid">
              <PdPlot payload={shown!} ensemble={ens} pinned={overlay?.payload ?? null} pinName={ab ? otherName : undefined} cfg={cfgNow} detailRange={detailRange} onPickRange={(km) => setDetailReq((d) => ({ ...d, range_km: km }))} themeKey={themeKey} />
              <NoisePlot payload={shown!} pinned={overlay?.payload ?? null} pinName={ab ? otherName : undefined} cfg={cfgNow} detailRange={detailRange} onPickRange={(km) => setDetailReq((d) => ({ ...d, range_km: km }))} themeKey={themeKey} />
            </div>
            <div className="detail-bar">
              <h2>At one range</h2>
              <label>
                Range{" "}
                <input
                  type="number"
                  min={0.1}
                  max={300}
                  step={0.1}
                  aria-label="Detail range (km)"
                  value={detailReq.range_km ?? +(detail?.range_km ?? 0).toPrecision(4)}
                  disabled={detailReq.range_km === null}
                  onChange={(e) => {
                    const v = Number(e.currentTarget.value);
                    if (v > 0 && v <= 300) setDetailReq((d) => ({ ...d, range_km: v }));
                  }}
                />{" "}
                km
              </label>
              <label className="inline">
                <input type="checkbox" checked={detailReq.range_km === null} onChange={(e) => setDetailReq((d) => ({ ...d, range_km: e.currentTarget.checked ? null : +(detail?.range_km ?? 10).toPrecision(4) }))} />
                <span>auto (geometric middle of the sweep)</span>
              </label>
              {detail?.depression_deg !== undefined && <span className="hint">depression {fmt(detail.depression_deg, 3)}°</span>}
            </div>
            <div className="grid">
              <WaterfallPlot detail={detail} threshold={res.meta.threshold_sigma} />
              <SpectraPlot detail={detail} band={band} limits={bandLimits} onBand={(edge, um) => onChange(edge === 0 ? "band.lambda_min_um" : "band.lambda_max_um", um)} themeKey={themeKey} />
              <DiurnalPlot diurnal={shown!.diurnal} pinned={overlay?.payload ?? null} pinName={ab ? otherName : undefined} onHour={(h) => onChange("site.local_hour", h)} themeKey={themeKey} />
              <MtfPlot detail={detail} pinned={overlay?.payload ?? null} pinName={ab ? otherName : undefined} themeKey={themeKey} />
              <ImagePlot detail={detail} seed={detailReq.seed} onSeed={(s) => setDetailReq((d) => ({ ...d, seed: s }))} />
              <GeometryPlot detail={detail} />
            </div>
            <footer className="prov">
              irsense {shown!.provenance.model_version} · config {shown!.provenance.config_hash.slice(0, 12)} · {fidelity} fidelity. Presets and band defaults are generic,
              illustrative values, not any specific system.
            </footer>
          </>
        )}
      </main>
      {view ? (
        <Drawer schema={schema} cfg={cfgNow} notices={notices} />
      ) : (
        scenario &&
        guide && (
          <GuidedPanel
            s={scenario}
            run={guide}
            onStep={(i) => applyStep(scenario, i, i === 0 && !guide.seen[0])}
            onReveal={() => setGuide({ ...guide, reveal: true })}
            onClose={() => {
              guidedPending.current = null;
              setGuide(null);
            }}
          />
        )
      )}
    </div>
    </ExplainContext.Provider>
  );
}

function Spread({ s, pending }: { s?: HeadlineSpread; pending: boolean }) {
  if (pending) return <span className="delta">uncertainty: computing…</span>;
  if (!s || s.min_km === null || s.max_km === null) return null;
  const beyond = s.n_beyond ? ` (${s.n_beyond} beyond the sweep)` : "";
  const never = s.n_never ? ` (${s.n_never} never reach it)` : "";
  return (
    <span className="delta" data-testid="spread">
      ensemble {fmt(s.min_km, 3)}–{fmt(s.max_km, 3)} km{beyond}
      {never}
    </span>
  );
}

function Headline({ payload, pinned, ensemble, pending }: { payload: Payload; pinned: Pinned | null; ensemble: Ensemble | null; pending: boolean }) {
  const r = payload.result;
  const f = r.fom;
  const delta = (k: "range_pd90" | "range_pd50") => {
    const a = r.headline[k],
      b = pinned?.payload.result.headline[k];
    if (!b || a.value_km === null || b.value_km === null || a.status !== "within" || b.status !== "within") return null;
    const d = a.value_km - b.value_km;
    return <span className="delta">{`${d >= 0 ? "+" : "−"}${fmt(Math.abs(d), 3)} km vs ${pinned.ab ? pinned.label : "pinned"}`}</span>;
  };
  return (
    <div className="headline" aria-label="Headline results">
      <div className="tile">
        <span className="k">Range at Pd 0.9</span>
        <span className="v" data-testid="headline-pd90">
          {r.headline.range_pd90.status === "within" ? fmtKm(r.headline.range_pd90.value_km) : crossingText(r.headline.range_pd90, r)}
        </span>
        {delta("range_pd90")}
        <Spread s={ensemble?.headline.range_pd90} pending={pending} />
      </div>
      <div className="tile">
        <span className="k">Range at Pd 0.5</span>
        <span className="v" data-testid="headline-pd50">
          {r.headline.range_pd50.status === "within" ? fmtKm(r.headline.range_pd50.value_km) : crossingText(r.headline.range_pd50, r)}
        </span>
        {delta("range_pd50")}
        <Spread s={ensemble?.headline.range_pd50} pending={pending} />
      </div>
      <dl className="fom">
        <dt>F-number</dt>
        <dd>{fmt(f.F_number, 3)}</dd>
        <dt>IFOV</dt>
        <dd>{fmt(f.ifov_urad, 3)} µrad</dd>
        <dt>FOV</dt>
        <dd>
          {fmt(f.fov_h_deg, 3)}° × {fmt(f.fov_v_deg, 3)}°
        </dd>
        <dt>Integration</dt>
        <dd>{fmt(f.t_int_ms, 3)} ms</dd>
        <dt>Well fill</dt>
        <dd>{fmt(f.well_fill !== null ? 100 * f.well_fill : null, 3)} %</dd>
        <dt>NETD (lab)</dt>
        <dd>{fmt(f.NETD_mK, 3)} mK</dd>
      </dl>
      {pinned?.ab && <span className="pin-label">Solid: {pinned.label === "A" ? "B" : "A"} (editing). Dashed: {pinned.label}.</span>}
      {pinned && !pinned.ab && <span className="pin-label">Dashed lines: pinned reference “{pinned.label}”.</span>}
    </div>
  );
}


function ABSummary({ a, b, diffLabels, editing }: { a: Payload | null; b: Payload | null; diffLabels: string[]; editing: "A" | "B" }) {
  const cell = (p: Payload | null, k: "range_pd90" | "range_pd50") => {
    const h = p?.result.headline[k];
    if (!p || !h) return "…";
    return h.status === "within" ? fmtKm(h.value_km) : crossingText(h, p.result);
  };
  const diffKm = (k: "range_pd90" | "range_pd50") => {
    const x = a?.result.headline[k], y = b?.result.headline[k];
    if (!x || !y || x.value_km === null || y.value_km === null || x.status !== "within" || y.status !== "within") return "–";
    const d = y.value_km - x.value_km;
    return `${d >= 0 ? "+" : "−"}${fmt(Math.abs(d), 3)} km`;
  };
  return (
    <section className="ab" data-testid="ab-summary" aria-label="A/B comparison">
      <table>
        <thead>
          <tr>
            <th />
            <th className={editing === "A" ? "editing" : ""}>A</th>
            <th className={editing === "B" ? "editing" : ""}>B</th>
            <th>B − A</th>
          </tr>
        </thead>
        <tbody>
          {(["range_pd90", "range_pd50"] as const).map((k) => (
            <tr key={k}>
              <th scope="row">{k === "range_pd90" ? "Range at Pd 0.9" : "Range at Pd 0.5"}</th>
              <td data-testid={`ab-a-${k}`}>{cell(a, k)}</td>
              <td data-testid={`ab-b-${k}`}>{cell(b, k)}</td>
              <td data-testid={`ab-d-${k}`}>{diffKm(k)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="hint" data-testid="ab-diff">
        {diffLabels.length ? `B differs from A in: ${diffLabels.join(", ")}.` : "A and B are identical: edit the other one to see what a change does."} Uncertainty, what-changed and sensitivity apply to A.
      </p>
    </section>
  );
}
