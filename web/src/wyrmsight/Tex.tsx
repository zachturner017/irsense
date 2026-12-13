// KaTeX rendering for Wyrmsight, loaded on first use (the same lazy module the explorer's explainers use).
import { useEffect, useState } from "react";

let texModule: Promise<typeof import("../tex")> | null = null;

export function Tex({ tex, inline = false }: { tex: string; inline?: boolean }) {
  const [html, setHtml] = useState<string | null>(null);
  useEffect(() => {
    texModule ??= import("../tex");
    let live = true;
    void texModule.then((m) => live && setHtml(m.renderTex(tex, !inline)));
    return () => {
      live = false;
    };
  }, [tex, inline]);
  if (inline) return html ? <span className="ws-tex-inline" dangerouslySetInnerHTML={{ __html: html }} /> : <code>{tex}</code>;
  return html ? <div className="ws-tex" dangerouslySetInnerHTML={{ __html: html }} /> : <code>{tex}</code>;
}
