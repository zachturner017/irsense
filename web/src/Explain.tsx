// "How this is computed": the right-hand drawer, the confidence chips on every plot and the
// validity notices.  The text comes from the engine (/api/explain, /api/evaluate "validity");
// nothing here restates a number.
import { createContext, useContext, useEffect, useState } from "react";
import type { Cfg, ConfidenceTag, ExplainData, Notice, Schema } from "./api";
import { fmt } from "./format";
import { getPath } from "./schema";

export type DrawerView = { kind: "plot"; id: string } | { kind: "validity" } | null;

export interface ExplainCtx {
  data: ExplainData | null;
  view: DrawerView;
  open: (v: DrawerView) => void;
}
export const ExplainContext = createContext<ExplainCtx>({ data: null, view: null, open: () => {} });

/** Button for a panel header that opens its explainer. */
export function ExplainButton({ id }: { id: string }) {
  const { data, view, open } = useContext(ExplainContext);
  if (!data?.plots[id]) return null;
  const active = view?.kind === "plot" && view.id === id;
  return (
    <button
      type="button"
      className="small"
      aria-pressed={active}
      aria-label="ƒ How this is computed"
      title="How this is computed"
      data-testid={`explain-${id}`}
      onClick={() => open(active ? null : { kind: "plot", id })}
    >
      ƒ How
    </button>
  );
}

function Chip({ tag }: { tag: ConfidenceTag }) {
  return (
    <span className={`conf-chip ${tag.level}`} title={tag.text}>
      <span aria-hidden>{tag.level === "checked" ? "✓" : "○"}</span> {tag.label}
    </span>
  );
}

/** Confidence tags for a plot (what has and has not been checked). */
export function ConfidenceChips({ id }: { id: string }) {
  const { data } = useContext(ExplainContext);
  const e = data?.plots[id];
  if (!e) return null;
  return (
    <div className="conf" aria-label="Confidence" data-testid={`confidence-${id}`}>
      {e.confidence.map((c) => data.confidence[c] && <Chip key={c} tag={data.confidence[c]} />)}
    </div>
  );
}

let texModule: Promise<typeof import("./tex")> | null = null;

function Tex({ tex }: { tex: string }) {
  const [html, setHtml] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    texModule ??= import("./tex");
    void texModule.then((m) => live && setHtml(m.renderTex(tex)));
    return () => {
      live = false;
    };
  }, [tex]);
  return html ? <div className="tex" dangerouslySetInnerHTML={{ __html: html }} /> : <code className="tex">{tex}</code>;
}

/** Scroll the rail to a control, open its group, focus it and flash it. */
export function jumpToControl(key: string): boolean {
  const el = document.querySelector<HTMLElement>(`.rail [data-key="${CSS.escape(key)}"]`);
  if (!el) return false;
  const g = el.closest("details");
  if (g && !g.open) g.open = true;
  el.scrollIntoView({ block: "center", behavior: "smooth" });
  el.querySelector<HTMLElement>("input, select")?.focus({ preventScroll: true });
  el.classList.remove("flash");
  void el.offsetWidth;
  el.classList.add("flash");
  return true;
}

function valueText(schema: Schema, cfg: Cfg, key: string): string {
  const c = schema.controls.find((x) => x.key === key);
  const v = getPath(cfg, key);
  const s = typeof v === "number" ? fmt(v, 4) : v === null || v === undefined ? "–" : typeof v === "object" ? JSON.stringify(v) : String(v).replace(/_/g, " ");
  return c?.unit && typeof v === "number" ? `${s} ${c.unit}` : s;
}

function KeyList({ keys, schema, cfg }: { keys: string[]; schema: Schema; cfg: Cfg }) {
  const [missing, setMissing] = useState<string | null>(null);
  return (
    <ul className="keys">
      {keys.map((k) => {
        const c = schema.controls.find((x) => x.key === k);
        return (
          <li key={k}>
            <button type="button" className="link" title={`${k}: show this control`} onClick={() => setMissing(jumpToControl(k) ? null : k)}>
              {c?.label ?? k}
            </button>{" "}
            <span className="val">{valueText(schema, cfg, k)}</span>
            {missing === k && <span className="hint"> (hidden for the current settings or by the filter)</span>}
          </li>
        );
      })}
    </ul>
  );
}

function source(ref: string): { file: string; name: string } {
  const p = ref.split(".");
  return { file: `src/${p[0]}/${p[1]}.py`, name: p.slice(2).join(".") };
}

export function NoticeList({ notices, schema }: { notices: Notice[]; schema: Schema }) {
  return (
    <ul className="notices">
      {notices.map((n, i) => (
        <li key={i} className={`notice ${n.level}`}>
          <span className="notice-head">
            <span aria-hidden>{n.level === "red" ? "⛔" : "⚠"}</span> {n.level === "red" ? "Outside hard limits" : n.label[0].toUpperCase() + n.label.slice(1)} ·{" "}
            <code>{n.module}</code>
          </span>
          <span>{n.reason}</span>
          <span className="hint">
            Inputs:{" "}
            {n.keys.map((k, j) => (
              <span key={k}>
                {j > 0 && ", "}
                <button type="button" className="link" onClick={() => jumpToControl(k)}>
                  {schema.controls.find((c) => c.key === k)?.label ?? k}
                </button>
              </span>
            ))}
          </span>
        </li>
      ))}
    </ul>
  );
}

export function Drawer({ schema, cfg, notices }: { schema: Schema; cfg: Cfg; notices: Notice[] }) {
  const { data, view, open } = useContext(ExplainContext);
  useEffect(() => {
    const f = (e: KeyboardEvent) => e.key === "Escape" && open(null);
    window.addEventListener("keydown", f);
    return () => window.removeEventListener("keydown", f);
  }, [open]);
  if (!view) return null;
  let body: React.ReactNode;
  let title: string;
  if (view.kind === "validity") {
    title = "Validity envelope";
    body = notices.length ? (
      <>
        <p>
          These inputs take the model outside the range it was fitted or checked over, or give a result it cannot represent. The run still proceeds; treat
          the affected numbers as less certain. Values beyond hard physical or schema limits are refused and shown in red on the control.
        </p>
        <NoticeList notices={notices} schema={schema} />
      </>
    ) : (
      <p>Every input is inside the envelope the model was fitted and checked over.</p>
    );
  } else {
    const e = data?.plots[view.id];
    if (!e) return null;
    title = e.title;
    const mine = notices.filter((n) => n.keys.some((k) => e.keys.includes(k)));
    body = (
      <>
        <p>{e.summary}</p>
        <h3>Equations</h3>
        {e.equations.map((q, i) => (
          <div className="eq" key={i}>
            <Tex tex={q.tex} />
            <p className="hint">{q.note}</p>
          </div>
        ))}
        <h3>Inputs that feed it</h3>
        <KeyList keys={e.keys} schema={schema} cfg={cfg} />
        <h3>Computed in</h3>
        <ul className="fns">
          {e.functions.map((f) => {
            const s = source(f);
            return (
              <li key={f}>
                <code>{s.name}</code> <span className="hint">{s.file}</span>
              </li>
            );
          })}
        </ul>
        <h3>How far it is checked</h3>
        <ul className="conf-list">
          {e.confidence.map((c) => {
            const t = data!.confidence[c];
            return (
              t && (
                <li key={c}>
                  <Chip tag={t} />
                  <p className="hint">{t.text}</p>
                </li>
              )
            );
          })}
        </ul>
        {mine.length > 0 && (
          <>
            <h3>Validity notices for these inputs</h3>
            <NoticeList notices={mine} schema={schema} />
          </>
        )}
      </>
    );
  }
  return (
    <aside className="drawer" aria-label={title} data-testid="drawer">
      <header>
        <h2>{title}</h2>
        <button type="button" className="small" aria-label="Close" onClick={() => open(null)}>
          ✕
        </button>
      </header>
      <div className="drawer-body">{body}</div>
    </aside>
  );
}
