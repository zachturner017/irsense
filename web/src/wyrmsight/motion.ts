// One motion system for Wyrmsight (see the "Motion" block in wyrmsight.css): three durations and one easing, all
// zeroed under prefers-reduced-motion. Scripted motion (scrolling) asks the same question here, so the CSS and the
// script never disagree.

/** True when the player has asked the system for less motion. */
export function reducedMotion(): boolean {
  return typeof window !== "undefined" && typeof window.matchMedia === "function"
    && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** Smooth scrolling, unless the player asked for less motion. */
export function scrollBehavior(): ScrollBehavior {
  return reducedMotion() ? "auto" : "smooth";
}
