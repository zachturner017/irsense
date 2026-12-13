// KaTeX rendering for Wyrmsight, loaded on first use (the same lazy module the explorer's explainers use).
import { useEffect, useState } from "react";

let texModule: Promise<typeof import("../tex")> | null = null;

export function Tex({ tex }: { tex: string }) {
  const [html, setHtml] = useState<string | null>(null);
  useEffect(() => {
    texModule ??= import("../tex");
    let live = true;
    void texModule.then((m) => live && setHtml(m.renderTex(tex)));
    return () => {
      live = false;
    };
  }, [tex]);
  return html ? <div className="ws-tex" dangerouslySetInnerHTML={{ __html: html }} /> : <code>{tex}</code>;
}
