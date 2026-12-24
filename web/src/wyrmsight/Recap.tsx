// A locked puzzle, looked back on from the chapter map (Chapter 1 UX item 2): the brief, what the player predicted and
// answered, and the debrief as it stood when they locked it. Read-only: the guild reopens decisions, not the player
// (PLAN.md W49/W50), so there is nothing to change here.
//
// The debrief is not kept in the save, so it is judged again from the ledger entry: the same answers, prediction, reason,
// hints and design, against the ledger as it stood just before that entry (so a later decision cannot change it).
import { useEffect, useRef, useState } from "react";
import { fetchPuzzle, judge } from "./api";
import type { Campaign, LedgerEntry, Puzzle, SaveGame, Verdict } from "./api";
import { Debrief } from "./Outcome";
import { designText, type Lens } from "./lens";
import { chapterName } from "./sideQuest";

/** The prediction's reason back from the ledger's rationale line (an offered reason's words, the player's own, or both). */
export function reasonFromRationale(puzzle: Puzzle, rationale: string): { id?: string; text?: string } | null {
  const line = rationale.trim();
  if (!line) return null;
  for (const r of puzzle.predict.reasons ?? []) {
    const words = r.text.replace(/\.$/, "");
    if (line === words) return { id: r.id };
    if (line.startsWith(`${words} and `)) return { id: r.id, text: line.slice(words.length + 5).slice(0, 200) };
  }
  return { text: line.slice(0, 200) };
}

/** The entry for ``pid`` that still stands (a reopened decision supersedes its old entry). */
export function liveEntry(save: SaveGame, pid: string): LedgerEntry | null {
  const dead = new Set(save.ledger.map((e) => e.supersedes).filter((x) => x !== null && x !== undefined));
  return [...save.ledger].reverse().find((e) => e.puzzle === pid && !dead.has(e.seq)) ?? null;
}

export function Recap({ campaign, save, pid, lens, onBack }: {
  campaign: Campaign; save: SaveGame; pid: string; lens: Lens; onBack: () => void;
}) {
  const [puzzle, setPuzzle] = useState<Puzzle | null>(null);
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  const [error, setError] = useState<string | null>(null);
  const ref = useRef<HTMLHeadingElement>(null);
  const entry = liveEntry(save, pid);
  const chapter = campaign.chapters.find((c) => c.puzzles.some((p) => p.id === pid));
  const n = chapter ? chapter.puzzles.findIndex((p) => p.id === pid) + 1 : 0;

  useEffect(() => { ref.current?.focus(); }, []);
  useEffect(() => {
    if (!entry) return;
    let live = true;
    fetchPuzzle(pid).then(async (p) => {
      if (!live) return;
      setPuzzle(p);
      const before = { ...save, ledger: save.ledger.filter((e) => e.seq < entry.seq), pending_requests: [] };
      const v = await judge(before, {
        puzzle: pid, answers: (entry.answers ?? {}) as Record<string, number | [number, number]>,
        prediction: entry.prediction?.value ?? null, reason: reasonFromRationale(p, entry.rationale),
        hints_used: entry.hints_used, candidate: entry.design,
      });
      if (live) setVerdict(v);
    }).catch((e: Error) => { if (live) setError(e.message); });
    return () => { live = false; };
    // one recap per puzzle opened; the save does not change while it shows
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pid]);

  const stars = entry?.result?.stars?.insight ?? 0;
  const title = chapter?.puzzles.find((p) => p.id === pid)?.title ?? pid;
  return (
    <article className="ws-card ws-recap" aria-labelledby="ws-recap-h" data-testid="ws-recap">
      <p className="ws-note">Looking back{chapter ? `: ${chapterName(chapter)}, puzzle ${n} of ${chapter.puzzles.length}` : ""}</p>
      <h2 id="ws-recap-h" tabIndex={-1} ref={ref}>{title}</h2>
      {!entry ? <p>This puzzle is not locked in yet.</p> : (
        <>
          <p data-testid="ws-recap-stars">Locked in with <span aria-hidden="true">{"★".repeat(stars)}{"☆".repeat(3 - stars)}</span>
            <span className="ws-sr">{stars} of 3 stars</span>
            {Object.keys(entry.diff).length && puzzle ? <> · your choice: <strong>{designText(entry.design, puzzle.units, lens)}</strong></> : null}.</p>
          {puzzle ? <p className="ws-brief"><strong>{puzzle.brief}</strong></p> : null}
          {error ? <p className="banner error" role="alert">Could not show the debrief: {error}</p>
            : verdict && puzzle ? <Debrief verdict={verdict} puzzle={puzzle} lens={lens} still proving={chapter?.proving === pid} />
              : <p role="status" className="ws-note ws-loading">Fetching your debrief…</p>}
        </>
      )}
      <div className="ws-nav">
        <button type="button" className="primary" onClick={onBack} data-testid="ws-recap-back">Back to the map</button>
      </div>
    </article>
  );
}
