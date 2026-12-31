// The codex (Chapter 1 UX item 5; game design doc, "Codex"): a page per dragon breed, opened once the chapter that meets
// the breed is done. It shows the breed's glow beside a blackbody at the same temperature, where the glow peaks, and how
// much of it falls in each glow-colour, all from the simulator. The breed's numbers are game assumptions, and it says so.
import { useEffect, useRef, useState } from "react";
import { fetchCodex } from "./api";
import type { Campaign, CodexPage, SaveGame } from "./api";
import { SpectrumPlot } from "./SpectrumPlot";
import { choiceLabel, type Lens } from "./lens";

/** Which chapter's Proving opens each codex page: the chapter that is about that breed. */
const OPENED_BY: Record<string, number> = { "copper-drake": 1, "ember-wyrm": 4 };

/** The codex pages this save has opened, in campaign order. */
export function openCodex(campaign: Campaign, save: SaveGame): { id: string; name: string }[] {
  const done = new Set(save.ledger.map((e) => e.puzzle));
  return (campaign.codex ?? []).filter((c) => {
    const ch = campaign.chapters.find((x) => x.number === OPENED_BY[c.id]);
    return ch !== undefined && done.has(ch.proving);
  });
}

export function CodexView({ id, lens, onBack, backLabel }: { id: string; lens: Lens; onBack: () => void; backLabel: string }) {
  const [page, setPage] = useState<CodexPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => { ref.current?.focus(); }, []);
  useEffect(() => {
    let live = true;
    fetchCodex(id).then((p) => { if (live) setPage(p); }).catch((e: Error) => { if (live) setError(e.message); });
    return () => { live = false; };
  }, [id]);
  const f = page?.figures ?? null;
  const richest = f ? choiceLabel(f.richest_band, lens) : "";
  return (
    <article className="ws-card ws-codex" aria-labelledby="ws-codex-h" data-testid="ws-codex">
      <p className="ws-note">The codex</p>
      <h2 id="ws-codex-h" tabIndex={-1} ref={ref}>{page?.name ?? "Codex"}</h2>
      {error ? <p className="banner error" role="alert">Could not open the codex: {error}</p> : null}
      {!page && !error ? <p role="status" className="ws-note ws-loading">Opening the codex…</p> : null}
      {f ? (
        <>
          <ul className="ws-codex-facts" data-testid="ws-codex-facts">
            <li>Scales at about <strong>{f.temperature_k.toFixed(0)} K</strong> on the wing. At rest they sit at about 305 K, about as warm as a person's skin.</li>
            <li>Emissivity <strong>{f.emissivity}</strong>: it glows at {Math.round(f.emissivity * 100)} % of a perfect glower (a blackbody) at the same heat.</li>
            {f.area_m2 ? <li>About <strong>{f.area_m2} m²</strong> seen nose-on.</li> : null}
            <li>Its glow peaks near <strong>{f.peak_um.toFixed(1)} µm</strong>, far past the red the eye can see.</li>
          </ul>
          <SpectrumPlot id="codex" temperatures={[f.temperature_k]} explore={false} table={false} peaks />
          <table className="ws-table" data-testid="ws-codex-bands">
            <caption>Share of a {f.temperature_k.toFixed(0)} K blackbody's glow in each glow-colour</caption>
            <thead><tr><th scope="col">Glow-colour</th><th scope="col">Share</th></tr></thead>
            <tbody>{f.bands.map((b) => (
              <tr key={b.name}><td>{choiceLabel(b.name, lens)} ({b.lambda_min_um}–{b.lambda_max_um} µm)</td>
                <td>{(b.share * 100).toPrecision(3)} %</td></tr>
            ))}</tbody>
          </table>
          <p data-testid="ws-codex-why">At {f.temperature_k.toFixed(0)} K the glow peaks near {f.peak_um.toFixed(1)} µm, so
            the {richest} holds more of it. Holding more glow is not the same as seeing further: the air between decides that,
            as the noon patrol showed.</p>
          {id === "ember-wyrm" ? (
            <p data-testid="ws-codex-breath">These figures are for its body alone. Its breath is hot gas, which glows only in narrow
              colours of its own, near 4.3 µm and 2.7 µm. The first of those lies in the Middle Glow, as the last crystal puzzle showed.</p>
          ) : null}
        </>
      ) : null}
      {page ? <p className="ws-note" data-testid="ws-codex-assumption">{page.assumption}</p> : null}
      <div className="ws-nav">
        <button type="button" className="primary" onClick={onBack} data-testid="ws-codex-back">{backLabel}</button>
      </div>
    </article>
  );
}

/** The codex pages a chapter's end opens. */
export function codexFor(campaign: Campaign, chapter: number): { id: string; name: string }[] {
  return (campaign.codex ?? []).filter((c) => OPENED_BY[c.id] === chapter);
}
