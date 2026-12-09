/**
 * One set of copy and download actions, used wherever a signature (and, for occasions, a message) is shown.
 * See copySignature.ts for what each one puts on the clipboard.
 */
import { useState } from "react";
import {
  copyAsImage, copyFormatted, copyHtmlSource, copyMessageAndSignature, copyMessageOnly, downloadHtml, downloadPng,
  type CopyResult,
} from "./copySignature";

type Action = "signature" | "image" | "both" | "message" | "png" | "html" | "source";

const DONE: Record<Action, string> = {
  signature: "Signature copied: paste it into Outlook, Gmail or any rich-text editor. Links stay clickable.",
  image: "Copied as a picture: it pastes as one image (links don't work in a picture).",
  both: "Message and signature copied: paste into a new email, then add the subject.",
  message: "Message copied (without a signature).",
  png: "PNG downloaded.",
  html: "HTML downloaded.",
  source: "HTML source copied.",
};

export function CopyActions({ signatureHtml, messageHtml, name, small, showSource, onCopied }: {
  signatureHtml: string;
  /** An occasion message to go above the signature; enables the message options. */
  messageHtml?: string;
  /** File name for downloads, without extension. */
  name: string;
  small?: boolean;
  /** Also offer "Copy HTML source" (for admins pasting into a console). */
  showSource?: boolean;
  /** After a message was copied (to record that it was used). */
  onCopied?: (what: Action) => void;
}) {
  const [busy, setBusy] = useState<Action | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const run = async (what: Action, fn: () => Promise<CopyResult>) => {
    setBusy(what); setMsg(null);
    try {
      const r = await fn();
      setMsg(r.ok ? { ok: true, text: DONE[what] + (r.note ? ` ${r.note}` : "") } : { ok: false, text: r.error });
      if (r.ok) onCopied?.(what);
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message });
    } finally {
      setBusy(null);
    }
  };
  const cls = (primary: boolean) => `${primary ? "" : "secondary"} ${small ? "small" : ""}`.trim();
  const none = !signatureHtml.trim();
  const message = messageHtml?.trim() ? messageHtml : "";
  return (
    <div className="copy-actions">
      <div className="row tight" role="group" aria-label="Copy and download">
        {message && <button type="button" className={cls(true)} disabled={!!busy || none} onClick={() => run("both", () => copyMessageAndSignature(message, signatureHtml))}>
          {busy === "both" ? "Copying…" : "Copy message + signature"}</button>}
        {message && <button type="button" className={cls(false)} disabled={!!busy} onClick={() => run("message", () => copyMessageOnly(message))}>
          {busy === "message" ? "Copying…" : "Copy message only"}</button>}
        <button type="button" className={cls(!message)} disabled={!!busy || none} onClick={() => run("signature", () => copyFormatted(signatureHtml))}>
          {busy === "signature" ? "Copying…" : "Copy signature"}</button>
        <button type="button" className={cls(false)} disabled={!!busy || none} title="One high-resolution picture with a transparent background"
          onClick={() => run("image", () => copyAsImage(signatureHtml))}>{busy === "image" ? "Making picture…" : "Copy as image"}</button>
        <button type="button" className={`ghost ${small ? "small" : ""}`} disabled={!!busy || none} onClick={() => run("png", () => downloadPng(signatureHtml, name))}>
          {busy === "png" ? "Making picture…" : "Download PNG"}</button>
        <button type="button" className={`ghost ${small ? "small" : ""}`} disabled={!!busy || none}
          title={message ? "The message and signature as an HTML page" : "The signature as an HTML page"}
          onClick={() => run("html", () => downloadHtml(message ? `${message}<br>${signatureHtml}` : signatureHtml, name))}>Download HTML</button>
        {showSource && <button type="button" className={`ghost ${small ? "small" : ""}`} disabled={!!busy || none} onClick={() => run("source", () => copyHtmlSource(signatureHtml))}>Copy HTML source</button>}
      </div>
      {msg && <div className={`note ${msg.ok ? "good" : "bad"}`} role={msg.ok ? "status" : "alert"}>{msg.ok ? "✓ " : ""}{msg.text}</div>}
    </div>
  );
}

const MENU: { id: Action; label: string; hint: string }[] = [
  { id: "signature", label: "Copy signature", hint: "Formatted, with clickable links: paste into Outlook or Gmail" },
  { id: "image", label: "Copy as image", hint: "One high-resolution picture (links don't work in a picture)" },
  { id: "source", label: "Copy HTML source", hint: "The signature's HTML code" },
  { id: "png", label: "Download PNG", hint: "Transparent picture file" },
  { id: "html", label: "Download HTML", hint: "The signature as a web page" },
];

/** A compact "Copy ▾" menu for lists (every signature card). */
export function CopyMenu({ html, name, label = "Copy" }: { html: string; name: string; label?: string }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const act = async (id: Action) => {
    setOpen(false); setBusy(true); setMsg(null);
    try {
      const fn = { signature: copyFormatted, image: copyAsImage, source: copyHtmlSource,
        png: (h: string) => downloadPng(h, name), html: (h: string) => downloadHtml(h, name) }[id as "signature" | "image" | "source" | "png" | "html"];
      const r = await fn(html);
      setMsg(r.ok ? { ok: true, text: id === "png" || id === "html" ? "Downloaded" : "Copied" + (r.note ? `. ${r.note}` : "") } : { ok: false, text: r.error });
      if (r.ok) setTimeout(() => setMsg(null), 4000);
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  return (
    <span className="dl-menu copy-menu" onClick={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape") setOpen(false); }}>
      <button type="button" className="secondary small" aria-haspopup="menu" aria-expanded={open} disabled={!html.trim() || busy}
        aria-label={`${label} ${name}`} onClick={() => setOpen(!open)}>{busy ? "Working…" : `${label} ▾`}</button>
      {open && (
        <div className="menu" role="menu" onMouseLeave={() => setOpen(false)}>
          {MENU.map((m) => (
            <button key={m.id} type="button" role="menuitem" className="menu-item" onClick={() => act(m.id)}>
              <strong>{m.label}</strong><span className="sub">{m.hint}</span>
            </button>
          ))}
        </div>
      )}
      {msg && <span className={msg.ok ? "sub copy-ok" : "note bad"} role={msg.ok ? "status" : "alert"}>{msg.ok ? "✓ " : ""}{msg.text}</span>}
    </span>
  );
}
