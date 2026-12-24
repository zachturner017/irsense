// The head of a lesson card, a puzzle brief and a Prologue step: where it sits in the campaign, the title set in the
// game's display face, and the mentor who speaks, with a large portrait. Screens with no painted scene above them
// (Chapter 2 on) open on a banner cut from the world map (art M1), zoomed in on the region the screen is set in, so the
// player sees where the story has gone. The map is pointer-free decoration; the region's name sits on a solid chip,
// never on the paint (where a painted scene stands above instead, that scene shows the place), and every word of the header sits on the card's own surface, so its contrast is the page's.

import type { Ref } from "react";
import { MAP_H, MAP_W, PLACES, type PlaceId } from "./WorldMap";
import { Portrait, shortRole } from "./Portrait";

type Mentor = { name: string; role: string };

export interface IntroPlace {
  /** the region's name as the player reads it */
  name: string;
  /** the map point the banner centres on, in painting pixels */
  at: [number, number];
  /** how far the banner zooms in: 1 shows the map's full width across the banner */
  zoom: number;
  /** a screen set in two places shows two strips side by side, one zoomed on each */
  parts?: { at: [number, number]; zoom: number; name: string }[];
}

const pin = (id: PlaceId) => PLACES.find((p) => p.id === id)!;
const place = (id: PlaceId, zoom = 2.2): IntroPlace => ({ name: pin(id).name, at: pin(id).pin, zoom });

/** a Proving flies the glass in both skies: the banner splits, the north on the left and the coast on the right */
const BOTH_SKIES: IntroPlace = { name: "Frostmarch · Steaming South", at: pin("frostmarch").pin, zoom: 3,
  parts: [{ at: pin("frostmarch").pin, zoom: 3, name: pin("frostmarch").name }, { at: pin("steaming-south").pin, zoom: 3, name: pin("steaming-south").name }] };

/** the Lensgrinder's workshop is in the Aerie: the map strip (where no painting stands) still shows the fortress */
const WORKSHOP: IntroPlace = { ...place("aerie"), name: "The Lensgrinder's workshop" };

/** the Alchemist's crystal-works is in the Aerie too (Chapter 4; its painting, art B8, stands in for the map strip) */
const CRYSTAL_WORKS: IntroPlace = { ...place("aerie"), name: "The Alchemist's crystal-works" };

/** Screens set somewhere other than their chapter's home: Chapters 2 and 3 travel to the coast and the north. A puzzle
    whose data names a region (its `use` or every step) is listed here under that region, so the strip never names the
    Aerie over a puzzle set elsewhere (e2e "puzzle briefs" checks every brief). */
export const SCREEN_PLACE: Record<string, IntroPlace> = {
  "ch2-l1-thirsty-air": place("steaming-south"),
  "ch2-p1-thirsty": place("steaming-south"),
  // the fog puzzle names no region (it flies the Aerie's own air), but its village sits in a valley under the fortress
  "ch2-l2-fog": { ...place("aerie", 2.6), name: "Valleys below the Aerie" },
  "ch2-p2-fog": { ...place("aerie", 2.6), name: "Valleys below the Aerie" },
  "ch2-l3-path": place("steaming-south"),
  "ch2-p3-climb": place("steaming-south"),
  "ch2-proving": BOTH_SKIES,
  // Chapter 3's lessons and its first puzzle are at the Lensgrinder's bench in the Aerie (its painting, art B6, names the
  // workshop); the lens and focal puzzles are for the Steaming South sector
  "ch3-l1-blur": WORKSHOP,
  "ch3-p1-blur": WORKSHOP,
  "ch3-l2-weight": WORKSHOP,
  "ch3-l3-view": WORKSHOP,
  "ch3-p2-aperture": place("steaming-south"),
  "ch3-p3-focal": place("steaming-south"),
  "ch3-proving": BOTH_SKIES,
  // Chapter 4: the lessons at the Alchemist's crystal-works in the Aerie (its painting, art B8, names it); 4.1
  // works out the Steaming South's noon sky; the scout glass watches the Aerie's near sky; the patrol puzzles and the
  // Ember wyrm fly the Steaming South sector; the Fourth Proving flies both skies
  "ch4-l1-cup": CRYSTAL_WORKS,
  "ch4-l2-kinds": CRYSTAL_WORKS,
  "ch4-l3-cold": CRYSTAL_WORKS,
  "ch4-l4-readout": CRYSTAL_WORKS,
  "ch4-l5-breath": CRYSTAL_WORKS,
  "ch4-p1-cup": place("steaming-south"),
  "ch4-p2-frost": place("aerie"),
  "ch4-p3-cold": place("steaming-south"),
  "ch4-p4-readout": place("steaming-south"),
  "ch4-p5-ember": place("steaming-south"),
  "ch4-proving": BOTH_SKIES,
  // the High Aeries side quest: every screen at the mountain fortresses (no painting yet, so the map strip stands in)
  "sq-aeries-l1-thin-air": place("high-aeries"),
  "sq-aeries-p1-thin-air": place("high-aeries"),
  "sq-aeries-l2-colours": place("high-aeries"),
  "sq-aeries-p2-colour": place("high-aeries"),
  "sq-aeries-p3-floor": place("high-aeries"),
  "sq-aeries-proving": place("high-aeries"),
  // the change request after the First Proving moves the Aerie south (its painting names the place)
  "cr-steaming-south": place("steaming-south"),
};

/** Where a lesson, step or puzzle is set: its own place where it has one, else its chapter's home (the Aerie). */
export function placeFor(id: string): IntroPlace {
  return SCREEN_PLACE[id] ?? place("aerie");
}

/** Where across the map (in %) the strip centres: on the point, moved in where the strip would run past the map's torn
    edge (the outer 1 % of the painting). */
const across = (x: number, zoom: number) => {
  const half = 50 / zoom + 1;
  return Math.min(100 - half, Math.max(half, (x / MAP_W) * 100));
};

/** The map banner: the world map scaled up and moved so the place's point sits in the middle of the strip (or of each
    half, for a screen set in two places). */
export function MapBanner({ where }: { where: IntroPlace }) {
  const parts = where.parts ?? [{ at: where.at, zoom: where.zoom, name: where.name }];
  return (
    <div className={`ws-intro-map${parts.length > 1 ? " ws-intro-map-split" : ""}`} aria-hidden="true" data-testid="ws-intro-map">
      {parts.map(({ at: [x, y], zoom, name }, i) => (
        <div key={i} className="ws-intro-map-part">
          <img className="ws-intro-map-art" src="wyrmsight/art/map/world-map-1344.webp"
            srcSet="wyrmsight/art/map/world-map-720.webp 720w, wyrmsight/art/map/world-map-1344.webp 1344w"
            sizes="(max-width: 600px) 300vw, 1700px" width={MAP_W} height={MAP_H} alt="" decoding="async"
            style={{ ["--z" as string]: zoom, transform: `translate(-${across(x, zoom)}%, -${(y / MAP_H) * 100}%)` }} />
          {parts.length > 1 ? <span className="ws-intro-place ws-intro-place-part">{name}</span> : null}
        </div>
      ))}
    </div>
  );
}

export function Intro({ kicker, title, titleId, headingRef, mentorId, mentors, where, banner = true, compact = false }: {
  kicker: string;
  title: string;
  titleId: string;
  headingRef?: Ref<HTMLHeadingElement>;
  mentorId?: string | null;
  mentors: Record<string, Mentor>;
  where: IntroPlace;
  /** false where a painted scene already shows the place above the card */
  banner?: boolean;
  /** past a puzzle's brief, the head shrinks so the work starts higher */
  compact?: boolean;
}) {
  const m = mentorId ? mentors[mentorId] : undefined;
  const showMap = banner && !compact;
  return (
    <header className={`ws-intro${showMap ? " ws-intro-banner" : ""}${compact ? " ws-intro-compact" : ""}`} data-testid="ws-intro"
      data-place={where.name}>
      {showMap ? <MapBanner where={where} /> : null}
      {/* the region's name, for everyone: on a chip over the strip (one per half when split), else for screen readers */}
      {showMap ? <p className={where.parts ? "ws-visually-hidden" : "ws-intro-place"} data-testid="ws-intro-place">{where.name}</p> : null}
      <div className="ws-intro-body">
        <p className="ws-intro-kicker" data-testid="ws-intro-kicker">{kicker}</p>
        <h2 className="ws-intro-title" id={titleId} ref={headingRef} tabIndex={headingRef ? -1 : undefined}>{title}</h2>
        {m && mentorId ? (
          <>
            <Portrait id={mentorId} mentor={m} size={compact ? "card" : "intro"} />
            <p className="ws-intro-mentor" data-testid="ws-mentor" data-mentor={mentorId}>
              <span className="ws-mentor-name">{m.name}</span>
              <span className="ws-mentor-role">{shortRole(m)}</span>
            </p>
          </>
        ) : null}
      </div>
    </header>
  );
}
