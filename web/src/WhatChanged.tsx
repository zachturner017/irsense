// "What changed": after an edit, how much of the change in the headline comes from each stage of the
// signal chain.  The split is computed by the engine (irsense.attribution); this only draws it.
import { useState } from "react";
import type { Attribution } from "./api";
import { fmt } from "./format";

export interface Change {
  a: Attribution;
  edits: string[];
}

const metricText = (a: Attribution) => (a.metric === "range_pd90" ? "Range at Pd 0.9" : `SNR over threshold at ${fmt(a.range_km, 3)} km`);
const signed = (x: number, unit: string) => `${x >= 0 ? "+" : "−"}${fmt(Math.abs(x), 3)} ${unit}`;

export function WhatChanged({ change, onClose }: { change: Change; onClose: () => void }) {
  const [open, setOpen] = useState(false);
  const { a, edits } = change;
  const rows = a.stages.filter((s) => s.changed).sort((x, y) => Math.abs(y.effect) - Math.abs(x.effect));
  const big = Math.max(0, ...rows.map((s) => Math.abs(s.effect)));
  const top = rows.filter((s) => Math.abs(s.effect) > 1e-9 && Math.abs(s.effect) >= 0.2 * big).slice(0, 2);
  const scale = Math.max(1e-12, ...rows.map((s) => Math.abs(s.effect)), Math.abs(a.interaction ?? 0));
  const editText = edits.length > 3 ? `${edits.slice(0, 3).join(", ")} and ${edits.length - 3} more` : edits.join(", ");
  return (
    <div className="tile what-changed" data-testid="what-changed">
      <span className="k">
        What changed <span className="hint">({editText})</span>
        <button type="button" className="small close" aria-label="Dismiss what changed" onClick={onClose}>
          ✕
        </button>
      </span>
      <button type="button" className="link summary" aria-expanded={open} onClick={() => setOpen(!open)}>
        {metricText(a)}: {fmt(a.old, 3)} → {fmt(a.new, 3)} {a.unit} ({signed(a.total, a.unit)})
        {a.separable && top.length > 0 && <> · mostly {top.map((s) => `${s.label.split(" (")[0].toLowerCase()} ${signed(s.effect, a.unit)}`).join(", ")}</>}
      </button>
      {open &&
        (a.separable ? (
          <table className="stage-table" data-testid="stage-table">
            <tbody>
              {rows.map((s) => (
                <tr key={s.stage}>
                  <th scope="row">{s.label}</th>
                  <td className="num-cell">{signed(s.effect, a.unit)}</td>
                  <td className="bar-cell">
                    <Bar x={s.effect / scale} />
                  </td>
                </tr>
              ))}
              {Math.abs(a.interaction ?? 0) > 1e-9 && (
                <tr className="interaction">
                  <th scope="row" title="Stages interact because Pd is non-linear; this is the part of the total the one-at-a-time swaps do not account for.">
                    Interaction between stages
                  </th>
                  <td className="num-cell">{signed(a.interaction ?? 0, a.unit)}</td>
                  <td className="bar-cell">
                    <Bar x={(a.interaction ?? 0) / scale} />
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        ) : (
          <p className="hint">Not split by stage: {a.reason}.</p>
        ))}
      {open && a.separable && (
        <p className="hint">Each stage is swapped from the old to the new values on its own, in both directions, and the two differences averaged.</p>
      )}
    </div>
  );
}

function Bar({ x }: { x: number }) {
  const w = Math.min(1, Math.abs(x)) * 50;
  return (
    <svg className="bar" viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden>
      <line x1="50" x2="50" y1="0" y2="10" className="axis" />
      <rect x={x >= 0 ? 50 : 50 - w} width={w} y="2" height="6" rx="1" className={x >= 0 ? "pos" : "neg"} />
    </svg>
  );
}
