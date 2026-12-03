import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { api } from "./api";

/** Load data from the API; reload() refetches. */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const reload = useCallback(() => {
    setError(null);
    load().then(setData).catch((e: Error) => setError(e.message));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(reload, [reload]);
  return { data, error, reload };
}

export function Page({ title, intro, actions, children, wide }: { title: string; intro?: string; actions?: ReactNode; children: ReactNode; wide?: boolean }) {
  return (
    <section className={`page ${wide ? "wide" : ""}`}>
      <header className="page-head">
        <div>
          <h1>{title}</h1>
          {intro && <p className="intro">{intro}</p>}
        </div>
        {actions && <div className="page-actions">{actions}</div>}
      </header>
      {children}
    </section>
  );
}

export function ErrorNote({ error }: { error: string | null }) {
  return error ? <div className="note bad" role="alert">{error}</div> : null;
}

export function Badge({ tone = "neutral", children }: { tone?: "good" | "warn" | "bad" | "neutral" | "info"; children: ReactNode }) {
  return <span className={`badge ${tone}`}>{children}</span>;
}

/** Signature previews: no script ever runs, but links can be clicked and open in a new tab, as they do in email. */
export const LINKS_ONLY = "allow-popups allow-popups-to-escape-sandbox";
export const NEW_TAB = '<base target="_blank">';

/** Signature HTML is shown in a sandbox so template markup can never run script here. */
export function SignaturePreview({ html, height = 190 }: { html: string; height?: number }) {
  if (!html) return <div className="empty">No signature</div>;
  return <iframe className="sig-preview" sandbox={LINKS_ONLY} title="Signature preview" srcDoc={`${NEW_TAB}<body style="margin:12px;background:#fff">${html}</body>`} style={{ height }} />;
}

const STATE_TONES: Record<string, "good" | "warn" | "bad" | "neutral" | "info"> = {
  active: "good", live: "good", verified: "good", approved: "good",
  pending: "warn", scheduled: "info", draft: "neutral",
  rejected: "bad", revoked: "neutral", expired: "neutral", retired: "neutral",
  completed: "good", partial: "warn", failed: "bad", running: "info", queued: "info",
};

export function StateBadge({ state }: { state: string }) {
  const text = (state.charAt(0).toUpperCase() + state.slice(1)).replace(/_/g, " ");
  return <Badge tone={STATE_TONES[state] ?? "neutral"}>{text}</Badge>;
}

export const FLAG_TEXT: Record<string, string> = {
  no_approval: "No approval on record",
  unused_90_days: "Not used in 90 days",
};

export function flagText(flag: string): string {
  if (FLAG_TEXT[flag]) return FLAG_TEXT[flag];
  const m = flag.match(/^older_than_(\d+)_days$/);
  return m ? `Older than ${m[1]} days` : flag;
}

export const PERMISSION_TEXT: Record<string, string> = {
  full_access: "Full access",
  send_as: "Send as",
  send_on_behalf: "Send on behalf",
};

export function ScoreBadge({ score, grade }: { score: number; grade?: string }) {
  const tone = score >= 90 ? "good" : score >= 70 ? "info" : score >= 50 ? "warn" : "bad";
  return <Badge tone={tone}>{grade ? `${grade} · ` : ""}{score}/100</Badge>;
}

const SEVERITY_TONE: Record<string, "bad" | "warn" | "info" | "neutral"> = {
  critical: "bad", error: "bad", warning: "warn", info: "info",
};

export function SeverityBadge({ severity }: { severity: string }) {
  const text = severity.charAt(0).toUpperCase() + severity.slice(1);
  return <Badge tone={SEVERITY_TONE[severity] ?? "neutral"}>{text}</Badge>;
}

export function Toggle({ checked, onChange, label, disabled, ariaLabel }: { checked: boolean; onChange: (v: boolean) => void; label: ReactNode; disabled?: boolean; ariaLabel?: string }) {
  return (
    <label className={`toggle ${disabled ? "disabled" : ""}`}>
      <input type="checkbox" role="switch" aria-label={ariaLabel} checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      <span className="toggle-track" aria-hidden="true"><span className="toggle-thumb" /></span>
      <span>{label}</span>
    </label>
  );
}

export function StatTile({ label, value, note, tone }: { label: string; value: ReactNode; note?: string; tone?: "good" | "warn" | "bad" }) {
  return (
    <div className="stat">
      <div className="stat-label">{label}</div>
      <div className={`stat-value ${tone ?? ""}`}>{value}</div>
      {note && <div className="stat-note">{note}</div>}
    </div>
  );
}

/** Run an action and report success or failure in one place. */
export function useAction(after?: () => void) {
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async (fn: () => Promise<unknown>, message?: string) => {
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      await fn();
      if (message) setNotice(message);
      after?.();
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  };
  const Notes = () => (
    <>
      <ErrorNote error={error} />
      {notice && <div className="note good" role="status">{notice}</div>}
    </>
  );
  return { run, busy, error, notice, Notes };
}

export function toLocalInput(value: string | null): string {
  if (!value) return "";
  const d = new Date(value.endsWith("Z") ? value : `${value}Z`);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function fromLocalInput(value: string): string | null {
  return value ? new Date(value).toISOString() : null;
}

/** Right-side editing pane (CodeTwo-style). Closes on Escape or backdrop click. */
export function Drawer({ title, onClose, children, footer, width }: { title: ReactNode; onClose: () => void; children: ReactNode; footer?: ReactNode; width?: number }) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onClose]);
  return (
    <>
      <div className="drawer-backdrop" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-modal="true" aria-label={typeof title === "string" ? title : undefined} style={width ? { width: `min(${width}px, 100vw)` } : undefined}>
        <div className="drawer-head"><h2>{title}</h2><button className="icon" aria-label="Close" onClick={onClose}>✕</button></div>
        <div className="drawer-body">{children}</div>
        {footer && <div className="drawer-foot">{footer}</div>}
      </aside>
    </>
  );
}

/** Half-size, non-interactive rendering of a signature for lists. */
export function SignatureThumb({ html, height = 132 }: { html: string; height?: number }) {
  return (
    <div className="sig-thumb" style={{ height }}>
      {html ? <iframe sandbox="" tabIndex={-1} aria-hidden="true" title="" scrolling="no" style={{ height: height / 0.65 }}
        srcDoc={`<!doctype html><html><body style="margin:16px;background:#fff;overflow:hidden">${html}</body></html>`} /> : <div className="sub" style={{ padding: 12 }}>No preview</div>}
    </div>
  );
}

export type PreviewLook = "desktop" | "mobile" | "dark";

/** A signature as recipients see it: on a desktop, on a phone (Apple Mail and Gmail shrink a wider
 * signature to the screen), or in dark mode. Dark mode is an approximation of the full colour inversion
 * Outlook.com and Apple Mail apply; Outlook for Windows and Gmail treat colours differently. */
export function EmailPreview({ html, look, height = 260 }: { html: string; look: PreviewLook; height?: number }) {
  const phone = look === "mobile";
  const dark = look === "dark";
  const body = dark
    ? `<body style="margin:16px;background:#1e1e1e;"><div style="filter:invert(1) hue-rotate(180deg);background:#fff;"><style>img{filter:invert(1) hue-rotate(180deg)}</style>${html}</div></body>`
    : phone
      ? `<body style="margin:0;background:#fff;"><div style="padding:12px;transform:scale(${(375 - 24) / 600});transform-origin:0 0;width:600px;">${html}</div></body>`
      : `<body style="margin:16px;background:#fff">${html}</body>`;
  return (
    <div className={`email-preview ${look}`} style={{ height }}>
      {html ? <iframe sandbox={LINKS_ONLY} title="Signature preview" style={{ width: phone ? 375 : "100%", height: "100%" }}
        srcDoc={`<!doctype html><html><head><meta name="viewport" content="width=device-width">${NEW_TAB}</head>${body}</html>`} /> : <div className="sub" style={{ padding: 12 }}>Loading…</div>}
    </div>
  );
}

/** Shows HTML designed for a fixed width (a banner) shrunk to fit its container, never cropped or scrolled. */
export function FitPreview({ html, width = 620, height = 150 }: { html: string; width?: number; height?: number }) {
  const ref = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(0.45);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const fit = () => setScale(Math.min(1, el.clientWidth / width));
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    return () => ro.disconnect();
  }, [width]);
  return (
    <div ref={ref} className="fit-preview" style={{ height: Math.round(height * scale) }}>
      <iframe sandbox="" tabIndex={-1} aria-hidden="true" title="" scrolling="no" style={{ width, height, transform: `scale(${scale})` }}
        srcDoc={`<!doctype html><html><body style="margin:8px;background:#fff;overflow:hidden">${html}</body></html>`} />
    </div>
  );
}

/** Grey placeholder lines shown while a section loads, so the layout doesn't jump. */
export function Skeleton({ lines = 3, height = 14 }: { lines?: number; height?: number }) {
  return (
    <div className="skeleton" aria-busy="true" aria-label="Loading">
      {Array.from({ length: lines }, (_, n) => <span key={n} style={{ height, width: `${n === lines - 1 ? 60 : 100}%` }} />)}
    </div>
  );
}

/** One-sentence empty state with an optional next action. */
export function EmptyState({ title, detail, action }: { title: string; detail?: string; action?: ReactNode }) {
  return (
    <div className="empty-state">
      <strong>{title}</strong>
      {detail && <p>{detail}</p>}
      {action && <div className="empty-action">{action}</div>}
    </div>
  );
}

interface ConfirmOptions { title: string; detail?: string; confirm?: string; danger?: boolean }

/**
 * In-app confirm dialog (replaces window.confirm, which looks foreign and blocks the page).
 * const [ask, dialog] = useConfirm();  if (await ask({ title: "Delete?" })) …;  render {dialog}
 */
export function useConfirm(): [(o: ConfirmOptions) => Promise<boolean>, ReactNode] {
  const [open, setOpen] = useState<(ConfirmOptions & { resolve: (v: boolean) => void }) | null>(null);
  const ask = useCallback((o: ConfirmOptions) => new Promise<boolean>((resolve) => setOpen({ ...o, resolve })), []);
  const close = (v: boolean) => { open?.resolve(v); setOpen(null); };
  const okRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    okRef.current?.focus();
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") close(false); };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  });
  const dialog = open && (
    <div className="confirm-backdrop" onMouseDown={() => close(false)}>
      <div className="confirm" role="alertdialog" aria-modal="true" aria-labelledby="confirm-title" onMouseDown={(e) => e.stopPropagation()}>
        <h2 id="confirm-title">{open.title}</h2>
        {open.detail && <p>{open.detail}</p>}
        <div className="confirm-actions">
          <button className="secondary" onClick={() => close(false)}>Cancel</button>
          <button ref={okRef} className={open.danger ? "danger-solid" : ""} onClick={() => close(true)}>{open.confirm ?? "Continue"}</button>
        </div>
      </div>
    </div>
  );
  return [ask, dialog];
}

/** An email address that may wrap before the @ when its column is narrow (use in .addr-table). */
export function breakable(email: string): ReactNode {
  const i = email.indexOf("@");
  return i < 0 ? email : <>{email.slice(0, i)}<wbr />{email.slice(i)}</>;
}

/** Upload a PNG, JPEG or GIF to SignGuard; calls onUploaded with its public address (/img/...). */
/** An image file as the upload endpoints take it; checks the size first. */
export async function photoFile(file: File): Promise<{ filename: string; data_base64: string }> {
  if (file.size > 512 * 1024) throw new Error("Images must be 512 KB or smaller");
  const data = await new Promise<string>((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(",", 2)[1] ?? "");
    r.onerror = () => reject(new Error("The file couldn't be read"));
    r.readAsDataURL(file);
  });
  return { filename: file.name, data_base64: data };
}

export function ImageUpload({ onUploaded, disabled, label = "Upload image", crop, upload }: {
  onUploaded: (url: string) => void; disabled?: boolean; label?: string;
  /** Crop before uploading: photos to a circle or square; "free" for logos and images (choose the frame). */
  crop?: "circle" | "square" | "free";
  /** Upload somewhere else than /assets (e.g. /me/photo); returns the address. */
  upload?: (file: File) => Promise<string>;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [cropping, setCropping] = useState<File | null>(null);
  const send = async (file: File) => {
    setBusy(true); setError(null);
    try {
      onUploaded(upload ? await upload(file) : (await api<{ url: string }>("/assets", { body: await photoFile(file) })).url);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  // GIFs keep their animation, so they're never cropped.
  const pick = (file: File) => (crop && file.type !== "image/gif" ? setCropping(file) : send(file));
  return (
    <span className="image-upload">
      <label className={`file-button small ${disabled || busy ? "disabled" : ""}`}>
        {busy ? "Uploading…" : label}
        <input type="file" accept="image/png,image/jpeg,image/gif" disabled={disabled || busy}
          onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) pick(f); }} />
      </label>
      {error && <span className="field-error">{error}</span>}
      {cropping && crop && (
        <PhotoCropper source={cropping} shape={crop} onCancel={() => setCropping(null)}
          onDone={(f) => { setCropping(null); send(f); }} />
      )}
    </span>
  );
}

/** Re-crop a photo that's already uploaded (a SignGuard /img/ address or any image the browser may read). */
export function AdjustPhoto({ url, onUploaded, disabled, shape = "circle", upload, label = "Adjust photo" }: {
  url: string; onUploaded: (url: string) => void; disabled?: boolean; shape?: "circle" | "square" | "free"; upload?: (file: File) => Promise<string>; label?: string;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const done = async (file: File) => {
    setOpen(false); setBusy(true); setError(null);
    try { onUploaded(upload ? await upload(file) : (await api<{ url: string }>("/assets", { body: await photoFile(file) })).url); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };
  return (
    <span className="image-upload">
      <button type="button" className="link-button" disabled={disabled || busy} onClick={() => setOpen(true)}>{busy ? "Saving…" : label}</button>
      {error && <span className="field-error">{error}</span>}
      {open && <PhotoCropper source={url} shape={shape} onCancel={() => setOpen(false)} onDone={done} />}
    </span>
  );
}

const CROP_VIEW = 280;  // on-screen frame (px), the longer side
const CROP_OUT = 400;   // saved photo (px): sharp at up to 200 px in a signature on high-density screens
/** Frames for logos and images: width / height (0 = the picture's own shape). */
const FRAMES: [string, number][] = [["Original", 0], ["Wide 3:1", 3], ["4:3", 4 / 3], ["Square", 1]];

/** Zoom and drag a picture inside a frame; saves exactly what's in the frame. Photos use a round or
 * square frame (saved as JPEG); logos and images ("free") choose a frame and keep transparency (PNG). */
export function PhotoCropper({ source, shape, onCancel, onDone }: {
  source: File | string; shape: "circle" | "square" | "free"; onCancel: () => void; onDone: (file: File) => void;
}) {
  const [aspect, setAspect] = useState(shape === "free" ? 0 : 1);
  const [img, setImg] = useState<HTMLImageElement | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [zoom, setZoom] = useState(1);
  const [pos, setPos] = useState({ x: 0, y: 0 });  // image centre offset from the frame centre (frame px)
  const drag = useRef<{ x: number; y: number; px: number; py: number } | null>(null);
  useEffect(() => {
    const url = typeof source === "string" ? source : URL.createObjectURL(source);
    const i = new Image();
    if (typeof source === "string") i.crossOrigin = "anonymous";
    i.onload = () => setImg(i);
    i.onerror = () => setError("This picture couldn't be opened for cropping. Upload it again instead.");
    i.src = url;
    return () => { if (typeof source !== "string") URL.revokeObjectURL(url); };
  }, [source]);
  // The frame: width/height on screen. "Original" uses the picture's own shape.
  const ratio = aspect || (img ? img.naturalWidth / img.naturalHeight : 1);
  const fw = ratio >= 1 ? CROP_VIEW : Math.round(CROP_VIEW * ratio), fh = ratio >= 1 ? Math.round(CROP_VIEW / ratio) : CROP_VIEW;
  // At zoom 1 the picture just covers the frame.
  const cover = img ? Math.max(fw / img.naturalWidth, fh / img.naturalHeight) : 1;
  const scale = cover * zoom;
  const w = img ? img.naturalWidth * scale : 0, h = img ? img.naturalHeight * scale : 0;
  // The picture moves freely; it only has to keep a corner inside the frame, so it can't be lost.
  const clamp = (p: { x: number; y: number }) => {
    const mx = Math.max(Math.abs(w - fw) / 2, (w + fw) / 2 - 24), my = Math.max(Math.abs(h - fh) / 2, (h + fh) / 2 - 24);
    return { x: Math.max(-mx, Math.min(mx, p.x)), y: Math.max(-my, Math.min(my, p.y)) };
  };
  useEffect(() => { setPos((p) => clamp(p)); }, [zoom, img, aspect]); // eslint-disable-line react-hooks/exhaustive-deps
  const nudge = (dx: number, dy: number) => setPos((p) => clamp({ x: p.x + dx, y: p.y + dy }));
  const save = () => {
    if (!img) return;
    const free = shape === "free";
    // Logos keep their own resolution (up to 800 px wide); photos are saved at 400 x 400.
    const k = free ? Math.min(800 / fw, 1 / scale) : CROP_OUT / CROP_VIEW;
    const c = document.createElement("canvas");
    c.width = Math.max(1, Math.round(fw * k)); c.height = Math.max(1, Math.round(fh * k));
    const ctx = c.getContext("2d")!;
    if (!free) { ctx.fillStyle = "#ffffff"; ctx.fillRect(0, 0, c.width, c.height); }
    ctx.drawImage(img, (fw / 2 + pos.x - w / 2) * k, (fh / 2 + pos.y - h / 2) * k, w * k, h * k);
    try {
      c.toBlob((b) => {
        if (!b) { setError("The picture couldn't be saved. Try another one."); return; }
        if (b.size > 512 * 1024) { setError("The cropped picture is over 512 KB. Zoom in a little, or use a smaller picture."); return; }
        onDone(new File([b], free ? "image.png" : "photo.jpg", { type: free ? "image/png" : "image/jpeg" }));
      }, free ? "image/png" : "image/jpeg", 0.9);
    } catch {
      setError("This picture is hosted somewhere that doesn't allow editing. Upload it again instead.");
    }
  };
  return (
    <div className="crop-backdrop" role="dialog" aria-modal="true" aria-label="Crop photo" onKeyDown={(e) => {
      if (e.key === "Escape") onCancel();
      const step = e.shiftKey ? 10 : 2;
      if (e.key === "ArrowLeft") nudge(-step, 0); if (e.key === "ArrowRight") nudge(step, 0);
      if (e.key === "ArrowUp") nudge(0, -step); if (e.key === "ArrowDown") nudge(0, step);
    }}>
      <div className="crop-box">
        <h2>{shape === "free" ? "Crop image" : "Crop photo"}</h2>
        <p className="sub">{shape === "free" ? "Choose a frame, drag the picture to place it and zoom to trim the edges." : `Drag the picture to place it, and zoom to frame the face. The ${shape === "circle" ? "circle" : "square"} shows what the signature uses.`}</p>
        {shape === "free" && <div className="seg" style={{ marginBottom: 6 }}>{FRAMES.map(([l, a]) => (
          <button key={l} type="button" className={aspect === a ? "on" : ""} onClick={() => { setAspect(a); setZoom(1); setPos({ x: 0, y: 0 }); }}>{l}</button>
        ))}</div>}
        {error ? <div className="note bad">{error}</div> : (
          <div className={`crop-frame ${shape === "free" ? "square checker" : shape}`} style={{ width: fw, height: fh }} tabIndex={0}
            aria-label="Picture position: drag, or use the arrow keys"
            onPointerDown={(e) => { (e.target as HTMLElement).setPointerCapture?.(e.pointerId); drag.current = { x: e.clientX, y: e.clientY, px: pos.x, py: pos.y }; }}
            onPointerMove={(e) => { if (drag.current) setPos(clamp({ x: drag.current.px + e.clientX - drag.current.x, y: drag.current.py + e.clientY - drag.current.y })); }}
            onPointerUp={() => { drag.current = null; }}
            onWheel={(e) => setZoom((z) => Math.max(0.4, Math.min(4, z - e.deltaY * 0.002)))}>
            {img && <img src={img.src} alt="" draggable={false}
              style={{ width: w, height: h, left: fw / 2 + pos.x - w / 2, top: fh / 2 + pos.y - h / 2 }} />}
            <span className="crop-mask" />
          </div>
        )}
        <label className="crop-zoom">Zoom
          <input type="range" min={0.4} max={4} step={0.01} value={zoom} disabled={!img} onChange={(e) => setZoom(Number(e.target.value))} />
        </label>
        <div className="row tight" style={{ justifyContent: "flex-end" }}>
          <button className="secondary" onClick={() => { setZoom(1); setPos({ x: 0, y: 0 }); }} disabled={!img}>Reset</button>
          <button className="secondary" onClick={onCancel}>Cancel</button>
          <button onClick={save} disabled={!img || !!error}>Use this photo</button>
        </div>
      </div>
    </div>
  );
}

type SortValue = string | number | null | undefined;

/** Sortable table columns: click a header to sort, click again to reverse. Headers carry aria-sort. */
export function useSort<T>(rows: T[], getters: Record<string, (r: T) => SortValue>, initial: { key: string; dir: "asc" | "desc" }) {
  const [sort, setSort] = useState(initial);
  const get = getters[sort.key];
  const sorted = get ? [...rows].sort((a, b) => {
    const x = get(a) ?? "", y = get(b) ?? "";
    const c = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true, sensitivity: "base" });
    return sort.dir === "asc" ? c : -c;
  }) : rows;
  const th = (key: string, label: string, className?: string) => (
    <th className={className} aria-sort={sort.key === key ? (sort.dir === "asc" ? "ascending" : "descending") : "none"}>
      <button type="button" className="th-sort" onClick={() => setSort((s) => ({ key, dir: s.key === key && s.dir === "asc" ? "desc" : "asc" }))}>
        {label}<span aria-hidden="true" className="th-arrow">{sort.key === key ? (sort.dir === "asc" ? "▲" : "▼") : "↕"}</span>
      </button>
    </th>
  );
  return { sorted, th };
}

/** Text filter over the given fields of each row (case-insensitive, every word must match). */
export function matches(query: string, ...fields: (string | null | undefined)[]): boolean {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const hay = fields.filter(Boolean).join(" ").toLowerCase();
  return words.every((w) => hay.includes(w));
}

/** A search box with the "x of y" count, for list pages. */
export function ListSearch({ value, onChange, placeholder, shown, total, children }: {
  value: string; onChange: (v: string) => void; placeholder: string; shown: number; total: number; children?: ReactNode;
}) {
  return (
    <div className="toolbar">
      <input className="search" type="search" placeholder={placeholder} aria-label={placeholder} value={value} onChange={(e) => onChange(e.target.value)} />
      {children}
      <span className="spacer" />
      <span className="sub nowrap" aria-live="polite">{shown === total ? `${total}` : `${shown} of ${total}`}</span>
    </div>
  );
}
