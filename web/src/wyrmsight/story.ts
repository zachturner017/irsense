// Chapters 5 to 7, told as story after the last Proving (PLAN.md, "Chapters 5 to 7 as story chapters"). Pure functions
// (unit-tested in story.test.ts): when the campaign's puzzles are done, which story chapter comes next, and the reader's
// progress. The progress sits beside the save, as the lessons read do: a story chapter is not a decision.
import type { Campaign, SaveGame, StoryChapter } from "./api";

export interface StoryProgress {
  /** ids of the story chapters read to their end */
  read: string[];
  /** the scene reached in the chapter being read */
  scene: number;
}

export const NO_STORY: StoryProgress = { read: [], scene: 0 };

/** Every puzzle of the main campaign is locked and no change request is open: the story can go on. */
export const mainDone = (campaign: Campaign, save: SaveGame): boolean => {
  const locked = new Set(save.ledger.map((e) => e.puzzle));
  return !save.pending_requests.length
    && campaign.chapters.every((c) => c.prologue || !!c.quest_after || c.puzzles.every((p) => !p.graded || locked.has(p.id)));
}

/** The next story chapter to read, or null when all are read. */
export const nextStory = (campaign: Campaign, p: StoryProgress): StoryChapter | null =>
  campaign.story_chapters.find((c) => !p.read.includes(c.id)) ?? null;

/** A story chapter opens once the puzzles are done and the story chapters before it are read. */
export function storyOpen(campaign: Campaign, save: SaveGame, p: StoryProgress, id: string): boolean {
  if (!mainDone(campaign, save)) return false;
  const i = campaign.story_chapters.findIndex((c) => c.id === id);
  return i >= 0 && campaign.story_chapters.slice(0, i).every((c) => p.read.includes(c.id));
}

/** Browser storage back into progress; anything unreadable starts the story again. */
export function parseStory(raw: string | null): StoryProgress {
  try {
    const v = JSON.parse(raw ?? "null") as Partial<StoryProgress> | null;
    return {
      read: Array.isArray(v?.read) ? v.read.filter((x): x is string => typeof x === "string") : [],
      scene: Number.isInteger(v?.scene) && (v!.scene as number) >= 0 ? (v!.scene as number) : 0,
    };
  } catch {
    return { ...NO_STORY };
  }
}

const STORY_KEY = "wyrmsight.story.v1";

/** How far the story chapters are read, beside the save like the lessons (story.ts). */
export function loadStory(): StoryProgress {
  try {
    return parseStory(localStorage.getItem(STORY_KEY));
  } catch {
    return parseStory(null);
  }
}

export function storeStory(p: StoryProgress): void {
  try {
    localStorage.setItem(STORY_KEY, JSON.stringify(p));
  } catch {
    /* ignore */
  }
}
