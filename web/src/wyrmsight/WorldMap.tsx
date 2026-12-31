// The painted world map (art M1) at the top of the chapter map: the Aerie, the Steaming South and the Frostmarch, each
// a tap area traced around its painted shape. The picture and its traced shapes are pointer extras and hidden from
// assistive tech; the row of place buttons under it is the keyboard and screen-reader way in, and does the same thing.
// The map's own lettering is decorative scribble, so the names shown on it sit on solid chips, never on the paint.

import { useEffect, useRef, useState } from "react";

const ART = "wyrmsight/art/map";
/** The painting's pixel size; every shape and label below is in these pixels. */
export const MAP_W = 1344;
export const MAP_H = 896;

export type PlaceId = "aerie" | "steaming-south" | "frostmarch" | "high-aeries";

export interface Place {
  id: PlaceId;
  name: string;
  /** one line for the player, shown when the place is picked */
  blurb: string;
  /** the chapters set (wholly or partly) in this place, side quests by their number (101 on); Intro.tsx SCREEN_PLACE says which screens are set where, and an
      e2e test checks that every chapter has a place here */
  chapters: number[];
  /** the traced outline, in painting pixels */
  shape: string;
  /** where the name chip sits, in painting pixels (on plain parchment or beside the shape, not over the scribble) */
  label: [number, number];
  /** where the "you are here" ring sits */
  pin: [number, number];
}

/** Region ids match data/regions.yaml where the region exists there (the Aerie is the guild's home, not an atmosphere). */
export const PLACES: Place[] = [
  {
    id: "frostmarch", name: "The Frostmarch", chapters: [2, 3, 4],
    blurb: "Subarctic highlands in the north: cold, dry, clear air where every ridge stays sharp to the horizon.",
    shape: "M188,52 L300,66 L450,82 L600,112 L720,92 L780,60 L850,78 L992,34 L1012,92 L1082,112 L1062,182 L1002,216 L900,216 "
      + "L800,202 L700,236 L600,242 L530,202 L440,202 L380,242 L300,222 L258,170 L200,152 L160,120 Z",
    label: [560, 64], pin: [640, 160],
  },
  {
    id: "aerie", name: "The Aerie", chapters: [0, 1, 3, 4, 5, 7],
    blurb: "The guild's brass fortress in the mountains, where the dragon riders train. The Prologue and Chapter 1 are set here, "
      + "Chapter 3's glass is ground at the Lensgrinder's bench, and Chapter 4's crystal grown at the Alchemist's crystal-works. The story chapters come home to it.",
    shape: "M682,330 L700,298 L760,278 L812,240 L832,268 L892,298 L952,330 L962,420 L902,424 L842,402 L760,402 L700,382 Z",
    label: [826, 456], pin: [822, 330],
  },
  {
    id: "steaming-south", name: "The Steaming South", chapters: [2, 3, 4],
    blurb: "A jungle coast in the south-east: warm, wet air that drinks long-wave heat, with distance dissolving into haze.",
    shape: "M836,542 L920,514 L1000,514 L1062,520 L1102,560 L1112,622 L1092,692 L1062,742 L1002,782 L900,792 L800,772 "
      + "L730,742 L760,718 L900,722 L862,642 L830,582 Z",
    label: [820, 826], pin: [960, 640],
  },
  {
    // the towered cliffs running down the east coast from the Aerie
    id: "high-aeries", name: "The High Aeries", chapters: [101],
    blurb: "Mountain fortresses strung along the eastern cliffs, so high that the air is thin, cold and nearly dry. A side quest is set here.",
    shape: "M972,340 L1040,362 L1104,396 L1160,424 L1184,470 L1160,512 L1168,566 L1192,630 L1164,690 L1122,704 L1098,694 "
      + "L1118,622 L1108,558 L1066,514 L1004,506 L976,440 Z",
    label: [1076, 304], pin: [1090, 470]       // the chip stays inside the phone's crop, which drops the right edge,
  },
];

export function WorldMap({ open, here, selected, onSelect }: {
  /** chapter number -> whether the player can play it yet */
  open: (chapter: number) => boolean;
  /** the chapter the player is in now (null: none yet) */
  here: number | null;
  selected: PlaceId | null;
  onSelect: (id: PlaceId) => void;
}) {
  const imgRef = useRef<HTMLImageElement>(null);
  const [loaded, setLoaded] = useState(false);
  useEffect(() => { if (imgRef.current?.complete && imgRef.current.naturalWidth > 0) setLoaded(true); }, []);
  const locked = (p: Place) => !p.chapters.some(open);
  const pct = (x: number, total: number) => `${(x / total) * 100}%`;
  const picked = PLACES.find((p) => p.id === selected) ?? null;
  return (
    <figure className="ws-world" data-testid="ws-world">
      <div className="ws-world-frame" aria-hidden="true">
        <div className="ws-world-canvas">
          <img ref={imgRef} onLoad={() => setLoaded(true)} data-loaded={loaded} className="ws-world-art"
            src={`${ART}/world-map-1344.webp`} srcSet={`${ART}/world-map-720.webp 720w, ${ART}/world-map-1344.webp 1344w`}
            sizes="(max-width: 1100px) 100vw, 1000px" width={MAP_W} height={MAP_H} alt="" decoding="async" />
          <svg className="ws-world-shapes" viewBox={`0 0 ${MAP_W} ${MAP_H}`} preserveAspectRatio="none">
            <defs><filter id="ws-world-soft" x="-10%" y="-10%" width="120%" height="120%"><feGaussianBlur stdDeviation="14" /></filter></defs>
            {PLACES.map((p) => (
              <path key={p.id} d={p.shape} pointerEvents="all" onClick={() => onSelect(p.id)} data-testid={`ws-world-hit-${p.id}`}
                className={`ws-world-shape${locked(p) ? " ws-world-shape-locked" : ""}${p.id === selected ? " ws-world-shape-sel" : ""}`} />
            ))}
            {PLACES.filter((p) => here !== null && p.chapters.includes(here)).map((p) => (
              <g key={p.id} className="ws-world-here" data-testid={`ws-world-here-${p.id}`} transform={`translate(${p.pin[0]} ${p.pin[1]})`}>
                <circle className="ws-world-here-pulse" r="22" />
                <circle className="ws-world-here-dot" r="9" />
              </g>
            ))}
          </svg>
          {PLACES.map((p) => (
            <span key={p.id} className={`ws-world-label${locked(p) ? " ws-world-label-locked" : ""}`}
              style={{ left: pct(p.label[0], MAP_W), top: pct(p.label[1], MAP_H) }}>
              {p.name.replace(/^The /, "")}{locked(p) ? <span className="ws-world-lock"> · locked</span> : null}
            </span>
          ))}
        </div>
      </div>
      <figcaption className="ws-world-caption">
        <div className="ws-world-places" role="group" aria-label="Places on the map">
          {PLACES.map((p) => (
            <button key={p.id} type="button" aria-pressed={p.id === selected} onClick={() => onSelect(p.id)} data-testid={`ws-world-${p.id}`}>
              {p.name}{locked(p) ? <span className="ws-note"> (locked)</span> : null}
            </button>
          ))}
        </div>
        <p className="ws-note ws-world-about" aria-live="polite" data-testid="ws-world-about">
          {picked ? <><strong>{picked.name}.</strong> {picked.blurb}</> : "Tap a place on the map to find its chapters below."}
        </p>
      </figcaption>
    </figure>
  );
}
