// A painted scene strip above the puzzle card: the region the chapter is set in (art brief, section 3), and in
// Chapter 1 the copper drake on the ledge. It is the eye view only, so it is decoration (empty alt) and never
// carries a simulator result; the heat-glass view (HeatGlass.tsx) is drawn by the game from a mask instead.

import { useEffect, useRef, useState } from "react";
import type { RefObject } from "react";

/** Which painted backdrop each chapter uses. Chapters without art show none. */
const CHAPTER_BACKDROP: Record<number, string> = { 0: "aerie-dusk", 1: "aerie-dusk" };
/** Screens painted with their own place, ahead of their chapter's backdrop: Chapter 2 travels to the coast and the north
 * (art B2 the Steaming South, B3 the Frostmarch, B5 the high patrol over the Steaming South's haze), and Valley Fog and
 * its lesson show art B4, the valley under the Aerie with the fog layer over it. Chapter 3 is cut at the Lensgrinder's
 * bench (art B6, the workshop) and flown over the coast at patrol height (B5) and in both skies; Chapter 4's lessons are
 * taught at the Alchemist's crystal-works (art B8). A screen not listed
 * shows its chapter's backdrop, or, with none, the world-map strip in its card head. Keys are lesson, puzzle and
 * change-request ids. */
const SCREEN_BACKDROP: Record<string, string> = {
  "ch2-l1-thirsty-air": "steaming-south",
  "ch2-p1-thirsty": "steaming-south",
  "ch2-l2-fog": "valley-fog",
  "ch2-p2-fog": "valley-fog",
  // 2.3 Climb Above It: the high patrol (art B5), the coast's fortress bridge over the warm haze with clear sky above
  "ch2-l3-path": "high-patrol",
  "ch2-p3-climb": "high-patrol",
  // the Second Proving flies both skies: the Frostmarch on the left fades into the Steaming South on the right
  "ch2-proving": "both-skies",
  "cr-steaming-south": "steaming-south",
  // the night-raids letter reaches the Aerie as the light goes (art B1, the Aerie at dusk)
  "cr-night-raids": "aerie-dusk",
  // Chapter 3: the lessons and 3.1 at the Lensgrinder's workshop (art B6); the lens and focal-length puzzles fly the glass
  // over the Steaming South sector from the patrol height locked in 2.3 (B5); the Third Proving flies both skies
  "ch3-l1-blur": "workshop",
  "ch3-p1-blur": "workshop",
  "ch3-l2-weight": "workshop",
  "ch3-l3-view": "workshop",
  "ch3-p2-aperture": "high-patrol",
  "ch3-p3-focal": "high-patrol",
  "ch3-proving": "both-skies",
  // Chapter 4: the lessons at the Alchemist's crystal-works (art B8); the patrol puzzles and the Ember wyrm fly the
  // Steaming South sector at patrol height (B5) and the Fourth Proving both skies; 4.1 (the Steaming South's noon sky)
  // and the scout glass (the Aerie's near sky) are set elsewhere, so they keep the map strip
  "ch4-l1-cup": "crystal-works",
  "ch4-l2-kinds": "crystal-works",
  "ch4-l3-cold": "crystal-works",
  "ch4-l4-readout": "crystal-works",
  "ch4-l5-breath": "crystal-works",
  "ch4-p3-cold": "high-patrol",
  "ch4-p4-readout": "high-patrol",
  "ch4-p5-ember": "high-patrol",
  "ch4-proving": "both-skies",
};
/** Which drake stands in each chapter's scene: Chapter 1 is about the copper drake, so it perches on the ledge; in Chapters 2
 * and 3 the riders are out on patrol, so it flies across the sky of the place (art D2), always in clear air above any haze
 * or fog. Indoor scenes (the Lensgrinder's workshop, the Alchemist's crystal-works) have no drake. */
const CHAPTER_SUBJECT: Record<number, Subject> = { 1: "perched", 2: "flying", 3: "flying", 4: "flying" };
const INDOOR_SCENES = new Set(["workshop", "crystal-works"]);

/** Chapter title cards (art C1-C3): a text-free painting that opens the chapter; the game sets the title over it. C2 shows
 * the Steaming South's wet air drinking the distance: the near drake sharp, the far ones fading into the haze. C3 is the
 * Lensgrinder at his bench holding up the first darkglass, opaque black with only a reflection (germanium, not glass). */
const CHAPTER_TITLE_CARD: Record<number, string> = { 1: "title-heat-of-wyrms", 2: "title-thirsty-sky", 3: "title-darkglass" };

/** Chapter-end paintings (art E2 on): one finished painting, rider and drake in it, over the chapter's last card. A chapter
 * not listed ends on its painted scene (Chapter 1) or, with none, on the world-map strip. E2 is the Second Proving's
 * flight: the Marshal on the copper drake with the instrument behind the saddle, high in clear air over the peaks. E3 is
 * the Third Proving's: the drake flying past a mountain fortress city. */
const CHAPTER_END_PAINTING: Record<number, string> = { 2: "both-skies-end", 3: "darkglass-end" };

export type Subject = "perched" | "wings-raised" | "flying";

const ART = "wyrmsight/art";

/** The cut-out drake poses (art D1 and the wings-raised candidate for D6), WebP with alpha, two widths for srcset. */
const DRAKE: Record<Subject, { file: string; widths: [number, number]; ratio: number }> = {
  perched: { file: "copper-drake-perched", widths: [480, 960], ratio: 1289 / 591 },
  "wings-raised": { file: "copper-drake-wings-raised", widths: [600, 1200], ratio: 1171 / 885 },
  flying: { file: "copper-drake-flying", widths: [600, 1200], ratio: 1344 / 734 },
};

export function titleCardFor(chapter: number | null | undefined): string | null {
  return chapter === null || chapter === undefined ? null : CHAPTER_TITLE_CARD[chapter] ?? null;
}

export function endPaintingFor(chapter: number | null | undefined): string | null {
  return chapter === null || chapter === undefined ? null : CHAPTER_END_PAINTING[chapter] ?? null;
}

/** A chapter's end painting, over its closing card; decoration, so an empty alt. */
export function EndPainting({ painting }: { painting: string }) {
  const [ref, loaded, onLoad] = useLoaded();
  return (
    <figure className="ws-endpainting" aria-hidden="true" data-testid="ws-end-painting" data-painting={painting}>
      <img ref={ref} onLoad={onLoad} data-loaded={loaded} src={`${ART}/end/${painting}-1680.webp`}
        srcSet={`${ART}/end/${painting}-840.webp 840w, ${ART}/end/${painting}-1680.webp 1680w`}
        sizes="(max-width: 600px) 135vw, (max-width: 1100px) 100vw, 1060px" width={1680} height={720} alt="" decoding="async" />
    </figure>
  );
}

/** The title card painting alone (no title), for the chapter map; decoration, so an empty alt. */
export function TitleCardImg(props: { card: string; className: string; sizes: string }) {
  const [ref, loaded, onLoad] = useLoaded();
  return (
    <img ref={ref} onLoad={onLoad} data-loaded={loaded} data-card={props.card} className={props.className} src={`${ART}/title/${props.card}-840.webp`}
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

/** The painted place of one screen (a lesson, puzzle or change request), if it has its own; else null. */
export function screenBackdropFor(id: string | null | undefined): string | null {
  return id ? SCREEN_BACKDROP[id] ?? null : null;
}

/** The drake in a chapter's scene; none indoors, so pass the scene where one is known. */
export function subjectFor(chapter: number | null | undefined, scene?: string | null): Subject | null {
  if (chapter === null || chapter === undefined || (scene && INDOOR_SCENES.has(scene))) return null;
  return CHAPTER_SUBJECT[chapter] ?? null;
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

/** Valley Fog's two skies, named as the puzzle's steps: "clear" shows the valley sharp, "fog" sinks the valley floor (the
 * village, the river, the drake's hunting ground) under the 200 m layer while the peaks stand clear, and "rolling" starts
 * clear and lets the fog roll in once, so the player sees the same place go from sharp to hidden. */
export type Sky = "clear" | "fog" | "rolling";

/** Valley Fog's painting is the clear valley (the base art) with a separate fog layer laid over it. */
const FOG_LAYER: Record<string, string> = { "valley-fog": "valley-fog-layer" };
const BASE_ART: Record<string, string> = { "valley-fog": "valley-fog-clear", "both-skies": "frostmarch" };

function BackdropImg(props: { file: string; imgRef: RefObject<HTMLImageElement | null>; loaded: boolean; onLoad: () => void; extra?: string }) {
  const { file } = props;
  return (
    <img ref={props.imgRef} onLoad={props.onLoad} data-loaded={props.loaded} className={`ws-backdrop-art${props.extra ?? ""}`} data-file={file}
      src={`${ART}/backdrop/${file}-1680.webp`} srcSet={`${ART}/backdrop/${file}-840.webp 840w, ${ART}/backdrop/${file}-1680.webp 1680w`}
      sizes="(max-width: 1100px) 100vw, 1060px" width={1680} height={720} alt="" decoding="async" />
  );
}

/** The second painting of a two-region strip, laid over the first and faded in across the middle by a gradient mask. */
function BlendImg({ file }: { file: string }) {
  const [ref, loaded, onLoad] = useLoaded();
  return <BackdropImg file={file} imgRef={ref} loaded={loaded} onLoad={onLoad} extra=" ws-backdrop-blend" />;
}

/** A painted scene strip: B1 the Aerie at dusk (with a violet sky wash, since its painted sky runs grey to tan), B2 the
 * Steaming South, B5 its high patrol or B3 the Frostmarch, or the two blended for a Proving that flies both, or B4 the
 * valley under the Aerie, whose fog layer thickens with the sky, or B6 the Lensgrinder's workshop,
 * or B8 the Alchemist's crystal-works; a drake on top. A place away from the Aerie names itself
 * on a solid chip, never on the paint, as the map strip it stands in for did. */
export function Backdrop(props: { scene: string; subject?: Subject | null; hero?: boolean; compact?: boolean; place?: string | null; sky?: Sky | null }) {
  const { scene, subject, hero, compact, place } = props;
  const [ref, loaded, onLoad] = useLoaded();
  const art = BASE_ART[scene] ?? scene;
  const fog = FOG_LAYER[scene];
  const sky = fog ? props.sky ?? "fog" : null;
  return (
    <figure className={`ws-backdrop ws-backdrop-${scene}${hero ? " ws-backdrop-hero" : ""}${compact ? " ws-backdrop-compact" : ""}`} aria-hidden={place ? undefined : "true"}
      data-testid="ws-backdrop" data-compact={compact ? "true" : "false"} data-scene={scene} data-subject={subject ?? ""} data-sky={sky ?? undefined}>
      <BackdropImg file={art} imgRef={ref} loaded={loaded} onLoad={onLoad} />
      {scene === "both-skies" ? <BlendImg file="steaming-south" /> : null}
      {scene === "aerie-dusk" ? <span className="ws-backdrop-sky" aria-hidden="true" /> : null}
      {fog && sky ? <FogLayer file={fog} sky={sky} ready={loaded} /> : null}
      {place ? <p className={compact ? "ws-visually-hidden" : "ws-intro-place ws-backdrop-place"} data-testid="ws-backdrop-place">{place}</p> : null}
      {subject ? <DrakeImg subject={subject} className={`ws-backdrop-drake ws-drake-${subject}`}
        sizes={subject === "perched" ? "(max-width: 600px) 60vw, 380px" : subject === "flying" ? "(max-width: 600px) 15vw, 120px" : "(max-width: 600px) 70vw, 460px"} /> : null}
    </figure>
  );
}

/** The fog over a valley: a ground veil that thickens toward the valley floor, and the painted fog banks (art B4's fog
 * layer, cut out of its sand-coloured ground so only the cloud is left). Both wait for the valley and the fog painting to
 * load, so the fog never rolls over an empty strip; the CSS sets how thick each sky is and rolls one into the other. */
function FogLayer({ file, sky, ready }: { file: string; sky: Sky; ready: boolean }) {
  const [ref, loaded, onLoad] = useLoaded();
  return (
    <span className="ws-fog" data-testid="ws-fog" data-sky={sky} data-loaded={ready && loaded} aria-hidden="true">
      <span className="ws-fog-veil" />
      <img ref={ref} onLoad={onLoad} className="ws-fog-banks" src={`${ART}/backdrop/${file}-1200.webp`}
        srcSet={`${ART}/backdrop/${file}-600.webp 600w, ${ART}/backdrop/${file}-1200.webp 1200w`}
        sizes="(max-width: 1100px) 100vw, 1060px" width={1200} height={672} alt="" decoding="async" />
    </span>
  );
}
