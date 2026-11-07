const ESCAPES: Record<string, string> = {
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;",
};

export const escapeHtml = (v: string | null | undefined): string =>
  (v ?? "").replace(/[&<>"']/g, (c) => ESCAPES[c] ?? c);

/** Minimal, safe Markdown for story text: escape first, then **bold**, *italic* / _italic_, "speech", paragraphs. */
export function markdown(v: string | null | undefined): string {
  let s = escapeHtml(v).replace(/\r/g, "");
  s = s.replace(/\*\*(?=\S)([^*]*?\S)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/(^|[^*\w])\*(?=\S)([^*\n]*?\S)\*(?![*\w])/g, "$1<em>$2</em>");
  s = s.replace(/(^|[^_\w])_(?=\S)([^_\n]*?\S)_(?![_\w])/g, "$1<em>$2</em>");
  s = s.replace(
    /&quot;(?:(?!&quot;|\n\n)[\s\S])*?&quot;|“[^”]*?”/g,
    (m) => `<span class="speech">${m}</span>`,
  );
  return s
    .split(/\n{2,}/)
    .filter((p) => p.trim())
    .map((p) => `<p>${p.trim().replace(/\n/g, "<br>")}</p>`)
    .join("");
}
