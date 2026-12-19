// Mentor portraits (art M1-M9): a painted head-and-shoulders beside the mentor's name in the head of a lesson, a brief,
// the Prologue steps and the change request. Mentors without a finished portrait show the name alone, never a broken
// image. The box is sized before the picture arrives, so nothing moves; the painting fades in once it has loaded.

import { useState } from "react";
import { useLoaded } from "./Backdrop";

const ART = "wyrmsight/art/mentors";

/** Mentors with a finished portrait (square WebP at 256 and 512 px). The sigil-reader has none yet. */
export const PORTRAITS = new Set([
  "artificer", "wing-marshal", "quartermaster", "weather-scholar", "lensgrinder", "alchemist", "clockwright", "old-rider",
]);

type Mentor = { name: string; role: string };

/** "Portrait of <name> (<role>)": the role up to its first semicolon, which is the part a player needs. */
export function shortRole(m: Mentor): string {
  return m.role.split(";")[0].trim();
}

export function altText(m: Mentor): string {
  const role = shortRole(m);
  return `Portrait of ${m.name}${role ? ` (${role})` : ""}`;
}

export function Portrait({ id, mentor, size = "card" }: { id: string; mentor: Mentor; size?: "intro" | "card" | "small" }) {
  const [ref, loaded, onLoad] = useLoaded();
  const [failed, setFailed] = useState(false);
  if (!PORTRAITS.has(id) || failed) return null;
  return (
    <img ref={ref} onLoad={onLoad} onError={() => setFailed(true)} data-loaded={loaded}
      className={`ws-portrait ws-portrait-${size}`} src={`${ART}/${id}-512.webp`}
      srcSet={`${ART}/${id}-256.webp 256w, ${ART}/${id}-512.webp 512w`}
      sizes={size === "small" ? "48px" : size === "intro" ? "(max-width: 600px) 96px, 144px" : "(max-width: 600px) 56px, 96px"}
      width={512} height={512} alt={altText(mentor)} decoding="async" data-testid={`ws-portrait-${id}`} />
  );
}
