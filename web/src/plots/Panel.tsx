// A plot panel: title, short reading note, PNG and CSV export of what it shows.
import { useRef, type ReactNode } from "react";
import { saveBlob } from "../api";
import { ConfidenceChips, ExplainButton } from "../Explain";
import { cssVar } from "../format";

export interface PanelProps {
  id: string;
  title: string;
  note?: ReactNode;
  csv?: () => string;
  children: ReactNode;
  footer?: ReactNode;
}

export function Panel({ id, title, note, csv, children, footer }: PanelProps) {
  const ref = useRef<HTMLElement>(null);
  return (
    <section className="panel" id={`panel-${id}`} ref={ref} aria-labelledby={`h-${id}`}>
      <header>
        <h2 id={`h-${id}`}>{title}</h2>
        <span className="actions">
          <ExplainButton id={id} />
          <button type="button" className="small" onClick={() => void panelPng(ref.current, title).then((b) => b && saveBlob(b, `irsense_${id}.png`))}>
            PNG
          </button>
          {csv && (
            <button type="button" className="small" onClick={() => saveBlob(new Blob([csv()], { type: "text/csv" }), `irsense_${id}.csv`)}>
              CSV
            </button>
          )}
        </span>
      </header>
      {note && <p className="note">{note}</p>}
      <div className="panel-body">{children}</div>
      {footer && <div className="panel-footer">{footer}</div>}
      <ConfidenceChips id={id} />
    </section>
  );
}

function loadSvg(svg: SVGSVGElement): Promise<HTMLImageElement> {
  const s = new XMLSerializer().serializeToString(svg);
  const img = new Image();
  return new Promise((res, rej) => {
    img.onload = () => res(img);
    img.onerror = rej;
    img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(s);
  });
}

/** Stack every chart canvas, exportable SVG and image canvas in the panel into one PNG. */
export async function panelPng(panel: HTMLElement | null, title: string): Promise<Blob | null> {
  if (!panel) return null;
  const dpr = devicePixelRatio;
  const parts: { img: CanvasImageSource; w: number; h: number }[] = [];
  for (const el of panel.querySelectorAll<HTMLElement | SVGSVGElement>(".chart canvas, svg.export, canvas.export")) {
    if (el instanceof HTMLCanvasElement) {
      const r = el.getBoundingClientRect();
      parts.push({ img: el, w: r.width * dpr, h: r.height * dpr });
    } else if (el instanceof SVGSVGElement) {
      const r = el.getBoundingClientRect();
      parts.push({ img: await loadSvg(el), w: r.width * dpr, h: r.height * dpr });
    }
  }
  if (!parts.length) return null;
  const pad = 28 * dpr;
  const W = Math.max(...parts.map((p) => p.w));
  const H = pad + parts.reduce((a, p) => a + p.h, 0);
  const c = document.createElement("canvas");
  c.width = Math.ceil(W);
  c.height = Math.ceil(H);
  const ctx = c.getContext("2d")!;
  ctx.fillStyle = cssVar("--surface-1") || "#fff";
  ctx.fillRect(0, 0, c.width, c.height);
  ctx.fillStyle = cssVar("--text-primary") || "#000";
  ctx.font = `${13 * dpr}px system-ui, sans-serif`;
  ctx.fillText(title, 8 * dpr, 18 * dpr);
  let y = pad;
  for (const p of parts) {
    (ctx as CanvasRenderingContext2D).imageSmoothingEnabled = !(p.img instanceof HTMLCanvasElement && p.img.classList.contains("pixelated"));
    ctx.drawImage(p.img, 0, y, p.w, p.h);
    y += p.h;
  }
  return new Promise((res) => c.toBlob(res, "image/png"));
}
