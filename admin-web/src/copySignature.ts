/**
 * Copying and exporting signatures and occasion messages so they paste correctly into Outlook, Gmail and other
 * rich-text editors.
 *
 * - Copy signature: HTML (logo, colours, fonts, clickable links) + plain text. The signature is first rendered in a
 *   sandboxed frame and "grouped": every picture gets its exact pixel size and the whole signature sits in one
 *   fixed-width table, so after pasting it stays one aligned block instead of loose pieces that re-flow.
 * - Copy as image: a high-resolution PNG with a transparent background: one picture that can't be pulled apart.
 *   Links don't work in a picture (use Copy signature for that).
 * - Copy message + signature / message only: the occasion greeting stays ordinary, editable email text; the
 *   signature follows it unchanged.
 * - Download PNG / HTML.
 *
 * Signature HTML is never put into this page itself: it's rendered in a sandboxed frame (no scripts, no event
 * handlers), and scripts, frames and on* attributes are removed before anything is copied.
 */

export type CopyResult = { ok: true; how: "clipboard" | "selection"; note?: string } | { ok: false; error: string };

// ---------------------------------------------------------------- cleaning and plain text

/** Scripts, frames, forms, event handlers and javascript: links removed; leading/trailing blank lines trimmed. */
export function sanitize(html: string): string {
  const doc = new DOMParser().parseFromString(html, "text/html");
  doc.querySelectorAll("script, iframe, object, embed, form, base, meta, link").forEach((el) => el.remove());
  doc.querySelectorAll("*").forEach((el) => {
    for (const a of [...el.attributes]) {
      const v = a.value.trim().toLowerCase();
      if (a.name.startsWith("on") || ((a.name === "href" || a.name === "src") && v.startsWith("javascript:"))) el.removeAttribute(a.name);
    }
  });
  // Excess whitespace before and after: empty paragraphs/divs and <br>s at the edges.
  const body = doc.body;
  const blank = (n: ChildNode | null) => !!n && (
    (n.nodeType === Node.TEXT_NODE && !n.textContent?.trim()) ||
    (n.nodeName === "BR") ||
    ((n.nodeName === "P" || n.nodeName === "DIV") && !(n as Element).querySelector("img, table") && !n.textContent?.trim()));
  while (blank(body.firstChild)) body.firstChild!.remove();
  while (blank(body.lastChild)) body.lastChild!.remove();
  return body.innerHTML;
}

export function plainText(html: string): string {
  const doc = new DOMParser().parseFromString(html, "text/html");
  doc.querySelectorAll("style, script").forEach((el) => el.remove());
  doc.querySelectorAll("br").forEach((br) => br.replaceWith("\n"));
  // Links keep their address in plain text, so they still work in plain-text email.
  doc.querySelectorAll("a[href]").forEach((a) => {
    const href = a.getAttribute("href") ?? "";
    if (!/^https?:/i.test(href)) return;
    const label = (a.textContent ?? "").trim();
    // An icon-only link (LinkedIn, X…): its picture's description and the address.
    if (!label) a.append(` ${a.querySelector("img")?.getAttribute("alt") || "Link"}: ${href} `);
    else if (!href.includes(label)) a.append(` <${href}>`);
  });
  doc.querySelectorAll("p, h1, h2, h3").forEach((el) => el.append("\n\n"));
  doc.querySelectorAll("tr, div, li").forEach((el) => el.append("\n"));
  doc.querySelectorAll("td").forEach((el) => el.append(" "));
  return (doc.body.textContent ?? "").replace(/[ \t]+\n/g, "\n").replace(/[ \t]{2,}/g, " ").replace(/\n{3,}/g, "\n\n").trim();
}

// ---------------------------------------------------------------- rendering in a sandbox

interface Rendered { frame: HTMLIFrameElement; root: HTMLElement; width: number; height: number }

/** Lay the HTML out in a hidden sandboxed frame (same origin so we can measure it, but no scripts can run). */
async function render(html: string, width = 700): Promise<Rendered> {
  const frame = document.createElement("iframe");
  frame.setAttribute("sandbox", "allow-same-origin");
  frame.setAttribute("aria-hidden", "true");
  frame.tabIndex = -1;
  frame.style.cssText = `position:fixed;left:-20000px;top:0;width:${width}px;height:2000px;border:0;visibility:hidden`;
  document.body.appendChild(frame);
  const doc = frame.contentDocument!;
  doc.open();
  doc.write(`<!doctype html><html><head><meta charset="utf-8"></head><body style="margin:0;background:transparent">` +
    `<div id="sg-root" style="display:inline-block;vertical-align:top">${sanitize(html)}</div></body></html>`);
  doc.close();
  const root = doc.getElementById("sg-root")!;
  // Wait for pictures (up to 8 s): their size decides the layout.
  await Promise.all([...root.querySelectorAll("img")].map((img) => img.complete ? null : new Promise<void>((res) => {
    const done = () => res();
    img.addEventListener("load", done, { once: true });
    img.addEventListener("error", done, { once: true });
    setTimeout(done, 8000);
  })));
  await doc.fonts?.ready;
  const r = root.getBoundingClientRect();
  return { frame, root, width: Math.ceil(r.width), height: Math.ceil(r.height) };
}

/**
 * The signature as one fixed block: each picture gets the exact size it's shown at (so mail apps can't stretch or
 * shrink it), and everything sits in one table of the signature's measured width.
 */
export async function groupForPaste(html: string): Promise<string> {
  const cleaned = sanitize(html);
  if (!cleaned.trim()) return "";
  const r = await render(cleaned);
  try {
    r.root.querySelectorAll("img").forEach((img) => {
      const b = img.getBoundingClientRect();
      const w = Math.round(b.width), h = Math.round(b.height);
      if (w > 0 && h > 0) {
        img.setAttribute("width", String(w));
        img.setAttribute("height", String(h));
        img.style.width = `${w}px`;
        img.style.height = `${h}px`;
        img.style.maxWidth = "none";
      }
      img.removeAttribute("draggable");
    });
    const w = Math.max(1, r.width);
    return `<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="${w}" ` +
      `style="border-collapse:collapse;width:${w}px;mso-table-lspace:0;mso-table-rspace:0"><tr><td style="padding:0;vertical-align:top">` +
      `${r.root.innerHTML}</td></tr></table>`;
  } finally {
    r.frame.remove();
  }
}

// ---------------------------------------------------------------- picture (PNG)

async function asDataUrl(url: string): Promise<string | null> {
  if (url.startsWith("data:")) return url;
  try {
    const res = await fetch(url, { mode: "cors", credentials: "omit" });
    if (!res.ok) return null;
    const blob = await res.blob();
    return await new Promise((resolve) => {
      const fr = new FileReader();
      fr.onload = () => resolve(String(fr.result));
      fr.onerror = () => resolve(null);
      fr.readAsDataURL(blob);
    });
  } catch {
    return null;
  }
}

export interface PngResult { blob: Blob; width: number; height: number; missing: number }

/**
 * Draw the HTML into a PNG at `scale`× (3× = sharp on high-resolution screens and when printed), transparent
 * background. Pictures are embedded first; a picture whose server doesn't allow it (no CORS) is left out and counted.
 */
export async function renderPng(html: string, scale = 3): Promise<PngResult> {
  const cleaned = sanitize(html);
  if (!cleaned.trim()) throw new Error("There's nothing to turn into a picture yet.");
  const r = await render(cleaned);
  let missing = 0;
  try {
    const clone = r.root.cloneNode(true) as HTMLElement;
    const live = [...r.root.querySelectorAll("img")];
    const copies = [...clone.querySelectorAll("img")];
    await Promise.all(copies.map(async (img, i) => {
      const b = live[i].getBoundingClientRect();
      img.setAttribute("width", String(Math.round(b.width)));
      img.setAttribute("height", String(Math.round(b.height)));
      const src = img.getAttribute("src") ?? "";
      const data = src ? await asDataUrl(new URL(src, location.href).href) : null;
      if (data) img.setAttribute("src", data);
      else { missing += 1; img.removeAttribute("src"); img.style.visibility = "hidden"; }
    }));
    clone.querySelectorAll("a").forEach((a) => a.removeAttribute("target"));
    const w = Math.max(1, r.width), h = Math.max(1, r.height);
    const xhtml = new XMLSerializer().serializeToString(clone);
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}"><foreignObject x="0" y="0" width="100%" height="100%">` +
      `<div xmlns="http://www.w3.org/1999/xhtml" style="margin:0;font-family:Arial,Helvetica,sans-serif">${xhtml}</div></foreignObject></svg>`;
    const img = new Image();
    img.decoding = "sync";
    img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
    await img.decode();
    // Keep the canvas within what every browser can draw (about 16 megapixels).
    const s = Math.max(1, Math.min(scale, Math.sqrt(16_000_000 / (w * h)), 8192 / Math.max(w, h)));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(w * s);
    canvas.height = Math.round(h * s);
    const ctx = canvas.getContext("2d")!;
    ctx.scale(s, s);
    ctx.drawImage(img, 0, 0, w, h);
    const blob = await new Promise<Blob | null>((res) => canvas.toBlob(res, "image/png"));
    if (!blob) throw new Error("The browser couldn't make the picture.");
    return { blob, width: canvas.width, height: canvas.height, missing };
  } catch (e) {
    if ((e as Error).name === "SecurityError") {
      throw new Error("This browser doesn't allow turning HTML into a picture (Safari). Use Chrome or Edge, or Download PNG from there.");
    }
    throw e;
  } finally {
    r.frame.remove();
  }
}

// ---------------------------------------------------------------- the clipboard

function copyViaSelection(html: string): boolean {
  // Rendered in a sandboxed frame, so nothing in the HTML can run while it's selected and copied.
  const frame = document.createElement("iframe");
  frame.setAttribute("sandbox", "allow-same-origin");
  frame.style.cssText = "position:fixed;left:-20000px;top:0;width:800px;height:600px;border:0";
  document.body.appendChild(frame);
  try {
    const doc = frame.contentDocument!;
    doc.open();
    doc.write(`<!doctype html><html><body contenteditable="true">${sanitize(html)}</body></html>`);
    doc.close();
    const range = doc.createRange();
    range.selectNodeContents(doc.body);
    const sel = frame.contentWindow!.getSelection();
    sel?.removeAllRanges();
    sel?.addRange(range);
    try { return doc.execCommand("copy"); } catch { return false; }
  } finally {
    frame.remove();
  }
}

/** HTML + plain text on the clipboard. `html` may still be computing: the clipboard waits for it. */
async function writeRich(html: Promise<string>, fallbackError: string): Promise<CopyResult> {
  if (window.ClipboardItem && navigator.clipboard?.write) {
    try {
      // Promises keep the click's permission to copy while the signature is measured (Safari requires this).
      await navigator.clipboard.write([new ClipboardItem({
        "text/html": html.then((h) => new Blob([h], { type: "text/html" })),
        "text/plain": html.then((h) => new Blob([plainText(h)], { type: "text/plain" })),
      })]);
      return { ok: true, how: "clipboard" };
    } catch { /* blocked, or a browser without promise support: try below */ }
  }
  const h = await html;
  if (window.ClipboardItem && navigator.clipboard?.write) {
    try {
      await navigator.clipboard.write([new ClipboardItem({
        "text/html": new Blob([h], { type: "text/html" }), "text/plain": new Blob([plainText(h)], { type: "text/plain" }),
      })]);
      return { ok: true, how: "clipboard" };
    } catch { /* fall through to the selection copy */ }
  }
  return copyViaSelection(h) ? { ok: true, how: "selection" } : { ok: false, error: fallbackError };
}

const BLOCKED = "Your browser blocked copying. Select the preview with the mouse and press Ctrl + C.";

/** Copy signature: formatted HTML with clickable links, as one grouped block. */
export async function copyFormatted(html: string): Promise<CopyResult> {
  if (!html.trim()) return { ok: false, error: "There's no signature to copy yet." };
  return writeRich(groupForPaste(html), BLOCKED);
}

/** Copy message + signature: the greeting as ordinary editable text, then the signature as one block. */
export async function copyMessageAndSignature(messageHtml: string, signatureHtml: string): Promise<CopyResult> {
  if (!messageHtml.trim()) return { ok: false, error: "There's no message to copy yet." };
  const html = groupForPaste(signatureHtml).then((sig) => `${sanitize(messageHtml)}<br>${sig}`);
  return writeRich(html, BLOCKED);
}

/** Copy message only: the greeting, without any signature (Outlook adds yours). */
export async function copyMessageOnly(messageHtml: string): Promise<CopyResult> {
  if (!messageHtml.trim()) return { ok: false, error: "There's no message to copy yet." };
  return writeRich(Promise.resolve(sanitize(messageHtml)), BLOCKED);
}

/** Copy as image: one high-resolution, transparent PNG. */
export async function copyAsImage(html: string): Promise<CopyResult> {
  if (!html.trim()) return { ok: false, error: "There's no signature to copy yet." };
  if (!window.ClipboardItem || !navigator.clipboard?.write) {
    return { ok: false, error: "This browser can't put pictures on the clipboard. Use Download PNG instead." };
  }
  let missing = 0;
  const png = renderPng(html).then((r) => { missing = r.missing; return r.blob; });
  try {
    await navigator.clipboard.write([new ClipboardItem({ "image/png": png })]);
  } catch (e) {
    // Older Firefox/Chromium don't accept a promise: wait for the picture and try once more.
    try {
      const blob = await png;
      await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
    } catch {
      return { ok: false, error: (e as Error).message && !(e as Error).message.includes("ClipboardItem") ? (e as Error).message
        : "Your browser blocked copying a picture. Use Download PNG instead." };
    }
  }
  return { ok: true, how: "clipboard", note: missing ? `${missing} picture(s) couldn't be included: their website doesn't allow it.` : undefined };
}

/** Copy text: the signature as plain text only (name, designation, company, contact details and link addresses). */
export async function copyText(html: string): Promise<CopyResult> {
  if (!html.trim()) return { ok: false, error: "There's no signature to copy yet." };
  const text = plainText(sanitize(html));
  try {
    await navigator.clipboard.writeText(text);
    return { ok: true, how: "clipboard" };
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.cssText = "position:fixed;left:-10000px;top:0;opacity:0";
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch { ok = false; }
    ta.remove();
    return ok ? { ok: true, how: "selection" } : { ok: false, error: "Your browser blocked copying the text." };
  }
}

/** The HTML source: for tools that take signature HTML (e.g. an admin console). */
export async function copyHtmlSource(html: string): Promise<CopyResult> {
  if (!html.trim()) return { ok: false, error: "There's no signature to copy yet." };
  const grouped = await groupForPaste(html);
  try {
    await navigator.clipboard.writeText(grouped);
    return { ok: true, how: "clipboard" };
  } catch {
    const ta = document.createElement("textarea");
    ta.value = grouped;
    ta.style.cssText = "position:fixed;left:-10000px;top:0;opacity:0";
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch { ok = false; }
    ta.remove();
    return ok ? { ok: true, how: "selection" } : { ok: false, error: "Your browser blocked copying the HTML." };
  }
}

// ---------------------------------------------------------------- downloads

function save(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename.replace(/[\\/:*?"<>|]+/g, " ").trim() || "signature";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

export async function downloadPng(html: string, name: string): Promise<CopyResult> {
  try {
    const r = await renderPng(html);
    save(r.blob, `${name}.png`);
    return { ok: true, how: "clipboard", note: r.missing ? `${r.missing} picture(s) couldn't be included: their website doesn't allow it.` : undefined };
  } catch (e) {
    return { ok: false, error: (e as Error).message };
  }
}

export async function downloadHtml(html: string, name: string, title = name): Promise<CopyResult> {
  const body = await groupForPaste(html);
  if (!body) return { ok: false, error: "There's nothing to download yet." };
  const esc = title.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]!));
  const doc = `<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><title>${esc}</title></head>\n` +
    `<body style="margin:24px;background:#ffffff">\n${body}\n</body></html>\n`;
  save(new Blob([doc], { type: "text/html;charset=utf-8" }), `${name}.html`);
  return { ok: true, how: "clipboard" };
}
