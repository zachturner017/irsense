// A story chapter's screens, and the campaign's end (PLAN.md, "Chapters 5 to 7 as story chapters"). Story only: scenes and
// mentor lines, with nothing to solve and nothing graded.
import type { Campaign, SaveGame, StoryChapter } from "./api";
import { Intro, placeFor } from "./Intro";
import { Voices } from "./Outcome";
import { Coin } from "./Economy";
import { ProvingMedal } from "./Props";
import { liveEntry } from "./Recap";
import { mainChapters, nextPuzzle, questOpen, sideQuests } from "./sideQuest";
import { Paragraphs } from "./Teaching";

export function StoryView({ campaign, chapter, scene, reread, onScene, onDone }: {
  campaign: Campaign; chapter: StoryChapter; scene: number; reread: boolean;
  onScene: (i: number) => void;
  /** past the last scene */
  onDone: () => void;
}) {
  const s = chapter.scenes[scene];
  const last = scene === chapter.scenes.length - 1;
  const after = campaign.story_chapters.find((c) => c.number === chapter.number + 1);
  return (
    <article className="ws-card" aria-labelledby="ws-story-h" data-testid="ws-story-chapter" data-chapter={chapter.id}>
      <Intro kicker={`Chapter ${chapter.number} · Story ${scene + 1} of ${chapter.scenes.length} · ${s.place}`} title={s.title}
        titleId="ws-story-h" mentorId={s.mentor} mentors={campaign.mentors} where={placeFor("")} banner={false} />
      {scene === 0 ? <p className="ws-note" data-testid="ws-story-note">A chapter to read. There is nothing to solve in it, and your design stays as you locked it.</p> : null}
      <Paragraphs text={s.story} testId="ws-story" />
      <Voices voices={s.voices} mentors={campaign.mentors} />
      <nav className="ws-nav" aria-label="Story scenes">
        <button type="button" disabled={scene === 0} onClick={() => onScene(scene - 1)} data-testid="ws-story-back">Back</button>
        <button type="button" className="primary" onClick={() => (last ? onDone() : onScene(scene + 1))} data-testid="ws-story-next">
          {!last ? `Next: ${chapter.scenes[scene + 1].title}` : reread ? "Back to the map"
            : after ? `On to Chapter ${after.number}: ${after.title}` : "Close the guild's book"}
        </button>
      </nav>
    </article>
  );
}

/** The end of the campaign: what the player locked, chapter by chapter, and what is still there to do. */
export function CampaignEnd({ campaign, save, onMap, onQuest, onTradeStudy, studyNote }: {
  campaign: Campaign; save: SaveGame; onMap: () => void; onQuest: (n: number) => void; onTradeStudy: () => void; studyNote: string | null;
}) {
  const rows = [...mainChapters(campaign).filter((c) => !c.prologue), ...sideQuests(campaign)].map((c) => {
    const locked = c.puzzles.flatMap((p) => liveEntry(save, p.id) ?? []);
    const thrift = locked.flatMap((e) => e.result?.stars?.thrift ?? []);
    return { c, n: locked.length, insight: locked.reduce((a, e) => a + (e.result?.stars?.insight ?? 0), 0),
      thrift: thrift.reduce((a, x) => a + x, 0), thriftOf: thrift.length * 3 };
  }).filter((r) => r.n);
  const quests = sideQuests(campaign).filter((q) => questOpen(q, save) && nextPuzzle(campaign, save, q));
  const story = campaign.story_chapters;
  return (
    <article className="ws-card" aria-labelledby="ws-finale-h" data-testid="ws-campaign-end">
      <div className="ws-end-head">
        <ProvingMedal size="end" />
        <div>
          <h2 id="ws-finale-h">The campaign is complete</h2>
          <p>Every Proving is signed, and the guild's book holds a reason for every choice in it. Here is your part of it:</p>
        </div>
      </div>
      <ul data-testid="ws-finale-chapters">
        {rows.map(({ c, n, insight, thrift, thriftOf }) => (
          <li key={c.id}><strong>{c.quest_after ? `Side quest: ${c.title}` : `Chapter ${c.number}: ${c.title}`}</strong>
            {" "}· insight stars {insight} of {n * 3}{thriftOf ? <> · thrift stars {thrift} of {thriftOf} <Coin /></> : null}</li>
        ))}
      </ul>
      {story.length ? <p className="ws-note">The story chapters ({story.map((c) => c.number).join(", ")}) have no stars. You can read them again from the chapter map.</p> : null}
      <p className="ws-study">
        <button type="button" onClick={onTradeStudy} data-testid="ws-trade-study">Download your trade study</button>
        <span className="ws-note"> Every decision, why you made it, and how it was graded, as a Markdown file.</span>
        {studyNote ? <span className="ws-note" role="status"> {studyNote}</span> : null}
      </p>
      {quests.map((q) => (
        <p key={q.id} className="ws-quest-offer" data-testid={`ws-quest-offer-${q.id}`}>
          <strong>A side quest is still open: {q.title}.</strong> {q.beat}{" "}
          <button type="button" onClick={() => onQuest(q.number)} data-testid={`ws-quest-go-${q.id}`}>Go there now</button>
        </p>
      ))}
      <div className="ws-nav">
        <button type="button" className="primary" onClick={onMap} data-testid="ws-finale-map">Look back from the chapter map</button>
      </div>
    </article>
  );
}
