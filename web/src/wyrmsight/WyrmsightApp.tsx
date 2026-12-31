// Wyrmsight view (/?view=wyrmsight). The puzzle loop for every graded puzzle: brief, predict, design (the unlocked
// controls with the engine's preview) and the slate, test-fire, debrief, lock; then any change request the
// lock fired, the chapter's end, and the next puzzle. A reopened decision starts with its old design filled in.
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";
import type { ReactNode } from "react";
import { clearLessonsRead, clearStoredSave, exportTradeStudy, fetchCampaign, fetchPuzzle, judge, loadLessonsRead, loadPrologue, loadStoredSave, lock, replay, storeContinue, storeLessonsRead, storeSave, warm } from "./api";
import type { Campaign, ChangeRequest, Judging, PendingRequest, Puzzle, Regrade, SaveGame, Verdict } from "./api";
import { hasReason, initial, parseNumber, percentToFraction, reduce, toDraft } from "./state";
import { calc } from "./calc";
import { LessonView, Prologue } from "./Prologue";
import { Backdrop, backdropFor, EndPainting, endPaintingFor, screenBackdropFor, subjectFor, TitleCard, TitleCardImg, titleCardFor } from "./Backdrop";
import { Intro, placeFor } from "./Intro";
import { HintLadder, MethodView, EquationCardView, Paragraphs } from "./Teaching";
import { SpectrumPlot } from "./SpectrumPlot";
import { DesignControls, PdPlot, PreviewView, usePreview } from "./Design";
import { Coin } from "./Economy";
import { ProvingMedal } from "./Props";
import { RestartChapter } from "./RestartChapter";
import { resetChapter } from "./chapterReset";
import { carryParked, chapterName, chapterShort, chapterWord, mainChapters, nextPuzzle, questOpen, sideQuests, travel } from "./sideQuest";
import { CampaignEnd, StoryView } from "./Story";
import { loadStory, mainDone, nextStory, NO_STORY, storeStory, storyOpen, type StoryProgress } from "./story";
import { ChapterEnd, Debrief, LastTry, LockedChoices, reasonText, RegradePanel, RequestPanel, StepWhy } from "./Outcome";
import { choiceLabel, type Lens } from "./lens";
import { liveEntry, Recap } from "./Recap";
import { codexFor, CodexView, openCodex } from "./Codex";
import { PLACES, WorldMap, type PlaceId } from "./WorldMap";
import "./wyrmsight.css";

/** The open change request that reopens ``pid``, if any. */
function pendingFor(save: SaveGame, pid: string): PendingRequest | null {
  return save.pending_requests.find((q) => q.reopens.includes(pid) || (q.offer_reference && pid in q.offer_reference.designs)) ?? null;
}

/** The header's one menu (UX item 5): the lens, the Prologue, saves, Start over and the expert tools. Closes on Escape,
 * on a click outside, and after a choice. */
function GameMenu({ children }: { children: (close: () => void) => ReactNode }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); button.current?.focus(); } };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  return (
    <div className="ws-menu" ref={box}>
      <button type="button" ref={button} aria-expanded={open} aria-controls="ws-menu-panel" onClick={() => setOpen(!open)}
        data-testid="ws-menu">Menu</button>
      {open ? <div id="ws-menu-panel" className="ws-menu-panel" data-testid="ws-menu-panel">{children(() => setOpen(false))}</div> : null}
    </div>
  );
}

/** The design a puzzle starts with: a reopen's old (or offered) design, else each slider at its default. */
function startDesign(p: Puzzle, save: SaveGame): Record<string, unknown> {
  const q = pendingFor(save, p.id);
  if (q) {
    if (q.offer_reference && p.id in q.offer_reference.designs && !q.reopens.includes(p.id)) return { ...q.offer_reference.designs[p.id] };
    const dead = new Set(save.ledger.map((e) => e.supersedes).filter((x) => x !== null && x !== undefined));
    const e = [...save.ledger].reverse().find((x) => x.puzzle === p.id && !dead.has(x.seq));
    if (e) return { ...e.design };
  }
  const out: Record<string, unknown> = {};
  for (const u of p.unlocked) {
    if (u.choices) continue;                                  // a choice is the player's to make
    const lo = u.min ?? u.control?.min ?? 0, hi = u.max ?? u.control?.max ?? lo;
    const d = typeof u.control?.default === "number" ? u.control.default : lo;
    out[u.id] = Math.min(hi, Math.max(lo, d));
  }
  return out;
}

export function WyrmsightApp() {
  const [campaign, setCampaign] = useState<Campaign | null>(null);
  const [save, setSave] = useState<SaveGame | null>(null);
  const [puzzle, setPuzzle] = useState<Puzzle | null>(null);
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  const [lastMiss, setLastMiss] = useState<Verdict | null>(null);     // kept beside the slate after Try again
  const [tries, setTries] = useState(0);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loop, dispatch] = useReducer(reduce, initial(""));
  const [inPrologue, setInPrologue] = useState(false);
  const [showMap, setShowMap] = useState(false);           // the chapter map (UX item 7)
  const [lessonsRead, setLessonsRead] = useState<Set<string>>(() => loadLessonsRead());   // chapter lessons (PLAN.md W53)
  const [rereading, setRereading] = useState(false);
  const [story, setStoryState] = useState<StoryProgress>(() => loadStory());   // Chapters 5 to 7, told after the last Proving
  const [reread, setReread] = useState<{ id: string; scene: number } | null>(null);   // a story chapter opened from the map
  const setStory = (p: StoryProgress) => { storeStory(p); setStoryState(p); };
  const [confirmRestart, setConfirmRestart] = useState(false);
  const [confirmChapter, setConfirmChapter] = useState<number | null>(null);   // Menu > Restart this chapter
  const [requests, setRequests] = useState<ChangeRequest[] | null>(null);
  const [chapterEnd, setChapterEnd] = useState<number | null>(null);
  // the chapter whose Proving was just locked: the header keeps naming it through the change request and the chapter's
  // end, until the player goes on (Chapter 1 UX item 1)
  const [endedChapter, setEndedChapter] = useState<number | null>(null);
  const [recap, setRecap] = useState<string | null>(null);
  const [codex, setCodex] = useState<string | null>(null);  // an open codex page (Chapter 1 UX item 5)
  const [studyNote, setStudyNote] = useState<string | null>(null);  // a locked puzzle opened from the map (Chapter 1 UX item 2)
  const [regrade, setRegrade] = useState<Regrade | null>(null);
  const [saveNote, setSaveNote] = useState<string | null>(null);
  const screenRef = useRef<HTMLDivElement>(null);
  const lastScreen = useRef<string | null>(null);
  // After each render: when the screen changed (not on the first one), bring the page back to its top if the player had
  // scrolled down (a lock at the foot of a long card used to leave the next puzzle opening mid-page), and move the focus
  // to the new screen's heading so a keyboard or screen-reader player starts there. The map and Start over focus their
  // own controls. The fade-in itself is CSS (.ws-screen).
  useEffect(() => {
    const el = screenRef.current;
    if (!el) return;
    const key = el.dataset.screen ?? null;
    const prev = lastScreen.current;
    lastScreen.current = key;
    // the first screen after loading (the brief, or a "not yet" while the puzzle loads) is not a change
    if (prev === null || prev === "not-yet" || prev === key) return;
    if (el.getBoundingClientRect().top < 0) window.scrollTo({ top: 0, behavior: "auto" });
    if (key === "map" || key === "restart" || key?.startsWith("restart-ch")) return;
    const h = el.querySelector<HTMLElement>("h2");
    if (h) {
      h.tabIndex = -1;
      h.focus({ preventScroll: true });
    }
  });

  /** Replay a save on the server (it validates it, and regrades when the engine changed), then adopt it. */
  const adopt = async (raw: unknown, c: Campaign, from: string): Promise<boolean> => {
    try {
      const out = await replay(raw);
      const s = { ...out.save, pending_requests: out.save.pending_requests ?? [] };
      storeSave(s);
      setRequests(null);
      setReread(null);
      setChapterEnd(null);
      setEndedChapter(null);
      setRecap(null);
      setRegrade(out.regrade);
      setSave(s);
      return true;
    } catch (e) {
      setSaveNote(`${from} could not be read: ${(e as Error).message}`);
      if (!save) setSave(c.new_save);
      return false;
    }
  };

  useEffect(() => {
    document.title = "Wyrmsight · irsense";
    fetchCampaign()
      .then((c) => {
        setCampaign(c);
        const pro = c.chapters.find((ch) => ch.prologue);
        setInPrologue(pro !== undefined && !loadPrologue(pro.sequence.length).done);
        const stored = loadStoredSave();
        if (stored && stored.campaign?.id === c.id) void adopt(stored, c, "The save in this browser");
        else setSave(c.new_save);
      })
      .catch((e: Error) => setLoadError(e.message));
  }, []);

  const lens: Lens = save?.player.lens === "real" ? "real" : "guild";
  const position = save?.position.puzzle ?? null;
  const summary = useMemo(() => campaign?.chapters.flatMap((ch) => ch.puzzles).find((p) => p.id === position) ?? null,
    [campaign, position]);

  useEffect(() => {
    if (!position || !summary?.gradeable || !summary.graded || !save) {
      setPuzzle(null);
      return;
    }
    let live = true;
    fetchPuzzle(position).then((p) => {
      if (!live) return;
      setPuzzle(p);
      setVerdict(null);
      dispatch({ type: "start", puzzle: p.id, candidate: startDesign(p, save) });
      const d = loadStoredSave()?.position.draft;                 // resume a puzzle left mid-way
      if (d && d.puzzle === p.id) dispatch({ type: "resume", draft: d, none: p.predict.kind === "none", predict: p.predict });
    }).catch((e: Error) => setLoadError(e.message));
    return () => { live = false; };
    // the save changes on every lock; the puzzle reloads only when the position does
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [position, summary?.gradeable, summary?.graded]);

  // autosave the puzzle in progress (prediction, design, slate, hints) beside the ledger, so a reload resumes it
  useEffect(() => {
    if (!save || !puzzle || loop.puzzle !== puzzle.id || loop.phase === "done" || loop.phase === "locking") return;
    const stored = loadStoredSave() ?? save;
    if (stored.position.puzzle !== puzzle.id || stored.ledger.length !== save.ledger.length) return;
    storeSave({ ...stored, position: { ...stored.position, draft: toDraft(loop) } });
  }, [loop, puzzle, save]);

  // warm the engine for the current chapter once, while the player reads the brief (the first evaluation is slow)
  const warmChapter = summary?.chapter ?? null;
  useEffect(() => {
    if (warmChapter !== null && warmChapter > 0) void warm(warmChapter);
  }, [warmChapter]);

  // the landing page's Continue card: where this player is, once they have started (Chapter 1 UX item 1)
  useEffect(() => {
    if (!campaign || !save) return;
    const pro = campaign.chapters.find((c) => c.prologue);
    const started = save.ledger.length > 0 || (pro ? loadPrologue(pro.sequence.length) : { step: 0, done: false }).step > 0
      || (pro ? loadPrologue(pro.sequence.length).done : false);
    if (!started) return storeContinue(null);
    if (position === null && mainDone(campaign, save)) {
      const next = nextStory(campaign, story);
      return storeContinue({ where: next ? `Chapter ${next.number}, ${next.title}` : "the campaign is complete" });
    }
    if (inPrologue && pro) return storeContinue({ where: `Prologue: ${pro.title}` });
    const ch = campaign.chapters.find((c) => c.puzzles.some((p) => p.id === position));
    const p = ch?.puzzles.find((x) => x.id === position);
    storeContinue({ where: ch && p ? `${chapterName(ch)}, ${p.title}` : "the guild's latest work" });
  }, [campaign, save, inPrologue, position, story]);

  const designReady = !!puzzle && puzzle.unlocked.every((u) => loop.candidate[u.id] !== undefined);
  const designing = ["design", "testfire", "debrief", "locking", "done"].includes(loop.phase);
  const pv = usePreview(save, puzzle, loop.candidate, designing && designReady && puzzle?.page !== undefined);
  // a page plot as the estimate's method (Valley Fog reads the Pd curves): the puzzle's own steps, nothing to design
  const pagePlot = usePreview(save, puzzle, {}, puzzle?.method?.kind === "page_plot" && !puzzle.unlocked.length);

  const judging = useCallback((): Judging | null => {
    if (!puzzle || !designReady) return null;
    const answers: Record<string, number | [number, number]> = {};
    for (const a of puzzle.answer) {
      if (a.kind === "interval") {
        const lo = parseNumber(loop.answers[`${a.id}:lo`] ?? ""), hi = parseNumber(loop.answers[`${a.id}:hi`] ?? "");
        if (lo === null || hi === null) return null;
        answers[a.id] = [lo, hi];
        continue;
      }
      const v = a.metric === "band_emission_fraction" ? percentToFraction(loop.answers[a.id] ?? "") : parseNumber(loop.answers[a.id] ?? "");
      if (v === null) return null;
      answers[a.id] = v;
    }
    const reason = hasReason(loop.reason)
      ? { ...(loop.reason.id ? { id: loop.reason.id } : {}), ...(loop.reason.text.trim() ? { text: loop.reason.text.trim() } : {}) } : null;
    return { puzzle: puzzle.id, answers, prediction: loop.prediction, reason, hints_used: loop.hintsShown,
      show_working: loop.workingShown, candidate: loop.candidate };
  }, [puzzle, designReady, loop.answers, loop.prediction, loop.reason, loop.hintsShown, loop.workingShown, loop.candidate]);

  // a disabled primary button says why (UX item 7)
  const fireWhy = !puzzle || loop.phase !== "design" || judging() !== null ? null
    : !designReady ? "Choose a design to test-fire."
      : puzzle.answer.reduce((n, a) => n + (a.kind === "interval" ? 2 : 1), 0) === 2 ? "Fill in both answers to test-fire."
        : puzzle.answer.length === 1 && puzzle.answer[0].kind !== "interval" ? "Fill in the answer to test-fire."
          : "Fill in every answer to test-fire.";

  const testFire = async () => {
    const j = judging();
    if (!j || !save) return;
    dispatch({ type: "testfire" });
    try {
      const v = await judge(save, j);
      setVerdict(v);
      setLastMiss(null);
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
    if (!j || !save || !puzzle) return;
    dispatch({ type: "lock" });
    try {
      // no reason is asked at lock (Zach, 2026-12-13); the save keeps the prediction's reason for the trade study
      const why = hasReason(loop.reason) ? reasonText(puzzle, loop.reason).replace(/[“”]/g, "") : "";
      const out = await lock(save, j, why, pendingFor(save, puzzle.id)?.id ?? null);
      const next = carryParked(loadStoredSave() ?? save, { ...out.save, pending_requests: out.save.pending_requests ?? [] });
      storeSave(next);
      dispatch({ type: "locked" });
      if (out.requests.length) setRequests(out.requests);
      const ch = campaign?.chapters.find((c) => c.proving === puzzle.id);
      if (ch && !next.pending_requests.length) setChapterEnd(ch.number);
      setEndedChapter(ch ? ch.number : null);
      setSave(next);
    } catch (e) {
      dispatch({ type: "error", message: (e as Error).message });
    }
  };

  const setLens = (l: Lens) => {
    if (!save) return;
    const next = { ...save, player: { ...save.player, lens: l } };
    storeSave(next);
    setSave(next);
  };

  const restart = () => {
    if (!campaign) return;
    clearStoredSave();
    clearLessonsRead();
    setLessonsRead(new Set());
    setStory(NO_STORY);
    setReread(null);
    setRequests(null);
    setChapterEnd(null);
    setEndedChapter(null);
    setRecap(null);
    setCodex(null);
    setRegrade(null);
    setSaveNote(null);
    setSave(campaign.new_save);
  };

  /** Undo one chapter (a development convenience): earlier chapters stay, the chapter starts again at its first puzzle. */
  const restartChapter = async (number: number) => {
    const ch = campaign?.chapters.find((c) => c.number === number);
    if (!campaign || !save || !ch) return;
    const r = resetChapter(loadStoredSave() ?? save, ch);
    setSaveNote(null);
    if (!(await adopt(r.save, campaign, "The restarted chapter"))) return;
    const read = new Set([...lessonsRead].filter((id) => !r.lessons.includes(id)));
    storeLessonsRead(read);
    setLessonsRead(read);
    if (!ch.quest_after) setStory(NO_STORY);       // the story follows the last Proving, which has gone
    setReread(null);
    setRereading(false);
    setShowMap(false);
    setCodex(null);
    setRegrade(null);
    setInPrologue(false);
    // already at the chapter's first puzzle: the puzzle does not reload, so start it afresh here
    const now = loadStoredSave();
    if (puzzle && now && now.position.puzzle === puzzle.id) {
      setVerdict(null);
      setLastMiss(null);
      dispatch({ type: "start", puzzle: puzzle.id, candidate: startDesign(puzzle, now) });
    }
    setSaveNote(`${chapterName(ch)} restarted.`);
  };

  /** Go to a side quest, or with null back to the main campaign; the puzzle left mid-way is parked in the save. */
  const goTo = (quest: number | null) => {
    if (!campaign || !save) return;
    const next = travel(campaign, loadStoredSave() ?? save, campaign.chapters.find((c) => c.number === quest) ?? null);
    storeSave(next);
    setVerdict(null);
    setLastMiss(null);
    setChapterEnd(null);
    setEndedChapter(null);
    setRereading(false);
    setReread(null);
    setShowMap(false);
    setRecap(null);
    setInPrologue(false);
    setSave(next);
  };

  const upload = async (f: File | undefined) => {
    if (!f || !campaign) return;
    setSaveNote(null);
    let raw: unknown;
    try {
      raw = JSON.parse(await f.text());
    } catch {
      setSaveNote(`${f.name} is not a save file (not JSON).`);
      return;
    }
    if (await adopt(raw, campaign, f.name)) setSaveNote(`Loaded ${f.name}.`);
  };

  const download = () => {
    if (!save) return;
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(loadStoredSave() ?? save, null, 1)], { type: "application/json" }));
    a.download = "game.wyrmsight.json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };

  /** The ledger as a trade study (Chapter 1 UX item 6): the server writes it from the save alone, in Markdown. */
  const downloadStudy = async () => {
    if (!save) return;
    setStudyNote(null);
    try {
      const out = await exportTradeStudy(loadStoredSave() ?? save);
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([out.text], { type: "text/markdown" }));
      a.download = out.filename;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    } catch (e) {
      setStudyNote(`Could not write the trade study: ${(e as Error).message}`);
    }
  };

  if (loadError) return <div className="ws"><p className="banner error" role="alert">Could not load the game: {loadError}</p></div>;
  if (!campaign || !save) return <div className="ws"><p role="status" className="ws-loading">Loading your game…</p></div>;

  const chapter = campaign.chapters.find((c) => c.puzzles.some((p) => p.id === position))
    ?? mainChapters(campaign).slice(-1)[0];
  const prologue = campaign.chapters.find((c) => c.prologue);
  // the chapter Restart this chapter resets: the one the header names (through a Proving's request and the chapter's end,
  // the chapter just finished)
  const restartable = inPrologue ? null : campaign.chapters.find((c) => c.number === ((requests || chapterEnd !== null)
    ? (chapterEnd ?? endedChapter ?? chapter.number) : chapter.number)) ?? null;
  // with every main puzzle locked, the story goes on: the next chapter to read, then the campaign's end
  const storyDue = position === null && mainDone(campaign, save);
  const telling = reread ? campaign.story_chapters.find((c) => c.id === reread.id) ?? null : storyDue ? nextStory(campaign, story) : null;
  const tellScene = telling ? Math.min(reread ? reread.scene : story.scene, telling.scenes.length - 1) : 0;
  const homeLabel = inPrologue ? "Back to the Prologue" : chapterEnd !== null ? "Back to the chapter's end" : requests ? "Back to the change request"
    : telling ? "Back to the story" : puzzle || position ? "Back to your puzzle" : "Back to the campaign's end";
  const confirming = confirmRestart || confirmChapter !== null;
  // the chapter lesson that comes just before this puzzle in its chapter's sequence (lesson.before), read once first
  const lessonFor = (() => {
    if (!puzzle) return null;
    const seq = campaign.chapters.find((c) => c.puzzles.some((p) => p.id === puzzle.id))?.sequence ?? [];
    const i = seq.findIndex((x) => x.kind === "puzzle" && x.id === puzzle.id);
    return i > 0 && seq[i - 1].kind === "lesson" ? seq[i - 1] : null;
  })();
  const reopening = puzzle ? pendingFor(save, puzzle.id) : null;
  const hasSlate = !!puzzle && (puzzle.answer.length > 0 || puzzle.method !== null || puzzle.equations.length > 0);
  // the painted scene shows above the Prologue and puzzle cards only, not over menus, the map or debrief panels
  const onPuzzle = !telling && !confirming && !showMap && !codex && (inPrologue || (!regrade && !requests && chapterEnd === null && !!puzzle));
  // the screen the scene is for: the lesson when it is up, else the puzzle; one with its own painted place (Chapter 2's
  // coast and north, Valley Fog's valley) shows that place and names it, else the chapter's backdrop shows
  const sceneScreen = onPuzzle && !inPrologue && puzzle ? (lessonFor && (!lessonsRead.has(lessonFor.id) || rereading) ? lessonFor.id : puzzle.id) : null;
  const ownScene = screenBackdropFor(sceneScreen);
  // the story is told on the Aerie's ledge at dusk (art B1); the Stormwall has no painting yet, so it shows none
  const storyUp = !confirming && !showMap && !codex && !inPrologue && !regrade && !requests && chapterEnd === null && !!telling;
  const storyScene = storyUp && telling!.scenes[tellScene].place === "The Aerie" ? backdropFor(0) : null;
  const scene = onPuzzle ? ownScene ?? backdropFor(inPrologue ? (prologue?.number ?? 0) : chapter.number) : null;
  const scenePlace = ownScene && sceneScreen ? placeFor(sceneScreen).name : null;
  // a change request that moves the Aerie (the redeploy south) stands under the painting of where it goes
  const requestScene = !confirming && !showMap && !codex && !regrade && requests?.length ? screenBackdropFor(requests[0].id) : null;
  // the copper drake perches on the ledge through Chapter 1's puzzles, and raises its wings over the chapter's end; in
  // Chapters 2 and 3 it flies across the place's sky (none indoors)
  const subject = onPuzzle && !inPrologue ? subjectFor(chapter.number, scene) : null;
  // once the player is working on a puzzle (past its brief), the scene shrinks to a thin strip so the work starts higher,
  // above all on a phone (Chapter 1 UX item 3); the brief, the lessons and the Prologue keep the full scene
  const lessonUp = !!puzzle && !!lessonFor && (!lessonsRead.has(lessonFor.id) || rereading);
  const compactScene = onPuzzle && !inPrologue && !lessonUp && loop.phase !== "brief";
  // Valley Fog's sky (art B4): on the lesson and the brief the valley starts clear and the fog rolls in once, the puzzle's
  // two skies in the same place; at work the strip stays in fog, the sky the player's reach is asked for
  const sky = compactScene ? "fog" : "rolling";
  // the chapter's opener (art C1): on the brief of a chapter's first puzzle, its title card stands in for the scene
  const titleCard = onPuzzle && !inPrologue && !lessonUp && loop.phase === "brief" && chapter.puzzles[0]?.id === puzzle?.id
    ? titleCardFor(chapter.number) : null;
  // the chapter's end: its own painting where it has one (Chapters 2 and 3, art E2 and E3), else its painted scene (Chapter 1)
  const atEnd = !confirming && !showMap && !codex && !inPrologue && !regrade && !requests && chapterEnd !== null;
  const endPainting = atEnd ? endPaintingFor(chapterEnd) : null;
  const endScene = atEnd && !endPainting && subjectFor(chapterEnd) ? backdropFor(chapterEnd) : null;

  // where the header says the player is (Chapter 1 UX item 1): the chapter, the puzzle's number in it and its title; a
  // shorter form on a phone. Through a Proving's change request and the chapter's end it still names the chapter just
  // finished, not the next one.
  const place = ((): { long: string; short: string } => {
    if (inPrologue && prologue) return { long: `Prologue: ${prologue.title}`, short: "Prologue" };
    const ended = (requests || chapterEnd !== null) ? (chapterEnd ?? endedChapter) : null;
    if (ended === null && telling) return { long: `Chapter ${telling.number}: ${telling.title}`, short: `Ch ${telling.number} · ${telling.title}` };
    if (ended === null && storyDue) return { long: "The campaign is complete", short: "Complete" };
    const endCh = ended !== null ? campaign.chapters.find((c) => c.number === ended) : undefined;
    if (endCh) return { long: `${chapterWord(endCh)}: ${endCh.title} · complete`, short: `${chapterShort(endCh)} · complete` };
    const i = chapter.puzzles.findIndex((p) => p.id === position);
    const name = chapter.title === summary?.title ? chapterWord(chapter) : `${chapterWord(chapter)}: ${chapter.title}`;
    if (i < 0 || !summary) return { long: name, short: chapterShort(chapter) };
    // counted as the brief's kicker counts: the Proving is not one of the puzzles, so 2.2 is "2/3" in both places
    const c = puzzleCount(chapter, position);
    if (!c) return { long: `${name} · ${summary.title}`, short: `${chapterShort(chapter)} · ${summary.title}` };
    return { long: `${name} · Puzzle ${c.n} of ${c.of} · ${summary.title}`, short: `${chapterShort(chapter)} · ${c.n}/${c.of} · ${summary.title}` };
  })();

  // which screen is up: a change of screen fades the new one in, puts the page back at its top and the focus on its heading
  const screenKey = confirmRestart ? "restart" : confirmChapter !== null ? `restart-ch${confirmChapter}` : codex ? `codex-${codex}` : showMap && recap ? `recap-${recap}` : showMap ? "map" : inPrologue ? "prologue" : regrade ? "regrade"
    : requests ? "requests" : chapterEnd !== null ? `end-${chapterEnd}` : telling ? `story-${telling.id}-${tellScene}`
      : storyDue ? "campaign-end" : !puzzle ? "not-yet"
      : lessonFor && (!lessonsRead.has(lessonFor.id) || rereading) ? `lesson-${lessonFor.id}` : `puzzle-${puzzle.id}`;

  return (
    <div className="ws" data-testid="wyrmsight">
      <a className="ws-skip" href="#ws-main" data-testid="ws-skip"
        onClick={(e) => { e.preventDefault(); const m = document.getElementById("ws-main"); m?.focus(); m?.scrollIntoView({ block: "start" }); }}>
        Skip to the puzzle</a>
      <header className="ws-top">
        <h1>Wyrmsight</h1>
        <button type="button" className="ws-pos" aria-expanded={showMap} onClick={() => { setShowMap(!showMap); setRecap(null); setCodex(null); }} data-testid="ws-position"
          title="Open the chapter map">
          <span className="ws-pos-text ws-pos-long">{place.long}</span>
          <span className="ws-pos-text ws-pos-short">{place.short}</span>
          <span className="ws-pos-map" aria-hidden="true"> ▾ Map</span>
        </button>
        <span className="ws-grow" />
        <GameMenu>
          {(close) => (
            <>
              <div className="segmented" role="group" aria-label="Lens: guild words or real terms">
                <button type="button" aria-pressed={lens === "guild"} onClick={() => { setLens("guild"); close(); }} data-testid="ws-lens-guild">Guild words</button>
                <button type="button" aria-pressed={lens === "real"} onClick={() => { setLens("real"); close(); }} data-testid="ws-lens-real">Real terms</button>
              </div>
              {prologue && !inPrologue ? <button type="button" onClick={() => { setInPrologue(true); close(); }} data-testid="ws-open-prologue">Prologue</button> : null}
              {openCodex(campaign, save).map((c) => (
                <button key={c.id} type="button" onClick={() => { setCodex(c.id); close(); }} data-testid={`ws-menu-codex-${c.id}`}>Codex: {c.name}</button>
              ))}
              <button type="button" onClick={() => { download(); close(); }} data-testid="ws-download">Download save</button>
              {save.ledger.length ? <button type="button" onClick={() => { void downloadStudy(); close(); }} data-testid="ws-menu-trade-study">Download trade study</button> : null}
              <label className="ws-upload">
                <input type="file" accept=".json,application/json" onChange={(e) => { void upload(e.target.files?.[0]); e.target.value = ""; close(); }}
                  data-testid="ws-upload" />
                <span>Load save</span>
              </label>
              {restartable && !restartable.prologue ? (
                <button type="button" onClick={() => { close(); setShowMap(false); setConfirmRestart(false); setConfirmChapter(restartable.number); }}
                  data-testid="ws-restart-chapter">Restart {chapterName(restartable)}</button>
              ) : null}
              <button type="button" onClick={() => { close(); setShowMap(false); setConfirmChapter(null); setConfirmRestart(true); }} data-testid="ws-restart">Start over</button>
              <nav className="ws-expert" aria-label="Expert tools">
                <span className="ws-menu-head">Expert tools</span>
                <span className="ws-note ws-expert-note">The full simulator, with every control and no story. Your game stays saved here.</span>
                <a href="?view=imager" data-testid="ws-expert-imager">Imager</a>
                <a href="?view=irst" data-testid="ws-expert-irst">IRST</a>
              </nav>
            </>
          )}
        </GameMenu>
      </header>

      {saveNote ? <p className="banner ws-save-note" role="status" data-testid="ws-save-note">{saveNote}</p> : null}
      <main className="ws-main ws-main-solo" id="ws-main" tabIndex={-1}>
        {titleCard ? <TitleCard card={titleCard} number={chapter.number} title={chapter.title} />
          : scene ? <Backdrop scene={scene} subject={subject} compact={compactScene} place={scenePlace} sky={sky} /> : null}
        {storyScene ? <Backdrop scene={storyScene} subject="perched" /> : null}
        {requestScene ? <Backdrop scene={requestScene} place={placeFor(requests![0].id).name} /> : null}
        {endPainting ? <EndPainting painting={endPainting} /> : null}
        {endScene ? <Backdrop scene={endScene} subject="wings-raised" hero /> : null}
        <div className="ws-screen" key={screenKey} ref={screenRef} data-testid="ws-screen" data-screen={screenKey}>
        {confirmRestart ? (
          <StartOver save={save} onDownload={download} onCancel={() => setConfirmRestart(false)}
            onConfirm={() => { setConfirmRestart(false); restart(); }} />
        ) : confirmChapter !== null && campaign.chapters.some((c) => c.number === confirmChapter) ? (
          <RestartChapter save={save} chapter={campaign.chapters.find((c) => c.number === confirmChapter)!} onDownload={download}
            onCancel={() => setConfirmChapter(null)}
            onConfirm={() => { const n = confirmChapter; setConfirmChapter(null); void restartChapter(n); }} />
        ) : codex ? (
          <CodexView id={codex} lens={lens} onBack={() => setCodex(null)}
            backLabel={showMap ? "Back to the map" : homeLabel} />
        ) : showMap && recap ? (
          <Recap campaign={campaign} save={save} pid={recap} lens={lens} onBack={() => setRecap(null)} />
        ) : showMap ? (
          <ChapterMap campaign={campaign} save={save} position={inPrologue ? null : position} inPrologue={inPrologue}
            onPrologue={() => { setInPrologue(true); setShowMap(false); }} onClose={() => setShowMap(false)} onRecap={setRecap}
            codex={openCodex(campaign, save)} onCodex={setCodex} onTravel={goTo} backLabel={homeLabel}
            story={story} telling={inPrologue ? null : telling?.id ?? null}
            onStory={(id) => {
              // the chapter that is next opens where it was left; one already read opens at its first scene, to read again
              setReread(story.read.includes(id) || !storyDue ? { id, scene: 0 } : null);
              setInPrologue(false);
              setShowMap(false);
            }} />
        ) : inPrologue ? (
          <Prologue campaign={campaign} onDone={() => setInPrologue(false)} />
        ) : regrade ? (
          <RegradePanel regrade={regrade} campaign={campaign} onDismiss={() => {
            setRegrade(null);
            if (regrade.requests.length) setRequests(regrade.requests);
          }} />
        ) : requests ? (
          <RequestPanel requests={requests} campaign={campaign} lens={lens} onDismiss={() => setRequests(null)} />
        ) : chapterEnd !== null ? (
          <ChapterEnd campaign={campaign} save={save} chapter={chapterEnd} lens={lens} onContinue={() => { setChapterEnd(null); setEndedChapter(null); }}
            codex={codexFor(campaign, chapterEnd)} onCodex={setCodex}
            where={endScene || endPainting ? null : endPlace(campaign, chapterEnd)}
            onQuest={save.pending_requests.length ? undefined : goTo}
            then={mainDone(campaign, save) ? nextStory(campaign, story) : null}
            onTradeStudy={() => void downloadStudy()} studyNote={studyNote} />
        ) : telling ? (
          <StoryView campaign={campaign} chapter={telling} scene={tellScene} reread={!!reread}
            onScene={(i) => (reread ? setReread({ ...reread, scene: i }) : setStory({ ...story, scene: i }))}
            onDone={() => {
              if (!story.read.includes(telling.id)) setStory({ read: [...story.read, telling.id], scene: 0 });
              if (reread) { setReread(null); setShowMap(true); }
            }} />
        ) : storyDue ? (
          <CampaignEnd campaign={campaign} save={save} onMap={() => setShowMap(true)} onQuest={goTo}
            onTradeStudy={() => void downloadStudy()} studyNote={studyNote} />
        ) : !puzzle ? (
          <NotYet campaign={campaign} position={position} />
        ) : lessonFor && (!lessonsRead.has(lessonFor.id) || rereading) ? (
          <article className="ws-card" aria-labelledby="ws-lesson-h" data-testid="ws-chapter-lesson">
            <Intro kicker={`${chapterWord(chapter)} · Lesson`} title={lessonFor.title} titleId="ws-lesson-h"
              mentorId={lessonFor.mentor} mentors={campaign.mentors} where={placeFor(lessonFor.id)} banner={!scene} />
            <LessonView key={lessonFor.id} id={lessonFor.id} />
            <div className="ws-nav">
              <button type="button" className="primary" data-testid="ws-lesson-continue" onClick={() => {
                const next = new Set(lessonsRead).add(lessonFor.id);
                storeLessonsRead(next);
                setLessonsRead(next);
                setRereading(false);
              }}>{rereading ? "Back to the puzzle" : `On to ${puzzle.title}`}</button>
            </div>
          </article>
        ) : (
          <article className="ws-card" aria-labelledby="ws-title">
            <Intro kicker={puzzleKicker(chapter, puzzle.id)} title={puzzle.title} titleId="ws-title" mentorId={puzzle.mentor}
              mentors={campaign.mentors} where={placeFor(puzzle.id)} banner={!scene && !titleCard} compact={loop.phase !== "brief"} />
            {reopening ? <p className="banner" role="note" data-testid="ws-reopened">Reopened by a change request. Your previous design is filled in; lock it again when it holds.</p> : null}
            {puzzle.story ? <Paragraphs text={puzzle.story} testId="ws-story" /> : null}
            <p className="ws-brief" data-testid="ws-brief"><strong>{puzzle.brief}</strong></p>
            {lessonFor ? <button type="button" className="ws-linkish ws-reread" onClick={() => setRereading(true)} data-testid="ws-reread-lesson">
              Read the lesson again: {lessonFor.title}</button> : null}
            {puzzle.requirement.length ? (
              <p className="ws-needed" data-testid="ws-needed">
                {lens === "guild" ? "The Marshal needs" : "Requirement"}: {puzzle.requirement.map((r) =>
                  `${lens === "guild" ? "sighting reach" : "detection range at Pd 0.9"} ${r.op === ">=" ? "of at least" : r.op} ${r.value} km${r.steps ? ` at the ${r.steps.join(" and ")} step${r.steps.length > 1 ? "s" : ""}` : puzzle.steps.length > 1 ? ` at every step (${puzzle.steps.join(", ")})` : ""}`).join("; ")}
                {puzzle.carry ? <>, and <Coin /> a weight within the {puzzle.carry.drake.toLowerCase()}'s {puzzle.carry.limit_kg} kg carry limit</> : null}.
              </p>
            ) : null}

            {loop.phase === "brief" && puzzle.stars_note ? (
              // the stars rule, once, before it first applies (UX item 4)
              <p className="ws-stars-note" role="note" data-testid="ws-stars-note"><strong>How stars work.</strong> {puzzle.stars_note}</p>
            ) : null}
            {loop.phase === "brief" ? (
              <button type="button" className="primary" onClick={() => dispatch({ type: "toPredict", none: puzzle.predict.kind === "none" })}
                data-testid="ws-to-predict">
                {puzzle.predict.kind === "none" ? "Start working" : "Predict"}
              </button>
            ) : null}

            {loop.phase !== "brief" && loop.phase !== "predict" && puzzle.predict.kind !== "none" ? (
              // once committed, the prediction shrinks to one line so the work sits near the top (UX item 1)
              <p className="ws-predicted" data-testid="ws-predict">
                Your prediction: <strong>{choiceLabel(loop.prediction, lens)}</strong>
                {hasReason(loop.reason) ? <>, because {reasonText(puzzle, loop.reason)}</> : null}
                {" "}<span className="ws-note">(committed: {puzzle.predict.prompt})</span>
              </p>
            ) : null}
            {loop.phase === "predict" ? (
              <fieldset className="ws-predict" data-testid="ws-predict">
                <legend>Predict before you see: {puzzle.predict.prompt}</legend>
                {(puzzle.predict.choices ?? []).map((c) => (
                  <label key={c} className="ws-choice">
                    <input type="radio" name="ws-prediction" checked={loop.prediction === c}
                      onChange={() => dispatch({ type: "predict", value: c })} data-testid={`ws-predict-${c}`} /> {choiceLabel(c, lens)}
                  </label>
                ))}
                <p className="ws-note" data-testid="ws-predict-note">Go by the story and what you have learned so far. {opensOnCommit(puzzle)}</p>
                <fieldset className="ws-reason" data-testid="ws-reason">
                  <legend>What makes you think so?</legend>
                  {(puzzle.predict.reasons ?? []).map((r) => (
                    <label key={r.id} className="ws-choice">
                      <input type="radio" name="ws-reason" checked={loop.reason.id === r.id}
                        onChange={() => dispatch({ type: "reason", id: r.id })} data-testid={`ws-reason-${r.id}`} /> {r.text}
                    </label>
                  ))}
                  <label className="ws-own-reason">
                    {puzzle.predict.reasons?.length ? "Or in your own words" : "In your own words"}
                    <input type="text" maxLength={200} value={loop.reason.text}
                      onChange={(e) => dispatch({ type: "reason", text: e.target.value })} data-testid="ws-reason-own"
                      onKeyDown={(e) => {
                        // Enter commits once a prediction and a reason are in (Chapter 1 UX item 4)
                        if (e.key === "Enter" && !e.nativeEvent.isComposing && loop.prediction !== null && hasReason(loop.reason)) {
                          e.preventDefault();
                          dispatch({ type: "commitPrediction", prompt: puzzle.predict.prompt });
                        }
                      }} />
                  </label>
                </fieldset>
                <button type="button" className="primary" disabled={loop.prediction === null || !hasReason(loop.reason)}
                  aria-describedby="ws-commit-why" onClick={() => dispatch({ type: "commitPrediction", prompt: puzzle.predict.prompt })} data-testid="ws-commit">
                  Commit prediction
                </button>
                {loop.prediction === null || !hasReason(loop.reason) ? (
                  <span id="ws-commit-why" className="ws-note" data-testid="ws-commit-why">
                    {" "}{loop.prediction === null ? "Pick a prediction" : "Pick a reason or write one"} to commit.
                  </span>
                ) : null}
              </fieldset>
            ) : null}

            {designing ? (
              <>
                <DesignControls puzzle={puzzle} candidate={loop.candidate} editable={loop.phase === "design"}
                  onSet={(id, v) => dispatch({ type: "set", id, value: v })} lens={lens} lexicon={campaign.lexicon} />
                {!puzzle.unlocked.length && chapter?.proving === puzzle.id ? <LockedChoices save={save} chapter={chapter} campaign={campaign} lens={lens} /> : null}
                {puzzle.unlocked.length ? (
                  <PreviewView p={pv.preview} busy={pv.busy} error={pv.error} lens={lens}
                    showDiurnal={puzzle.unlocked.some((u) => u.key === "site.local_hour")} />
                ) : null}
                {hasSlate ? (
                  <Workbench puzzle={puzzle} answers={loop.answers} editable={loop.phase === "design"}
                    method={puzzle.method?.kind === "page_plot"
                      ? (pagePlot.preview ? <PdPlot p={pagePlot.preview} lens={lens} />
                        : <p role="status" className="ws-note ws-loading">{pagePlot.error ?? "Drawing the curves…"}</p>) : undefined}
                    onAnswer={(id, text) => dispatch({ type: "answer", id, text })}
                    onEnter={() => { if (loop.phase === "design" && judging() !== null) void testFire(); }} scrollTo={loop.phase === "design"} scrollKey={tries}
                    beside={loop.phase === "design" && lastMiss ? <LastTry verdict={lastMiss} puzzle={puzzle} /> : null}>
                    <HintLadder puzzle={puzzle} shown={loop.hintsShown} onHint={() => dispatch({ type: "hint", max: puzzle.hint_ladder.length })}
                      canAsk={loop.phase === "design"} />
                    <button type="button" className="primary" disabled={!(loop.phase === "design" && judging() !== null)} onClick={testFire}
                      aria-describedby={fireWhy ? "ws-fire-why" : undefined} data-testid="ws-fire">
                      {loop.phase === "testfire" ? "Test-firing…" : "Test-fire"}
                    </button>
                    {fireWhy ? <span id="ws-fire-why" className="ws-note" data-testid="ws-fire-why"> {fireWhy}</span> : null}
                  </Workbench>
                ) : (
                  <>
                    <HintLadder puzzle={puzzle} shown={loop.hintsShown} onHint={() => dispatch({ type: "hint", max: puzzle.hint_ladder.length })}
                      canAsk={loop.phase === "design"} />
                    <button type="button" className="primary" disabled={!(loop.phase === "design" && judging() !== null)} onClick={testFire}
                      aria-describedby={fireWhy ? "ws-fire-why" : undefined} data-testid="ws-fire">
                      {loop.phase === "testfire" ? "Test-firing…" : "Test-fire"}
                    </button>
                    {fireWhy ? <span id="ws-fire-why" className="ws-note" data-testid="ws-fire-why"> {fireWhy}</span> : null}
                  </>
                )}
              </>
            ) : null}

            {loop.error ? <p className="banner error" role="alert">{loop.error}</p> : null}

            {verdict && ["debrief", "locking", "done"].includes(loop.phase) ? (
              <>
                <Debrief verdict={verdict} puzzle={puzzle} lens={lens}
                  proving={!!campaign?.chapters.some((c) => c.proving === puzzle.id)} />
                {/* an estimate's steps are its answer (2.2 divides the fog reach by the clear one), so the breakdown
                    waits, like the answer, until the estimate holds */}
                {puzzle.steps.length > 1 && (verdict.passed || !puzzle.answer.length)
                  ? <StepWhy save={save} puzzle={puzzle} candidate={loop.candidate} lens={lens} /> : null}
              </>
            ) : null}

            {loop.phase === "debrief" && verdict && !verdict.passed ? (
              <div className="ws-nav">
                <button type="button" className="primary" data-testid="ws-revise"
                  onClick={() => { setLastMiss(verdict); setTries((n) => n + 1); dispatch({ type: "revise" }); }}>
                  Try again
                </button>
                {!loop.workingShown && verdict.answers.some((a) => !a.passed) ? (
                  <>
                    <button type="button" onClick={showWorking} data-testid="ws-show-working">Show me the working</button>
                    <span className="ws-note">{puzzle.learning ? "Seeing the working is free in this chapter."
                      : "Seeing the working uses every hint, so it costs the no-hints star."}</span>
                  </>
                ) : null}
              </div>
            ) : null}

            {(loop.phase === "debrief" || loop.phase === "locking") && verdict?.passed ? (
              <div className="ws-lock">
                <button type="button" className="primary" disabled={loop.phase === "locking"} onClick={doLock} data-testid="ws-lock">
                  {loop.phase === "locking" ? "Locking…" : "Lock it in and go on"}
                </button>
              </div>
            ) : null}
          </article>
        )}
        </div>
      </main>
    </div>
  );
}

/** The work for an estimate: the material it needs (the equation in use, the slice rows that matter) beside the
 * slate (answer boxes, calculator, hints, test-fire). Everything else is under "Other reference" (UX item 1). */
function Workbench(props: {
  puzzle: Puzzle; answers: Record<string, string>; editable: boolean; onAnswer: (id: string, text: string) => void;
  scrollTo: boolean; children: ReactNode;
  /** Enter in an answer box: test-fire, when every answer is in (Chapter 1 UX item 4) */
  onEnter?: () => void;
  /** what to work from when the method is a page plot (rendered by the caller, which has the preview) */
  method?: ReactNode;
  /** scrolls the work back into view when it changes (Try again) */
  scrollKey?: number;
  /** shown at the top of the slate: the last try's feedback and working (UX item 4) */
  beside?: ReactNode;
}) {
  const { puzzle } = props;
  const [expr, setExpr] = useState("");
  const ref = useRef<HTMLDivElement>(null);
  const scrolled = useRef<number | null>(null);
  useEffect(() => {
    // on entering the design (and again after Try again), bring the work to the top of the screen, so the learner
    // need not scroll to it
    const key = props.scrollKey ?? 0;
    if (props.scrollTo && scrolled.current !== key && ref.current) {
      scrolled.current = key;
      ref.current.scrollIntoView({ block: "start" });
    }
  }, [props.scrollTo, props.scrollKey]);
  let result: string;
  try {
    result = expr.trim() ? String(Number(calc(expr).toPrecision(6))) : "";
  } catch (e) {
    result = (e as Error).message;
  }
  const enter = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter" && !e.nativeEvent.isComposing && props.onEnter) { e.preventDefault(); props.onEnter(); }
  };
  const percent = puzzle.answer.some((a) => a.metric === "band_emission_fraction");
  const bands = puzzle.answer.filter((a) => a.metric === "band_emission_fraction")
    .map((a) => [Number(a.args.lambda_min_um), Number(a.args.lambda_max_um)] as [number, number]);
  const cards = puzzle.equations.filter((eq) => eq.support.includes("card"));
  const inUse = cards.filter((eq) => eq.in_use);
  const other = cards.filter((eq) => !eq.in_use);
  const sliceTemp = puzzle.method?.kind === "slice_table" ? puzzle.method.args.temperature_k : null;
  return (
    <>
      <div className="ws-work" ref={ref} data-testid="ws-work">
        <div className="ws-work-material" data-testid="ws-work-material">
          {inUse.map((eq) => <EquationCardView key={eq.id} eq={eq} />)}
          {props.method ?? (puzzle.method ? <MethodView method={puzzle.method} bands={bands} /> : null)}
        </div>
        <section className="ws-slate ws-slate-framed" aria-labelledby="ws-slate-h">
          <div className="ws-board" data-testid="ws-board">
          <h3 id="ws-slate-h">The guild's slate</h3>
          {puzzle.answer.map((a) => a.kind === "interval" ? (
            <fieldset key={a.id} className="ws-answer ws-interval" disabled={!props.editable}>
              <legend>{a.prompt} (within {a.tolerance.abs ?? 0} {a.unit ?? ""} of the exact answer; at most 3 h wide)</legend>
              <label>From <input type="text" inputMode="decimal" value={props.answers[`${a.id}:lo`] ?? ""}
                onChange={(e) => props.onAnswer(`${a.id}:lo`, e.target.value)} onKeyDown={enter} data-testid={`ws-answer-${a.id}-lo`} /> h</label>
              <label>to <input type="text" inputMode="decimal" value={props.answers[`${a.id}:hi`] ?? ""}
                onChange={(e) => props.onAnswer(`${a.id}:hi`, e.target.value)} onKeyDown={enter} data-testid={`ws-answer-${a.id}-hi`} /> h</label>
              <span className="ws-note">Hours of the day, 0 to 24 (6.5 is 06:30).</span>
            </fieldset>
          ) : (
            <label key={a.id} className="ws-answer">
              <span>{a.prompt}{a.tolerance.rel ? ` (within ${a.tolerance.rel * 100}%)` : ""}</span>
              <span className="ws-input">
                <input type="text" inputMode="decimal" value={props.answers[a.id] ?? ""} disabled={!props.editable}
                  onChange={(e) => props.onAnswer(a.id, e.target.value)} onKeyDown={enter} data-testid={`ws-answer-${a.id}`}
                  aria-describedby={a.metric === "band_emission_fraction" ? "ws-unit" : a.metric === "range_pd90_ratio" ? "ws-ratio-unit" : undefined} /> {a.metric === "band_emission_fraction" ? "%" : a.unit ?? ""}
              </span>
            </label>
          ))}
          {percent ? <span id="ws-unit" className="ws-note">Enter shares in percent.</span> : null}
          {puzzle.answer.some((a) => a.metric === "range_pd90_ratio") ? (
            // a ratio of two reaches: say plainly that it is a bare number, and what it means
            <span id="ws-ratio-unit" className="ws-note" data-testid="ws-ratio-unit">A plain number with no units: one reach in km divided
              by the other, as written above. 0.5 would mean half the reach is left.</span>
          ) : null}
          </div>
          {props.beside}
          {puzzle.answer.some((a) => a.kind !== "interval") ? (
            <>
              <label className="ws-calc">
                Calculator <input type="text" value={expr} onChange={(e) => setExpr(e.target.value)} placeholder="e.g. 1.20 + 0.23"
                  data-testid="ws-calc" />
                <output data-testid="ws-calc-out">{result}</output>
              </label>
              <p className="ws-note">Constants: pi, e, h, c, k, sigma (SI); functions exp, ln, log10, sqrt, abs; powers with ^.</p>
            </>
          ) : null}
          {props.children}
        </section>
      </div>
      {other.length || sliceTemp !== null ? (
        <details className="ws-other" data-testid="ws-other-reference">
          <summary>Other reference</summary>
          {other.map((eq) => <EquationCardView key={eq.id} eq={eq} />)}
          {sliceTemp !== null ? <SpectrumPlot id="slate" temperatures={[sliceTemp]} explore={false} table={false} peaks /> : null}
        </details>
      ) : null}
    </>
  );
}

/** The chapter map (UX item 7): every chapter and its puzzles, where you are, and what unlocks a locked chapter. */
function ChapterMap({ campaign, save, position, inPrologue, onPrologue, onClose, onRecap, codex, onCodex, onTravel, backLabel, story, telling, onStory }: {
  campaign: Campaign; save: SaveGame; position: string | null; inPrologue: boolean; onPrologue: () => void; onClose: () => void;
  onRecap: (pid: string) => void; codex: { id: string; name: string }[]; onCodex: (id: string) => void;
  /** go to a side quest by its number, or with null back to the main campaign */
  onTravel: (quest: number | null) => void;
  backLabel: string;
  /** Chapters 5 to 7: how far they are read, the one being told now, and opening one */
  story: StoryProgress; telling: string | null; onStory: (id: string) => void;
}) {
  const done = new Set(save.ledger.map((e) => e.puzzle));
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => { ref.current?.focus(); }, []);
  const chapters = mainChapters(campaign).sort((a, b) => a.number - b.number);
  const quests = sideQuests(campaign);
  const listed = [...chapters, ...quests];
  const isOpen = (n: number) => {
    const quest = quests.find((q) => q.number === n);
    if (quest) return questOpen(quest, save);
    const tale = campaign.story_chapters.find((s) => s.number === n);
    if (tale) return storyOpen(campaign, save, story, tale.id);
    const i = chapters.findIndex((c) => c.number === n);
    const c = chapters[i];
    const prev = chapters[i - 1];
    return !!c && (c.prologue || c.number <= 1 || (prev !== undefined && done.has(prev.proving)));
  };
  // the painted map (art M1): picking a place marks its chapters in the list and brings the first into view
  const [place, setPlace] = useState<PlaceId | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const inPlace = new Set(PLACES.find((p) => p.id === place)?.chapters ?? []);
  const pick = (id: PlaceId) => {
    setPlace(id);
    const first = PLACES.find((p) => p.id === id)?.chapters[0];
    const li = listRef.current?.querySelector(`[data-chapter="${first}"]`);
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    li?.scrollIntoView?.({ block: "nearest", behavior: still ? "auto" : "smooth" });
  };
  const here = inPrologue ? 0 : campaign.story_chapters.find((s) => s.id === telling)?.number ?? listed.find((c) => c.puzzles.some((p) => p.id === position))?.number ?? null;
  const puzzleList = (c: Campaign["chapters"][number], open: boolean) => (
    <ol className="ws-map-puzzles">
      {c.puzzles.map((p) => {
        const state = done.has(p.id) ? "locked in" : p.id === position ? "you are here" : open ? "ahead" : "";
        const entry = done.has(p.id) ? liveEntry(save, p.id) : null;
        const stars = entry?.result?.stars?.insight ?? 0;
        return (
          <li key={p.id} className={p.id === position ? "ws-map-here" : undefined} aria-current={p.id === position ? "step" : undefined}
            data-testid={`ws-map-${p.id}`}>
            {p.title}{state ? <span className="ws-note"> · {state}</span> : null}
            {entry ? (
              <>
                {" "}<span className="ws-map-stars" data-testid={`ws-map-stars-${p.id}`}>
                  <span aria-hidden="true">{"★".repeat(stars)}{"☆".repeat(3 - stars)}</span>
                  <span className="ws-sr">{stars} of 3 stars</span></span>
                {" "}<button type="button" className="ws-linkish ws-map-recap" onClick={() => onRecap(p.id)}
                  data-testid={`ws-map-recap-${p.id}`}>Look back<span className="ws-sr"> at {p.title}</span></button>
              </>
            ) : null}
          </li>
        );
      })}
    </ol>
  );
  return (
    <article className="ws-card ws-map" aria-labelledby="ws-map-h" data-testid="ws-map">
      <h2 id="ws-map-h" tabIndex={-1} ref={ref}>Chapter map</h2>
      <WorldMap open={isOpen} here={here} selected={place} onSelect={pick} />
      <div ref={listRef}>
      <ol className="ws-map-chapters">
        {chapters.map((c, i) => {
          const prev = chapters[i - 1];
          const open = isOpen(c.number);
          const provingTitle = prev?.puzzles.find((p) => p.id === prev.proving)?.title ?? "its Proving";
          return (
            <li key={c.id} className={`${open ? "ws-map-open" : "ws-map-locked"}${inPlace.has(c.number) ? " ws-map-sel" : ""}`}
              data-chapter={c.number} data-testid={`ws-map-ch${c.number}`}>
              <h3>{c.prologue ? `Prologue: ${c.title}` : `Chapter ${c.number}: ${c.title}`}{open ? null : <span className="ws-note"> (locked)</span>}
                {!c.prologue && done.has(c.proving) ? <> <ProvingMedal size="mark" label="Proving passed" /></> : null}</h3>
              <p className="ws-note">{c.beat}</p>
              {titleCardFor(c.number) ? <TitleCardImg card={titleCardFor(c.number)!} className="ws-map-chapter-art"
                sizes="(max-width: 600px) 92vw, 480px" /> : null}
              {!open && prev ? (
                <p className="ws-map-unlock" data-testid={`ws-map-unlock-${c.number}`}>
                  Unlocks when you lock <strong>{provingTitle}</strong>, the Proving at the end of Chapter {prev.number}.</p>
              ) : null}
              {c.prologue ? (
                <button type="button" onClick={onPrologue} data-testid="ws-map-prologue">{inPrologue ? "Back to the Prologue" : "Open the Prologue"}</button>
              ) : puzzleList(c, open)}
            </li>
          );
        })}
        {campaign.story_chapters.map((s, i) => {
          const open = isOpen(s.number);
          const read = story.read.includes(s.id);
          const last = chapters[chapters.length - 1];
          const before = campaign.story_chapters[i - 1];
          return (
            <li key={s.id} className={`${open ? "ws-map-open" : "ws-map-locked"}${inPlace.has(s.number) ? " ws-map-sel" : ""}`}
              data-chapter={s.number} data-testid={`ws-map-ch${s.number}`} aria-current={telling === s.id ? "step" : undefined}>
              <h3>Chapter {s.number}: {s.title}{open ? null : <span className="ws-note"> (locked)</span>}</h3>
              <p className="ws-note">{s.beat} A chapter to read, with nothing to solve.</p>
              {!open ? (
                <p className="ws-map-unlock" data-testid={`ws-map-unlock-${s.number}`}>{before ? <>Opens when you have read Chapter {before.number}.</>
                  : <>Unlocks when you lock <strong>{last.puzzles.find((p) => p.id === last.proving)?.title}</strong>, the Proving at the end of Chapter {last.number}.</>}</p>
              ) : (
                <button type="button" onClick={() => onStory(s.id)} data-testid={`ws-map-story-${s.number}`}>
                  {read ? "Read it again" : "Read it"}<span className="ws-sr">: {s.title}</span></button>
              )}
            </li>
          );
        })}
      </ol>
      {quests.length ? (
        <section className="ws-map-quests" aria-labelledby="ws-map-quests-h" data-testid="ws-map-quests">
          <h3 id="ws-map-quests-h">Side quests</h3>
          <p className="ws-note">Optional work for the guild. Each has a glass of its own, so nothing you lock there changes your main design.</p>
          <ul className="ws-map-chapters">{quests.map((q) => {
            const open = isOpen(q.number);
            const opener = chapters.find((c) => c.proving === q.quest_after);
            const inIt = here === q.number;
            const left = nextPuzzle(campaign, save, q);
            return (
              <li key={q.id} className={`${open ? "ws-map-open" : "ws-map-locked"}${inPlace.has(q.number) ? " ws-map-sel" : ""}`}
                data-chapter={q.number} data-testid={`ws-map-${q.id}`}>
                <h4>{q.title}{open ? null : <span className="ws-note"> (locked)</span>}
                  {done.has(q.proving) ? <> <ProvingMedal size="mark" label="Proving passed" /></> : null}</h4>
                <p className="ws-note">{q.beat}</p>
                {!open && opener ? (
                  <p className="ws-map-unlock" data-testid={`ws-map-unlock-${q.id}`}>
                    Unlocks when you lock <strong>{opener.puzzles.find((p) => p.id === opener.proving)?.title}</strong>, the Proving at the end of Chapter {opener.number}.</p>
                ) : null}
                {puzzleList(q, open)}
                {open && left && !inIt ? (
                  <button type="button" disabled={!!save.pending_requests.length} aria-describedby={save.pending_requests.length ? `ws-why-${q.id}` : undefined}
                    onClick={() => onTravel(q.number)} data-testid={`ws-map-go-${q.id}`}>
                    {q.puzzles.some((p) => done.has(p.id)) ? "Continue the side quest" : "Start the side quest"}</button>
                ) : null}
                {open && left && !inIt && save.pending_requests.length ? (
                  <span id={`ws-why-${q.id}`} className="ws-note"> Answer the open change request first.</span>
                ) : null}
              </li>
            );
          })}</ul>
          {quests.some((q) => q.number === here) ? (
            <button type="button" onClick={() => onTravel(null)} data-testid="ws-map-leave-quest">Back to the main campaign</button>
          ) : null}
        </section>
      ) : null}
      </div>
      {codex.length ? (
        <section className="ws-map-codex" aria-labelledby="ws-map-codex-h" data-testid="ws-map-codex">
          <h3 id="ws-map-codex-h">The codex</h3>
          <ul>{codex.map((c) => <li key={c.id}><button type="button" className="ws-linkish" onClick={() => onCodex(c.id)}
            data-testid={`ws-map-codex-${c.id}`}>{c.name}</button></li>)}</ul>
        </section>
      ) : null}
      <button type="button" className="primary" onClick={onClose} data-testid="ws-map-close">{backLabel}</button>
    </article>
  );
}

/** Start over, asked first (UX item 7): what is lost, a download first, or cancel. */
/** What the prediction is keeping back, named for this puzzle (it was "the table" everywhere, which 1.3 has none of). */
/** Where a chapter's end is set, for the map strip on a chapter with no painted end scene: where its Proving flew. */
function endPlace(campaign: Campaign, number: number) {
  const ch = campaign.chapters.find((c) => c.number === number);
  return ch && !ch.prologue ? placeFor(ch.proving) : null;
}

/** The line over a puzzle's title: its chapter and its place in it ("Chapter 2 · Puzzle 1 of 3", or the Proving). */
function puzzleKicker(chapter: Campaign["chapters"][number], pid: string): string {
  if (pid === chapter.proving) return `${chapterWord(chapter)} · The Proving`;
  const c = puzzleCount(chapter, pid);
  return c ? `${chapterWord(chapter)} · Puzzle ${c.n} of ${c.of}` : chapterWord(chapter);
}

/** A puzzle's number among its chapter's puzzles, the Proving left out (null for the Proving or an unknown id). The
    header and the brief's kicker both count this way, so they never disagree. */
function puzzleCount(chapter: Campaign["chapters"][number], pid: string | null): { n: number; of: number } | null {
  const plain = chapter.puzzles.filter((p) => p.id !== chapter.proving);
  const i = plain.findIndex((p) => p.id === pid);
  return i < 0 ? null : { n: i + 1, of: plain.length };
}

function opensOnCommit(p: Puzzle): string {
  const m = p.method?.kind;
  if (m === "slice_table") return "The table opens once you commit.";
  if (m === "spectrum_plot" || m === "page_plot") return "The plot opens once you commit.";
  if (p.unlocked.length) return "The controls and their plots open once you commit.";
  return "The rest opens once you commit.";
}

function StartOver({ save, onDownload, onCancel, onConfirm }: {
  save: SaveGame; onDownload: () => void; onCancel: () => void; onConfirm: () => void;
}) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => { ref.current?.focus(); }, []);
  const n = save.ledger.length;
  const draft = save.position.draft;
  return (
    <article className="ws-card ws-confirm" role="alertdialog" aria-labelledby="ws-confirm-h" aria-describedby="ws-confirm-what"
      data-testid="ws-confirm-restart">
      <h2 id="ws-confirm-h" tabIndex={-1} ref={ref}>Start over?</h2>
      <div id="ws-confirm-what">
        <p>This clears, in this browser:</p>
        <ul>
          <li data-testid="ws-confirm-ledger">{n === 0 ? "nothing locked in yet" : `${n} locked-in puzzle${n === 1 ? "" : "s"} and their stars`}</li>
          <li>{draft ? "your work on the puzzle in progress (prediction, answers and hints)" : "your place in the chapters"}</li>
          {save.pending_requests.length ? <li>{save.pending_requests.length} open change request(s)</li> : null}
        </ul>
        <p>Your Prologue progress stays. This cannot be undone unless you have a downloaded save.</p>
      </div>
      <div className="ws-nav">
        <button type="button" onClick={onDownload} data-testid="ws-confirm-download">Download save first</button>
        <button type="button" className="danger" onClick={onConfirm} data-testid="ws-confirm-yes">Start over</button>
        <button type="button" onClick={onCancel} data-testid="ws-confirm-cancel">Cancel</button>
      </div>
    </article>
  );
}

/** No puzzle on the page: it is being fetched, or (while content is authored) its targets are not frozen yet. */
function NotYet({ campaign, position }: { campaign: Campaign; position: string | null }) {
  const next = campaign.chapters.flatMap((c) => c.puzzles).find((p) => p.id === position);
  if (next?.gradeable) return <p role="status" className="ws-loading" data-testid="ws-puzzle-loading">Opening {next.title}…</p>;
  return (
    <article className="ws-card" data-testid="ws-not-yet">
      <h2>{next ? `Next: ${next.title}` : "There is nothing to do here yet"}</h2>
      <p>{next ? "This puzzle's targets are still being set, so it cannot be graded yet." : "Open the chapter map to choose where to go."}{" "}
        Your progress is saved in this browser.</p>
    </article>
  );
}
