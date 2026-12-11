// KaTeX, loaded on demand by the explanation drawer (bundled; fonts are local woff2 files).
import katex from "katex";
import "katex/dist/katex.min.css";

export function renderTex(tex: string, display = true): string {
  return katex.renderToString(tex, { displayMode: display, throwOnError: false, output: "htmlAndMathml", strict: "ignore" });
}
