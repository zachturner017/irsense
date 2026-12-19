// A painted scene strip above the puzzle card: the region the chapter is set in (art brief, section 3).
// It is the eye view only, so it is decoration (empty alt) and never carries a simulator result.

/** Which painted backdrop each chapter uses. Chapters without art show none. */
const CHAPTER_BACKDROP: Record<number, string> = { 0: "aerie-dusk", 1: "aerie-dusk" };

const ART = "wyrmsight/art/backdrop";

export function backdropFor(chapter: number | null | undefined): string | null {
  return chapter === null || chapter === undefined ? null : CHAPTER_BACKDROP[chapter] ?? null;
}

/** B1 the Aerie at dusk: the painting plus a violet sky wash, since the painted sky runs grey to tan. */
export function Backdrop(props: { scene: string }) {
  const { scene } = props;
  return (
    <figure className={`ws-backdrop ws-backdrop-${scene}`} aria-hidden="true" data-testid="ws-backdrop" data-scene={scene}>
      <img src={`${ART}/${scene}-1680.webp`} srcSet={`${ART}/${scene}-840.webp 840w, ${ART}/${scene}-1680.webp 1680w`}
        sizes="(max-width: 1100px) 100vw, 1060px" width={1680} height={720} alt="" decoding="async" />
      <span className="ws-backdrop-sky" />
    </figure>
  );
}
