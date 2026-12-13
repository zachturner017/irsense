// The Prologue, "The Aerie Calls": a story-led lesson and two guided steps, checked by the engine but not graded and
// not recorded in the ledger (PLAN.md W26, W31). Progress is kept in browser storage beside the save.
import { useEffect, useState } from "react";
import { checkStep, fetchLesson, fetchPuzzle, loadPrologue, storePrologue } from "./api";
import type { AnswerSpec, Campaign, EquationCard, Lesson, Method, Puzzle, Verdict } from "./api";
import { SpectrumPlot } from "./SpectrumPlot";
import { Tex } from "./Tex";
import { calc } from "./calc";

type Chapter = Campaign["chapters"][number];

const isShare = (a: AnswerSpec) => a.metric === "band_emission_fraction";
const shown = (a: AnswerSpec, v: number) => (isShare(a) ? `${(v * 100).toFixed(2)} %` : `${v.toFixed(2)} ${a.unit ?? ""}`.trim());

function Paragraphs({ text, testId }: { text: string; testId?: string }) {
  return <div className="ws-story" data-testid={testId}>{text.split(/\n\s*\n/).map((p, i) => <p key={i}>{p}</p>)}</div>;
}

export function Prologue({ campaign, onDone }: { campaign: Campaign; onDone: () => void }) {
  const chapter = campaign.chapters.find((c) => c.prologue) as Chapter;
  const steps = chapter.sequence;
  const [step, setStep] = useState(() => loadPrologue(steps.length).step);
  const item = steps[step];

  const go = (i: number) => {
    setStep(i);
    storePrologue({ step: i, done: false });
    window.scrollTo?.(0, 0);
  };
  const finish = () => {
    storePrologue({ step, done: true });
    onDone();
  };

  return (
    <article className="ws-card" aria-labelledby="ws-title" data-testid="ws-prologue">
      <p className="ws-note">Prologue · {chapter.title} · step {step + 1} of {steps.length}</p>
      <h2 id="ws-title">{item.title}</h2>
      {item.kind === "lesson"
        ? <LessonView key={item.id} id={item.id} campaign={campaign} />
        : <GuidedStep key={item.id} id={item.id} campaign={campaign} />}
      <nav className="ws-nav" aria-label="Prologue steps">
        <button type="button" disabled={step === 0} onClick={() => go(step - 1)} data-testid="ws-back">Back</button>
        {step < steps.length - 1 ? (
          <button type="button" className="primary" onClick={() => go(step + 1)} data-testid="ws-next">Next: {steps[step + 1].title}</button>
        ) : (
          <button type="button" className="primary" onClick={finish} data-testid="ws-begin">Begin Chapter 1</button>
        )}
        <span className="ws-grow" />
        <button type="button" onClick={finish} data-testid="ws-skip">Skip the Prologue</button>
      </nav>
    </article>
  );
}

function LessonView({ id, campaign }: { id: string; campaign: Campaign }) {
  const [lesson, setLesson] = useState<Lesson | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    fetchLesson(id).then(setLesson).catch((e: Error) => setErr(e.message));
  }, [id]);
  if (err) return <p className="banner error" role="alert">{err}</p>;
  if (!lesson) return <p role="status">Opening the lesson…</p>;
  return (
    <div data-testid="ws-lesson">
      <p className="ws-mentor">{campaign.mentors[lesson.mentor]?.name}</p>
      <Paragraphs text={lesson.story} testId="ws-story" />
      {lesson.sections.map((s, i) => {
        if (s.kind === "text") return <p key={i} className="ws-brief">{s.text}</p>;
        if (s.kind === "plot") return <SpectrumPlot key={i} id={`lesson-${i}`} temperatures={s.args.temperatures_k} />;
        if (s.kind === "derivation") return <Derivation key={i} eq={s.equation} />;
        return <EquationCardView key={i} eq={s.equation} />;
      })}
      <p className="ws-note">Ideas introduced: {lesson.teaches.map((c) => c.name).join("; ")}.</p>
    </div>
  );
}

/** "Work it through": one small step at a time, revealed on demand. */
function Derivation({ eq }: { eq: EquationCard }) {
  const [n, setN] = useState(0);
  return (
    <details className="ws-derivation" data-testid="ws-derivation">
      <summary>Work it through: {eq.name}</summary>
      <ol>
        {eq.derivation.slice(0, n).map((s, i) => (
          <li key={i}>{s.text}{s.calc ? <Tex tex={s.calc} /> : null}</li>
        ))}
      </ol>
      {n < eq.derivation.length
        ? <button type="button" onClick={() => setN(n + 1)} data-testid="ws-derive-next">{n === 0 ? "Start" : "Next step"} ({n}/{eq.derivation.length})</button>
        : <EquationCardView eq={eq} />}
    </details>
  );
}

function EquationCardView({ eq }: { eq: EquationCard }) {
  return (
    <section className="ws-eqcard" aria-label={`Reference card: ${eq.name}`} data-testid={`ws-card-${eq.id}`}>
      <h4>Reference card: {eq.name}</h4>
      <Tex tex={eq.latex} />
      <ul className="ws-symbols">
        {eq.symbols.map((s) => <li key={s.symbol}><strong>{s.symbol}</strong>: {s.meaning}</li>)}
      </ul>
      {eq.card ? <p>{eq.card}</p> : null}
    </section>
  );
}

function MethodView({ method }: { method: Method }) {
  if (method.kind === "spectrum_plot") return <SpectrumPlot id="method" temperatures={method.args.temperatures_k} />;
  if (method.kind === "slice_table") {
    return (
      <table className="ws-table ws-slices" data-testid="ws-slice-table">
        <caption>Share of a {method.args.temperature_k} K body's glow in each one-micron slice</caption>
        <thead><tr><th scope="col">Slice</th><th scope="col">Share of all its glow</th></tr></thead>
        <tbody>
          {method.slices.map((r) => (
            <tr key={r.lo_um}><th scope="row">{r.lo_um}–{r.hi_um} µm</th><td>{(r.fraction * 100).toFixed(2)} %</td></tr>
          ))}
        </tbody>
      </table>
    );
  }
  return <p className="ws-note">Read the {method.args.plot} plot.</p>;
}

function GuidedStep({ id, campaign }: { id: string; campaign: Campaign }) {
  const [p, setP] = useState<Puzzle | null>(null);
  const [text, setText] = useState<Record<string, string>>({});
  const [hints, setHints] = useState(0);
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [expr, setExpr] = useState("");
  useEffect(() => {
    fetchPuzzle(id).then(setP).catch((e: Error) => setErr(e.message));
  }, [id]);
  if (!p) return err ? <p className="banner error" role="alert">{err}</p> : <p role="status">Opening the step…</p>;

  const values: Record<string, number> = {};
  let complete = true;
  for (const a of p.answer) {
    const raw = (text[a.id] ?? "").trim().replace(",", ".");
    const v = raw === "" ? NaN : Number(raw);
    if (!Number.isFinite(v)) complete = false;
    else values[a.id] = isShare(a) ? v / 100 : v;
  }
  const check = async () => {
    setBusy(true);
    setErr(null);
    try {
      setVerdict(await checkStep(p.id, values, hints));
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  let result = "";
  try {
    result = expr.trim() ? String(Number(calc(expr).toPrecision(6))) : "";
  } catch (e) {
    result = (e as Error).message;
  }
  const shareAnswer = p.answer.find(isShare);
  const prompts = Object.fromEntries(p.answer.map((a) => [a.id, a]));

  return (
    <div data-testid="ws-guided">
      <p className="ws-mentor">{campaign.mentors[p.mentor]?.name}</p>
      <Paragraphs text={p.story} testId="ws-story" />
      <p className="ws-brief" data-testid="ws-brief"><strong>{p.brief}</strong></p>
      {p.method ? <MethodView method={p.method} /> : null}
      {p.equations.map((eq) => (
        <div key={eq.id}>
          {eq.support.includes("card") ? <EquationCardView eq={eq} /> : null}
          {eq.support.includes("derivation") && eq.derivation.length ? <Derivation eq={eq} /> : null}
          {eq.support.includes("worked_example") && eq.worked_example ? (
            <details className="ws-example"><summary>Worked example with other numbers</summary><p>{eq.worked_example.text}</p></details>
          ) : null}
        </div>
      ))}

      <section className="ws-slate" aria-labelledby="ws-slate-h">
        <h3 id="ws-slate-h">Your slate</h3>
        {p.answer.map((a) => (
          <label key={a.id} className="ws-answer">
            <span>{a.prompt}</span>
            <span className="ws-input">
              <input type="text" inputMode="decimal" value={text[a.id] ?? ""} onChange={(e) => setText({ ...text, [a.id]: e.target.value })}
                data-testid={`ws-answer-${a.id}`} /> {isShare(a) ? "%" : a.unit}
            </span>
          </label>
        ))}
        <label className="ws-calc">
          Calculator <input type="text" value={expr} onChange={(e) => setExpr(e.target.value)} placeholder="e.g. 2898/305" data-testid="ws-calc" />
          <output data-testid="ws-calc-out">{result}</output>
        </label>
        <div className="ws-hints">
          {p.hint_ladder.slice(0, hints).map((h, i) => <p key={i} className="ws-hint">Hint {i + 1}: {h.text}</p>)}
          {hints < p.hint_ladder.length
            ? <button type="button" onClick={() => setHints(hints + 1)} data-testid="ws-hint">Ask for a hint ({hints}/{p.hint_ladder.length})</button>
            : null}
        </div>
        <button type="button" className="primary" disabled={!complete || busy} onClick={check} data-testid="ws-check">
          {busy ? "Checking…" : "Check"}
        </button>
        <span className="ws-note"> Not graded: the guild checks your working and shows its own.</span>
      </section>
      {err ? <p className="banner error" role="alert">{err}</p> : null}

      {verdict ? (
        <section className={`ws-debrief ${verdict.passed ? "pass" : "fail"}`} aria-live="polite" data-testid="ws-debrief">
          <h3>{verdict.passed ? "Well worked" : "Here is the working"}</h3>
          {verdict.answers.map((a) => {
            const spec = prompts[a.id];
            return (
              <div key={a.id} className="ws-answer-check">
                <p>
                  {spec.prompt}: you said {a.given === null ? "nothing" : shown(spec, a.given)}
                  {a.reference !== null ? <> · the engine says <strong data-testid={`ws-ref-${a.id}`}>{shown(spec, a.reference)}</strong></> : null}
                  {a.passed ? " ✓" : a.off ? ` · too ${a.off}` : ""}
                </p>
                {a.working ? (
                  <details open={!a.passed} className="ws-physics">
                    <summary>{a.passed ? "The guild's working" : "How to get there"}</summary>
                    <Tex tex={a.working.equation} />
                    <ol>{a.working.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
                  </details>
                ) : null}
              </div>
            );
          })}
          {shareAnswer && p.method?.kind === "slice_table" ? (
            <>
              <p>Compare your sum with the shaded area on the plot:</p>
              <SpectrumPlot id="compare" explore={false} temperatures={[p.method.args.temperature_k]}
                initialBand={[Number(shareAnswer.args.lambda_min_um), Number(shareAnswer.args.lambda_max_um)]} />
            </>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}
