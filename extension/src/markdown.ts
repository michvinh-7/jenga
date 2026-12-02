// Pasted chat answers arrive as markdown with LaTeX and link chips. The claim reader works on plain sentences,
// so strip the formatting first. Only used for text pasted into the panel: a selection from a page must stay
// exactly as the page has it, or the claim positions wouldn't line up for highlighting.

const LATEX_WORDS: Record<string, string> = {
  rightleftharpoons: "⇌", rightarrow: "→", leftarrow: "←", leftrightarrow: "↔", to: "→", times: "×", cdot: "·",
  approx: "≈", leq: "≤", geq: "≥", pm: "±", degree: "°",
};

function plainMath(inner: string): string {
  return inner
    .replace(/\\([A-Za-z]+)/g, (_, w: string) => LATEX_WORDS[w] ?? "")
    .replace(/[{}_]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

export function stripMarkdown(input: string): string {
  let t = input.replace(/\r\n?/g, "\n");
  t = t.replace(/```[^\n]*\n([\s\S]*?)```/g, "$1");                 // code fences: keep the code, lose the fence
  t = t.replace(/\\{1,2}\[[\s\S]*?\\{1,2}\]/g, "");                 // display math \[ ... \]
  t = t.replace(/\$\$[\s\S]*?\$\$/g, "");                           // display math $$ ... $$
  t = t.replace(/\\{1,2}\(([\s\S]*?)\\{1,2}\)/g, (_, m: string) => plainMath(m));  // inline math \( ... \)
  t = t.replace(/!\[[^\]]*\]\([^)]*\)/g, "");                       // images
  const lines = t.split("\n").flatMap((raw): string[] => {
    let line = raw.trim();
    if (/^\[[^\]]+\]\([^)]+\)$/.test(line)) return [];              // a line that is only a link: a source chip
    if (/^\d{1,3}$/.test(line)) return [];                           // a stray citation number
    if (/^\|?[\s:|-]+\|?$/.test(line) && line.includes("-")) return []; // table rule |---|---|
    if (line.startsWith("|")) {                                      // table row -> "a: b"
      const cells = line.split("|").map((c) => c.trim()).filter(Boolean);
      line = cells.length === 2 ? `${cells[0]}: ${cells[1]}` : cells.join(", ");
    }
    line = line
      .replace(/^#{1,6}\s+/, "")                                     // headings
      .replace(/^>+\s?/, "")                                         // quotes
      .replace(/^(?:[-*+]|\d+[.)])\s+/, "")                          // list markers
      .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")                       // [text](url) -> text
      .replace(/(\*\*|__)(.+?)\1/g, "$2")                            // bold
      .replace(/(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])/g, "$1")   // italic *x*
      .replace(/~~(.+?)~~/g, "$1")
      .replace(/`([^`]+)`/g, "$1")
      .replace(/\\([*_`#[\]()])/g, "$1")                             // escaped characters
      .replace(/^[-*_]{3,}$/, "")                                    // horizontal rules
      .replace(/^[:\s]+(?=\w)/, "")                                  // a leading ": " left where math was cut
      .replace(/\s+/g, " ")
      .trim();
    return [line];
  });
  return lines.join("\n").replace(/\n{3,}/g, "\n\n").trim();
}
