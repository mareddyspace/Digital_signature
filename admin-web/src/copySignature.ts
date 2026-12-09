/**
 * Copying a signature so it pastes correctly into Outlook or Gmail signature settings.
 *
 * Formatted copy puts the signature on the clipboard as HTML (what Outlook and Gmail paste: logo, colours,
 * fonts, alignment, clickable icons and links) plus a plain-text version. Browsers that refuse the modern
 * clipboard API get the same result by copying the rendered signature through a temporary selection.
 * Images must be full https:// addresses (SignGuard's always are), or mail apps can't load them.
 */

export type CopyResult = { ok: true; how: "clipboard" | "selection" } | { ok: false; error: string };

function plainText(html: string): string {
  const doc = new DOMParser().parseFromString(html, "text/html");
  doc.querySelectorAll("br").forEach((br) => br.replaceWith("\n"));
  doc.querySelectorAll("tr, p, div").forEach((el) => el.append("\n"));
  return (doc.body.textContent ?? "").replace(/[ \t]+\n/g, "\n").replace(/\n{3,}/g, "\n\n").trim();
}

function copyViaSelection(html: string): boolean {
  const box = document.createElement("div");
  box.contentEditable = "true";
  box.innerHTML = html;
  box.style.cssText = "position:fixed;left:-10000px;top:0;opacity:0;pointer-events:none;background:#fff";
  document.body.appendChild(box);
  const range = document.createRange();
  range.selectNodeContents(box);
  const sel = window.getSelection();
  sel?.removeAllRanges();
  sel?.addRange(range);
  let ok = false;
  try { ok = document.execCommand("copy"); } catch { ok = false; }
  sel?.removeAllRanges();
  box.remove();
  return ok;
}

/** The signature as it looks: for pasting into Outlook's or Gmail's signature box. */
export async function copyFormatted(html: string): Promise<CopyResult> {
  if (!html.trim()) return { ok: false, error: "There's no signature to copy yet." };
  if (window.ClipboardItem && navigator.clipboard?.write) {
    try {
      await navigator.clipboard.write([new ClipboardItem({
        "text/html": new Blob([html], { type: "text/html" }),
        "text/plain": new Blob([plainText(html)], { type: "text/plain" }),
      })]);
      return { ok: true, how: "clipboard" };
    } catch { /* blocked (permissions, an older browser): try the selection way below */ }
  }
  return copyViaSelection(html) ? { ok: true, how: "selection" }
    : { ok: false, error: "Your browser blocked copying. Select the signature preview with the mouse and press Ctrl + C." };
}

/** The HTML source: for mail apps or tools that take signature HTML (e.g. an admin console). */
export async function copyHtmlSource(html: string): Promise<CopyResult> {
  if (!html.trim()) return { ok: false, error: "There's no signature to copy yet." };
  try {
    await navigator.clipboard.writeText(html);
    return { ok: true, how: "clipboard" };
  } catch {
    const ta = document.createElement("textarea");
    ta.value = html;
    ta.style.cssText = "position:fixed;left:-10000px;top:0;opacity:0";
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch { ok = false; }
    ta.remove();
    return ok ? { ok: true, how: "selection" } : { ok: false, error: "Your browser blocked copying the HTML." };
  }
}
