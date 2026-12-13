// Wyrmsight view (/?view=wyrmsight). Slice-one MVP: the puzzle loop for puzzles the engine can grade today (1.1);
// the others show as "being set from engine runs" until their values are frozen.
import { useCallback, useEffect, useMemo, useReducer, useState } from "react";
import { clearStoredSave, fetchCampaign, fetchPuzzle, judge, loadPrologue, loadStoredSave, lock, storeSave } from "./api";
import type { Campaign, Judging, Puzzle, SaveGame, Verdict } from "./api";
import { initial, percentToFraction, reduce } from "./state";
import { calc } from "./calc";
import { Tex } from "./Tex";
import { Prologue } from "./Prologue";
import { EquationCardView, HintLadder, MethodView, Paragraphs } from "./Teaching";
import { SpectrumPlot } from "./SpectrumPlot";
import "./wyrmsight.css";

const pct = (x: number) => `${(x * 100).toPrecision(3)} %`;

export function WyrmsightApp() {
  const [campaign, setCampaign] = useState<Campaign | null>(null);
  const [save, setSave] = useState<SaveGame | null>(null);
  const [puzzle, setPuzzle] = useState<Puzzle | null>(null);
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [rationale, setRationale] = useState("");
  const [loop, dispatch] = useReducer(reduce, initial(""));
  const [inPrologue, setInPrologue] = useState(false);

  useEffect(() => {
    document.title = "Wyrmsight · irsense";
    fetchCampaign()
      .then((c) => {
        setCampaign(c);
        const pro = c.chapters.find((ch) => ch.prologue);
        setInPrologue(pro !== undefined && !loadPrologue(pro.sequence.length).done);
        const stored = loadStoredSave();
        setSave(stored && stored.campaign?.id === c.id ? stored : c.new_save);
      })
      .catch((e: Error) => setLoadError(e.message));
  }, []);

  const position = save?.position.puzzle ?? null;
  const summary = useMemo(() => campaign?.chapters.flatMap((ch) => ch.puzzles).find((p) => p.id === position) ?? null,
    [campaign, position]);

  useEffect(() => {
    // the MVP view plays estimate puzzles; design controls for the other types arrive with task 8
    if (!position || !summary?.gradeable || summary.type !== "estimate") {
      setPuzzle(null);
      return;
    }
    fetchPuzzle(position).then((p) => {
      setPuzzle(p);
      setVerdict(null);
      setRationale("");
      dispatch({ type: "start", puzzle: p.id });
    }).catch((e: Error) => setLoadError(e.message));
  }, [position, summary?.gradeable, summary?.type]);

  const judging = useCallback((): Judging | null => {
    if (!puzzle) return null;
    const answers: Record<string, number> = {};
    for (const a of puzzle.answer) {
      const v = percentToFraction(loop.answers[a.id] ?? "");
      if (v === null) return null;
      answers[a.id] = v;
    }
    return { puzzle: puzzle.id, answers, prediction: loop.prediction, hints_used: loop.hintsShown, show_working: loop.workingShown };
  }, [puzzle, loop.answers, loop.prediction, loop.hintsShown, loop.workingShown]);

  const testFire = async () => {
    const j = judging();
    if (!j || !save) return;
    dispatch({ type: "testfire" });
    try {
      const v = await judge(save, j);
      setVerdict(v);
      dispatch({ type: "verdict", verdict: v });
    } catch (e) {
      dispatch({ type: "error", message: (e as Error).message });
    }
  };

  const showWorking = async () => {
    const j = judging();
    if (!j || !save || !puzzle) return;
    const max = puzzle.hint_ladder.length;
    dispatch({ type: "showWorking", max });
    try {
      const v = await judge(save, { ...j, hints_used: Math.max(j.hints_used, max), show_working: true });
      setVerdict(v);
      dispatch({ type: "verdict", verdict: v });
    } catch (e) {
      dispatch({ type: "error", message: (e as Error).message });
    }
  };

  const doLock = async () => {
    const j = judging();
    if (!j || !save || !rationale.trim()) return;
    dispatch({ type: "lock" });
    try {
      const out = await lock(save, j, rationale.trim());
      storeSave(out.save);
      setSave(out.save);
      dispatch({ type: "locked" });
    } catch (e) {
      dispatch({ type: "error", message: (e as Error).message });
    }
  };

  const restart = () => {
    if (!campaign) return;
    clearStoredSave();
    setSave(campaign.new_save);
  };

  const download = () => {
    if (!save) return;
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(save, null, 1)], { type: "application/json" }));
    a.download = "game.wyrmsight.json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };

  if (loadError) return <div className="ws"><p className="banner error" role="alert">Could not load the game: {loadError}</p></div>;
  if (!campaign || !save) return <div className="ws"><p role="status">Loading the guild's ledger…</p></div>;

  const chapter = campaign.chapters.find((c) => c.puzzles.some((p) => p.id === position))
    ?? campaign.chapters[campaign.chapters.length - 1];
  const prologue = campaign.chapters.find((c) => c.prologue);
  const mentor = puzzle ? campaign.mentors[puzzle.mentor] : null;

  return (
    <div className="ws" data-testid="wyrmsight">
      <header className="ws-top">
        <h1>Wyrmsight</h1>
        <span className="ws-pos" data-testid="ws-position">
          {inPrologue && prologue ? `Prologue: ${prologue.title}`
            : `Chapter ${chapter.number}: ${chapter.title}${summary ? ` · ${summary.title}` : ""}`}
        </span>
        <span className="ws-grow" />
        {prologue && !inPrologue ? <button type="button" onClick={() => setInPrologue(true)} data-testid="ws-open-prologue">Prologue</button> : null}
        <button type="button" onClick={download}>Download save</button>
        <button type="button" onClick={restart} data-testid="ws-restart">Start over</button>
        <nav className="segmented" aria-label="Pages">
          <a href="?" className="seg-link">Imager</a>
          <a href="?view=irst" className="seg-link">IRST</a>
        </nav>
      </header>

      <main className="ws-main">
        {inPrologue ? (
          <Prologue campaign={campaign} onDone={() => setInPrologue(false)} />
        ) : !puzzle ? (
          <NotYet campaign={campaign} save={save} position={position} />
        ) : (
          <article className="ws-card" aria-labelledby="ws-title">
            <h2 id="ws-title">{puzzle.title}</h2>
            {mentor ? <p className="ws-mentor">{mentor.name}</p> : null}
            {puzzle.story ? <Paragraphs text={puzzle.story} testId="ws-story" /> : null}
            <p className="ws-brief" data-testid="ws-brief"><strong>{puzzle.brief}</strong></p>

            {loop.phase === "brief" ? (
              <button type="button" className="primary" onClick={() => dispatch({ type: "toPredict" })} data-testid="ws-to-predict">
                Predict
              </button>
            ) : null}

            {loop.phase !== "brief" ? (
              <fieldset className="ws-predict" disabled={loop.phase !== "predict"} data-testid="ws-predict">
                <legend>Predict before you see: {puzzle.predict.prompt}</legend>
                {(puzzle.predict.choices ?? []).map((c) => (
                  <label key={c} className="ws-choice">
                    <input type="radio" name="ws-prediction" checked={loop.prediction === c}
                      onChange={() => dispatch({ type: "predict", value: c })} /> {c}
                  </label>
                ))}
                {loop.phase === "predict" ? (
                  <button type="button" className="primary" disabled={loop.prediction === null}
                    onClick={() => dispatch({ type: "commitPrediction" })} data-testid="ws-commit">
                    Commit prediction
                  </button>
                ) : <p className="ws-note">Prediction committed.</p>}
              </fieldset>
            ) : null}

            {["design", "testfire", "debrief", "locking", "done"].includes(loop.phase) ? (
              <Slate puzzle={puzzle} answers={loop.answers} editable={loop.phase === "design"}
                onAnswer={(id, text) => dispatch({ type: "answer", id, text })}
                hintsShown={loop.hintsShown} onHint={() => dispatch({ type: "hint", max: puzzle.hint_ladder.length })}
                onFire={testFire} canFire={loop.phase === "design" && judging() !== null} busy={loop.phase === "testfire"} />
            ) : null}

            {loop.error ? <p className="banner error" role="alert">{loop.error}</p> : null}

            {verdict && ["debrief", "locking", "done"].includes(loop.phase) ? (
              <Debrief verdict={verdict} puzzle={puzzle} />
            ) : null}

            {loop.phase === "debrief" && verdict && !verdict.passed ? (
              <div className="ws-nav">
                <button type="button" onClick={() => dispatch({ type: "revise" })} data-testid="ws-revise">Revise the estimate</button>
                {!loop.workingShown ? (
                  <button type="button" onClick={showWorking} data-testid="ws-show-working">Show me the working</button>
                ) : null}
                {!loop.workingShown ? <span className="ws-note">Seeing the working uses every hint, so it costs the no-hints star.</span> : null}
              </div>
            ) : null}

            {(loop.phase === "debrief" || loop.phase === "locking") && verdict?.passed ? (
              <div className="ws-lock">
                <label>
                  Your reason, in one line, for the guild's ledger
                  <input type="text" value={rationale} maxLength={500} onChange={(e) => setRationale(e.target.value)} data-testid="ws-rationale" />
                </label>
                <button type="button" className="primary" disabled={!rationale.trim() || loop.phase === "locking"} onClick={doLock} data-testid="ws-lock">
                  Lock into the ledger
                </button>
              </div>
            ) : null}
          </article>
        )}
        <Ledger save={save} campaign={campaign} />
      </main>
    </div>
  );
}

function Slate(props: {
  puzzle: Puzzle; answers: Record<string, string>; editable: boolean; onAnswer: (id: string, text: string) => void;
  hintsShown: number; onHint: () => void; onFire: () => void; canFire: boolean; busy: boolean;
}) {
  const { puzzle } = props;
  const [expr, setExpr] = useState("");
  let result: string;
  try {
    result = expr.trim() ? String(Number(calc(expr).toPrecision(6))) : "";
  } catch (e) {
    result = (e as Error).message;
  }
  return (
    <section className="ws-slate" aria-labelledby="ws-slate-h">
      <h3 id="ws-slate-h">The guild's slate</h3>
      {puzzle.method ? (
        <details open className="ws-method">
          <summary>What to work from</summary>
          <MethodView method={puzzle.method} />
          {puzzle.method.kind === "slice_table" ? (
            <SpectrumPlot id="slate" temperatures={[puzzle.method.args.temperature_k]} />
          ) : null}
        </details>
      ) : null}
      {puzzle.equations.filter((eq) => eq.support.includes("card")).map((eq) => <EquationCardView key={eq.id} eq={eq} />)}
      {puzzle.answer.map((a) => (
        <label key={a.id} className="ws-answer">
          <span>{a.prompt}{a.tolerance.rel ? ` (within ${a.tolerance.rel * 100}%)` : ""}</span>
          <span className="ws-input">
            <input type="text" inputMode="decimal" value={props.answers[a.id] ?? ""} disabled={!props.editable}
              onChange={(e) => props.onAnswer(a.id, e.target.value)} data-testid={`ws-answer-${a.id}`} aria-describedby="ws-unit" /> %
          </span>
        </label>
      ))}
      <span id="ws-unit" className="ws-note">Enter shares in percent.</span>
      <label className="ws-calc">
        Calculator <input type="text" value={expr} onChange={(e) => setExpr(e.target.value)} placeholder="e.g. 2897.8/305"
          data-testid="ws-calc" />
        <output data-testid="ws-calc-out">{result}</output>
      </label>
      <p className="ws-note">Constants: pi, e, h, c, k, sigma (SI); functions exp, ln, log10, sqrt, abs; powers with ^.</p>
      <HintLadder puzzle={puzzle} shown={props.hintsShown} onHint={props.onHint} canAsk={props.editable} />
      <button type="button" className="primary" disabled={!props.canFire} onClick={props.onFire} data-testid="ws-fire">
        {props.busy ? "Test-firing…" : "Test-fire"}
      </button>
    </section>
  );
}

function Debrief({ verdict, puzzle }: { verdict: Verdict; puzzle: Puzzle }) {
  const prompts = Object.fromEntries(puzzle.answer.map((a) => [a.id, a.prompt]));
  const withWorking = verdict.answers.filter((a) => a.working);
  const working = withWorking.length > 0;
  return (
    <section className={`ws-debrief ${verdict.passed ? "pass" : "fail"}`} aria-live="polite" data-testid="ws-debrief">
      <h3>{verdict.passed ? "The estimate holds" : working ? "Not yet: here is the working" : "Not yet"}</h3>
      <ul>
        {verdict.answers.map((a) => (
          <li key={a.id}>
            {prompts[a.id]}: you said {a.given === null ? "nothing" : pct(a.given)}
            {a.reference !== null ? <> · the engine says <strong data-testid={`ws-ref-${a.id}`}>{pct(a.reference)}</strong></> : null}
            {a.off ? <> · <strong>too {a.off}</strong></> : null}
          </li>
        ))}
      </ul>
      <p>
        Your prediction: {String(verdict.prediction.value)}
        {verdict.prediction.correct === true ? " — right." : verdict.prediction.correct === false ? ` — the engine says ${verdict.prediction.answer}.` : ""}
      </p>
      {verdict.debrief.misconceptions.map((m) => <p key={m.id} className="ws-misconception">{m.text}</p>)}
      {verdict.passed ? (
        <p data-testid="ws-stars">Insight stars: {"★".repeat(verdict.stars.insight)}{"☆".repeat(3 - verdict.stars.insight)}
          <span className="ws-note"> (finishing, a right prediction, no hints)</span></p>
      ) : null}
      {withWorking.map((a, i) => a.working ? (
        <details key={a.id} open={i === 0 || !a.passed} className="ws-physics" data-testid={`ws-working-${a.id}`}>
          <summary>{verdict.passed ? "Real physics" : "How to get there"}: {prompts[a.id]}</summary>
          <Tex tex={a.working.equation} />
          <ol>{a.working.steps.map((s, j) => <li key={j}>{s}</li>)}</ol>
          <p className="ws-note">Computed by {a.working.functions.join(", ")}.</p>
        </details>
      ) : null)}
    </section>
  );
}

function NotYet({ campaign, save, position }: { campaign: Campaign; save: SaveGame; position: string | null }) {
  const next = campaign.chapters.flatMap((c) => c.puzzles).find((p) => p.id === position);
  return (
    <article className="ws-card" data-testid="ws-not-yet">
      {next ? (
        <>
          <h2>Next: {next.title}</h2>
          <p>{next.gradeable
            ? "This puzzle's values are set from engine runs, and the design controls it needs arrive in the next build."
            : "This puzzle's requirement values are still being set from engine runs, so it cannot be graded yet."}{" "}
            Your ledger is saved in this browser.</p>
        </>
      ) : <h2>The campaign so far is complete.</h2>}
      <p className="ws-note">{save.ledger.length} decision(s) in the ledger.</p>
    </article>
  );
}

function Ledger({ save, campaign }: { save: SaveGame; campaign: Campaign }) {
  const titles = Object.fromEntries(campaign.chapters.flatMap((c) => c.puzzles).map((p) => [p.id, p.title]));
  return (
    <aside className="ws-ledger" aria-labelledby="ws-ledger-h" data-testid="ws-ledger">
      <h3 id="ws-ledger-h">Design ledger</h3>
      {save.ledger.length === 0 ? <p className="ws-note">No decisions locked yet.</p> : (
        <ol>
          {save.ledger.map((e) => (
            <li key={e.seq}>
              <strong>{titles[e.puzzle] ?? e.puzzle}</strong>
              <div className="ws-note">“{e.rationale}”</div>
            </li>
          ))}
        </ol>
      )}
    </aside>
  );
}
