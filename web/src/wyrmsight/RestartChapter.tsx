// Menu > Restart this chapter: a development convenience (Zach, 2026-12-19). It takes the save back to just before the
// chapter's first locked decision, so the chapter plays again from its first puzzle while earlier chapters stay as
// they were. The new save is replayed on the server like a loaded file, so it is validated the same way.
import { useEffect, useRef } from "react";
import type { Campaign, SaveGame } from "./api";

type Chapter = Campaign["chapters"][number];

export interface ChapterReset {
  /** the save with the chapter undone, at the chapter's first puzzle */
  save: SaveGame;
  /** lesson ids of this chapter, to be marked unread again */
  lessons: string[];
  /** locked decisions removed that belong to this chapter */
  removed: number;
  /** locked decisions removed that belong to other chapters (they came after this chapter's first lock) */
  later: number;
  /** open change requests removed */
  requests: number;
}

/** What restarting chapter ``ch`` does to ``save``. The ledger keeps every entry before the chapter's first lock (a
 * prefix of a valid ledger is still valid: supersedes only point back); change requests go when their Proving's
 * lock is gone or their Proving is in this chapter. */
export function resetChapter(save: SaveGame, ch: Chapter): ChapterReset {
  const ids = new Set(ch.puzzles.map((p) => p.id));
  const mine = save.ledger.filter((e) => ids.has(e.puzzle));
  const first = mine.find((e) => !e.reopened_by) ?? mine[0];
  const cut = first ? first.seq : Infinity;
  const ledger = save.ledger.filter((e) => e.seq < cut);
  const gone = save.ledger.filter((e) => e.seq >= cut);
  const kept = new Set(ledger.map((e) => e.puzzle));
  const pending = save.pending_requests.filter((q) => !ids.has(q.proving) && kept.has(q.proving));
  const start = ch.puzzles[0]?.id ?? save.position.puzzle;
  return {
    save: { ...save, ledger, pending_requests: pending, position: { chapter: ch.number, puzzle: start, state: "brief" } },
    lessons: ch.sequence.filter((x) => x.kind === "lesson").map((x) => x.id),
    removed: gone.filter((e) => ids.has(e.puzzle)).length,
    later: gone.filter((e) => !ids.has(e.puzzle)).length,
    requests: save.pending_requests.length - pending.length,
  };
}

export function RestartChapter({ save, chapter, onDownload, onCancel, onConfirm }: {
  save: SaveGame; chapter: Chapter; onDownload: () => void; onCancel: () => void; onConfirm: () => void;
}) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => { ref.current?.focus(); }, []);
  const r = resetChapter(save, chapter);
  const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;
  return (
    <article className="ws-card ws-confirm" role="alertdialog" aria-labelledby="ws-confirm-ch-h" aria-describedby="ws-confirm-ch-what"
      data-testid="ws-confirm-restart-chapter">
      <h2 id="ws-confirm-ch-h" tabIndex={-1} ref={ref}>Restart Chapter {chapter.number}?</h2>
      <div id="ws-confirm-ch-what">
        <p>This resets only Chapter {chapter.number}: {chapter.title}, and starts it again from its first puzzle. In this browser it clears:</p>
        <ul>
          <li data-testid="ws-confirm-ch-ledger">{r.removed === 0 ? "nothing locked in this chapter yet"
            : `${plural(r.removed, "locked-in puzzle")} in this chapter, and their stars`}</li>
          <li>your work on the puzzle in progress, and this chapter's lessons (they show again)</li>
          {r.later ? <li data-testid="ws-confirm-ch-later">{plural(r.later, "later decision")} made after this chapter began</li> : null}
          {r.requests ? <li>{plural(r.requests, "open change request")}</li> : null}
        </ul>
        <p data-testid="ws-confirm-ch-keeps">Other chapters and your Prologue progress stay. This cannot be undone unless you have a downloaded save.</p>
      </div>
      <div className="ws-nav">
        <button type="button" onClick={onDownload} data-testid="ws-confirm-ch-download">Download save first</button>
        <button type="button" className="danger" onClick={onConfirm} data-testid="ws-confirm-ch-yes">Restart chapter</button>
        <button type="button" onClick={onCancel} data-testid="ws-confirm-ch-cancel">Cancel</button>
      </div>
    </article>
  );
}
