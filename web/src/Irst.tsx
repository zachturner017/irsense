// The IRST page: a second, separate use case (point-source search at a stated false-alarm rate).  It has its own
// schema, presets and results; nothing here touches the imager page's configuration or results.
import { useEffect, useMemo, useRef, useState } from "react";
import { evaluateIrst, fetchIrstPresets, fetchIrstSchema, irstImage, irstShootout } from "./api";
import type { Cfg, IrstImage, IrstResult, IrstShootout, Notice, Preset, Schema } from "./api";
import { Controls } from "./Controls";
import { fmt } from "./format";
import { crossText, IrstBudgetPlot, IrstCumPlot, IrstFarPlot, IrstImagePanel, IrstPdPlot, IrstScanPanel, IrstShootoutPanel, IrstSpectrumPlot } from "./plots/IrstPlots";
import { decodeHash, defaultsFrom, diff, encodeHash, getPath, merge, sanitize, setPath } from "./schema";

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

export function IrstApp() {
  const [schema, setSchema] = useState<Schema | null>(null);
  const [presets, setPresets] = useState<Preset[]>([]);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    Promise.all([fetchIrstSchema(), fetchIrstPresets()])
      .then(([s, p]) => {
        setSchema(s);
        setPresets(p.presets);
      })
      .catch((e: Error) => setErr(e.message));
  }, []);
  if (err) return <div className="fatal">Could not reach the irsense server: {err}</div>;
  if (!schema) return <div className="fatal">Loading…</div>;
  return <IrstExplorer schema={schema} presets={presets} />;
}

function IrstExplorer({ schema, presets }: { schema: Schema; presets: Preset[] }) {
  const defaults = useMemo(() => defaultsFrom(schema), [schema]);
  const initial = useMemo(() => {
    const h = decodeHash(location.hash);
    return "error" in h ? { cfg: defaults, error: h.error } : { cfg: sanitize(schema, merge(defaults, h.diff), defaults), error: null as string | null };
  }, [schema, defaults]);
  const [cfg, setCfg] = useState<Cfg>(initial.cfg);
  const [res, setRes] = useState<IrstResult | null>(null);
  const [error, setError] = useState<string | null>(initial.error);
  const [busy, setBusy] = useState(false);
  const [presetId, setPresetId] = useState("");
  const [detailRange, setDetailRange] = useState<number | null>(null);
  const [showNotices, setShowNotices] = useState(false);
  const [shoot, setShoot] = useState<IrstShootout | null>(null);
  const [shootBusy, setShootBusy] = useState(false);
  const [seed, setSeed] = useState(1);
  const [image, setImage] = useState<IrstImage | null>(null);
  const [imageErr, setImageErr] = useState<string | null>(null);
  const themeKey = useThemeKey();
  const seq = useRef(0);
  const ctl = useRef<AbortController | null>(null);

  useEffect(() => {
    const h = encodeHash({ diff: diff(schema, cfg, defaults), range_km: detailRange, seed: 1 });
    history.replaceState(null, "", h || location.pathname + location.search);
    const id = ++seq.current;
    setBusy(true);
    const t = setTimeout(() => {
      ctl.current?.abort();
      ctl.current = new AbortController();
      const t0 = performance.now();
      evaluateIrst(cfg, detailRange, ctl.current.signal)
        .then((r) => {
          if (id !== seq.current) return;
          setRes(r);
          setError(null);
          setBusy(false);
          (window as unknown as { __irst?: object }).__irst = { cfg, ms: performance.now() - t0, res: r };
        })
        .catch((e: Error) => {
          if (e.name === "AbortError" || id !== seq.current) return;
          setError(e.message);
          setBusy(false);
        });
    }, 120);
    return () => clearTimeout(t);
  }, [cfg, detailRange, schema, defaults]);

  const runShootout = () => {
    setShootBusy(true);
    irstShootout(cfg)
      .then((d) => setShoot(d))
      .catch((e: Error) => setError(`Band comparison: ${e.message}`))
      .finally(() => setShootBusy(false));
  };
  const imgRange = res?.spectra?.range_km ?? null;
  useEffect(() => {
    if (imgRange === null) return;
    const ac = new AbortController();
    const t = setTimeout(() => {
      irstImage(cfg, imgRange, seed, ac.signal)
        .then((d) => {
          setImage(d);
          setImageErr(null);
        })
        .catch((e: Error) => e.name !== "AbortError" && setImageErr(e.message));
    }, 250);
    return () => {
      clearTimeout(t);
      ac.abort();
    };
  }, [cfg, imgRange, seed]);
  useEffect(() => setShoot(null), [cfg]);                    // a comparison belongs to the settings it was run with
  const onChange = (key: string, value: unknown) => {
    setCfg((c) => setPath(c, key, value as never));
    setPresetId("");
  };
  const applyPreset = (id: string) => {
    setPresetId(id);
    if (id === "") return;
    if (id === "__defaults") setCfg(defaults);
    else {
      const p = presets.find((x) => x.id === id);
      if (p) setCfg(sanitize(schema, p.config, defaults));
    }
    setDetailRange(null);
  };
  const notices: Notice[] = res?.notices ?? [];
  const noticeByKey = useMemo(() => {
    const m: Record<string, Notice[]> = {};
    for (const n of notices) for (const k of n.keys) (m[k] ??= []).push(n);
    return m;
  }, [notices]);
  const share = async () => {
    try {
      await navigator.clipboard.writeText(location.href);
    } catch {
      /* the address bar already holds the link */
    }
  };

  return (
    <div className="app">
      <header className="topbar">
        <h1>irsense</h1>
        <nav className="segmented" aria-label="Page">
          <a href="?view=imager" className="seg-link" data-testid="page-imager">Imager</a>
          <a href="?view=irst" className="seg-link active" aria-current="page" data-testid="page-irst">IRST</a>
        </nav>
        <label className="preset">
          <span>Preset</span>
          <select value={presetId} onChange={(e) => applyPreset(e.currentTarget.value)} aria-label="Preset">
            <option value="">(custom)</option>
            <option value="__defaults">Defaults</option>
            {presets.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
        <button type="button" onClick={() => void share()}>
          Share link
        </button>
        <button type="button" className={notices.length ? "validity amber" : "validity ok"} data-testid="validity" aria-pressed={showNotices} onClick={() => setShowNotices((s) => !s)}>
          {notices.length ? `⚠ ${notices.length} notice${notices.length === 1 ? "" : "s"}` : "✓ In validated range"}
        </button>
        <span className={`status ${busy ? "connecting" : "open"}`} data-testid="status" role="status">
          <span className="dot" aria-hidden />
          {busy ? "computing" : "ready"}
        </span>
      </header>
      {error && (
        <div className="banner error" role="alert">
          {error}
          <button type="button" className="small" aria-label="Dismiss" onClick={() => setError(null)}>
            ✕
          </button>
        </div>
      )}
      <Controls schema={schema} cfg={cfg} onChange={onChange} defaults={defaults} notices={noticeByKey} />
      <main className="plots">
        {!res ? (
          <p className="empty">Computing…</p>
        ) : (
          <>
            {showNotices && (
              <div className="banner" role="status" data-testid="notices">
                <ul>
                  {notices.map((n, i) => (
                    <li key={i}>
                      <b>{n.module}</b>: {n.reason}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <IrstHeadline res={res} />
            <div className="grid">
              <IrstPdPlot res={res} themeKey={themeKey} />
              <IrstBudgetPlot res={res} themeKey={themeKey} />
            </div>
            <div className="detail-bar">
              <h2>Spectrum at one range</h2>
              <label>
                Range{" "}
                <input
                  type="number"
                  min={0.1}
                  max={300}
                  step={1}
                  aria-label="Spectrum range (km)"
                  value={detailRange ?? +(res.spectra?.range_km ?? 0).toPrecision(4)}
                  disabled={detailRange === null}
                  onChange={(e) => {
                    const v = Number(e.currentTarget.value);
                    if (v > 0 && v <= 300) setDetailRange(v);
                  }}
                />{" "}
                km
              </label>
              <label className="inline">
                <input type="checkbox" checked={detailRange === null} onChange={(e) => setDetailRange(e.currentTarget.checked ? null : +(res.spectra?.range_km ?? 50).toPrecision(4))} />
                <span>auto (geometric middle of the sweep)</span>
              </label>
            </div>
            <div className="grid">
              <IrstFarPlot res={res} themeKey={themeKey} />
              <IrstSpectrumPlot res={res} themeKey={themeKey} />
              <IrstCumPlot res={res} themeKey={themeKey} />
              <IrstScanPanel res={res} azCenter={Number(getPath(cfg, "geometry.los_azimuth_deg"))} elCenter={Number(getPath(cfg, "scan.el_center_deg"))} />
              <IrstImagePanel im={image} seed={seed} onSeed={setSeed} error={imageErr} />
              <IrstShootoutPanel data={shoot} busy={shootBusy} onRun={runShootout} themeKey={themeKey} />
            </div>
            <footer className="prov">
              irsense {res.provenance.model_version} · IRST page. The source, its temperature and area, the clutter and the presets are generic, illustrative assumptions, not any specific system or measured data.
            </footer>
          </>
        )}
      </main>
    </div>
  );
}

function IrstHeadline({ res }: { res: IrstResult }) {
  const h = res.headline;
  return (
    <div className="headline" aria-label="Headline results">
      <div className="tile">
        <span className="k">Range at Pd 0.9</span>
        <span className="v" data-testid="irst-headline-pd90">{crossText(h.r90)}</span>
      </div>
      <div className="tile">
        <span className="k">Range at Pd 0.5</span>
        <span className="v" data-testid="irst-headline-pd50">{crossText(h.r50)}</span>
      </div>
      <div className="tile">
        <span className="k">Pd 0.9 in {h.cumulative_scans} scans</span>
        <span className="v" data-testid="irst-headline-cum">{crossText(h.r90_cum)}</span>
      </div>
      <dl className="fom">
        <dt>Threshold</dt>
        <dd>{fmt(h.threshold_sigma, 3)} σ</dd>
        <dt>Per-look Pfa</dt>
        <dd>{fmt(h.pfa_look, 3)}</dd>
        <dt>Looks / s</dt>
        <dd>{fmt(h.looks_per_s, 3)}</dd>
        <dt>Revisit</dt>
        <dd>{fmt(res.scan.revisit_s, 3)} s</dd>
        <dt>Pixels</dt>
        <dd>{fmt(h.n_pixels, 4)}</dd>
        <dt>IFOV</dt>
        <dd>{fmt(h.ifov_urad, 3)} µrad</dd>
        <dt>FOV</dt>
        <dd>
          {fmt(h.fov_deg[0], 3)}° × {fmt(h.fov_deg[1], 3)}°
        </dd>
        <dt>Behind source</dt>
        <dd>{h.background.join(", ") || "n/a"}</dd>
      </dl>
    </div>
  );
}
