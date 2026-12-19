// Guild props (art brief U2 and U4): the Proving medal and the guild's slate. The slate's frame is a CSS border image
// (wyrmsight.css, "The guild's slate"), so it only needs a class here; the medal is a plain image that fades in once
// it has loaded, like the other paintings.

import { useLoaded } from "./Backdrop";

const ART = "wyrmsight/art/props";

/** The Proving medal (art U2): a brass eye inside a wing on a green ribbon. Decoration unless given a label. */
export function ProvingMedal({ size, label }: { size: "seal" | "end" | "mark"; label?: string }) {
  const [ref, loaded, onLoad] = useLoaded();
  return (
    <img ref={ref} onLoad={onLoad} data-loaded={loaded} className={`ws-medal ws-medal-${size}`} src={`${ART}/proving-medal-320.webp`}
      width={154} height={320} alt={label ?? ""} decoding="async" data-testid={`ws-medal-${size}`} />
  );
}

/** The seal at the top of a passed Proving's debrief. */
export function ProvingSeal({ title }: { title: string }) {
  return (
    <div className="ws-seal" data-testid="ws-proving-seal">
      <ProvingMedal size="seal" />
      <p><strong>{title} passed.</strong> The guild sets its seal on your design.</p>
    </div>
  );
}
