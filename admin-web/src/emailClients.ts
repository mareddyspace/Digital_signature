/**
 * How a signature renders in each email app. The HTML SignGuard sends is the same for everyone; each app
 * then drops what it doesn't support and handles dark mode its own way. simulate() applies those known
 * limits to the HTML so a preview shows the real difference, and lists every change it made.
 *
 * Works on SignGuard's own output (inline styles, tables, <img>): plain string rules, no DOM needed.
 */

export type EmailClient = "designed" | "outlook_win" | "outlook_web" | "gmail_web" | "gmail_app" | "apple_mail";

export const CLIENTS: { id: EmailClient; label: string; phone?: boolean }[] = [
  { id: "designed", label: "As designed" },
  { id: "outlook_win", label: "Outlook for Windows" },
  { id: "outlook_web", label: "New Outlook / Outlook on the web" },
  { id: "gmail_web", label: "Gmail (web)" },
  { id: "gmail_app", label: "Gmail app (phone)", phone: true },
  { id: "apple_mail", label: "Apple Mail (iPhone)", phone: true },
];

export interface Simulated {
  html: string;
  /** What this app changes, in plain words. */
  notes: string[];
  /** Page background and default text colour of the reading pane. */
  page: { background: string; color: string };
  /** Whole-message colour inversion (Gmail app in dark mode). */
  invertAll: boolean;
  phone: boolean;
}

/** Gmail hides everything after the first 102 KB of a message behind "[Message clipped]". */
export const GMAIL_CLIP_BYTES = 102 * 1024;
/** Gmail refuses signatures longer than this in its settings (matters when SignGuard pushes to Gmail). */
export const GMAIL_SIGNATURE_CHARS = 10_000;

// ---------------------------------------------------------------- colours

function parseHex(v: string): [number, number, number] | null {
  const m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(v.trim());
  if (!m) return null;
  const h = m[1].length === 3 ? m[1].split("").map((c) => c + c).join("") : m[1];
  return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)) as [number, number, number];
}
const toHex = (rgb: number[]) => "#" + rgb.map((c) => Math.round(Math.max(0, Math.min(255, c))).toString(16).padStart(2, "0")).join("");

/** Relative luminance, 0 (black) to 1 (white). */
export function luminance(hex: string): number | null {
  const rgb = parseHex(hex);
  if (!rgb) return null;
  const [r, g, b] = rgb.map((c) => { const s = c / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function rgbToHsl([r, g, b]: number[]): [number, number, number] {
  r /= 255; g /= 255; b /= 255;
  const max = Math.max(r, g, b), min = Math.min(r, g, b), l = (max + min) / 2;
  if (max === min) return [0, 0, l];
  const d = max - min, s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  const h = max === r ? (g - b) / d + (g < b ? 6 : 0) : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [h / 6, s, l];
}
function hslToRgb([h, s, l]: number[]): number[] {
  if (s === 0) return [l * 255, l * 255, l * 255];
  const q = l < 0.5 ? l * (1 + s) : l + s - l * s, p = 2 * l - q;
  const f = (t: number) => { t = (t + 1) % 1; return t < 1 / 6 ? p + (q - p) * 6 * t : t < 1 / 2 ? q : t < 2 / 3 ? p + (q - p) * (2 / 3 - t) * 6 : p; };
  return [f(h + 1 / 3) * 255, f(h) * 255, f(h - 1 / 3) * 255];
}
/** Same hue, lightness flipped and kept in a range (how "partial inversion" dark modes treat colour). */
function flip(hex: string, lo: number, hi: number): string {
  const rgb = parseHex(hex);
  if (!rgb) return hex;
  const [h, s, l] = rgbToHsl(rgb);
  return toHex(hslToRgb([h, s, Math.max(lo, Math.min(hi, 1 - l))]));
}

// ---------------------------------------------------------------- style rules

type StyleRule = { test: RegExp; note: string };

/** Each style declaration matching a rule is removed, and counted under its note. */
function dropStyles(html: string, rules: StyleRule[], counts: Map<string, number>): string {
  return html.replace(/style="([^"]*)"/gi, (_m, css: string) => {
    const kept = css.split(";").filter((decl) => {
      const d = decl.trim();
      if (!d) return false;
      const hit = rules.find((r) => r.test.test(d));
      if (hit) { counts.set(hit.note, (counts.get(hit.note) ?? 0) + 1); return false; }
      return true;
    });
    return `style="${kept.join(";")}"`;
  });
}

const RADIUS: StyleRule = { test: /^border-(top-|bottom-)?(left-|right-)?radius\s*:/i, note: "rounded corners show square" };
const MAXW: StyleRule = { test: /^max-width\s*:/i, note: "max-width is ignored (fixed widths are kept)" };
const BGIMG: StyleRule = { test: /^background(-image)?\s*:[^;]*url\(/i, note: "background pictures are not shown" };
const SHADOW: StyleRule = { test: /^(box|text)-shadow\s*:/i, note: "shadows are not shown" };
const TRANSFORM: StyleRule = { test: /^transform\s*:/i, note: "rotated or scaled elements show straight" };
const POSITION: StyleRule = { test: /^position\s*:/i, note: "positioning is removed" };

function svgImages(html: string, counts: Map<string, number>): string {
  return html.replace(/<img\b[^>]*>/gi, (tag) => {
    const src = /\ssrc="([^"]*)"/i.exec(tag)?.[1] ?? "";
    if (!/^data:image\/svg|\.svg(\?|#|$)/i.test(src)) return tag;
    counts.set("SVG pictures are not shown", (counts.get("SVG pictures are not shown") ?? 0) + 1);
    return altBox(tag);
  });
}

/** An image the app doesn't load: a grey box the size of the image with its alt text, as Outlook draws it. */
function altBox(tag: string): string {
  const attr = (name: string) => new RegExp(`\\s${name}="([^"]*)"`, "i").exec(tag)?.[1] ?? "";
  const w = Number(attr("width")) || Number(/width:\s*(\d+)px/i.exec(tag)?.[1]) || 80;
  const h = Number(attr("height")) || Number(/height:\s*(\d+)px/i.exec(tag)?.[1]) || 24;
  const alt = attr("alt").replace(/</g, "&lt;");
  return `<span style="display:inline-block;width:${w}px;height:${h}px;box-sizing:border-box;border:1px dashed #9aa5b1;background:#f0f2f5;color:#52606d;font:11px Arial,sans-serif;overflow:hidden;vertical-align:middle;padding:2px">${alt}</span>`;
}

function picturesOff(html: string, notes: string[]): string {
  let total = 0, noAlt = 0;
  const out = html.replace(/<img\b[^>]*>/gi, (tag) => {
    total += 1;
    if (!/\salt="[^"]+"/i.test(tag)) noAlt += 1;
    return altBox(tag);
  });
  if (total) notes.push(`Pictures off: ${total} picture${total > 1 ? "s show" : " shows"} as a box with its alt text until the reader downloads pictures.`);
  if (noAlt) notes.push(`${noAlt} picture${noAlt > 1 ? "s have" : " has"} no alt text, so ${noAlt > 1 ? "they show" : "it shows"} as an empty box.`);
  return out;
}

/** Partial inversion (Outlook, Apple Mail): light backgrounds go dark, dark text goes light; strong colours,
 * pictures and anything already dark stay. `backgrounds` = also flip light backgrounds the design set.
 * The exact colours each app picks aren't published; this follows the documented behaviour, not the exact shade. */
function partialDark(html: string, backgrounds: boolean, counts: Map<string, number>): string {
  const flipBg = (v: string) => { const l = luminance(v); if (l === null || l < 0.6) return v; counts.set("bg", (counts.get("bg") ?? 0) + 1); return flip(v, 0.08, 0.22); };
  const flipText = (v: string) => { const l = luminance(v); if (l === null || l > 0.18) return v; counts.set("text", (counts.get("text") ?? 0) + 1); return flip(v, 0.78, 0.92); };
  let out = html.replace(/style="([^"]*)"/gi, (_m, css: string) => `style="${css
    .replace(/(^|;)(\s*color\s*:\s*)(#[0-9a-f]{3,6})/gi, (_x, a, b, c) => a + b + flipText(c))
    .replace(/(^|;)(\s*background(?:-color)?\s*:\s*)(#[0-9a-f]{3,6})/gi, (_x, a, b, c) => a + b + (backgrounds ? flipBg(c) : c))}"`);
  if (backgrounds) out = out.replace(/\sbgcolor="(#[0-9a-f]{3,6})"/gi, (_m, c) => ` bgcolor="${flipBg(c)}"`);
  return out;
}

// ---------------------------------------------------------------- per app

export function simulate(html: string, client: EmailClient, opts: { dark?: boolean; picturesOff?: boolean } = {}): Simulated {
  const notes: string[] = [];
  const counts = new Map<string, number>();
  const dark = !!opts.dark;
  const phone = !!CLIENTS.find((c) => c.id === client)?.phone;
  let out = html;
  let page = { background: "#ffffff", color: "#1f2933" };
  let invertAll = false;
  const listCounts = () => {
    for (const [note, n] of counts) if (note !== "bg" && note !== "text") notes.push(`${note[0].toUpperCase()}${note.slice(1)} (${n}).`);
    counts.clear();
  };

  if (client === "outlook_win") {
    // Word renders the email: no rounded corners, no max-width, no background pictures, shadows or transforms; no SVG.
    out = dropStyles(out, [RADIUS, MAXW, BGIMG, SHADOW, TRANSFORM, POSITION], counts);
    out = svgImages(out, counts);
    listCounts();
  } else if (client === "outlook_web") {
    out = dropStyles(out, [POSITION], counts);
    out = svgImages(out, counts);
    listCounts();
  } else if (client === "gmail_web" || client === "gmail_app") {
    // Gmail drops <style> blocks and class names, keeps inline styles; no SVG; clips long messages.
    const styles = (out.match(/<style\b[\s\S]*?<\/style>/gi) ?? []).length;
    if (styles) { out = out.replace(/<style\b[\s\S]*?<\/style>/gi, ""); notes.push(`<style> blocks are removed (${styles}); only inline styles count.`); }
    out = out.replace(/\sclass="[^"]*"/gi, "");
    out = dropStyles(out, [POSITION], counts);
    out = svgImages(out, counts);
    listCounts();
    const bytes = new TextEncoder().encode(html).length;
    if (bytes > GMAIL_CLIP_BYTES) notes.push(`The signature alone is ${Math.round(bytes / 1024)} KB: Gmail clips messages over 102 KB.`);
    if (html.length > GMAIL_SIGNATURE_CHARS) notes.push(`${html.length.toLocaleString()} characters: too long to save as a Gmail signature (limit ${GMAIL_SIGNATURE_CHARS.toLocaleString()}).`);
  }

  if (opts.picturesOff && client !== "designed") out = picturesOff(out, notes);

  if (dark && client !== "designed") {
    if (client === "gmail_web") {
      notes.push("Dark mode: Gmail on the web keeps the message white, so the signature looks as in light mode.");
    } else if (client === "gmail_app") {
      invertAll = true;
      notes.push("Dark mode: the Gmail app inverts every colour (pictures are kept). Brand colours change hue.");
    } else {
      out = partialDark(out, true, counts);
      page = { background: client === "apple_mail" ? "#000000" : "#1f1f1f", color: "#e6e6e6" };
      const t = counts.get("text") ?? 0, b = counts.get("bg") ?? 0;
      notes.push(`Dark mode (approximate): ${client === "apple_mail" ? "Apple Mail" : "Outlook"} darkens light backgrounds (${b}) and lightens dark text (${t}); strong colours and pictures stay.`);
    }
  }
  if (client !== "designed" && !notes.length) notes.push("No differences: everything in this signature is supported here.");
  return { html: out, notes, page, invertAll, phone };
}
