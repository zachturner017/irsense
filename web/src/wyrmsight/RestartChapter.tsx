// Menu > Restart this chapter: a development convenience (Zach, 2026-12-19). It takes the save back to just before the
// chapter's first locked decision, so the chapter plays again from its first puzzle while earlier chapters stay as
// they were. The new save is replayed on the server like a loaded file, so it is validated the same way.
import { useEffect, useRef } from "react";
import type { SaveGame } from "./api";
import { chapterName, isQuest } from "./sideQuest";
import { resetChapter, type Chapter } from "./chapterReset";

export function RestartChapter({ save, chapter, onDownload, onCancel, onConfirm }: {
  save: SaveGame; chapter: Chapter; onDownload: () => void; onCancel: () => void; onConfirm: () => void;
}) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => { ref.current?.focus(); }, []);
  const r = resetChapter(save, chapter);
  const word = isQuest(chapter) ? "quest" : "chapter";
  const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;
  return (
    <article className="ws-card ws-confirm" role="alertdialog" aria-labelledby="ws-confirm-ch-h" aria-describedby="ws-confirm-ch-what"
      data-testid="ws-confirm-restart-chapter">
      <h2 id="ws-confirm-ch-h" tabIndex={-1} ref={ref}>Restart {chapterName(chapter)}?</h2>
      <div id="ws-confirm-ch-what">
        <p>This resets only {isQuest(chapter) ? `the side quest ${chapter.title}` : `Chapter ${chapter.number}: ${chapter.title}`}, and starts it again from its first puzzle. In this browser it clears:</p>
        <ul>
          <li data-testid="ws-confirm-ch-ledger">{r.removed === 0 ? `nothing locked in this ${word} yet`
            : `${plural(r.removed, "locked-in puzzle")} in this ${word}, and their stars`}</li>
          <li>your work on the puzzle in progress, and this {word}'s lessons (they show again)</li>
          {r.later ? <li data-testid="ws-confirm-ch-later">{plural(r.later, "later decision")} made after this chapter began</li> : null}
          {r.requests ? <li>{plural(r.requests, "open change request")}</li> : null}
        </ul>
        <p data-testid="ws-confirm-ch-keeps">Other chapters and your Prologue progress stay. This cannot be undone unless you have a downloaded save.</p>
      </div>
      <div className="ws-nav">
        <button type="button" onClick={onDownload} data-testid="ws-confirm-ch-download">Download save first</button>
        <button type="button" className="danger" onClick={onConfirm} data-testid="ws-confirm-ch-yes">Restart {word}</button>
        <button type="button" onClick={onCancel} data-testid="ws-confirm-ch-cancel">Cancel</button>
      </div>
    </article>
  );
}
