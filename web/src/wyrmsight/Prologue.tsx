// The Prologue, "The Aerie Calls": a story-led lesson and two guided steps, checked by the engine but not graded and
// not recorded in the ledger (PLAN.md W26, W31). Progress is kept in browser storage beside the save. After the last
// step the Artificer gives the handoff to Chapter 1 (the step's `handoff`): why the guild trusts the player with a real
// glass, and the first task.
import { useEffect, useRef, useState } from "react";
import { checkStep, fetchLesson, fetchPuzzle, loadPrologue, storePrologue } from "./api";
import type { AnswerSpec, Campaign, Handoff, Lesson, Puzzle, Verdict } from "./api";
import { SpectrumPlot, type ExploreEvent } from "./SpectrumPlot";
import { Derivation, EquationCardView, HintLadder, MethodView, Paragraphs } from "./Teaching";
import { Tex } from "./Tex";
import { calc } from "./calc";
import { Intro, placeFor } from "./Intro";

type Chapter = Campaign["chapters"][number];

const isShare = (a: AnswerSpec) => a.metric === "band_emission_fraction";
const shown = (a: AnswerSpec, v: number) => (isShare(a) ? `${(v * 100).toFixed(2)} %` : `${v.toFixed(2)} ${a.unit ?? ""}`.trim());

export function Prologue({ campaign, onDone }: { campaign: Campaign; onDone: () => void }) {
  const chapter = campaign.chapters.find((c) => c.prologue) as Chapter;
  const steps = chapter.sequence;
  const [step, setStep] = useState(() => loadPrologue(steps.length).step);
  const item = steps[step];
  const last = steps[steps.length - 1];
  // the handoff screen is not a step: it is not counted in "Step N of M", and a reload returns to the last step
  const [handoff, setHandoff] = useState<Handoff | null>(null);
  const [closing, setClosing] = useState(false);
  useEffect(() => {
    if (last?.kind !== "puzzle") return;
    fetchPuzzle(last.id).then((p) => setHandoff(p.handoff ?? null)).catch(() => setHandoff(null));
  }, [last?.id, last?.kind]);

  const heading = useRef<HTMLHeadingElement>(null);
  const moved = useRef(false);
  // a new step starts at the top of the page with the focus on its title (not on first open)
  useEffect(() => {
    if (!moved.current) return;
    window.scrollTo?.({ top: 0, behavior: "auto" });
    heading.current?.focus({ preventScroll: true });
  }, [step, closing]);

  const go = (i: number) => {
    moved.current = true;
    setStep(i);
    storePrologue({ step: i, done: false });
  };
  const close = (on: boolean) => {
    moved.current = true;
    setClosing(on);
  };
  const finish = () => {
    storePrologue({ step, done: true });
    onDone();
  };

  if (closing && handoff) return (
    <article className="ws-card" aria-labelledby="ws-title" data-testid="ws-prologue">
      <div className="ws-step" key="handoff" data-testid="ws-handoff">
        <Intro kicker="Prologue · Before Chapter 1" title={handoff.title} titleId="ws-title" headingRef={heading}
          mentorId={last.mentor} mentors={campaign.mentors} where={placeFor(last.id)} banner={false} />
        <Paragraphs text={handoff.story} testId="ws-handoff-story" />
      </div>
      <nav className="ws-nav" aria-label="Prologue steps">
        <button type="button" onClick={() => close(false)} data-testid="ws-back">Back</button>
        <button type="button" className="primary" onClick={finish} data-testid="ws-begin">Begin Chapter 1</button>
      </nav>
    </article>
  );

  return (
    <article className="ws-card" aria-labelledby="ws-title" data-testid="ws-prologue">
      {/* each step fades in above a steady nav (wyrmsight.css, Motion) */}
      <div className="ws-step" key={item.id} data-testid="ws-step">
        <Intro kicker={`Prologue · Step ${step + 1} of ${steps.length}`} title={item.title} titleId="ws-title"
          headingRef={heading} mentorId={item.mentor} mentors={campaign.mentors} where={placeFor(item.id)} banner={false} />
        {item.kind === "lesson"
          ? <LessonView key={item.id} id={item.id} />
          : <GuidedStep key={item.id} id={item.id} />}
      </div>
      <nav className="ws-nav" aria-label="Prologue steps">
        <button type="button" disabled={step === 0} onClick={() => go(step - 1)} data-testid="ws-back">Back</button>
        {step < steps.length - 1 ? (
          <button type="button" className="primary" onClick={() => go(step + 1)} data-testid="ws-next">Next: {steps[step + 1].title}</button>
        ) : handoff ? (
          <button type="button" className="primary" onClick={() => close(true)} data-testid="ws-next">Next: {handoff.title}</button>
        ) : (
          <button type="button" className="primary" onClick={finish} data-testid="ws-begin">Begin Chapter 1</button>
        )}
        <span className="ws-grow" />
        <button type="button" onClick={finish} data-testid="ws-skip">Skip the Prologue</button>
      </nav>
    </article>
  );
}

/** Three things to do with the lesson plot, each ticked off once tried, with what to notice. */
const TRY: { id: ExploreEvent; text: string }[] = [
  { id: "body", text: "Drag the temperature slider to add a body of your own. As it gets hotter, its peak moves to shorter wavelengths." },
  { id: "true", text: "Tick \u201cShow true brightness\u201d. The hotter the body, the higher its curve at every wavelength." },
  { id: "band", text: "Tick \u201cShade a band\u201d. The table shows how much of your body's glow falls in it." },
];

function TryIt({ tried }: { tried: Set<ExploreEvent> }) {
  const done = TRY.filter((t) => tried.has(t.id)).length;
  return (
    <section className="ws-try" aria-labelledby="ws-try-h" data-testid="ws-try">
      <h4 id="ws-try-h">Try it ({done} of {TRY.length})</h4>
      <ul>
        {TRY.map((t) => (
          <li key={t.id} className={tried.has(t.id) ? "done" : undefined} data-testid={`ws-try-${t.id}`} data-done={tried.has(t.id)}>
            <span aria-hidden="true">{tried.has(t.id) ? "✓" : "○"}</span> {t.text}
            <span className="ws-sr">{tried.has(t.id) ? " (done)" : ""}</span>
          </li>
        ))}
      </ul>
      {done === TRY.length ? <p className="ws-note" role="status">That is the whole spectrum. Next, find the rule for where it peaks.</p> : null}
    </section>
  );
}

export function LessonView({ id }: { id: string }) {
  const [tried, setTried] = useState<Set<ExploreEvent>>(new Set());
  const [lesson, setLesson] = useState<Lesson | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    fetchLesson(id).then(setLesson).catch((e: Error) => setErr(e.message));
  }, [id]);
  if (err) return <p className="banner error" role="alert">{err}</p>;
  if (!lesson) return <p role="status" className="ws-loading">Opening the lesson…</p>;
  return (
    <div data-testid="ws-lesson">
      <Paragraphs text={lesson.story} testId="ws-story" />
      {lesson.sections.map((s, i) => {
        // a run of text sections reads as one sheet of parchment (art U3); plots and cards keep the page's own surface
        if (s.kind === "text") {
          if (lesson.sections[i - 1]?.kind === "text") return null;
          const run: string[] = [];
          for (let j = i; j < lesson.sections.length; j++) {
            const t = lesson.sections[j];
            if (t.kind !== "text") break;
            run.push(t.text);
          }
          return <div key={i} className="ws-paper ws-lesson-text">{run.map((t, k) => <p key={k} className="ws-brief">{t}</p>)}</div>;
        }
        if (s.kind === "plot") return (
          <div key={i}>
            <SpectrumPlot id={`lesson-${i}`} temperatures={s.args.temperatures_k} onExplore={(e) => setTried((t) => new Set(t).add(e))} />
            <TryIt tried={tried} />
          </div>
        );
        if (s.kind === "derivation") return <Derivation key={i} eq={s.equation} />;
        return <EquationCardView key={i} eq={s.equation} />;
      })}
      <p className="ws-note">Ideas introduced: {lesson.teaches.map((c) => c.name).join("; ")}.</p>
    </div>
  );
}

function GuidedStep({ id }: { id: string }) {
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
  if (!p) return err ? <p className="banner error" role="alert">{err}</p> : <p role="status" className="ws-loading">Opening the step…</p>;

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
      <Paragraphs text={p.story} testId="ws-story" />
      <p className="ws-brief" data-testid="ws-brief"><strong>{p.brief}</strong></p>
      <div className="ws-work" data-testid="ws-work">
      <div className="ws-work-material" data-testid="ws-work-material">
      {p.equations.map((eq) => (
        <div key={eq.id}>
          {eq.support.includes("card") ? <EquationCardView eq={eq} /> : null}
          {eq.support.includes("derivation") && eq.derivation.length ? <Derivation eq={eq} /> : null}
          {eq.support.includes("worked_example") && eq.worked_example ? (
            <details className="ws-example"><summary>Worked example with other numbers</summary><p>{eq.worked_example.text}</p></details>
          ) : null}
        </div>
      ))}
      {/* peak dots appear once the peak step has been checked (UX item 3) */}
      {p.method ? <MethodView method={p.method} peaks={verdict !== null} bands={p.answer.filter(isShare)
        .map((a) => [Number(a.args.lambda_min_um), Number(a.args.lambda_max_um)] as [number, number])} /> : null}
      </div>

      <section className="ws-slate ws-slate-framed" aria-labelledby="ws-slate-h">
        <div className="ws-board" data-testid="ws-board">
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
        </div>
        <label className="ws-calc">
          Calculator <input type="text" value={expr} onChange={(e) => setExpr(e.target.value)} placeholder="e.g. 2898/305" data-testid="ws-calc" />
          <output data-testid="ws-calc-out">{result}</output>
        </label>
        <HintLadder puzzle={p} shown={hints} onHint={() => setHints(hints + 1)} />
        <button type="button" className="primary" disabled={!complete || busy} onClick={check} aria-describedby={!complete ? "ws-check-why" : undefined} data-testid="ws-check">
          {busy ? "Checking…" : "Check"}
        </button>
        {!complete && !busy ? (
          <span id="ws-check-why" className="ws-note" data-testid="ws-check-why">
            {" "}{p.answer.length === 1 ? "Fill in the answer to check." : p.answer.length === 2 ? "Fill in both answers to check."
              : `Fill in all ${p.answer.length === 3 ? "three" : p.answer.length} answers to check.`}</span>
        ) : null}
        <span className="ws-note"> Not graded: the guild checks your working and shows its own.</span>
      </section>
      </div>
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
                  {a.reference !== null ? <> · the exact answer is <strong data-testid={`ws-ref-${a.id}`}>{shown(spec, a.reference)}</strong></> : null}
                  {a.passed ? " ✓" : a.off ? ` · too ${a.off}` : ""}
                </p>
                {a.slip ? <p className="ws-slip" data-testid={`ws-slip-${a.id}`}>{a.slip}</p> : null}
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
              <SpectrumPlot id="compare" explore={false} peak={false} peaks temperatures={[p.method.args.temperature_k]}
                initialBand={[Number(shareAnswer.args.lambda_min_um), Number(shareAnswer.args.lambda_max_um)]} />
            </>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}
