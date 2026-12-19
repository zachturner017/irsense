// A painted scene strip above the puzzle card: the region the chapter is set in (art brief, section 3), and in
// Chapter 1 the copper drake on the ledge. It is the eye view only, so it is decoration (empty alt) and never
// carries a simulator result; the heat-glass view (HeatGlass.tsx) is drawn by the game from a mask instead.

import { useEffect, useRef, useState } from "react";
import type { RefObject } from "react";

/** Which painted backdrop each chapter uses. Chapters without art show none. */
const CHAPTER_BACKDROP: Record<number, string> = { 0: "aerie-dusk", 1: "aerie-dusk" };
/** Which drake stands in each chapter's scene: Chapter 1 is about the copper drake, so it perches on the ledge. */
const CHAPTER_SUBJECT: Record<number, Subject> = { 1: "perched" };

/** Chapter title cards (art C1): a text-free painting that opens the chapter; the game sets the title over it. */
const CHAPTER_TITLE_CARD: Record<number, string> = { 1: "title-heat-of-wyrms" };

export type Subject = "perched" | "wings-raised";

const ART = "wyrmsight/art";

/** The cut-out drake poses (art D1 and the wings-raised candidate for D6), WebP with alpha, two widths for srcset. */
const DRAKE: Record<Subject, { file: string; widths: [number, number]; ratio: number }> = {
  perched: { file: "copper-drake-perched", widths: [480, 960], ratio: 1289 / 591 },
  "wings-raised": { file: "copper-drake-wings-raised", widths: [600, 1200], ratio: 1171 / 885 },
};

export function titleCardFor(chapter: number | null | undefined): string | null {
  return chapter === null || chapter === undefined ? null : CHAPTER_TITLE_CARD[chapter] ?? null;
}

/** The title card painting alone (no title), for the chapter map; decoration, so an empty alt. */
export function TitleCardImg(props: { card: string; className: string; sizes: string }) {
  const [ref, loaded, onLoad] = useLoaded();
  return (
    <img ref={ref} onLoad={onLoad} data-loaded={loaded} className={props.className} src={`${ART}/title/${props.card}-840.webp`}
      srcSet={`${ART}/title/${props.card}-840.webp 840w, ${ART}/title/${props.card}-1680.webp 1680w`} sizes={props.sizes}
      width={1680} height={688} alt="" decoding="async" />
  );
}

/** The chapter's opener (art C1): the title card painting with the chapter's number and name set by the game on a
 * dark band, so the words keep their contrast over a busy painting. Shown in place of the scene strip on the
 * chapter's first brief. The painting is decoration; the words are real text. */
export function TitleCard(props: { card: string; number: number; title: string }) {
  return (
    <figure className="ws-titlecard" data-testid="ws-title-card" data-card={props.card}>
      <TitleCardImg card={props.card} className="ws-titlecard-art" sizes="(max-width: 1100px) 100vw, 1060px" />
      <figcaption className="ws-titlecard-band">
        <span className="ws-titlecard-kicker">Chapter {props.number}</span>
        <span className="ws-titlecard-title">{props.title}</span>
      </figcaption>
    </figure>
  );
}

export function backdropFor(chapter: number | null | undefined): string | null {
  return chapter === null || chapter === undefined ? null : CHAPTER_BACKDROP[chapter] ?? null;
}

export function subjectFor(chapter: number | null | undefined): Subject | null {
  return chapter === null || chapter === undefined ? null : CHAPTER_SUBJECT[chapter] ?? null;
}

/** Marks an image loaded (also when it came from the cache before React saw it), so CSS can fade it in rather than
 * letting it pop in part-drawn. */
export function useLoaded(): [RefObject<HTMLImageElement | null>, boolean, () => void] {
  const ref = useRef<HTMLImageElement>(null);
  const [loaded, setLoaded] = useState(false);
  useEffect(() => { if (ref.current?.complete && ref.current.naturalWidth > 0) setLoaded(true); }, []);
  return [ref, loaded, () => setLoaded(true)];
}

export function DrakeImg(props: { subject: Subject; className: string; sizes: string }) {
  const d = DRAKE[props.subject];
  const [s, l] = d.widths;
  const [ref, loaded, onLoad] = useLoaded();
  return (
    <img ref={ref} onLoad={onLoad} data-loaded={loaded} className={props.className} src={`${ART}/drake/${d.file}-${l}.webp`}
      srcSet={`${ART}/drake/${d.file}-${s}.webp ${s}w, ${ART}/drake/${d.file}-${l}.webp ${l}w`} sizes={props.sizes}
      width={l} height={Math.round(l / d.ratio)} alt="" decoding="async" data-testid={`ws-drake-${props.subject}`} />
  );
}

/** B1 the Aerie at dusk: the painting plus a violet sky wash, since the painted sky runs grey to tan; a drake on top. */
export function Backdrop(props: { scene: string; subject?: Subject | null; hero?: boolean; compact?: boolean }) {
  const { scene, subject, hero, compact } = props;
  const [ref, loaded, onLoad] = useLoaded();
  return (
    <figure className={`ws-backdrop ws-backdrop-${scene}${hero ? " ws-backdrop-hero" : ""}${compact ? " ws-backdrop-compact" : ""}`} aria-hidden="true"
      data-testid="ws-backdrop" data-compact={compact ? "true" : "false"} data-scene={scene} data-subject={subject ?? ""}>
      <img ref={ref} onLoad={onLoad} data-loaded={loaded} className="ws-backdrop-art" src={`${ART}/backdrop/${scene}-1680.webp`} srcSet={`${ART}/backdrop/${scene}-840.webp 840w, ${ART}/backdrop/${scene}-1680.webp 1680w`}
        sizes="(max-width: 1100px) 100vw, 1060px" width={1680} height={720} alt="" decoding="async" />
      <span className="ws-backdrop-sky" />
      {subject ? <DrakeImg subject={subject} className={`ws-backdrop-drake ws-drake-${subject}`}
        sizes={subject === "perched" ? "(max-width: 600px) 60vw, 380px" : "(max-width: 600px) 70vw, 460px"} /> : null}
    </figure>
  );
}
