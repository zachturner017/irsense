// After the test-fire: the debrief (requirements, slate answers, prediction, misconceptions, working, why the reach
// changes between steps), the change requests a lock fires, and the chapter's end.
import { Coin, CoinLedger } from "./Economy";
import { fmt } from "../format";
import { useEffect, useRef, useState } from "react";
import { stepAttribution, type Attribution, type Campaign, type ChangeRequest, type ChapterOutro, type Puzzle, type Regrade, type SaveGame, type StepAttribution, type Verdict } from "./api";
import { choiceLabel, clock, designText, keyLabel, reachText, stageLabel, type Lens } from "./lens";
import { Tex } from "./Tex";
import { HeatGlass, type Pane } from "./HeatGlass";
import { scrollBehavior } from "./motion";
import { chapterWord, isQuest, mainChapters, nextPuzzle, sideQuests } from "./sideQuest";
import { Portrait, shortRole } from "./Portrait";
import { Intro, MapBanner, placeFor, type IntroPlace } from "./Intro";
import { Paragraphs } from "./Teaching";
import { ProvingMedal, ProvingSeal } from "./Props";
import { SIGHT_LINES, SightLines } from "./SightLines";
import { fetchExplain, type Explainer } from "../api";

const pct = (x: number) => `${(x * 100).toPrecision(3)} %`;

/** A change in reach or signal: one decimal (stages under 0.05 are left out), with a true minus sign. */
export const signed = (v: number) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(1)}`;

/** Insight stars as filled and empty marks, the same everywhere (debrief, map, chapter end). */
export const starMarks = (n: number) => `${"★".repeat(n)}${"☆".repeat(Math.max(0, 3 - n))}`;

function answerText(metric: string, v: unknown): string {
  if (v === null || v === undefined) return "nothing";
  if (Array.isArray(v)) return v.map((h) => (metric === "crossover_hours" ? clock(Number(h)) : String(h))).join(" to ");
  if (typeof v === "number") return metric === "band_emission_fraction" ? pct(v) : String(+v.toPrecision(3));
  return String(v);
}

function refText(metric: string, v: unknown): string {
  if (Array.isArray(v) && metric === "crossover_hours") return v.map((h) => clock(Number(h))).join(" and ");
  return answerText(metric, v);
}

/** Puzzles whose debrief shows the drake through the heat-glass once the estimate holds: one glass per band answer. */
const HEAT_GLASS = new Set(["ch1-p1-heat-seen"]);

/** The heat-glass panes for a passed band-share estimate, lit by the simulator's exact shares (never the player's). */
type Failing = ChangeRequest["failing"][number];

/** One failing line of a change request: a step's reach against the requirement, or the weight against the carry limit. */
function failingText(f: Failing): string {
  if (f.metric === "carry_kg") {
    return `the instrument weighs ${fmt(f.value as number, 3)} kg, over the drake's ${fmt(f.required, 3)} kg carry limit`;
  }
  return `${f.step} ${f.value && typeof f.value !== "number" ? reachText(f.value) : ""}${f.required ? ` against ${f.required} km` : ""}`;
}

export function heatGlassPanes(verdict: Verdict, puzzle: Puzzle): Pane[] | null {
  if (!verdict.passed || !HEAT_GLASS.has(puzzle.id)) return null;
  const panes: Pane[] = [];
  for (const spec of puzzle.answer) {
    const a = verdict.answers.find((x) => x.id === spec.id);
    if (spec.metric !== "band_emission_fraction" || !a || typeof a.reference !== "number") return null;
    const band = `${spec.args.lambda_min_um}–${spec.args.lambda_max_um} µm`;
    const label = (puzzle.predict.choices ?? []).find((c) => c.includes(band)) ?? band;
    panes.push({ label, value: a.reference, note: `${pct(a.reference)} of its heat-light` });
  }
  return panes.length ? panes : null;
}

/** The 2.3 sight-lines pictogram explains the answer, so it waits until the debrief shows the prediction's answer. */
export function sightLinesShown(verdict: Verdict, puzzle: Puzzle): boolean {
  return SIGHT_LINES.has(puzzle.id) && verdict.prediction.kind !== "none" && verdict.prediction.answer !== null;
}

/** "Your last try" beside the slate after Try again: what was off, the likely slip, and the working if it was shown. */
export function LastTry({ verdict, puzzle }: { verdict: Verdict; puzzle: Puzzle }) {
  const prompts = Object.fromEntries(puzzle.answer.map((a) => [a.id, a.prompt]));
  const metrics = Object.fromEntries(puzzle.answer.map((a) => [a.id, a.metric]));
  const missed = verdict.answers.filter((a) => !a.passed);
  return (
    <section className="ws-last-try" aria-label="Your last try" data-testid="ws-last-try">
      <h4>Your last try</h4>
      <ul>
        {missed.map((a) => (
          <li key={a.id}>{prompts[a.id]}: {answerText(metrics[a.id], a.given)}
            {a.off ? <> · <strong>too {metrics[a.id] === "crossover_hours" ? (a.off === "high" ? "late" : "early") : a.off}</strong></> : null}
            {a.slip ? <div className="ws-slip">{a.slip}</div> : null}
          </li>
        ))}
      </ul>
      {missed.map((a) => a.working?.steps ? (
        <details key={a.id} open className="ws-physics">
          <summary>How to get there: {prompts[a.id]}</summary>
          <Tex tex={a.working.equation} />
          <ol>{a.working.steps.map((s, j) => <li key={j}>{s}</li>)}</ol>
        </details>
      ) : null)}
    </section>
  );
}

export function Debrief({ verdict, puzzle, lens, still, proving }: {
  verdict: Verdict; puzzle: Puzzle; lens: Lens; still?: boolean;
  /** this puzzle is its chapter's Proving: a pass shows the guild's seal (art U2) */
  proving?: boolean;
}) {
  const here = useRef<HTMLElement>(null);
  // bring the result into view when it arrives (UX item 4: it sat below the slate, off screen); a recap stays put
  useEffect(() => { if (!still) here.current?.scrollIntoView({ block: "nearest", behavior: scrollBehavior() }); }, [verdict, still]);
  const prompts = Object.fromEntries(puzzle.answer.map((a) => [a.id, a.prompt]));
  const metrics = Object.fromEntries(puzzle.answer.map((a) => [a.id, a.metric]));
  const withWorking = verdict.answers.filter((a) => a.working);
  const working = withWorking.length > 0;
  const estimate = puzzle.answer.length > 0;
  const glass = heatGlassPanes(verdict, puzzle);
  const heading = verdict.passed ? (estimate ? "The estimate holds" : "The design holds")
    : working ? "Not yet: here is the working" : "Not yet";
  return (
    <section ref={here} className={`ws-debrief ${verdict.passed ? "pass" : "fail"}`} aria-live="polite" data-testid="ws-debrief">
      <h3>{heading}</h3>
      {proving && verdict.passed ? <ProvingSeal title={puzzle.title} /> : null}
      {verdict.requirements.length ? (
        <table className="ws-table" data-testid="ws-requirements">
          <caption>{lens === "guild" ? "Sighting reach" : "Detection range at Pd 0.9"} at each step</caption>
          <thead><tr><th scope="col">Step</th><th scope="col">Reach</th><th scope="col">Needed</th><th scope="col">Result</th></tr></thead>
          <tbody>
            {verdict.requirements.map((r) => (
              <tr key={`${r.step}-${r.metric}`}>
                <td>{r.step}</td>
                <td>{typeof r.value === "object" && r.value ? reachText(r.value) : String(r.value)}</td>
                <td>at least {r.required} km</td>
                <td data-testid={`ws-req-${r.step}`}>{r.passed ? "holds" : "falls short"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
      {verdict.swapc ? <CoinLedger swapc={verdict.swapc} carry={verdict.carry} imposed={verdict.imposed} lens={lens} /> : null}
      {verdict.validity_gate.length ? (
        <p className="banner error" role="note">Outside what the model was built for, so this cannot pass: {verdict.validity_gate.map((g) => `${g.step}: ${g.reason}`).join("; ")}</p>
      ) : null}
      {verdict.answers.length ? (
        <ul>
          {verdict.answers.map((a) => (
            <li key={a.id}>
              {prompts[a.id]}: you said {answerText(metrics[a.id], a.given)}
              {a.reference !== null ? <> · the exact answer is <strong data-testid={`ws-ref-${a.id}`}>{refText(metrics[a.id], a.reference)}</strong></> : null}
              {a.off ? <> · <strong>too {metrics[a.id] === "crossover_hours" ? (a.off === "high" ? "late" : "early") : a.off}</strong></> : null}
              {a.slip ? <div className="ws-slip" data-testid={`ws-slip-${a.id}`}>{a.slip}</div> : null}
            </li>
          ))}
        </ul>
      ) : null}
      {glass ? <HeatGlass panes={glass} caption={"The drake through each glass, lit by the simulator's exact shares. Both glasses "
        + "share one scale: the glass that catches the most heat-light draws the drake white, and a dim drake caught little."} /> : null}
      {verdict.prediction.kind !== "none" ? <PredictionVsResult verdict={verdict} lens={lens} /> : null}
      {sightLinesShown(verdict, puzzle) ? <SightLines /> : null}
      {verdict.debrief.misconceptions.map((m) => <p key={m.id} className="ws-misconception">{m.text}</p>)}
      {verdict.passed ? (
        <StarsLine verdict={verdict} />
      ) : null}
      {verdict.passed && verdict.thrift && verdict.stars.thrift !== undefined ? <ThriftLine verdict={verdict} lens={lens} /> : null}
      {withWorking.map((a, i) => a.working?.steps ? (
        <details key={a.id} open={i === 0 || !a.passed} className="ws-physics" data-testid={`ws-working-${a.id}`}>
          <summary>{verdict.passed ? "Real physics" : "How to get there"}: {prompts[a.id]}</summary>
          <Tex tex={a.working.equation} />
          <ol>{a.working.steps.map((s, j) => <li key={j}>{s}</li>)}</ol>
          {lens === "guild" ? null : <p className="ws-note">Computed by {a.working.functions.join(", ")}.</p>}
        </details>
      ) : null)}
      {verdict.passed ? verdict.debrief.explain.map((k) => <ExplainerNote key={k} id={k} />) : null}
    </section>
  );
}

let explainers: Promise<Record<string, Explainer>> | null = null;

/** A debrief's `explain:` key (1.3's day and night temperatures): the simulator's own "how this is computed" text for
    that plot, folded shut under "Real physics" like the slate's working. Nothing here restates a number. */
function ExplainerNote({ id }: { id: string }) {
  const [e, setE] = useState<Explainer | null>(null);
  useEffect(() => {
    let live = true;
    explainers ??= fetchExplain().then((d) => d.plots);
    explainers.then((d) => live && setE(d[id] ?? null)).catch(() => { explainers = null; });
    return () => { live = false; };
  }, [id]);
  if (!e) return null;
  return (
    <details className="ws-physics" data-testid={`ws-explain-${id}`}>
      <summary>Real physics: {e.title}</summary>
      <p>{e.summary}</p>
      <ol>{e.equations.map((q, j) => <li key={j}><Tex tex={q.tex} />{q.note}</li>)}</ol>
    </details>
  );
}

/** "Why the reach changes": the reach at the first step split by stage against each later step. */
export function StepWhy({ save, puzzle, candidate, lens }: { save: SaveGame; puzzle: Puzzle; candidate: Record<string, unknown>; lens: Lens }) {
  const [a, setA] = useState<StepAttribution | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const key = JSON.stringify(candidate);
  useEffect(() => {
    let live = true;
    stepAttribution(save, puzzle.id, candidate).then((r) => live && setA(r)).catch((e: Error) => live && setErr(e.message));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [save, puzzle.id, key]);
  if (err) return <p className="banner error" role="alert">{err}</p>;
  if (!a) return <p role="status" className="ws-note ws-loading">Working out why the reach changes between steps…</p>;
  if (!a.comparisons.length) return null;
  return (
    <details open className="ws-physics" data-testid="ws-why">
      <summary>Why the reach changes between steps</summary>
      {a.comparisons.map((c) => <AttributionView key={c.to_step} a={c} from={c.from_step} to={c.to_step} lens={lens} />)}
    </details>
  );
}

export function AttributionView({ a, from, to, lens }: { a: Attribution; from: string; to: string; lens: Lens }) {
  if (!a.separable) return <p className="ws-note">From {from} to {to}: {a.reason ?? "the stages cannot be separated"}.</p>;
  const moved = a.stages.filter((s) => s.changed && Math.abs(s.effect) >= 0.05).sort((x, y) => Math.abs(y.effect) - Math.abs(x.effect));
  const top = moved[0];
  const db = a.unit === "dB";
  const unit = db ? "dB" : "km";
  return (
    <div className="ws-attr" data-testid={`ws-attr-${to}`}>
      <p>
        {db
          // a reach past the end of the sweep has no number to split, so the signal at one range is compared instead
          ? <>A reach runs past the end of the sweep, so this compares the signal at {a.range_km?.toPrecision(3)} km instead: from {from} to {to} it
            goes from {a.old?.toPrecision(3)} to {a.new?.toPrecision(3)} dB.</>
          : <>From {from} to {to} the reach goes from {a.old?.toPrecision(3)} to {a.new?.toPrecision(3)} km.</>}
        {top ? <> The biggest part, {signed(top.effect)} {unit}, is <strong>{stageLabel(top.stage, top.label, lens)}</strong>.</> : null}
      </p>
      {moved.length > 1 ? (
        <table className="ws-table">
          <caption>{db ? "Change in signal by stage (dB)" : "Change in reach by stage (km)"}; the rest is how the stages interact</caption>
          <tbody>{moved.map((s) => <tr key={s.stage}><td>{stageLabel(s.stage, s.label, lens)}</td><td>{signed(s.effect)}</td></tr>)}</tbody>
        </table>
      ) : null}
    </div>
  );
}

/** A Proving with nothing left to set tests choices already locked: the puzzles it depends on (the Third Proving also
    tests Chapter 2's glow-colour and patrol height), or else this chapter's. Name each with what it sets ("Lens width:
    70 mm"), so the bench does not read as an empty card with a Test-fire button, nor as bare numbers. */
export function LockedChoices({ save, chapter, campaign, lens }: {
  save: SaveGame; chapter: Campaign["chapters"][number]; campaign: Campaign; lens: Lens;
}) {
  const dead = new Set(save.ledger.map((e) => e.supersedes).filter((x) => x !== null && x !== undefined));
  const all = campaign.chapters.flatMap((c) => c.puzzles);
  const deps = all.find((p) => p.id === chapter.proving)?.depends_on ?? [];
  const tested = deps.length ? all.filter((p) => deps.includes(p.id)) : chapter.puzzles.filter((p) => p.id !== chapter.proving);
  const rows = tested.flatMap((p) => {
    const e = [...save.ledger].reverse().find((x) => x.puzzle === p.id && !dead.has(x.seq));
    if (!e || !Object.keys(e.diff).length) return [];
    const what = Object.keys(e.design).map((k) => keyLabel(k.includes(".") ? k : null, k.includes(".") ? null : k, undefined,
      campaign.lexicon, lens)).filter(Boolean).join(", ");
    return [{ id: p.id, title: p.title, what, chose: designText(e.design, p.units, lens) }];
  });
  if (!rows.length) return null;
  return (
    <section className="ws-design" aria-labelledby="ws-locked-h" data-testid="ws-locked-choices">
      <h3 id="ws-locked-h">Your locked choices under test</h3>
      <ul>{rows.map((r) => <li key={r.id}>{r.what ? <>{r.what}: </> : null}<strong>{r.chose}</strong>, locked in {r.title}</li>)}</ul>
    </section>
  );
}

const titleOf = (c: Campaign, id: string) => c.chapters.flatMap((ch) => ch.puzzles).find((p) => p.id === id)?.title ?? id;

/** The change requests a lock fired: a scripted pass report, or the decisions to reopen. */
export function RequestPanel({ requests, campaign, onDismiss, lens }: {
  requests: ChangeRequest[]; campaign: Campaign; onDismiss: () => void; lens: Lens;
}) {
  return (
    <article className="ws-card ws-request" aria-labelledby="ws-request-h" data-testid="ws-request">
      <p className="ws-mentor">A change request from the Wing Marshal</p>
      {requests.map((r, i) => {
        // one request can answer to several Provings (Night raids adds steps to all of them): its letter and voices
        // show once, and each later Proving gets its own heading
        const again = i > 0 && requests[i - 1].id === r.id;
        return (
        <section key={`${r.id}:${r.proving}`} data-testid="ws-request-proving" data-proving={r.proving}>
          {again ? <h3>{r.proving_title}</h3> : <h2 id={i === 0 ? "ws-request-h" : undefined}>{r.title}</h2>}
          {r.text && !again ? <p className="ws-story-line">{r.text}</p> : null}
          {r.mentors.length && !again ? (
            <div className="ws-guild-voices" data-testid="ws-request-mentors">
              <p className="ws-note">Speaking for the guild:</p>
              <ul>
                {r.mentors.map((m) => (
                  <li key={m.id}><Portrait id={m.id} mentor={m} size="small" /><span>{m.name} ({m.role})</span></li>
                ))}
              </ul>
            </div>
          ) : null}
          {r.passed ? (
            <p className="ws-debrief pass" data-testid="ws-request-pass">{r.pass_text ?? `${r.proving_title} still holds.`}</p>
          ) : (
            <div className="ws-debrief fail" data-testid="ws-request-fail">
              <p>{r.proving_title} no longer holds: {r.failing.map(failingText).join("; ")}.</p>
              {r.reopens.length ? (
                <p data-testid="ws-request-reopens">This reopens {r.reopens.map((c) => {
                  const units = campaign.chapters.flatMap((ch) => ch.puzzles).find((p) => p.id === c.puzzle)?.units;
                  const chose = designText(c.design, units, lens);
                  return `${c.title}${chose ? `, where you chose ${chose}` : ""}`;
                }).join(", and ")}. Your earlier choice is filled in for you to change.</p>
              ) : null}
              {r.offer_reference ? <p>The guild offers its reference design for {Object.keys(r.offer_reference.designs).map((k) => titleOf(campaign, k)).join(", ")}.</p> : null}
              {r.waived ? <p>The guild accepts the shortfall for now.</p> : null}
            </div>
          )}
          {r.step && r.attribution?.stages?.length ? (
            <AttributionView a={r.attribution} from={r.attribution.from?.step ?? "before"} to={r.attribution.to?.step ?? r.step} lens={lens} />
          ) : null}
        </section>
        );
      })}
      <div className="ws-nav">
        <button type="button" className="primary" onClick={onDismiss} data-testid="ws-request-continue">
          {requests.some((r) => !r.passed && r.reopens.length) ? "Reopen the decision" : "Continue"}
        </button>
      </div>
    </article>
  );
}

/** Insight stars with what earned each one, so the line never reads as a list of things the player did. */
function StarsLine({ verdict }: { verdict: Verdict }) {
  const n = verdict.stars.insight;
  const predicted = verdict.prediction.kind === "none" || verdict.prediction.correct === true;
  const hints = n - 1 - (predicted ? 1 : 0) === 1;
  const parts: [boolean, string][] = [
    [true, "finished"],
    [predicted, verdict.prediction.kind === "none" ? "nothing to predict" : predicted ? "right prediction" : "prediction not right"],
    [hints, verdict.learning ? "hints are free in this chapter" : hints ? "no hints" : "hints used"],
  ];
  return (
    <p data-testid="ws-stars">Insight stars: {"★".repeat(n)}{"☆".repeat(3 - n)}
      <span className="ws-note"> ({parts.map(([ok, t]) => `${ok ? "✓" : "✗"} ${t}`).join(" · ")})</span></p>
  );
}

const LEDGER: Record<string, [string, string, string]> = {   // [guild, real, unit]
  weight_kg: ["weight", "weight", "kg"], power_w: ["boiler draw", "power", "W"], cost_silver: ["silver", "cost", "silver"],
};

/** Thrift stars (a guild rule, so it carries the coin): the design's largest share of the chapter's budget, and the
    spend that would have earned the next star. */
function ThriftLine({ verdict, lens }: { verdict: Verdict; lens: Lens }) {
  const t = verdict.thrift!;
  const n = verdict.stars.thrift ?? 0;
  const [guild, real, unit] = LEDGER[t.binding];
  const word = lens === "guild" ? guild : real;
  const used = t.spend * t.budget[t.binding];
  const next = n < 3 ? t.cutoffs[n] : null;
  return (
    <p data-testid="ws-thrift">Thrift stars: {"★".repeat(n)}{"☆".repeat(3 - n)} <Coin />
      <span className="ws-note"> (your {word}: {fmt(used, 3)} {unit} of the chapter's {fmt(t.budget[t.binding], 3)} {unit}, {fmt(t.spend * 100, 3)} %
        {next !== null ? `; ${fmt(next * t.budget[t.binding], 3)} ${unit} or less earns ${n === 2 ? "the third star" : "another star"}` : ""})</span></p>
  );
}

/** A line from each mentor under a scene: a chapter's outro, or a story chapter's scene. */
export function Voices({ voices, mentors }: { voices: ChapterOutro["voices"]; mentors: Campaign["mentors"] }) {
  if (!voices.length) return null;
  return (
    <ul className="ws-outro-voices" aria-label="What the guild says">
      {voices.map((v, i) => {
        const m = mentors[v.mentor];
        return (
          <li key={i} data-testid={`ws-outro-voice-${v.mentor}`}>
            {m ? <Portrait id={v.mentor} mentor={m} size="card" /> : null}
            <figure>
              <blockquote><p>{v.text}</p></blockquote>
              {m ? <figcaption><span className="ws-mentor-name">{m.name}</span>
                <span className="ws-mentor-role">{shortRole(m)}</span></figcaption> : null}
            </figure>
          </li>
        );
      })}
    </ul>
  );
}

/** The chapter's closing scene: the story of what the player's work did, told by one mentor, then a line from each
    mentor whose puzzle it pays off. The painted scene above the card shows the place, so the head has no map strip. */
function Outro({ outro, chapter, mentors }: { outro: ChapterOutro; chapter: Campaign["chapters"][number]; mentors: Campaign["mentors"] }) {
  return (
    <section className="ws-outro" aria-labelledby="ws-outro-h" data-testid="ws-outro">
      <Intro kicker={`${chapterWord(chapter)} · Epilogue`} title={outro.title} titleId="ws-outro-h" mentorId={outro.mentor}
        mentors={mentors} where={placeFor("")} banner={false} />
      <Paragraphs text={outro.story} testId="ws-outro-story" />
      <Voices voices={outro.voices} mentors={mentors} />
    </section>
  );
}

/** The chapter's end: its closing scene where it has one, then every puzzle in it, with the choice made and the stars. */
export function ChapterEnd({ campaign, save, chapter, lens, onContinue, codex = [], onCodex, onTradeStudy, studyNote, where, onQuest, then }: {
  campaign: Campaign; save: SaveGame; chapter: number; lens: Lens; onContinue: () => void;
  /** with no main puzzle left: the story chapter that comes next, if any */
  then?: { number: number; title: string } | null;
  /** go to a side quest this chapter's Proving opened (left out while a change request is open) */
  onQuest?: (number: number) => void;
  /** a chapter with no end painting or painted end scene (Chapter 4, until its art exists) heads the card with the world map strip of
      the places its Proving flew, as the briefs do */
  where?: IntroPlace | null;
  /** codex pages this chapter opened (Chapter 1 UX item 5) */
  codex?: { id: string; name: string }[]; onCodex?: (id: string) => void;
  /** download the design so far as a trade study (Chapter 1 UX item 6) */
  onTradeStudy?: () => void; studyNote?: string | null;
}) {
  const ch = campaign.chapters.find((c) => c.number === chapter)!;
  const ids = new Set(ch.puzzles.map((p) => p.id));
  const dead = new Set(save.ledger.map((e) => e.supersedes).filter((x) => x !== null && x !== undefined));
  const entries = save.ledger.filter((e) => ids.has(e.puzzle) && !dead.has(e.seq));
  const titles = Object.fromEntries(ch.puzzles.map((p) => [p.id, p.title]));
  const stars = entries.reduce((n, e) => n + (e.result?.stars?.insight ?? 0), 0);
  const thrifty = entries.filter((e) => e.result?.stars?.thrift !== undefined);
  // a finished side quest hands back to the main campaign, where the save already stands
  const next = (isQuest(ch) ? mainChapters(campaign).find((c) => c.puzzles.some((p) => p.id === save.position.puzzle))
    : mainChapters(campaign).find((c) => c.number === chapter + 1)) ?? then;
  const opened = sideQuests(campaign).filter((q) => q.quest_after === ch.proving && nextPuzzle(campaign, save, q));
  return (
    <article className="ws-card" aria-labelledby={ch.outro ? "ws-outro-h" : "ws-end-h"} data-testid="ws-chapter-end">
      {where ? (
        <div className="ws-end-banner" data-testid="ws-end-map" data-place={where.name}>
          <MapBanner where={where} />
          <p className={where.parts ? "ws-visually-hidden" : "ws-intro-place"}>{where.name}</p>
        </div>
      ) : null}
      {ch.outro ? <Outro outro={ch.outro} chapter={ch} mentors={campaign.mentors} /> : null}
      <div className={`ws-end-head${ch.outro ? " ws-end-after-outro" : ""}`}>
        {ids.has(ch.proving) && entries.some((e) => e.puzzle === ch.proving) ? <ProvingMedal size="end" /> : null}
        <div>
          <h2 id="ws-end-h">{chapterWord(ch)} complete: {ch.title}</h2>
          <p>The Wing Marshal signs for the guild's work. Your work this {isQuest(ch) ? "quest" : "chapter"}:</p>
        </div>
      </div>
      <ol>
        {entries.map((e) => (
          <li key={e.seq}><strong>{titles[e.puzzle]}</strong>{Object.keys(e.diff).length ? ` · ${designText(e.design, ch.puzzles.find((p) => p.id === e.puzzle)?.units, lens)}` : ""}{" "}
            <span aria-label={`${e.result?.stars?.insight ?? 0} of 3 stars`}>{starMarks(e.result?.stars?.insight ?? 0)}</span></li>
        ))}
      </ol>
      <p data-testid="ws-chapter-stars">Insight stars: {stars} of {entries.length * 3}.</p>
      {thrifty.length ? (
        <p data-testid="ws-chapter-thrift">Thrift stars: {thrifty.reduce((n, e) => n + (e.result?.stars?.thrift ?? 0), 0)} of {thrifty.length * 3} <Coin /></p>
      ) : null}
      {codex.length && onCodex ? (
        <p data-testid="ws-chapter-codex">New in the codex:{" "}
          {codex.map((c) => <button key={c.id} type="button" className="ws-linkish" onClick={() => onCodex(c.id)}
            data-testid={`ws-chapter-codex-${c.id}`}>{c.name}</button>)}</p>
      ) : null}
      {onTradeStudy ? (
        <p className="ws-study">
          <button type="button" onClick={onTradeStudy} data-testid="ws-trade-study">Download your trade study</button>
          <span className="ws-note"> Every decision so far, why you made it, and how it was graded, as a Markdown file.</span>
          {studyNote ? <span className="ws-note" role="status" data-testid="ws-trade-study-note"> {studyNote}</span> : null}
        </p>
      ) : null}
      {onQuest ? opened.map((q) => (
        <p key={q.id} className="ws-quest-offer" data-testid={`ws-quest-offer-${q.id}`}>
          <strong>A side quest has opened: {q.title}.</strong> {q.beat} It is optional, and it waits on the chapter map.{" "}
          <button type="button" onClick={() => onQuest(q.number)} data-testid={`ws-quest-go-${q.id}`}>Go there now</button>
        </p>
      )) : null}
      <div className="ws-nav">
        <button type="button" className="primary" onClick={onContinue} data-testid="ws-chapter-continue">
          {next ? `${isQuest(ch) ? "Back" : "On"} to Chapter ${next.number}: ${next.title}` : "Back to the guild"}
        </button>
      </div>
    </article>
  );
}

/** The regrade report after the engine changed: what moved, what could not be re-judged, and any Proving now lost. */
export function RegradePanel({ regrade, campaign, onDismiss }: { regrade: Regrade; campaign: Campaign; onDismiss: () => void }) {
  const changed = regrade.regraded.filter((r) => r.changed);
  const stars = (x?: Record<string, number>) => "★".repeat(x?.insight ?? 0) || "none";
  return (
    <article className="ws-card" aria-labelledby="ws-regrade-h" data-testid="ws-regrade">
      <h2 id="ws-regrade-h">The guild's measurements have changed</h2>
      <p>This version of the instrument-maker's tables differs from the one your save was graded with, so every decision
        was judged again: {regrade.regraded.length} regraded, {changed.length} changed.</p>
      {changed.length ? (
        <table className="ws-table">
          <caption>Decisions whose grade changed</caption>
          <thead><tr><th scope="col">Decision</th><th scope="col">Before</th><th scope="col">Now</th></tr></thead>
          <tbody>{changed.map((r) => (
            <tr key={r.seq}><td>{titleOf(campaign, r.puzzle)}</td>
              <td>{r.before.passed ? "passed" : "not passed"}, stars {stars(r.before.stars)}</td>
              <td>{r.after.passed ? "passed" : "not passed"}, stars {stars(r.after.stars)}</td></tr>
          ))}</tbody>
        </table>
      ) : <p data-testid="ws-regrade-same">Every grade stands.</p>}
      {regrade.skipped.length ? <p className="ws-note">Not re-judged: {regrade.skipped.map((x) => `${titleOf(campaign, x.puzzle)} (${x.reason})`).join("; ")}.</p> : null}
      {regrade.requests.length ? <p className="banner error" role="note">A Proving no longer holds, so a change request reopens: {regrade.requests.flatMap((r) => r.reopens.map((c) => c.title)).join(", ")}.</p> : null}
      <div className="ws-nav">
        <button type="button" className="primary" onClick={onDismiss} data-testid="ws-regrade-continue">Continue</button>
      </div>
    </article>
  );
}

/** The reason as the player gave it: the option's words, their own line, or both. */
export function reasonText(puzzle: Puzzle, r: { id: string | null; text: string }): string {
  const opt = puzzle.predict.reasons?.find((x) => x.id === r.id)?.text;
  const own = r.text.trim();
  return [opt ? `“${opt.replace(/\.$/, "")}”` : null, own ? `“${own}”` : null].filter(Boolean).join(" and ");
}

/** UX item 2: the prediction and its reason beside what the engine found, and what the working shows about the reason. */
function PredictionVsResult({ verdict, lens }: { verdict: Verdict; lens: Lens }) {
  const p = verdict.prediction;
  const r = p.reason;
  // until the estimate holds the engine's answer stays hidden, right or wrong, so the result cannot give it away (W41)
  const found = p.correct !== null && p.answer === null ? <>Hidden until your estimate holds.</>
    : p.correct === true ? <><strong>{choiceLabel(p.value, lens)}</strong> (right).</>
    : p.correct === false && p.answer ? <><strong>{p.answer.split(" or ").map((x) => choiceLabel(x, lens)).join(" or ")}</strong>.</>
      : <>See the result above.</>;
  return (
    <section className="ws-vs" aria-label="Your prediction beside the result" data-testid="ws-prediction-result">
      <div>
        <h4>You predicted</h4>
        <p><strong>{choiceLabel(p.value, lens)}</strong>
          {r ? <>, because {[r.text ? `“${r.text.replace(/\.$/, "")}”` : null, r.own ? `“${r.own}”` : null].filter(Boolean).join(" and ")}</> : null}.</p>
      </div>
      <div>
        <h4>What the working found</h4>
        <p>{found}</p>
      </div>
      {r?.note ? (
        <p className="ws-reason-note" data-testid="ws-reason-note"><strong>What the working shows about your reason:</strong> {r.note}</p>
      ) : r && verdict.passed && r.own ? (
        <p className="ws-reason-note" data-testid="ws-reason-note">Hold your own words up against the working below: does it bear them out?</p>
      ) : r && !verdict.passed ? (
        <p className="ws-note" data-testid="ws-reason-note">Once it holds, the guild also says what the working shows about your reason.</p>
      ) : null}
    </section>
  );
}
