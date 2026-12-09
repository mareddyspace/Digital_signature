import "./SignatureEditor.css";
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type DragEvent, type KeyboardEvent as ReactKeyboardEvent, type MouseEvent as ReactMouseEvent, type ReactNode } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, fmt, isFreeform, type AnyDesign, type Brand, type ComplianceReport, type Design, type DesignBlock, type DesignColumn, type DesignRow, type BlockType, type Employee, type FreeNode, type FreeformDesign } from "../api";
import FreeformStudio from "./FreeformStudio";
import { CLIENTS, simulate, type EmailClient } from "../emailClients";
import { AdjustPhoto, Badge, Drawer, EmailPreview, ImageUpload, type PreviewLook, ScoreBadge, SeverityBadge, SignatureThumb, StateBadge, useConfirm, useLoad, LINKS_ONLY, NEW_TAB } from "../ui";
import type { TemplateRow } from "./Signatures";

// ---------------------------------------------------------------- metadata

const FONTS = [
  "Arial, Helvetica, sans-serif", "Helvetica, Arial, sans-serif", "Verdana, Geneva, sans-serif",
  "Tahoma, Geneva, sans-serif", "'Segoe UI', Arial, sans-serif", "Georgia, 'Times New Roman', serif",
  "'Times New Roman', Times, serif", "'Trebuchet MS', Arial, sans-serif", "Calibri, Arial, sans-serif",
];
const TOOLBOX: { group: string; items: { type: BlockType; label: string; hint: string }[] }[] = [
  { group: "Personal fields", items: [
    { type: "name", label: "Name", hint: "Display name" },
    { type: "title", label: "Job title", hint: "Title and department" },
    { type: "contact", label: "Contact fields", hint: "Phone, mobile, email, web" },
    { type: "delegation", label: "On behalf of", hint: "Only on delegated email" },
  ] },
  { group: "Images", items: [
    { type: "logo", label: "Logo", hint: "From the brand kit" },
    { type: "photo", label: "Photo", hint: "Each person's photo" },
    { type: "image", label: "Image", hint: "Upload any picture" },
  ] },
  { group: "Company", items: [
    { type: "address", label: "Address", hint: "From the brand kit" },
    { type: "social", label: "Social links", hint: "From the brand kit" },
  ] },
  { group: "Content", items: [
    { type: "text", label: "Text", hint: "Tagline or note" },
    { type: "button", label: "Button", hint: "Call to action" },
    { type: "divider", label: "Divider", hint: "Horizontal line" },
    { type: "spacer", label: "Spacer", hint: "Vertical space" },
    { type: "emoji", label: "Emoji", hint: "Sun, night or cloud" },
    { type: "feedback", label: "Feedback", hint: "Great / OK / Poor" },
  ] },
  { group: "Placed by rules", items: [
    { type: "verification", label: "Verification code", hint: "External email only" },
    { type: "banner", label: "Campaign banner", hint: "Chosen per email" },
    { type: "disclaimer", label: "Disclaimers", hint: "Chosen per email" },
  ] },
];
export const LABEL: Record<string, string> = Object.fromEntries(TOOLBOX.flatMap((g) => g.items.map((i) => [i.type, i.label])));
/** key, name, Brand kit field (null: only a link typed in the signature), short mark, own colour. Matches designer.py. */
const NETWORKS: [string, string, keyof Brand | null, string, string][] = [
  ["linkedin", "LinkedIn", "linkedin_url", "in", "#0a66c2"], ["twitter", "X", "twitter_url", "X", "#000000"],
  ["facebook", "Facebook", "facebook_url", "f", "#1877f2"], ["instagram", "Instagram", "instagram_url", "IG", "#c13584"],
  ["youtube", "YouTube", "youtube_url", "YT", "#ff0000"], ["github", "GitHub", null, "GH", "#24292f"],
  ["whatsapp", "WhatsApp", null, "WA", "#25d366"], ["tiktok", "TikTok", null, "TT", "#010101"],
  ["website", "Website", "website", "www", "#5b6b7c"],
];
const SOCIAL_SIZE: Record<string, number> = { small: -3, medium: -1, large: 1 };
/** Logo versions a Brand kit can hold (match designer.LOGO_VARIANTS). */
export const LOGO_VERSIONS: [string, string][] = [["stacked", "Stacked"], ["icon", "Icon only"], ["mono", "Mono"], ["light", "For light backgrounds"], ["dark", "For dark backgrounds"]];
const rowId = () => `r${Date.now().toString(36)}${(seq++).toString(36)}`;
const COLUMN: DesignColumn = { width: 0, align: "left", valign: "top" };
const CONTACT = ["phone", "mobile", "email", "website"];
/** The emoji element's only choices: value, name, character. Matches EMOJIS in backend/app/designer.py. */
const EMOJIS: [string, string, string][] = [["sun", "Sun", "\u2600\uFE0F"], ["night", "Night", "\uD83C\uDF19"], ["cloud", "Cloud", "\u2601\uFE0F"]];
/** Elements whose words are typed in the designer (double-click on the canvas). */
const TYPED: Partial<Record<BlockType, string>> = { text: "text", button: "label", name: "text", title: "text", address: "text" };
/** Typed text as the server uses it: spaces collapsed; "" means each person's own value. */
const typedText = (v: unknown) => String(v ?? "").split(/\s+/).filter(Boolean).join(" ");
const NEW_KEY = "application/x-signguard-new";
let seq = 0;
const MOVE_KEY = "application/x-signguard-move";

const newId = () => `b${Date.now().toString(36)}${(seq++).toString(36)}`;

// ---------------------------------------------------------------- history (undo/redo)

function useHistory(initial: AnyDesign | null) {
  const [state, setState] = useState<{ past: AnyDesign[]; now: AnyDesign | null; future: AnyDesign[] }>({ past: [], now: initial, future: [] });
  const last = useRef<{ key: string; at: number }>({ key: "", at: 0 });
  /** Typing in one field within a second counts as one undo step. */
  const commit = useCallback((d: AnyDesign, key = "") => {
    // Decide outside the state updater: React may run an updater twice, and a side effect in it
    // made every edit look like a repeat of the one before, so nothing was ever recorded.
    const t = Date.now();
    const coalesce = !!key && last.current.key === key && t - last.current.at < 1000;
    last.current = { key, at: t };
    setState((s) => (!s.now ? { past: [], now: d, future: [] }
      : { past: coalesce ? s.past : [...s.past.slice(-49), s.now], now: d, future: [] }));
  }, []);
  /** Replace the current design without an undo step (a text box growing to fit its text). */
  const patch = useCallback((d: AnyDesign) => setState((s) => ({ ...s, now: d })), []);
  const reset = useCallback((d: AnyDesign | null) => setState({ past: [], now: d, future: [] }), []);
  const undo = useCallback(() => setState((s) => s.past.length && s.now ? { past: s.past.slice(0, -1), now: s.past[s.past.length - 1], future: [s.now, ...s.future] } : s), []);
  const redo = useCallback(() => setState((s) => s.future.length && s.now ? { past: [...s.past, s.now], now: s.future[0], future: s.future.slice(1) } : s), []);
  return { design: state.now, commit, patch, reset, undo, redo, canUndo: state.past.length > 0, canRedo: state.future.length > 0 };
}

// ---------------------------------------------------------------- page

type Mode = "design" | "html" | "history" | "preview";
interface Version { id: number; number: number; status: string; created_by: string; created_at: string; decided_by: string | null; decided_at: string | null; note?: string }

export default function SignatureEditor({ me }: { me: Employee }) {
  const [ask, confirmDialog] = useConfirm();
  const { id } = useParams();
  const tid = Number(id);
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [tpl, setTpl] = useState<TemplateRow | null>(null);
  const people = useLoad(() => api<Employee[]>("/employees"));
  const brand = useLoad(() => api<Brand>("/brand"));
  const approval = useLoad(() => api<{ mode: string; admins?: number }>("/settings/approval").catch(() => ({ mode: "two_admins", admins: undefined })));
  const approvalMode = approval.data?.mode ?? "two_admins";
  // "Two admins" with only one admin: nobody can ever approve that admin's own change.
  const soloAdmin = approvalMode === "two_admins" && approval.data?.admins !== undefined && approval.data.admins < 2;
  const hist = useHistory(null);
  const anyDesign = hist.design;
  // Rows-and-columns designs use the designer below; freeform ones use FreeformStudio.
  const design = anyDesign && !isFreeform(anyDesign) ? anyDesign : null;
  const ff = isFreeform(anyDesign) ? anyDesign : null;
  const [layoutProblems, setLayoutProblems] = useState<string[]>([]);
  const [savedJSON, setSavedJSON] = useState("null");
  const [saveState, setSaveState] = useState<"idle" | "saving" | "saved" | "error">("idle");
  const [savedAt, setSavedAt] = useState("");
  const [html, setHtml] = useState("");
  const [mode, setMode] = useState<Mode>(params.get("panel") === "history" ? "history" : "design");
  const [selected, setSelectedBlock] = useState<string | null>(null);
  const [selectedRow, setSelectedRow] = useState<string | null>(null);
  // One thing is selected at a time: an element or a row.
  const setSelected = (id: string | null) => { setSelectedBlock(id); if (id) setSelectedRow(null); };
  const selectRow = (id: string | null) => { setSelectedRow(id); if (id) setSelectedBlock(null); };
  const [previewAs, setPreviewAs] = useState(me.email);
  const [audience, setAudience] = useState<"external" | "internal">("external");
  const [onBehalf, setOnBehalf] = useState("");
  const [device, setDevice] = useState<"desktop" | "mobile">("desktop");
  // Preview a new email or a reply: elements can be set to show on only one of them.
  const [conversation, setConversation] = useState<"new" | "reply">("new");
  const [rendered, setRendered] = useState("");
  const [report, setReport] = useState<ComplianceReport | null>(null);
  const [fixing, setFixing] = useState(false);
  const [problems, setProblems] = useState<string[]>([]);
  const [showPreview, setShowPreview] = useState(true);
  const [sidePanel, setSidePanel] = useState<"props" | "checks">("props");
  const [versions, setVersions] = useState<Version[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [rejectNote, setRejectNote] = useState("");
  // Dashed outlines, tags and drop gaps on the canvas; off shows the design as recipients see it.
  const [guides, setGuides] = useState(true);
  // Bumped when a person's details change here (their photo), so the preview renders again.
  const [renderTick, setRenderTick] = useState(0);
  // Design protection from the server: elements of the approved design only an admin may change.
  const [protection, setProtection] = useState<{ protected_ids: string[]; can_change: boolean; has_approved: boolean } | null>(null);

  const canEdit = me.role === "admin" || me.role === "dept_admin";
  const latest = tpl?.latest;
  const pending = latest?.status === "pending";
  const readOnly = !canEdit || pending;
  const person = people.data?.find((p) => p.email === previewAs) ?? people.data?.[0];
  /** Locked for me: a protected element of the approved design, or one an admin locked, when I'm not an admin. */
  const lockedForMe = (id: string) => !!protection && !protection.can_change && protection.has_approved && protection.protected_ids.includes(id);

  const load = useCallback(async () => {
    const all = await api<TemplateRow[]>("/templates");
    const t = all.find((x) => x.id === tid) ?? null;
    setTpl(t);
    if (t) {
      setHtml(t.latest?.html ?? t.live_html ?? "");
      hist.reset(t.latest?.design ?? null);
      setSavedJSON(JSON.stringify(t.latest?.design ?? null));
      setMode((m) => (m === "history" ? m : t.latest?.design ? "design" : "html"));
      api<Version[]>(`/templates/${t.id}/versions`).then(setVersions).catch(() => setVersions([]));
      api<{ protected_ids: string[]; can_change: boolean; has_approved: boolean }>(`/templates/${t.id}/protection`).then(setProtection).catch(() => setProtection(null));
    }
  }, [tid]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { load().catch((e: Error) => setError(e.message)); }, [load]);

  // Compile the design (server is the single compiler), then render it for a real person.
  const renderSeq = useRef(0);
  useEffect(() => {
    if (!tpl) return;
    const mine = ++renderSeq.current;
    const t = setTimeout(async () => {
      try {
        let source = html;
        if (anyDesign) {
          const c = await api<{ html: string; compliance: ComplianceReport; layout_problems?: string[] }>("/designer/compile", { body: { design: anyDesign } });
          if (mine === renderSeq.current) setLayoutProblems(c.layout_problems ?? []);
          if (mine !== renderSeq.current) return;
          source = c.html;
          setHtml(c.html);
        }
        const r = await api<{ html: string; compliance: ComplianceReport; problems?: string[] }>("/templates/preview", {
          body: { html: source, employee_email: previewAs, with_code: audience === "external", with_extras: audience === "external", on_behalf_of_email: onBehalf || null, message_type: conversation },
        });
        if (mine !== renderSeq.current) return;
        setRendered(r.html);
        setReport(r.compliance);
        setProblems(r.problems ?? []);
      } catch (e) {
        if (mine === renderSeq.current) setError((e as Error).message);
      }
    }, 280);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [JSON.stringify(anyDesign), anyDesign ? "" : html, previewAs, audience, onBehalf, tpl?.id, renderTick, conversation]);

  // Compared with what was last saved here (loaded, saved by hand or autosaved).
  const dirty = !!latest && (JSON.stringify(anyDesign) !== savedJSON || (!anyDesign && html !== latest.html));

  // Autosave: two seconds after the last change, the design is saved as the draft.
  useEffect(() => {
    if (!anyDesign || !dirty || readOnly || busy) return;
    const timer = setTimeout(async () => {
      const snapshot = JSON.stringify(anyDesign);
      setSaveState("saving");
      try {
        const source = (await api<{ html: string }>("/designer/compile", { body: { design: anyDesign } })).html;
        const saved = await api<TemplateRow>(`/templates/${tid}`, { method: "PUT", body: { html: source, design: anyDesign } });
        setSavedJSON(snapshot);
        setTpl(saved);
        setSaveState("saved");
        setSavedAt(new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }));
      } catch {
        setSaveState("error");
      }
    }, 2000);
    return () => clearTimeout(timer);
  }, [JSON.stringify(anyDesign), dirty, readOnly, busy]); // eslint-disable-line react-hooks/exhaustive-deps

  // Warn before leaving with unsaved changes.
  useEffect(() => {
    if (!dirty) return;
    const h = (e: BeforeUnloadEvent) => { e.preventDefault(); };
    window.addEventListener("beforeunload", h);
    return () => window.removeEventListener("beforeunload", h);
  }, [dirty]);
  const leave = async () => {
    if (!dirty || await ask({ title: "Leave without saving?", detail: "Your unsaved changes to this signature will be lost.", confirm: "Leave", danger: true })) navigate("/signatures");
  };

  const run = async (fn: () => Promise<unknown>, message: string) => {
    setBusy(true); setError(null); setNotice(null);
    try { await fn(); setNotice(message); await load(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };

  const saveDraft = async () => {
    let source = html;
    if (anyDesign) source = (await api<{ html: string }>("/designer/compile", { body: { design: anyDesign } })).html;
    await api(`/templates/${tid}`, { method: "PUT", body: { html: source, design: anyDesign } });
  };
  const save = () => run(saveDraft, "Draft saved.");
  // One click from the designer: unsaved changes are saved as the draft, then submitted.
  const submit = () => run(async () => { if (dirty) await saveDraft(); await api(`/templates/${tid}/submit`, { body: {} }); },
    approvalMode === "off" ? "Published: this version is now live." : approvalMode === "one_admin" ? "Submitted. An admin can now approve it." : "Submitted. Another admin must approve it before it goes live.");
  const decide = (decision: "approve" | "reject") => run(() => api(`/templates/${tid}/decide`, { body: { decision, note: decision === "reject" ? rejectNote.trim() : "" } }).then(() => setRejectNote("")), decision === "approve" ? "Approved: this version is now live." : "Rejected.");
  // The same checks the server runs on Submit, shown before anyone clicks.
  const blockers = [
    ...problems,
    ...layoutProblems,
    ...(brand.data?.enforce_compliance && report ? [
      ...(report.score < brand.data.min_compliance_score ? [`Brand score ${report.score} is below the required ${brand.data.min_compliance_score}`] : []),
      ...report.issues.filter((i) => i.severity === "critical" || i.severity === "error").map((i) => i.message),
    ] : []),
  ];
  /** The Photo element's upload: saved on the previewed person's profile, like on People. */
  const setPersonPhoto = async (url: string) => {
    if (!person) return;
    setError(null); setNotice(null);
    try {
      await api(`/employees/${person.id}/details`, { method: "PUT", body: { photo_url: url } });
      people.reload();
      setRenderTick((n) => n + 1);
      setNotice(url ? `Saved as ${person.name}'s photo. Every signature with a Photo element now shows it for ${person.name.split(" ")[0]}.` : `Removed ${person.name}'s photo.`);
    } catch (e) { setError((e as Error).message); }
  };
  const withdraw = () => run(() => api(`/templates/${tid}/withdraw`, { body: {} }), "Withdrawn: this version is a draft again.");
  const resetToApproved = async () => {
    if (!await ask({ title: "Go back to the approved design?", detail: "Your unapproved changes are replaced by the live version. Earlier versions stay in History.", confirm: "Reset to approved", danger: true })) return;
    await run(() => api(`/templates/${tid}/reset`, { body: {} }), "Back to the approved design.");
  };

  // ---- design mutations
  const update = (d: AnyDesign, key = "") => { if (!readOnly) hist.commit(d, key); };
  // Turn a rows-and-columns design into a freeform one, keeping every element where it is on the canvas now.
  // One undo step, so Ctrl+Z brings the rows back.
  // Rows-and-columns designs open in the freeform canvas: each element keeps the place it has on the
  // old canvas, measured from the page (so it matches what people saw), and stays its own element.
  const measureFreeform = (): FreeformDesign | null => {
    const root = document.querySelector<HTMLElement>(".cv-sig");
    const wrap = root?.closest<HTMLElement>(".cv-wrap");
    if (!design || !root) return null;
    // Measure without the editor's labels and frames, which aren't part of the signature.
    const hadGuides = wrap && !wrap.classList.contains("no-guides");
    wrap?.classList.add("no-guides", "measuring");
    // At the signature's own width, however narrow the window is: that's the width it's sent at.
    const oldWidth = root.style.width;
    root.style.width = `${design.settings.width}px`;
    try {
      const base = root.getBoundingClientRect();
      const box = (el: HTMLElement) => {
        // The content edge, not the selection outline the old designer draws around each element.
        const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
        const [pl, pr, pt, pb] = [cs.paddingLeft, cs.paddingRight, cs.paddingTop, cs.paddingBottom].map((v) => parseFloat(v) || 0);
        return { x: Math.max(0, Math.round(r.left + pl - base.left)), y: Math.max(0, Math.round(r.top + pt - base.top)),
          w: Math.max(8, Math.round(r.width - pl - pr)), h: Math.max(8, Math.round(r.height - pt - pb)) };
      };
      const nodes: FreeNode[] = [];
      let z = 1;
      for (const row of design.settings.rows) {
        const el = root.querySelector<HTMLElement>(`[data-row="${row.id}"]`);
        if (!el) continue;
        const rb = box(el);
        if (row.background) nodes.push({ id: `bg-${row.id}`, type: "shape", ...rb, rot: 0, z: z++, props: { shape: "rect", background: row.background } });
        if (row.divider) {
          // The line between columns becomes a thin shape of the same colour.
          [...el.querySelectorAll<HTMLElement>(".cv-cell")].slice(0, -1).forEach((c, i) => {
            const cb = c.getBoundingClientRect();
            nodes.push({ id: `div-${row.id}-${i}`, type: "shape", x: Math.round(cb.right - base.left) - 1, y: rb.y, w: 2, h: rb.h, rot: 0, z: z++,
              props: { shape: "rect", background: design.settings.accent } });
          });
        }
      }
      for (const b of design.blocks) {
        const el = root.querySelector<HTMLElement>(`[data-block="${b.id}"]`);
        if (el) nodes.push({ id: b.id, type: b.type, ...box(el), rot: 0, z: z++, props: { ...b.props } });
      }
      const st = design.settings;
      return { mode: "freeform", nodes, settings: { width: st.width, font: st.font, font_size: st.font_size, text_color: st.text_color, accent: st.accent, muted: st.muted ?? "#6b7785", background: "", grid: 8 } };
    } finally {
      root.style.width = oldWidth;
      wrap?.classList.remove("measuring");
      if (hadGuides) wrap?.classList.remove("no-guides");
    }
  };
  const convertToFreeform = () => {
    if (readOnly) return;
    const f = measureFreeform();
    if (!f) return;
    hist.commit(f);
    setSelected(null); selectRow(null);
  };
  // Open in the canvas automatically, unless this person chose the old editor. Saved only once they
  // change something, so just opening a signature never makes a new draft.
  const [classic, setClassic] = useState(() => { try { return localStorage.getItem("sg.editor") === "classic"; } catch { return false; } });
  const autoFrom = useRef<Design | null>(null);
  // A design picked with "Change design" is an edit: converted in place (one undo step back to the old
  // design) and saved like any other change.
  const applyAsEdit = useRef(false);
  const [picking, setPicking] = useState(false);
  const applyDesign = (d: AnyDesign) => {
    setPicking(false);
    if (!isFreeform(d)) applyAsEdit.current = true;
    hist.commit(d);
    setMode("design"); setSelected(null); selectRow(null);
  };
  const [opened, setOpened] = useState(false);
  useEffect(() => {
    if (!design || mode !== "design" || classic) return;
    let cancelled = false;
    (async () => {
      // Wait for pictures, whose height decides where everything under them sits.
      const imgs = [...document.querySelectorAll<HTMLImageElement>(".cv-sig img")];
      await Promise.race([Promise.all(imgs.map((i) => (i.complete ? null : new Promise((r) => { i.onload = i.onerror = r; })))), new Promise((r) => setTimeout(r, 1500))]);
      await new Promise((r) => requestAnimationFrame(() => r(null)));
      if (cancelled) return;
      const f = measureFreeform();
      if (!f) { setClassic(true); return; }  // couldn't measure: stay in the old editor rather than show nothing
      if (applyAsEdit.current) { applyAsEdit.current = false; hist.patch(f); return; }
      autoFrom.current = design;
      hist.reset(f);
      setSavedJSON(JSON.stringify(f));
      setOpened(true);
    })();
    return () => { cancelled = true; };
  }, [design, mode, classic]); // eslint-disable-line react-hooks/exhaustive-deps
  const chooseClassic = (on: boolean) => {
    try { localStorage.setItem("sg.editor", on ? "classic" : "canvas"); } catch { /* storage unavailable */ }
    setClassic(on);
    if (on && autoFrom.current && opened) {
      const back = autoFrom.current;
      hist.reset(back); setSavedJSON(JSON.stringify(back)); setOpened(false);
    }
  };
  const setBlocks = (blocks: DesignBlock[]) => design && update({ settings: design.settings, blocks });
  const setSettings = (patch: Partial<Design["settings"]>, key = "") => design && update({ settings: { ...design.settings, ...patch }, blocks: design.blocks }, key);
  const setProps = (bid: string, patch: Record<string, unknown>, key = "") =>
    design && update({ settings: design.settings, blocks: design.blocks.map((b) => (b.id === bid ? { ...b, props: { ...b.props, ...patch } } : b)) }, key ? `${bid}:${key}` : "");
  const rows = design?.settings.rows ?? [];
  const cell = (row: string, col: number) => (design ? design.blocks.filter((b) => b.row === row && b.col === col) : []);
  const setRows = (next: DesignRow[], blocks?: DesignBlock[]) => design && update({ settings: { ...design.settings, rows: next }, blocks: blocks ?? design.blocks });

  /** Put a block at position `index` of a cell (row + column). The list order inside a cell is what counts. */
  const place = (block: DesignBlock, row: string, col: number, index: number) => {
    if (!design) return;
    const rest = design.blocks.filter((b) => b.id !== block.id);
    const target = rest.filter((b) => b.row === row && b.col === col);
    const anchor = target[index];
    const at = anchor ? rest.indexOf(anchor) : target.length ? rest.indexOf(target[target.length - 1]) + 1 : rest.length;
    rest.splice(at, 0, { ...block, row, col });
    setBlocks(rest);
    setSelected(block.id);
  };
  /** A click in the toolbox adds after the selected element (in its cell), else at the end of the selected
   *  row's first column, else at the end of the last row. */
  const addBlock = (type: BlockType, row?: string, col?: number, index?: number) => {
    if (!design || !rows.length) return;
    let r = row, c = col ?? 0, i = index;
    if (r === undefined) {
      const sel = design.blocks.find((b) => b.id === selected);
      if (sel) { r = sel.row; c = sel.col; i = cell(sel.row, sel.col).indexOf(sel) + 1; }
      else { r = selectedRow ?? rows[rows.length - 1].id; c = 0; }
    }
    place({ id: newId(), type, row: r, col: c, props: {} }, r, c, i ?? cell(r, c).length);
  };
  const removeBlock = (bid: string) => {
    if (!design || lockedForMe(bid)) return;  // the server would refuse the save anyway
    setBlocks(design.blocks.filter((b) => b.id !== bid)); setSelected(null);
  };
  const moveBlock = (bid: string, dir: -1 | 1) => {
    if (!design) return;
    const b = design.blocks.find((x) => x.id === bid)!;
    const list = cell(b.row, b.col);
    const i = list.indexOf(b);
    if (i + dir < 0 || i + dir >= list.length) return;
    const all = [...design.blocks];
    const a = all.indexOf(b), o = all.indexOf(list[i + dir]);
    [all[a], all[o]] = [all[o], all[a]];
    setBlocks(all);
  };
  /** Alt+Left/Right: into the column beside it, at the end. */
  const moveSide = (bid: string, dir: -1 | 1) => {
    if (!design) return;
    const b = design.blocks.find((x) => x.id === bid)!;
    const r = rows.find((x) => x.id === b.row);
    if (!r || b.col + dir < 0 || b.col + dir >= r.columns.length) return;
    place(b, b.row, b.col + dir, cell(b.row, b.col + dir).length);
  };
  const duplicateBlock = (bid: string) => {
    if (!design) return;
    const b = design.blocks.find((x) => x.id === bid)!;
    place({ ...b, id: newId(), props: { ...b.props } }, b.row, b.col, cell(b.row, b.col).indexOf(b) + 1);
  };

  /** Dropped on a row's left or right edge: a new column there, holding the element. */
  const dropBeside = (rowId: string, side: "left" | "right", type?: BlockType, moveId?: string) => {
    if (!design) return;
    const r = rows.find((x) => x.id === rowId);
    if (!r) return;
    const moving = moveId ? design.blocks.find((b) => b.id === moveId) : undefined;
    if (!type && !moving) return;
    if (r.columns.length >= 4) {
      // Already 4 columns: it goes into the outermost one instead.
      const col = side === "left" ? 0 : r.columns.length - 1;
      if (moving) place(moving, rowId, col, side === "left" ? 0 : cell(rowId, col).length); else addBlock(type!, rowId, col, 0);
      return;
    }
    const columns = side === "left" ? [{ ...COLUMN }, ...r.columns] : [...r.columns, { ...COLUMN, align: "right" as const }];
    let blocks = design.blocks.filter((b) => b.id !== moveId);
    if (side === "left") blocks = blocks.map((b) => (b.row === rowId ? { ...b, col: b.col + 1 } : b));
    const block: DesignBlock = moving ? { ...moving, row: rowId, col: side === "left" ? 0 : columns.length - 1 }
      : { id: newId(), type: type!, row: rowId, col: side === "left" ? 0 : columns.length - 1, props: {} };
    update({ settings: { ...design.settings, rows: rows.map((x) => (x.id === rowId ? { ...x, columns } : x)) }, blocks: [...blocks, block] });
    setSelected(block.id);
  };

  // ---- rows and columns
  const addRow = (columns = 1, after?: string) => {
    const id = rowId();
    const next = [...rows];
    const at = after ? next.findIndex((r) => r.id === after) + 1 : next.length;
    next.splice(at, 0, { id, columns: Array.from({ length: columns }, () => ({ ...COLUMN })), divider: false });
    setRows(next);
    selectRow(id);
  };
  const removeRow = async (id: string) => {
    if (!design || rows.length < 2) return;
    const inside = design.blocks.filter((b) => b.row === id).length;
    if (inside && !await ask({ title: "Delete this row?", detail: `Its ${inside} element${inside === 1 ? "" : "s"} are deleted too. You can undo this.`, confirm: "Delete row", danger: true })) return;
    setRows(rows.filter((r) => r.id !== id), design.blocks.filter((b) => b.row !== id));
    selectRow(null);
  };
  const moveRow = (id: string, dir: -1 | 1) => {
    const i = rows.findIndex((r) => r.id === id);
    if (i + dir < 0 || i + dir >= rows.length) return;
    const next = [...rows];
    [next[i], next[i + dir]] = [next[i + dir], next[i]];
    setRows(next);
  };
  const updateRow = (id: string, patch: Partial<DesignRow>, key = "") => {
    if (!design) return;
    const r = rows.find((x) => x.id === id)!;
    let blocks = design.blocks;
    if (patch.columns && patch.columns.length < r.columns.length) {
      // Fewer columns: elements in removed columns move into the last one that's left.
      const last = patch.columns.length - 1;
      blocks = blocks.map((b) => (b.row === id && b.col > last ? { ...b, col: last } : b));
    }
    update({ settings: { ...design.settings, rows: rows.map((x) => (x.id === id ? { ...x, ...patch } : x)) }, blocks }, key ? `${id}:${key}` : "");
  };

  // Keyboard: Delete removes, Ctrl+Z / Ctrl+Y undo/redo, Alt+arrows move.
  useEffect(() => {
    if (mode !== "design") return;
    const h = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement).tagName;
      const typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
      // Undo/redo work everywhere in the designer, also while a properties field has focus.
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z" && !readOnly) { e.preventDefault(); if (e.shiftKey) hist.redo(); else hist.undo(); return; }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y" && !readOnly) { e.preventDefault(); hist.redo(); return; }
      if (typing) return;
      if (selected && (e.key === "Delete" || e.key === "Backspace") && !readOnly) { e.preventDefault(); removeBlock(selected); }
      else if (selected && e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown") && !readOnly) { e.preventDefault(); moveBlock(selected, e.key === "ArrowUp" ? -1 : 1); }
      else if (selected && e.altKey && (e.key === "ArrowLeft" || e.key === "ArrowRight") && !readOnly) { e.preventDefault(); moveSide(selected, e.key === "ArrowLeft" ? -1 : 1); }
      else if (selectedRow && e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown") && !readOnly) { e.preventDefault(); moveRow(selectedRow, e.key === "ArrowUp" ? -1 : 1); }
      else if (e.key === "Escape") { setSelected(null); selectRow(null); }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  });

  const toDesigner = async () => {
    if (anyDesign) { setMode("design"); return; }
    if (readOnly) return;
    if (!await ask({ title: "Rebuild in the designer?", detail: "SignGuard rebuilds this signature as designer elements: the same fields in the same order, with its font, sizes and colours. Check it on the canvas and in the preview. Nothing is saved until you click Save draft, and the live version stays in use until the new one is approved.", confirm: "Rebuild" })) return;
    try {
      const r = await api<{ design: Design }>("/designer/from-html", { body: { html: latest?.html ?? html } });
      hist.commit(r.design);
      setMode("design");
      setNotice("Rebuilt from the older signature. Compare it with \"Preview as sent\", adjust anything, then Save draft. Nothing is saved yet.");
    } catch (e) { setError((e as Error).message); }
  };

  if (error && !tpl) return <div className="editor-error"><div className="note bad">{error}</div><Link to="/signatures">Back to signatures</Link></div>;
  if (!tpl) return <div className="editor-error sub">Loading…</div>;

  const blk = design?.blocks.find((b) => b.id === selected) ?? null;

  // Shared by both editors.
  const lockBar = readOnly ? (
<div className="se-lock" role="status">
                <span className="se-lock-icon" aria-hidden="true">🔒</span>
                <div>
                  <strong>{!canEdit ? "View only" : `Locked: version ${latest?.number} is waiting for approval`}</strong>
                  <span>{!canEdit ? " Changing signatures needs the Admin or Department admin role."
                    : soloAdmin ? " Approvals need two admins and you're the only one, so nobody can approve it. Withdraw it to keep editing, or switch approvals to one admin."
                    : " It can't be changed until it's approved, rejected or withdrawn."}</span>
                </div>
                {pending && (latest?.created_by === me.email || me.role === "admin") && <button className="small" disabled={busy} onClick={withdraw}>Withdraw to edit</button>}
                {pending && soloAdmin && me.role === "admin" && <Link className="small-link" to="/settings/automation">Approval settings</Link>}
              </div>
  ) : null;
  const previewPane = (
<PreviewPane open={showPreview} onToggle={() => setShowPreview(!showPreview)} html={rendered} people={people.data ?? []}
              previewAs={previewAs} setPreviewAs={setPreviewAs} audience={audience} setAudience={setAudience}
              onBehalf={onBehalf} setOnBehalf={setOnBehalf} device={device} setDevice={setDevice}
              conversation={conversation} setConversation={setConversation} />
  );

  return (
    <div className="se">
      <header className="se-bar">
        <button className="ghost" onClick={leave}>← Signatures</button>
        <div className="se-title">
          <strong>{tpl.name}</strong>
          <span className="row tight">
            {tpl.live_version ? <Badge tone="good">Live v{tpl.live_version}</Badge> : <Badge>Not live</Badge>}
            {latest && latest.status !== "live" && <><StateBadge state={latest.status} /><span className="sub">v{latest.number}</span></>}
            {anyDesign && !readOnly && (
              saveState === "saving" ? <span className="sub se-save">Saving…</span>
              : saveState === "error" ? <span className="se-save bad">Couldn't save. <button className="link-button" onClick={save}>Retry</button></span>
              : dirty ? <span className="sub se-save">Unsaved changes</span>
              : saveState === "saved" ? <span className="sub se-save">Saved {savedAt}</span> : null
            )}
            {dirty && !anyDesign && <Badge tone="warn">Unsaved</Badge>}
          </span>
        </div>
        <div className="seg" role="tablist" aria-label="Editor view">
          <button role="tab" aria-selected={mode === "design"} className={mode === "design" ? "on" : ""} onClick={toDesigner} disabled={!anyDesign && readOnly}>Design</button>
          {!anyDesign && <button role="tab" aria-selected={mode === "html"} className={mode === "html" ? "on" : ""} onClick={() => setMode("html")}>Preview</button>}
          {anyDesign && <button role="tab" aria-selected={mode === "preview"} className={mode === "preview" ? "on" : ""} onClick={() => setMode("preview")}
            title="The signature as recipients see it, in different email apps and devices: nothing can be changed here">Preview</button>}
          <button role="tab" aria-selected={mode === "history"} className={mode === "history" ? "on" : ""} onClick={() => setMode("history")}>History</button>
        </div>
        <span className="header-spacer" />
        {mode === "design" && design && (
          <label className="check se-guides" title="Show element outlines on the canvas"><input type="checkbox" checked={guides} onChange={(e) => setGuides(e.target.checked)} /> Guides</label>
        )}
        {mode === "design" && anyDesign && !readOnly && (
          <span className="row tight">
            <button className="icon" title="Undo (Ctrl+Z)" aria-label="Undo" disabled={!hist.canUndo} onClick={hist.undo}>↶</button>
            <button className="icon" title="Redo (Ctrl+Y)" aria-label="Redo" disabled={!hist.canRedo} onClick={hist.redo}>↷</button>
          </span>
        )}
        {mode === "design" && anyDesign && report && (
          <button className="ghost" onClick={() => setFixing(true)} title="See each check with how to fix it, and fix what can be fixed automatically">
            Quality <ScoreBadge score={report.score} grade={report.grade} /></button>
        )}
        {canEdit && !pending && (
          <>
            {tpl.live_version && latest?.status === "draft" && (
              <button className="ghost" disabled={busy} onClick={resetToApproved} title="Throw away unapproved changes and go back to the live design">Reset to approved</button>
            )}
            <button className="ghost" disabled={busy} onClick={() => setPicking(true)} title="Start this signature again from one of the gallery designs (a new draft; the live one changes only after approval)">Change design</button>
            <button className="secondary" disabled={!dirty || busy} onClick={save} title="Changes also save by themselves after two seconds">Save now</button>
            {((!dirty && latest?.status !== "draft") || blockers.length > 0) && (
              <span className="se-hint">{blockers.length ? "Fix the checks first" : "No changes to submit"}</span>
            )}
            <button disabled={busy || (!dirty && latest?.status !== "draft") || blockers.length > 0} onClick={submit}
              title={blockers.length ? `Fix first: ${blockers.join("; ")}` : !dirty && latest?.status !== "draft" ? "Make a change in the design first" : ""}>
              {dirty ? (approvalMode === "off" ? "Save and publish" : "Save and submit") : (approvalMode === "off" ? "Publish" : "Submit for approval")}
            </button>
          </>
        )}
        {pending && (latest?.created_by === me.email || me.role === "admin") && (
          <button className="secondary" disabled={busy} onClick={withdraw}>Withdraw</button>
        )}
        {pending && me.role === "admin" && (latest?.created_by !== me.email || approvalMode !== "two_admins") && (
          <>
            <button className="danger" disabled={busy} onClick={() => decide("reject")}>Reject</button>
            <button disabled={busy} onClick={() => decide("approve")}>Approve and publish</button>
          </>
        )}
      </header>

      {(error || notice || (pending && !(mode === "design" && anyDesign)) || tpl.integrity === false || (soloAdmin && canEdit && latest?.status === "draft") || (pending && me.role === "admin") || latest?.status === "rejected" || (canEdit && !pending && latest?.status === "draft" && blockers.length > 0)) && (
        <div className="se-notes">
          {error && <div className="note bad">{error}</div>}
          {notice && <div className="note good">{notice}</div>}
          {pending && !(mode === "design" && anyDesign) && <div className="note warn">Version {latest!.number} by {latest!.created_by} is waiting for approval{latest!.created_by === me.email && approvalMode === "two_admins" ? "; another admin must approve it." : "."} It can't be edited until it's approved, rejected or withdrawn.</div>}
          {canEdit && !pending && latest?.status === "draft" && blockers.length > 0 && (
            <div className="note warn">This version can't be submitted yet. Fix: {blockers.join("; ")}{brand.data?.enforce_compliance ? " (the brand kit enforces compliance)" : ""}.</div>
          )}
          {soloAdmin && canEdit && (latest?.status === "draft" || (pending && latest?.created_by === me.email && !(mode === "design" && anyDesign))) && <div className="note warn">Only one admin: their own changes can't be approved. Choose "One admin" in <Link to="/settings/automation">Automation & approvals</Link>.</div>}
          {latest?.status === "rejected" && (() => { const v = versions.find((x) => x.id === latest.id); return <div className="note bad">Version {latest.number} was rejected{v?.decided_by ? ` by ${v.decided_by}` : ""}{v?.note ? `: "${v.note}".` : "."}</div>; })()}
          {pending && me.role === "admin" && (latest?.created_by !== me.email || approvalMode !== "two_admins") && (
            <label className="field">Reason if you reject (the author sees it)
              <input value={rejectNote} maxLength={500} placeholder="e.g. The logo is missing" onChange={(e) => setRejectNote(e.target.value)} />
            </label>
          )}
          {tpl.integrity === false && <div className="note bad">The live version doesn't match what was approved, so it isn't used. Submit a new version.</div>}
        </div>
      )}

      {mode === "design" && ff && opened && autoFrom.current && (
        <div className="note" style={{ margin: "0 0 8px" }}>
          <button className="link-button" onClick={() => chooseClassic(true)}>Use the old rows-and-columns editor</button>
        </div>
      )}
      {mode === "design" && ff && (
        <FreeformStudio design={ff} brand={brand.data} person={person} readOnly={readOnly} canUpload={me.role === "admin"}
          onChange={(d, key) => update(d, key)} onPatch={(d: FreeformDesign) => { if (!readOnly) hist.patch(d); }}
          onPersonPhoto={setPersonPhoto} problems={layoutProblems} lockBar={lockBar} preview={previewPane} />
      )}

      {mode === "design" && design && classic && (
        <div className="note" style={{ margin: "0 0 8px" }}>
          You're in the rows-and-columns editor. <button className="link-button" onClick={() => chooseClassic(false)}>Open in the canvas</button> to place anything anywhere.
        </div>
      )}
      {mode === "design" && design && (
        <div className={`se-body ${classic ? "" : "se-opening"}`}>
          <aside className="se-toolbox" aria-label="Toolbox">
            {TOOLBOX.map((g) => (
              <div key={g.group} className="tb-group">
                <div className="tb-title">{g.group}</div>
                {g.items.map((i) => (
                  <button key={i.type} className="tb-item" draggable={!readOnly} disabled={readOnly}
                    onDragStart={(e) => { e.dataTransfer.setData(NEW_KEY, i.type); e.dataTransfer.effectAllowed = "copy"; }}
                    onClick={() => addBlock(i.type)} aria-label={`Add ${i.label}: ${i.hint}`}
                    title={`${i.hint}. Drag onto the canvas or click to add.`}>
                    <span>{i.label}</span><small>{i.hint}</small>
                  </button>
                ))}
              </div>
            ))}
          </aside>

          <section className="se-center">
            {lockBar}
            <Canvas design={design} brand={brand.data} person={person} selected={selected} selectedRow={selectedRow} readOnly={readOnly} guides={guides} locked={lockedForMe}
              onSelect={(id) => { setSelected(id); if (!id) selectRow(null); }} onSelectRow={selectRow} onAddRow={() => addRow(1)}
              onAdd={addBlock} onPlace={place} onRemove={removeBlock} onMove={moveBlock} onDuplicate={duplicateBlock} onBeside={dropBeside}
              onColumnWidth={(rid, ci, pct) => { const r = rows.find((x) => x.id === rid); if (r) updateRow(rid, { columns: r.columns.map((c, j) => (j === ci ? { ...c, width: pct } : c)) }, `w${ci}`); }}
              onWidth={(w) => setSettings({ width: w }, "w")}
              onEdit={(bid, patch, key) => setProps(bid, patch, key)} />
            {previewPane}
          </section>

          <aside className="se-props">
            <div className="tabs compact-tabs" role="tablist">
              <button role="tab" aria-selected={sidePanel === "props"} className={sidePanel === "props" ? "on" : ""} onClick={() => setSidePanel("props")}>Properties</button>
              <button role="tab" aria-selected={sidePanel === "checks"} className={sidePanel === "checks" ? "on" : ""} onClick={() => setSidePanel("checks")}>
                Checks {report && <ScoreBadge score={report.score} />}
              </button>
            </div>
            {sidePanel === "checks" ? <Checks report={report} /> : blk ? (<>
              {lockedForMe(blk.id) && (
                <div className="se-protect" role="status"><span aria-hidden="true">🔒</span>
                  <span>{blk.props.locked ? "Locked by an admin." : "A protected brand element of the approved design."} Only an admin can change or remove it.</span></div>
              )}
              {me.role === "admin" && !readOnly && !["logo", "disclaimer", "verification", "banner"].includes(blk.type) && (
                <label className="se-lock-toggle" title="Locked elements can be changed only by admins once the signature is approved">
                  <input type="checkbox" checked={!!blk.props.locked} onChange={(e) => setProps(blk.id, { locked: e.target.checked })} /> Lock this element
                </label>
              )}
              <BlockProps block={blk} brand={brand.data} disabled={readOnly || lockedForMe(blk.id)} person={person} canUpload={me.role === "admin"} onPersonPhoto={setPersonPhoto} onChange={(p, k) => setProps(blk.id, p, k)}
                onDelete={() => removeBlock(blk.id)} onDuplicate={() => duplicateBlock(blk.id)} onDone={() => setSelected(null)} />
            </>) : (
              selectedRow && rows.some((r) => r.id === selectedRow) ? (
                <RowProps row={rows.find((r) => r.id === selectedRow)!} index={rows.findIndex((r) => r.id === selectedRow)} count={rows.length} disabled={readOnly}
                  onChange={(patch, key) => updateRow(selectedRow, patch, key)} onMove={(d) => moveRow(selectedRow, d)}
                  onAddBelow={(n) => addRow(n, selectedRow)} onDelete={() => removeRow(selectedRow)} onDone={() => selectRow(null)} />
              ) : <SignatureProps design={design} disabled={readOnly} onChange={setSettings} onAddRow={addRow} onConvert={convertToFreeform} />
            )}
          </aside>
        </div>
      )}

      {mode === "preview" && anyDesign && (
        <div className="se-full-preview">
          <p className="sub" style={{ margin: "0 0 8px" }}>Preview mode: the signature as recipients see it. Choose the person, email app and device below; switch back to Design to make changes.</p>
          {previewPane}
        </div>
      )}
      {picking && <DesignPicker person={person?.email ?? me.email} onClose={() => setPicking(false)} onPick={applyDesign} />}
      {mode === "html" && !anyDesign && (
        <OlderHtmlView rendered={rendered} report={report} people={people.data ?? []}
          previewAs={previewAs} setPreviewAs={setPreviewAs} audience={audience} setAudience={setAudience}
          onBehalf={onBehalf} setOnBehalf={setOnBehalf} canConvert={!readOnly} onConvert={toDesigner} />
      )}

      {mode === "history" && (
        <div className="se-page">
          <table>
            <thead><tr><th>Version</th><th>Status</th><th>Written by</th><th>Decided by</th><th>Reason</th></tr></thead>
            <tbody>
              {versions.map((v) => (
                <tr key={v.id}>
                  <td>v{v.number}</td>
                  <td><StateBadge state={v.status} /></td>
                  <td>{v.created_by}<div className="sub">{fmt(v.created_at)}</div></td>
                  <td>{v.decided_by ?? "–"}<div className="sub">{v.decided_at ? fmt(v.decided_at) : ""}</div></td>
                  <td className="sub">{v.note || "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {confirmDialog}
      {fixing && anyDesign && <QualityDrawer design={anyDesign} report={report} readOnly={readOnly || !canEdit || !!pending}
        onApply={(d) => { update(d, ""); setFixing(false); }} onClose={() => setFixing(false)} />}
    </div>
  );
}

// ---------------------------------------------------------------- canvas (WYSIWYG)

/** Elements that only appear on some emails say so on the canvas, so the design isn't misread. */
const WHEN: Partial<Record<BlockType, string>> = {
  delegation: "Only when sending on behalf of someone",
  verification: "Only on email to people outside",
};

interface CanvasProps {
  design: Design; brand: Brand | null; person?: Employee; selected: string | null; selectedRow: string | null; readOnly: boolean; guides: boolean;
  locked?: (id: string) => boolean;
  onSelect: (id: string | null) => void; onSelectRow: (id: string | null) => void; onAddRow: () => void;
  onAdd: (t: BlockType, row?: string, col?: number, index?: number) => void;
  onPlace: (b: DesignBlock, row: string, col: number, index: number) => void; onRemove: (id: string) => void;
  onMove: (id: string, dir: -1 | 1) => void; onDuplicate: (id: string) => void;
  onEdit: (id: string, patch: Record<string, unknown>, key: string) => void;
  onBeside: (row: string, side: "left" | "right", type?: BlockType, moveId?: string) => void;
  onColumnWidth: (row: string, col: number, percent: number) => void;
  onWidth: (px: number) => void;
}

/** Pictures that can be resized by dragging: the property, its limits and its default. */
const RESIZE: Partial<Record<BlockType, [string, number, number, number]>> = {
  logo: ["width", 40, 300, 120], image: ["width", 16, 600, 160], photo: ["size", 40, 140, 72],
};
const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));

/** Follow the mouse from a mousedown until release; `move` gets the distance moved. */
function dragFrom(e: { clientX: number; preventDefault: () => void; stopPropagation: () => void }, move: (dx: number, x: number) => void, done?: () => void) {
  e.preventDefault(); e.stopPropagation();
  const x0 = e.clientX;
  const onMove = (ev: MouseEvent) => move(ev.clientX - x0, ev.clientX);
  const onUp = () => { window.removeEventListener("mousemove", onMove); window.removeEventListener("mouseup", onUp); document.body.classList.remove("sg-resizing"); done?.(); };
  document.body.classList.add("sg-resizing");
  window.addEventListener("mousemove", onMove);
  window.addEventListener("mouseup", onUp);
}

const VALIGN = { top: "flex-start", middle: "center", bottom: "flex-end" } as const;

function Canvas({ design, brand, person, selected, selectedRow, readOnly: allReadOnly, guides, locked, onSelect, onSelectRow, onAddRow, onAdd, onPlace, onRemove, onMove, onDuplicate, onEdit, onBeside, onColumnWidth, onWidth }: CanvasProps) {
  const readOnly = allReadOnly;
  // What is being resized, and its size now, for the label next to the handle.
  const [sizing, setSizing] = useState<{ key: string; text: string } | null>(null);
  const resizeBlock = (b: DesignBlock) => (e: ReactMouseEvent) => {
    const [prop, lo, hi, d] = RESIZE[b.type]!;
    const start = num(b.props[prop], b.type === "logo" ? brand?.logo_width ?? d : d);
    dragFrom(e, (dx) => {
      const v = clamp(Math.round(start + dx), lo, hi);
      onEdit(b.id, { [prop]: v }, prop);
      setSizing({ key: b.id, text: `${v} px` });
    }, () => setSizing(null));
  };
  const resizeColumn = (row: DesignRow, ci: number) => (e: ReactMouseEvent) => {
    const cellEl = (e.currentTarget as HTMLElement).parentElement!;
    const rowW = cellEl.parentElement!.getBoundingClientRect().width;
    const left = cellEl.getBoundingClientRect().left;
    dragFrom(e, (_dx, x) => {
      const pct = clamp(Math.round(((x - left) / rowW) * 100), 10, 90);
      onColumnWidth(row.id, ci, pct);
      setSizing({ key: `${row.id}:${ci}`, text: `${pct}%` });
    }, () => setSizing(null));
  };
  const resizeSignature = (e: ReactMouseEvent) => {
    const start = design.settings.width;
    dragFrom(e, (dx) => {
      const w = clamp(Math.round((start + dx) / 10) * 10, 280, 700);
      onWidth(w);
      setSizing({ key: "sig", text: `${w} px wide` });
    }, () => setSizing(null));
  };
  // True while anything is dragged over the signature, so the "beside" strips show.
  const [dragOver, setDragOver] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  useEffect(() => { if (editing && editing !== selected) setEditing(null); }, [selected, editing]);
  const firstName = person?.name.split(" ")[0] ?? "each person";
  const hint = (b: DesignBlock) => WHEN[b.type]
    ?? (b.props.show_on === "new" ? "Only on new emails" : b.props.show_on === "replies" ? "Only on replies and forwards" : null)
    ?? (selected !== b.id || readOnly ? null
      : editing === b.id ? (b.type === "text" || b.type === "button" ? "Typing: click outside or press Esc when done" : "Fixed text for everyone; leave empty for each person's own. Esc when done")
      : (b.type === "name" || b.type === "title") ? (typedText(b.props.text) ? "Fixed text: double-click to change" : `${firstName}'s own: double-click to type fixed text instead`)
      : b.type === "address" ? (typedText(b.props.text) ? "Fixed text: double-click to change" : "Brand kit address: double-click to type your own")
      : TYPED[b.type] ? "Double-click to type"
      : b.type === "contact" ? `${firstName}'s own details: type fixed ones or change the labels in Properties`
      : b.type === "photo" ? `${firstName}'s photo: upload it in Properties` : null);
  const [drop, setDrop] = useState<string | null>(null);
  const [dragging, setDragging] = useState<string | null>(null);
  const s = design.settings;
  const cellBlocks = (row: string, col: number) => design.blocks.filter((b) => b.row === row && b.col === col);

  const side = (row: DesignRow, where: "left" | "right") => {
    const key = `${row.id}:${where}`;
    return (
      <div className={`cv-side ${where} ${drop === key ? "on" : ""}`} aria-hidden="true"
        onDragOver={(e) => { if (!readOnly) { e.preventDefault(); e.stopPropagation(); setDrop(key); } }}
        onDragLeave={() => setDrop((d) => (d === key ? null : d))}
        onDrop={(e) => {
          e.preventDefault(); e.stopPropagation(); setDrop(null); setDragging(null); setDragOver(false);
          if (readOnly) return;
          const type = e.dataTransfer.getData(NEW_KEY) as BlockType;
          const mid = e.dataTransfer.getData(MOVE_KEY);
          onBeside(row.id, where, type || undefined, mid || undefined);
        }}>
        <span>{where === "right" ? "Put it on the right" : "Put it on the left"}</span>
      </div>
    );
  };
  const handleDrop = (e: DragEvent, row: string, col: number, index: number) => {
    e.preventDefault(); e.stopPropagation(); setDrop(null); setDragging(null); setDragOver(false);
    if (readOnly) return;
    const type = e.dataTransfer.getData(NEW_KEY) as BlockType;
    const mid = e.dataTransfer.getData(MOVE_KEY);
    if (type) onAdd(type, row, col, index);
    else if (mid) {
      const b = design.blocks.find((x) => x.id === mid);
      if (!b) return;
      const from = b.row === row && b.col === col ? cellBlocks(row, col).indexOf(b) : -1;
      onPlace(b, row, col, from >= 0 && from < index ? index - 1 : index);
    }
  };
  const zone = (row: string, col: number, index: number) => {
    const key = `${row}:${col}:${index}`;
    return (
      <div key={`z${key}`} className={`cv-drop ${drop === key ? "on" : ""}`}
        onDragOver={(e) => { if (!readOnly) { e.preventDefault(); e.stopPropagation(); setDrop(key); } }}
        onDragLeave={() => setDrop((d) => (d === key ? null : d))}
        onDrop={(e) => handleDrop(e, row, col, index)} />
    );
  };
  const element = (b: DesignBlock, i: number, count: number) => {
    // A protected or admin-locked element can be selected and looked at, not moved, typed into or removed.
    const readOnly = allReadOnly || !!locked?.(b.id);
    return (
    <div key={b.id}>
      <div data-block={b.id} className={`cv-el ${selected === b.id ? "sel" : ""} ${dragging === b.id ? "dragging" : ""} ${["banner", "disclaimer", "verification", "delegation"].includes(b.type) ? "rule" : ""} ${locked?.(b.id) ? "locked" : ""}`}
        draggable={!readOnly && editing !== b.id} tabIndex={0} role="button" aria-label={`${LABEL[b.type]} element`} aria-pressed={selected === b.id}
        onDoubleClick={(e) => { if (!readOnly && TYPED[b.type]) { e.stopPropagation(); onSelect(b.id); setEditing(b.id); } }}
        onDragStart={(e) => { e.stopPropagation(); e.dataTransfer.setData(MOVE_KEY, b.id); e.dataTransfer.effectAllowed = "move"; setDragging(b.id); }}
        onDragEnd={() => setDragging(null)}
        onClick={(e) => { e.stopPropagation(); onSelect(b.id); }}
        onKeyDown={(e) => {
          if (e.key !== "Enter" || editing === b.id) return;
          if (selected === b.id && TYPED[b.type] && !readOnly) setEditing(b.id); else onSelect(b.id);
        }}>
        <span className="cv-tag">{locked?.(b.id) ? "🔒 " : ""}{LABEL[b.type]}</span>
        {hint(b) && <span className="cv-when">{hint(b)}</span>}
        {selected === b.id && !readOnly && (
          <span className="cv-tools" onClick={(e) => e.stopPropagation()}>
            <button className="icon" aria-label="Move up" title="Move up (Alt+↑)" onClick={() => onMove(b.id, -1)} disabled={i === 0}>↑</button>
            <button className="icon" aria-label="Move down" title="Move down (Alt+↓)" onClick={() => onMove(b.id, 1)} disabled={i === count - 1}>↓</button>
            <button className="icon" aria-label="Duplicate" title="Duplicate" onClick={() => onDuplicate(b.id)}>⧉</button>
            <button className="icon" aria-label="Delete" title="Delete (Del)" onClick={() => onRemove(b.id)}>✕</button>
          </span>
        )}
        <div style={{ paddingTop: num(b.props.space_above, 0), paddingBottom: num(b.props.space_below, 0),
          ...(b.props.align === "center" || b.props.align === "right" ? { display: "flex", flexDirection: "column", alignItems: b.props.align === "right" ? "flex-end" : "center", textAlign: b.props.align as "center" | "right" } : {}) }}>
          {editing === b.id ? <InlineText block={b} s={s} person={person} brand={brand} onChange={(patch, key) => onEdit(b.id, patch, key)} onDone={() => setEditing(null)} />
            : RESIZE[b.type] ? (
              // The handle sits on the picture's own corner.
              <span className="cv-pic">
                <BlockView block={b} s={s} brand={brand} person={person} />
                {selected === b.id && !readOnly && (
                  <span className="cv-resize" title="Drag to resize" aria-hidden="true" onMouseDown={resizeBlock(b)} onClick={(e) => e.stopPropagation()}>
                    {sizing?.key === b.id && <span className="cv-size">{sizing.text}</span>}
                  </span>
                )}
              </span>
            ) : <BlockView block={b} s={s} brand={brand} person={person} />}
        </div>
      </div>
    </div>
  );
  };
  const column = (row: DesignRow, col: number) => {
    const items = cellBlocks(row.id, col);
    return (
      <>
        {zone(row.id, col, 0)}
        {items.map((b, i) => <div key={b.id}>{element(b, i, items.length)}{zone(row.id, col, i + 1)}</div>)}
        {items.length === 0 && <div className="cv-empty">{readOnly ? "Empty" : "Drag elements here"}</div>}
      </>
    );
  };

  return (
    <div className={`cv-wrap ${guides ? "" : "no-guides"} ${dragOver && !readOnly ? "dragging-any" : ""}`} onClick={() => { onSelect(null); onSelectRow(null); }}
      onDragEnter={() => setDragOver(true)}
      onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragOver(false); }}
      onDragOver={(e) => { if (dragging) e.preventDefault(); }}
      onDrop={(e) => { setDragOver(false); const mid = e.dataTransfer.getData(MOVE_KEY); if (mid && !readOnly) { e.preventDefault(); onRemove(mid); } setDragging(null); setDrop(null); }}>
      <div className="cv-sheet" style={{ width: Math.min(s.width + 48, 760) }}
        onDragOver={(e) => { if (!readOnly) { e.preventDefault(); e.stopPropagation(); } }}
        onDrop={(e) => {
          // Dropped on the signature but not on a gap: new elements go to the end; moves are cancelled.
          e.preventDefault(); e.stopPropagation(); setDrop(null); setDragging(null); setDragOver(false);
          const type = e.dataTransfer.getData(NEW_KEY) as BlockType;
          if (type && !readOnly) onAdd(type);
        }}>
        <div className="cv-sig" style={{ fontFamily: s.font, fontSize: s.font_size, color: s.text_color, maxWidth: s.width }}>
          {s.rows.map((row, ri) => (
            <div key={row.id} data-row={row.id} className={`cv-row ${selectedRow === row.id ? "sel" : ""}`}
              style={{ background: row.background || undefined, padding: row.padding ? `${14 + row.padding}px ${10 + row.padding}px ${4 + row.padding}px` : undefined,
                border: row.frame ? `1px solid ${row.frame}` : undefined, borderLeft: row.edge ? `${row.edge_px ?? 4}px solid ${row.edge}` : undefined,
                borderRadius: row.radius && (row.frame || row.edge || row.background) ? row.radius : undefined, overflow: row.radius ? "hidden" : undefined }}
              onClick={(e) => { e.stopPropagation(); onSelectRow(row.id); }}>
              <button type="button" className="cv-row-tag" onClick={(e) => { e.stopPropagation(); onSelectRow(row.id); }}
                title="Select this row to change its columns">Row {ri + 1}{row.columns.length > 1 ? ` · ${row.columns.length} columns` : ""}</button>
              {!readOnly && side(row, "left")}
              {!readOnly && side(row, "right")}
              <div className="cv-cols">
                {row.columns.map((c, ci) => (
                  <div key={ci} className="cv-cell"
                    style={{
                      flex: c.width ? `0 0 ${c.width}%` : "1 1 0", alignSelf: VALIGN[c.valign], textAlign: c.align,
                      borderRight: row.divider && ci < row.columns.length - 1 ? `2px solid ${s.accent}` : undefined,
                      paddingRight: ci < row.columns.length - 1 ? 16 : 0, paddingLeft: ci > 0 ? 16 : 0,
                      ...(c.background || c.padding ? { background: c.background || undefined, padding: `${c.padding || 12}px ${(c.padding || 12) + 4}px` } : {}),
                    }}>
                    {column(row, ci)}
                    {!readOnly && ci < row.columns.length - 1 && (
                      <span className="cv-col-resize" title="Drag to change this column's width" aria-hidden="true"
                        onMouseDown={resizeColumn(row, ci)} onClick={(e) => e.stopPropagation()}>
                        {sizing?.key === `${row.id}:${ci}` && <span className="cv-size">{sizing.text}</span>}
                      </span>
                    )}
                  </div>
                ))}
              </div>
            </div>
          ))}
          {!readOnly && <button type="button" className="cv-add-row" onClick={(e) => { e.stopPropagation(); onAddRow(); }}>+ Add a row</button>}
        </div>
        {!readOnly && (
          <span className="cv-width" title="Drag to change the signature's width" aria-hidden="true" onMouseDown={resizeSignature} onClick={(e) => e.stopPropagation()}>
            {sizing?.key === "sig" && <span className="cv-size">{sizing.text}</span>}
          </span>
        )}
      </div>
      {dragging && !readOnly && <div className="cv-trash">Drop outside the signature to remove</div>}
    </div>
  );
}

/** Typing straight on the canvas, for elements whose words are part of the design. */
export function InlineText({ block, s, person, brand, onChange, onDone }: { block: DesignBlock; s: Design["settings"]; person?: Employee; brand: Brand | null; onChange: (patch: Record<string, unknown>, key: string) => void; onDone: () => void }) {
  const p = block.props;
  const stop = (e: { stopPropagation: () => void }) => e.stopPropagation();
  const keys = (e: ReactKeyboardEvent) => { e.stopPropagation(); if (e.key === "Escape" || (e.key === "Enter" && block.type !== "text")) { e.preventDefault(); onDone(); } };
  if (block.type === "name" || block.type === "title") {
    const own = block.type === "name" ? person?.name : person?.job_title;
    return <input autoFocus className="cv-inline" maxLength={200} value={String(p.text ?? "")}
      aria-label={block.type === "name" ? "Fixed name" : "Fixed job title"} placeholder={own ? `${own} (each person's own)` : "Each person's own"}
      style={{ fontSize: block.type === "name" ? num(p.size, s.font_size + 4) : s.font_size, fontWeight: block.type === "name" && p.bold !== false ? 700 : 400, fontFamily: s.font }}
      onChange={(e) => onChange({ text: e.target.value }, "text")} onBlur={onDone} onKeyDown={keys} onClick={stop} onMouseDown={stop} />;
  }
  if (block.type === "address") {
    return <input autoFocus className="cv-inline" maxLength={200} value={String(p.text ?? "")} aria-label="Fixed address"
      placeholder={brand?.address ? `${brand.address} (from the Brand kit)` : "Type an address"}
      style={{ fontSize: s.font_size - 2, fontFamily: s.font }}
      onChange={(e) => onChange({ text: e.target.value }, "text")} onBlur={onDone} onKeyDown={keys} onClick={stop} onMouseDown={stop} />;
  }
  if (block.type === "button") {
    return <input autoFocus className="cv-inline button" aria-label="Button label" maxLength={60} value={String(p.label ?? "Book a meeting")}
      style={{ background: hex(p.color, s.accent), fontSize: s.font_size - 1 }}
      onChange={(e) => onChange({ label: e.target.value }, "label")} onBlur={onDone} onKeyDown={keys} onClick={stop} onMouseDown={stop} />;
  }
  const text = String(p.text ?? "");
  return <textarea autoFocus className="cv-inline" aria-label="Text" rows={Math.max(1, text.split("\n").length)} value={text}
    placeholder="Type here. Placeholders such as {{company}} work."
    style={{ fontSize: num(p.size, s.font_size - 1), color: hex(p.color, s.text_color), fontStyle: p.italic ? "italic" : undefined, fontFamily: s.font }}
    onChange={(e) => onChange({ text: e.target.value }, "text")} onBlur={onDone} onKeyDown={keys} onClick={stop} onMouseDown={stop} />;
}

const hex = (v: unknown, d: string) => (typeof v === "string" && /^#[0-9a-f]{6}$/i.test(v) ? v : d);
export const num = (v: unknown, d: number) => (typeof v === "number" && !Number.isNaN(v) ? v : d);

/** Mirrors backend/app/designer.py closely enough to design by eye; the preview pane shows the exact output. */
export function BlockView({ block, s, brand, person }: { block: DesignBlock; s: Design["settings"]; brand: Brand | null; person?: Employee }) {
  const p = block.props;
  const fs = s.font_size;
  const accent = hex(p.color, s.accent);
  const muted = s.muted ?? "#5b6b7c";
  const who = person ?? { name: "Priya Sharma", job_title: "Executive Assistant", department: "Finance", phone: "+91 80 4000 2002", mobile: "", email: "priya.sharma@contoso.com" } as Employee;
  const site = brand?.website ?? "";
  const row = (children: ReactNode, style: CSSProperties = {}) => <div style={{ padding: "2px 0", ...style }}>{children}</div>;
  switch (block.type) {
    case "logo": {
      const w = num(p.width, brand?.logo_width ?? 120);
      const variant = typeof p.variant === "string" ? brand?.logo_variants?.[p.variant] : undefined;
      const src = typeof p.src === "string" && /^https?:\/\//i.test(p.src) ? p.src : variant || brand?.logo_url;
      // Never stretched: only the width is set. A file narrower than twice its shown width looks soft on
      // high-resolution screens, so the canvas says so.
      return src ? row(<img src={src} width={w} alt={String(p.alt ?? brand?.company_name ?? "")} style={{ display: "block", maxWidth: w, height: "auto" }}
        onLoad={(e) => { const im = e.currentTarget; im.title = im.naturalWidth < w * 2 ? `This logo file is ${im.naturalWidth} px wide: upload one at least ${w * 2} px wide so it stays sharp on high-resolution screens.` : ""; im.classList.toggle("cv-soft", im.naturalWidth < w * 2); }} />, { paddingBottom: 8 })
        : <div className="cv-ph" style={{ width: w, height: Math.round(w * 0.35) }}>Logo: upload one in Properties</div>;
    }
    case "photo": {
      const size = num(p.size, 72);
      const radius = p.shape === "square" ? 6 : "50%";
      return row(who.photo_url
        ? <img src={who.photo_url} alt={who.name} width={size} height={size} style={{ display: "block", width: size, height: size, borderRadius: radius, objectFit: "cover" }} />
        : <div className="cv-photo cv-missing" title="No photo for this person: hidden in their email" style={{ width: size, height: size, borderRadius: radius, background: accent }}>
          {who.name.split(" ").map((x) => x[0]).slice(0, 2).join("")}</div>, { paddingBottom: 8 });
    }
    case "name": {
      const own = typedText(p.text);
      const cred = !own && p.show_credentials !== false && who.credentials ? `, ${who.credentials}` : "";
      const pron = !own && p.show_pronouns !== false && who.pronouns
        ? <span style={{ fontSize: Math.max(10, num(p.size, fs + 4) - 5), fontWeight: 400, color: s.muted ?? "#6b7785" }}> ({who.pronouns})</span> : null;
      return row(<>{own || who.name}{cred}{pron}</>, { fontSize: num(p.size, fs + 4), fontWeight: p.bold === false ? 400 : 700, color: hex(p.color, s.text_color), lineHeight: 1.3 });
    }
    case "title": {
      const own = typedText(p.text);
      const parts = [own || who.job_title];
      if (p.show_department !== false && who.department && !own) parts.push(who.department);
      if (p.show_company) parts.push(brand?.company_name || "Company");
      return row(parts.filter(Boolean).join(" | "), { color: accent, paddingBottom: 6 });
    }
    case "contact": {
      const fields = (p.fields as string[] | undefined) ?? CONTACT;
      const typed = (p.values ?? {}) as Record<string, unknown>;
      const pick = (f: string, own: string) => typedText(typed[f]) || own;
      const vals: Record<string, [string, string]> = {
        phone: ["T", pick("phone", who.phone)], mobile: ["M", pick("mobile", who.mobile)], email: ["E", pick("email", who.email)],
        website: ["W", pick("website", site).replace(/^https?:\/\//, "").replace(/\/$/, "")],
        office: ["A", pick("office", [who.office_location, who.city, who.country].filter(Boolean).join(", "))],
        booking_url: ["B", typedText(typed.booking_url) || (who.booking_url ? "Book a meeting" : "")],
        personal_linkedin: ["in", typedText(typed.personal_linkedin) || (who.personal_linkedin ? "LinkedIn profile" : "")],
      };
      const labels = (p.labels ?? {}) as Record<string, string | undefined>;
      const showLabels = p.show_labels !== false;
      const labelOf = (f: string) => (labels[f] !== undefined ? typedText(labels[f]).slice(0, 20) : vals[f][0]);
      const items = fields.filter((f) => vals[f]?.[1]).map((f) => (
        <span key={f} style={{ marginRight: p.inline ? 12 : 0, display: p.inline ? "inline" : "block", padding: p.inline ? 0 : "1px 0" }}>
          {showLabels && p.label_style === "icons"
            ? <><img src={`/icons/glyph/${({ booking_url: "website", personal_linkedin: "website", office: "address" } as Record<string, string>)[f] ?? f}/${s.accent.slice(1).toLowerCase()}/${Math.max(14, fs + 3)}.png`} alt="" width={Math.max(14, fs + 3)} height={Math.max(14, fs + 3)} style={{ verticalAlign: "middle" }} />&nbsp;&nbsp;</>
            : showLabels && labelOf(f) && <><b style={{ color: accent }}>{labelOf(f)}</b>&nbsp;</>}{vals[f][1]}
        </span>
      ));
      return row(items.length ? items : <span className="cv-dim">No contact details for this person</span>, { fontSize: fs - 1 });
    }
    case "text": {
      // Fields typed into text ({{company}}, {{website_label}}…) show this person's values, as the email will.
      const site = (brand?.website ?? "").replace(/^https?:\/\//, "").replace(/\/$/, "");
      const fill: Record<string, string> = { name: who.name, job_title: who.job_title, department: who.department, phone: who.phone, mobile: who.mobile,
        email: who.email, company: brand?.company_name ?? "", website: brand?.website ?? "", website_label: site, address: brand?.address ?? "" };
      const shown = String(p.text || "").replace(/\{\{(\w+)\}\}/g, (m, k: string) => fill[k] ?? m);
      return row(shown || <span className="cv-dim">Double-click to type</span>,
        { fontSize: num(p.size, fs - 1), color: hex(p.color, s.text_color), fontStyle: p.italic ? "italic" : undefined, fontWeight: p.bold ? 700 : undefined,
          textDecoration: p.link ? "underline" : undefined, whiteSpace: "pre-wrap", padding: "4px 0" });
    }
    case "image": {
      const w = num(p.width, 160);
      return typeof p.src === "string" && /^https?:\/\//i.test(p.src)
        ? row(<img src={p.src} width={w} alt={String(p.alt ?? "")} style={{ display: "inline-block", maxWidth: "100%", borderRadius: num(p.radius, 0) }} />, { padding: "4px 0" })
        : <div className="cv-ph" style={{ width: Math.min(w, 240), height: 60 }}>Image: upload one in Properties</div>;
    }
    case "feedback": {
      const tint = hex(p.color, accent);
      const labels = (p.labels ?? {}) as Record<string, string>;
      return row(<><span style={{ color: muted, fontSize: fs - 1 }}>{typedText(p.question) || "How did we do?"}</span>&nbsp;{" "}
        {([["great", "Great"], ["ok", "OK"], ["poor", "Poor"]] as const).map(([k, d]) => (
          <span key={k} style={{ display: "inline-block", margin: "0 6px 0 0", padding: "3px 10px", border: `1px solid ${tint}`, borderRadius: 3, color: tint, fontSize: fs - 2, fontWeight: 700 }}>{typedText(labels[k]).slice(0, 20) || d}</span>
        ))}</>, { padding: "6px 0 2px" });
    }
    case "divider":
      return <div style={{ padding: "8px 0" }}><div style={{ borderTop: `${num(p.thickness, 1)}px solid ${hex(p.color, "#e1e6ec")}` }} /></div>;
    case "spacer":
      return <div style={{ height: num(p.height, 8) }} className="cv-spacer" />;
    case "emoji": {
      const e = EMOJIS.find((x) => x[0] === p.emoji) ?? EMOJIS[0];
      return <span role="img" aria-label={e[1]} style={{ fontSize: num(p.size, 20), lineHeight: 1 }}>{e[2]}</span>;
    }
    case "social": {
      const nets = (p.networks as string[] | undefined) ?? ["linkedin", "twitter"];
      const urls = (p.urls ?? {}) as Record<string, string>;
      const style = p.style === "circles" || p.style === "text" || p.style === "icons" || p.style === "official" ? p.style : "buttons";
      if (style === "official") {
        // The same image SignGuard puts in the email: the Brand kit's official file in its frame.
        const o = officialLook(p, accent);
        const items = nets.map((n) => {
          const meta = NETWORKS.find((x) => x[0] === n);
          if (!meta) return null;
          const own = /^https?:\/\/\S+$/i.test(typedText(urls[n]));
          const personal = n === "linkedin" && p.linkedin_from === "person" && !!who.personal_linkedin;
          const has = own || personal || (!!meta[2] && !!brand?.[meta[2]]);
          const why = has ? meta[1] : meta[2] ? "No link in the Brand kit or here: hidden in email" : "Type a link in Properties: hidden in email until then";
          return (
            <span key={n} className={has ? "" : "cv-missing"} title={why} style={{ display: o.vertical ? "flex" : "inline-flex", alignItems: "center", gap: 6, margin: o.vertical ? `0 0 ${o.gap}px` : `0 ${o.gap}px 0 0` }}>
              <img alt={`${brand?.company_name || "Company"} on ${meta[1]}`} width={o.px} height={o.px} style={{ display: "block" }}
                src={`/icons/o/${n}/${o.variant}/${o.frame}/${o.tile}/${o.px}.png?v=${o.version}`} />
              {o.labels && <span style={{ fontSize: 12, color: hex(p.label_color, "#5b6b7c") }}>{meta[1]}</span>}
            </span>
          );
        });
        return row(<div style={{ display: o.vertical ? "block" : "flex", justifyContent: o.align === "center" ? "center" : o.align === "right" ? "flex-end" : "flex-start", textAlign: o.align }}>{items}</div>, { padding: "6px 0 2px" });
      }
      const iconPx = ({ small: 20, medium: 24, large: 30 } as Record<string, number>)[String(p.size)] ?? 20;
      const size = fs + (SOCIAL_SIZE[String(p.size)] ?? SOCIAL_SIZE.small);
      return row(nets.map((n) => {
        const meta = NETWORKS.find((x) => x[0] === n);
        if (!meta) return null;
        const own = /^https?:\/\/\S+$/i.test(typedText(urls[n]));
        const personal = n === "linkedin" && p.linkedin_from === "person" && !!who.personal_linkedin;
        const has = own || personal || (!!meta[2] && !!brand?.[meta[2]]);
        const tint = p.colors === "network" ? meta[4] : p.colors === "grey" ? "#5b6b7c" : p.colors === "custom" ? hex(p.color, accent) : accent;
        const look: CSSProperties = style === "text"
          ? { display: "inline-block", marginRight: 14, color: tint, fontSize: size, fontWeight: 700 }
          : style === "circles"
            ? { display: "inline-block", marginRight: 6, width: size * 2 + 2, height: size * 2 + 2, lineHeight: `${size * 2 + 2}px`, textAlign: "center", background: tint, color: "#fff", borderRadius: "50%", fontSize: size, fontWeight: 700 }
            : { display: "inline-block", marginRight: 6, padding: "3px 8px", background: tint, color: "#fff", borderRadius: 3, fontSize: size, fontWeight: 700 };
        const why = has ? meta[1] : meta[2] ? "No link in the Brand kit or here: hidden in email" : "Type a link in Properties: hidden in email until then";
        if (style === "icons") {
          const q = [...(p.icon_shape === "rounded" || p.icon_shape === "square" ? [`shape=${p.icon_shape}`] : []), ...(tint.toLowerCase() === "#ffffff" ? [`ink=${s.accent.slice(1).toLowerCase()}`] : [])];
          const shape = q.length ? `?${q.join("&")}` : "";
          return <img key={n} className={has ? "" : "cv-missing"} title={why} alt={meta[1]} width={iconPx} height={iconPx}
            src={brand?.icon_images?.[n] || `/icons/${n}/${tint.slice(1).toLowerCase()}/${iconPx}.png${shape}`} style={{ display: "inline-block", marginRight: 7, verticalAlign: "middle" }} />;
        }
        return <span key={n} className={has ? "" : "cv-missing"} title={why} style={look}>{style === "circles" ? meta[3] : meta[1]}</span>;
      }), { padding: "6px 0 2px" });
    }
    case "address":
      return row(<>{p.icon ? <><img src={`/icons/glyph/address/${s.accent.slice(1).toLowerCase()}/${Math.max(14, fs + 3)}.png`} alt="" width={Math.max(14, fs + 3)} height={Math.max(14, fs + 3)} style={{ verticalAlign: "middle" }} />&nbsp;&nbsp;</> : null}
        {typedText(p.text) || brand?.address || <span className="cv-dim">Address: double-click to type one, or set it in the Brand kit</span>}</>, { fontSize: fs - 2, color: hex(p.color, muted) });
    case "button": {
      const has = p.link_to === "booking" ? !!who.booking_url : !!p.url;
      return row(<span className={has ? "" : "cv-missing"} title={has ? "" : p.link_to === "booking" ? "This person has no booking link: left out of their email" : "Add a link: buttons without one are left out"}
        style={{ display: "inline-block", padding: "7px 14px", background: hex(p.color, accent), color: "#fff", borderRadius: 4, fontWeight: 700, fontSize: fs - 1 }}>
        {String(p.label || "Book a meeting")}</span>, { padding: "8px 0 2px" });
    }
    case "delegation":
      return row(<>{typedText(p.prefix).slice(0, 60) || "on behalf of"} <b>Arjun Rao</b>, Finance Director</>, { fontSize: fs - 1, color: muted, opacity: 0.7 });
    case "verification":
      return row(<><span style={{ color: muted }}>{(typedText(p.prefix).slice(0, 120) || "Verify this email at {{verify_url}} with code").replace("{{verify_url}}", `${location.host}/verify`)}</span> <b style={{ letterSpacing: 1 }}>SG-7K4P-Q2MX</b></>, { fontSize: fs - 3, paddingTop: 8 });
    case "banner":
      return <div className="cv-ph wide">Campaign banner · chosen by audience on each email</div>;
    case "disclaimer":
      return <div className="cv-ph wide">Disclaimers · added by rule on each email</div>;
    default:
      return null;
  }
}

/** Official icon settings for a social block, with the same defaults SignGuard's compiler uses (designer.py). */
function officialLook(p: Record<string, unknown>, accent = "#2878d0") {
  const frame = ["none", "circle", "rounded", "square", "ring"].includes(String(p.frame)) ? String(p.frame) : "none";
  const tileHex = /^#[0-9a-f]{6}$/i.test(String(p.tile)) ? String(p.tile) : frame === "ring" ? accent : "#eef1f5";
  const tile = tileHex.slice(1).toLowerCase();
  const dark = frame !== "none" && frame !== "ring" && [0, 2, 4].reduce((a, i) => a + parseInt(tile.slice(i, i + 2), 16), 0) < 384;
  const variant = dark ? "white" : ["colour", "black", "white"].includes(String(p.variant)) ? String(p.variant) : "colour";
  const px = [16, 20, 24, 28].includes(Number(p.px)) ? Number(p.px) : 20;
  const gap = Number.isFinite(Number(p.gap)) && p.gap !== undefined ? Math.max(0, Math.min(24, Number(p.gap))) : 8;
  const align: "left" | "center" | "right" = p.align === "center" || p.align === "right" ? p.align : "left";
  return { frame, tile, dark, variant, px, gap, align, vertical: p.direction === "column", labels: !!p.labels, version: ICON_VERSION };
}
/** Changes when the page loads, so a newly uploaded official icon shows at once. */
const ICON_VERSION = Date.now().toString(36);
/** Ready-made looks for official icons. */
const ICON_PRESETS: [string, Record<string, unknown>][] = [
  ["Official colour", { variant: "colour", frame: "none", tile: undefined }],
  ["Soft circles", { variant: "colour", frame: "circle", tile: "#eef1f5" }],
  ["Soft rounded", { variant: "colour", frame: "rounded", tile: "#eef1f5" }],
  ["Dark tiles", { variant: "colour", frame: "rounded", tile: "#1f2933" }],
  ["Accent ring", { variant: "colour", frame: "ring", tile: undefined }],
];

// ---------------------------------------------------------------- properties

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return <label className="pp-field"><span>{label}</span>{children}{hint && <small>{hint}</small>}</label>;
}

export function ColorInput({ value, onChange, disabled, fallback }: { value: string; onChange: (v: string) => void; disabled?: boolean; fallback: string }) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  const valid = /^#[0-9a-f]{6}$/i.test(value);
  return (
    <span className="color-field">
      <input type="color" value={valid ? value : fallback} disabled={disabled} onChange={(e) => onChange(e.target.value)} />
      <input value={text} placeholder={fallback} disabled={disabled} maxLength={7}
        onChange={(e) => { setText(e.target.value); if (/^#[0-9a-f]{6}$/i.test(e.target.value) || e.target.value === "") onChange(e.target.value); }} />
    </span>
  );
}

function RowProps({ row, index, count, disabled, onChange, onMove, onAddBelow, onDelete, onDone }: {
  row: DesignRow; index: number; count: number; disabled: boolean;
  onChange: (patch: Partial<DesignRow>, key?: string) => void; onMove: (dir: -1 | 1) => void;
  onAddBelow: (columns: number) => void; onDelete: () => void; onDone: () => void;
}) {
  const n = row.columns.length;
  const setCount = (k: number) => onChange({ columns: Array.from({ length: k }, (_, i) => row.columns[i] ?? { ...COLUMN }) });
  const setCol = (i: number, patch: Partial<DesignColumn>, key = "") => onChange({ columns: row.columns.map((c, j) => (j === i ? { ...c, ...patch } : c)) }, key);
  return (
    <div className="pp">
      <div className="pp-head"><strong>Row {index + 1}</strong><button className="link-button" onClick={onDone}>Done</button></div>
      <Field label="Columns side by side">
        <div className="seg">
          {[1, 2, 3, 4].map((k) => <button key={k} className={n === k ? "on" : ""} disabled={disabled} onClick={() => setCount(k)}>{k}</button>)}
        </div>
      </Field>
      {n > 1 && <label className="check"><input type="checkbox" checked={row.divider} disabled={disabled} onChange={(e) => onChange({ divider: e.target.checked })} /> Line between columns</label>}
      <Field label="Background"><ColorInput value={row.background ?? ""} fallback="#ffffff" disabled={disabled} onChange={(v) => onChange({ background: v }, "bg")} /></Field>
      <Field label="Inner space (px)"><input type="number" min={0} max={32} value={row.padding ?? 0} disabled={disabled} onChange={(e) => onChange({ padding: Number(e.target.value) }, "pad")} /></Field>
      <Field label="Card frame" hint="A thin line around the row; empty for none"><ColorInput value={row.frame ?? ""} fallback="#dde3ea" disabled={disabled} onChange={(v) => onChange({ frame: v }, "frame")} /></Field>
      <Field label="Rounded corners (px)" hint="Classic Outlook for Windows shows them square"><input type="number" min={0} max={16} value={row.radius ?? 0} disabled={disabled} onChange={(e) => onChange({ radius: Number(e.target.value) }, "radius")} /></Field>
      <Field label="Left edge" hint="A brand-colour edge on the card; empty for none"><ColorInput value={row.edge ?? ""} fallback="#2878d0" disabled={disabled} onChange={(v) => onChange({ edge: v }, "edge")} /></Field>
      {row.columns.map((c, i) => (
        <div key={i} className="pp-col">
          <div className="pp-col-head">{n > 1 ? `Column ${i + 1}` : "Column"}</div>
          {n > 1 && (
            <Field label="Width (% of the signature)" hint="Empty: as wide as its content">
              <input type="number" min={10} max={90} step={5} value={c.width || ""} placeholder="Auto" disabled={disabled}
                onChange={(e) => setCol(i, { width: e.target.value ? Number(e.target.value) : 0 }, `w${i}`)} />
            </Field>
          )}
          <Field label="Align">
            <div className="seg">
              {(["left", "center", "right"] as const).map((a) => <button key={a} className={c.align === a ? "on" : ""} disabled={disabled} onClick={() => setCol(i, { align: a })}>{a[0].toUpperCase() + a.slice(1)}</button>)}
            </div>
          </Field>
          <Field label="Panel colour" hint="A tinted background behind this column"><ColorInput value={c.background ?? ""} fallback="#eef3fb" disabled={disabled} onChange={(v) => setCol(i, { background: v }, `bg${i}`)} /></Field>
          {(c.background || c.padding) ? <Field label="Panel inner space (px)"><input type="number" min={0} max={32} value={c.padding ?? 0} disabled={disabled} onChange={(e) => setCol(i, { padding: Number(e.target.value) }, `cp${i}`)} /></Field> : null}
          {n > 1 && (
            <Field label="Vertical">
              <div className="seg">
                {(["top", "middle", "bottom"] as const).map((v) => <button key={v} className={c.valign === v ? "on" : ""} disabled={disabled} onClick={() => setCol(i, { valign: v })}>{v[0].toUpperCase() + v.slice(1)}</button>)}
              </div>
            </Field>
          )}
        </div>
      ))}
      {n > 1 && <p className="pp-info">With fewer columns, elements from the removed ones move into the last column.</p>}
      {!disabled && (
        <div className="pp-actions wrap">
          <button className="secondary small" disabled={index === 0} onClick={() => onMove(-1)}>Move up</button>
          <button className="secondary small" disabled={index === count - 1} onClick={() => onMove(1)}>Move down</button>
          <button className="secondary small" onClick={() => onAddBelow(n)}>Add a row below</button>
          <button className="danger small" disabled={count < 2} onClick={onDelete}>Delete row</button>
        </div>
      )}
    </div>
  );
}

function SignatureProps({ design, onChange, onAddRow, onConvert, disabled }: { design: Design; onChange: (p: Partial<Design["settings"]>, key?: string) => void; onAddRow: (columns: number) => void; onConvert: () => void; disabled: boolean }) {
  const s = design.settings;
  return (
    <div className="pp">
      <div className="pp-head"><strong>Signature</strong><span className="sub">Select an element or a row to edit it</span></div>
      <div className="pp-field"><span>Layout</span>
        <span className="row tight">
          {[1, 2, 3].map((n) => <button key={n} type="button" className="secondary small" disabled={disabled} onClick={() => onAddRow(n)}>+ Row with {n} column{n > 1 ? "s" : ""}</button>)}
        </span>
      </div>
      <div className="pp-field"><span>Place things anywhere</span>
        <span className="row tight"><button type="button" className="secondary small" disabled={disabled} onClick={onConvert}>Change to Freeform</button></span>
      </div>
      <Field label="Font">
        <select value={s.font} disabled={disabled} onChange={(e) => onChange({ font: e.target.value })}>
          {FONTS.map((f) => <option key={f} value={f}>{f.split(",")[0].replace(/'/g, "")}</option>)}
        </select>
      </Field>
      <div className="pp-pair">
        <Field label="Text size"><input type="number" min={10} max={16} value={s.font_size} disabled={disabled} onChange={(e) => onChange({ font_size: Number(e.target.value) }, "fs")} /></Field>
        <Field label="Width (px)"><input type="number" min={280} max={700} step={10} value={s.width} disabled={disabled} onChange={(e) => onChange({ width: Number(e.target.value) }, "w")} /></Field>
      </div>
      <Field label="Text colour"><ColorInput value={s.text_color} fallback="#1f2933" disabled={disabled} onChange={(v) => onChange({ text_color: v || "#1f2933" }, "tc")} /></Field>
      <Field label="Accent colour"><ColorInput value={s.accent} fallback="#2878d0" disabled={disabled} onChange={(v) => onChange({ accent: v || "#2878d0" }, "ac")} /></Field>
    </div>
  );
}

export function BlockProps({ block, brand, person, canUpload, onPersonPhoto, onChange, onDelete, onDuplicate, onDone, disabled }: {
  block: DesignBlock; brand: Brand | null; person?: Employee; canUpload: boolean; onPersonPhoto: (url: string) => void; onChange: (p: Record<string, unknown>, key?: string) => void;
  onDelete: () => void; onDuplicate: () => void; onDone: () => void; disabled: boolean;
}) {
  const p = block.props;
  const n = (k: string, label: string, min: number, max: number, d: number) => (
    <Field label={label}><input type="number" min={min} max={max} value={num(p[k], d)} disabled={disabled} onChange={(e) => onChange({ [k]: Number(e.target.value) }, k)} /></Field>
  );
  const t = (k: string, label: string, placeholder = "", hint?: string) => (
    <Field label={label} hint={hint}><input value={String(p[k] ?? "")} placeholder={placeholder} disabled={disabled} onChange={(e) => onChange({ [k]: e.target.value }, k)} /></Field>
  );
  const c = (k: string, label: string, fallback: string) => (
    <Field label={label}><ColorInput value={String(p[k] ?? "")} fallback={fallback} disabled={disabled} onChange={(v) => onChange({ [k]: v || undefined }, k)} /></Field>
  );
  const b = (k: string, label: string, d = false) => (
    <label className="check"><input type="checkbox" checked={Boolean(p[k] ?? d)} disabled={disabled} onChange={(e) => onChange({ [k]: e.target.checked })} /> {label}</label>
  );
  const multi = (k: string, options: [string, string][], d: string[]) => {
    const cur = (p[k] as string[] | undefined) ?? d;
    return (
      <div className="pp-multi">
        {options.map(([v, label]) => (
          <label key={v} className="check"><input type="checkbox" checked={cur.includes(v)} disabled={disabled}
            onChange={(e) => onChange({ [k]: e.target.checked ? options.map((o) => o[0]).filter((x) => x === v || cur.includes(x)) : cur.filter((x) => x !== v) })} /> {label}</label>
        ))}
      </div>
    );
  };
  const info = (text: ReactNode) => <p className="pp-info">{text}</p>;
  const who = person?.name ?? "this person";
  const profile = (what: string) => info(<>Leave empty to use each person's own {what}.</>);
  const fixedField = (label: string, own?: string) => (
    <Field label={`${label} (optional fixed text)`}>
      <input value={String(p.text ?? "")} maxLength={200} disabled={disabled} placeholder={own ? `${own} (each person's own)` : "Each person's own"}
        onChange={(e) => onChange({ text: e.target.value }, "text")} />
    </Field>
  );
  const values = (p.values ?? {}) as Record<string, string>;
  const local = person?.local_fields ?? [];
  const photoFromDirectory = !!person?.photo_url && !local.includes("photo_url");
  const ownLogo = typeof p.src === "string" && !!p.src;
  return (
    <div className="pp">
      <div className="pp-head"><strong>{LABEL[block.type]}</strong><button className="link-button" onClick={onDone}>Done</button></div>
      {block.type === "logo" && <>
        <div className="pp-field"><span>Image</span>
          <span className="row tight">
            {canUpload && <ImageUpload crop="free" disabled={disabled} label={ownLogo || !brand?.logo_url ? "Upload image" : "Use a different image"} onUploaded={(url) => onChange({ src: url })} />}
            {ownLogo && <button type="button" className="link-button" disabled={disabled} onClick={() => onChange({ src: undefined })}>Use the Brand kit logo</button>}
          </span>
          <small>{ownLogo ? "This signature uses its own uploaded image." : brand?.logo_url ? "The Brand kit logo: changing it there updates every signature." : "No logo in the Brand kit yet. Upload one here, or in Brand kit for every signature."}{!canUpload ? " Only admins can upload images." : ""}</small>
        </div>
        {!ownLogo && <Field label="Version">
          <select value={String(p.variant ?? "")} disabled={disabled} onChange={(e) => onChange({ variant: e.target.value || undefined })}>
            <option value="">Main logo</option>
            {LOGO_VERSIONS.map(([v, l]) => <option key={v} value={v}>{l}{brand?.logo_variants?.[v] ? "" : " (not uploaded: main logo used)"}</option>)}
          </select>
        </Field>}
        {n("width", "Width (px)", 16, 300, brand?.logo_width ?? 120)}{t("alt", "Alt text", "{{company}}")}{t("link", "Link", "{{website}}")}
        {info("Only the width is set, so a logo keeps its shape and is never stretched. Upload logos at least twice as wide as they're shown, so they stay sharp.")}</>}
      {block.type === "photo" && <>
        <div className="pp-field"><span>{who}'s photo</span>
          <span className="row tight">
            {person?.photo_url ? <img src={person.photo_url} alt="" className="photo-thumb small" /> : <span className="photo-thumb small empty" aria-hidden="true">{who.split(" ").map((x) => x[0]).slice(0, 2).join("")}</span>}
            {canUpload && person && !photoFromDirectory && <ImageUpload crop={p.shape === "square" ? "square" : "circle"} label={person.photo_url ? "Change photo" : `Upload ${who.split(" ")[0]}'s photo`} onUploaded={onPersonPhoto} />}
            {canUpload && person?.photo_url && !photoFromDirectory && <AdjustPhoto url={person.photo_url} shape={p.shape === "square" ? "square" : "circle"} onUploaded={onPersonPhoto} />}
            {canUpload && person?.photo_url && !photoFromDirectory && <button type="button" className="link-button" onClick={() => onPersonPhoto("")}>Remove</button>}
          </span>
          <small>{photoFromDirectory ? "From your directory; change it in Microsoft 365." : "Saved on their profile, so each person gets their own photo. Pick another person in the preview to upload theirs."}{!canUpload ? " Only admins can upload photos." : ""}</small>
        </div>
        <Field label="Shape"><div className="seg">
          <button className={p.shape !== "square" ? "on" : ""} disabled={disabled} onClick={() => onChange({ shape: "circle" })}>Circle</button>
          <button className={p.shape === "square" ? "on" : ""} disabled={disabled} onClick={() => onChange({ shape: "square" })}>Square</button>
        </div></Field>
        {n("size", "Size (px)", 40, 140, 72)}
        </>}
      {block.type === "name" && <>{fixedField("Name", person?.name)}{n("size", "Size (px)", 12, 26, 17)}{b("bold", "Bold", true)}
        {b("show_credentials", "Add credentials (e.g. MBA, PMP)", true)}{b("show_pronouns", "Add pronouns (e.g. she/her)", true)}
        {c("color", "Colour", "#1f2933")}{profile("name, credentials and pronouns (each left out when empty)")}</>}
      {block.type === "title" && <>{fixedField("Job title", person?.job_title)}{b("show_department", "Department", true)}{b("show_company", "Company name")}{c("color", "Colour", "#2878d0")}{profile("job title and department")}</>}
      {block.type === "contact" && <>{multi("fields", [["phone", "Phone"], ["mobile", "Mobile"], ["email", "Email"], ["website", "Website"], ["office", "Office"], ["booking_url", "Booking link"], ["personal_linkedin", "LinkedIn profile"]], CONTACT)}
        {((p.fields as string[] | undefined) ?? CONTACT).map((f) => {
          const label = ({ phone: "Phone", mobile: "Mobile", email: "Email", website: "Website", office: "Office", booking_url: "Booking link", personal_linkedin: "LinkedIn profile" } as Record<string, string>)[f] ?? f;
          const own = f === "website" ? brand?.website : f === "office" ? [person?.office_location, person?.city, person?.country].filter(Boolean).join(", ")
            : person?.[f as "phone" | "mobile" | "email" | "booking_url" | "personal_linkedin"];
          return (
            <Field key={f} label={`${label} (optional fixed text)`}>
              <input value={values[f] ?? ""} maxLength={200} disabled={disabled} placeholder={own ? `${own} (${f === "website" ? "from the Brand kit" : "each person's own"})` : f === "website" ? "From the Brand kit" : "Each person's own"}
                onChange={(e) => onChange({ values: { ...values, [f]: e.target.value } }, `v-${f}`)} />
            </Field>
          );
        })}
        {b("show_labels", "Show labels", true)}
        {p.show_labels !== false && <Field label="Labels look like"><div className="seg">
          {([["letters", "Letters (T, E, W)"], ["icons", "Round icons"]] as const).map(([v, l]) => (
            <button key={v} type="button" disabled={disabled} className={(p.label_style === "icons" ? "icons" : "letters") === v ? "on" : ""}
              onClick={() => onChange({ label_style: v === "icons" ? "icons" : undefined })}>{l}</button>
          ))}
        </div></Field>}
        {p.show_labels !== false && (
          <div className="pp-pair wrap">
            {((p.fields as string[] | undefined) ?? CONTACT).map((f) => (
              <Field key={f} label={`Label: ${({ phone: "Phone", mobile: "Mobile", email: "Email", website: "Website", office: "Office", booking_url: "Booking link", personal_linkedin: "LinkedIn profile" } as Record<string, string>)[f] ?? f}`}>
                <input value={(p.labels as Record<string, string> | undefined)?.[f] ?? ({ phone: "T", mobile: "M", email: "E", website: "W", office: "A", booking_url: "B", personal_linkedin: "in" } as Record<string, string>)[f] ?? ""} maxLength={20} disabled={disabled}
                  onChange={(e) => onChange({ labels: { ...((p.labels as Record<string, string>) ?? {}), [f]: e.target.value } }, `l-${f}`)} />
              </Field>
            ))}
          </div>
        )}
        {b("inline", "All on one line")}{c("color", "Text colour", "#1f2933")}{profile("phone numbers, email, office and links (empty ones are left out)")}</>}
      {block.type === "text" && <>
        <Field label="Text"><textarea rows={3} value={String(p.text ?? "")} disabled={disabled} onChange={(e) => onChange({ text: e.target.value }, "text")} /></Field>
        {n("size", "Size (px)", 9, 20, 12)}{b("bold", "Bold")}{b("italic", "Italic")}{c("color", "Colour", "#1f2933")}
        {t("link", "Link (optional)", "https:// or mailto:", "Makes the whole text a link")}
        {info("You can also double-click the text on the canvas and type there. Placeholders such as {{company}} work.")}</>}
      {block.type === "image" && <>
        <div className="pp-field"><span>Picture</span>
          <span className="row tight">
            {canUpload && <ImageUpload crop="free" disabled={disabled} label={p.src ? "Replace image" : "Upload image"} onUploaded={(url) => onChange({ src: url })} />}
            {canUpload && typeof p.src === "string" && p.src.includes("/img/") && <AdjustPhoto shape="free" label="Crop image" url={p.src} disabled={disabled} onUploaded={(url) => onChange({ src: url })} />}
          </span>
          <small>PNG, JPEG or GIF up to 512 KB, such as an award, a certification badge or an app store button.{!canUpload ? " Only admins can upload images." : ""}</small>
        </div>
        {t("src", "Or an image address", "https://")}
        {n("width", "Width (px)", 16, 600, 160)}{n("radius", "Rounded corners (px)", 0, 50, 0)}
        {t("alt", "Alt text", "Describe the picture")}{t("link", "Link (optional)", "https://")}</>}
      {block.type === "feedback" && <>
        {t("question", "Question", "How did we do?")}
        <div className="pp-pair wrap">
          {([["great", "Great"], ["ok", "OK"], ["poor", "Poor"]] as const).map(([k, d]) => (
            <Field key={k} label={`Answer: ${d}`}>
              <input value={(p.labels as Record<string, string> | undefined)?.[k] ?? ""} placeholder={d} maxLength={20} disabled={disabled}
                onChange={(e) => onChange({ labels: { ...((p.labels as Record<string, string>) ?? {}), [k]: e.target.value } }, `fb-${k}`)} />
            </Field>
          ))}
        </div>
        {c("color", "Colour", "#2878d0")}
        </>}
      {block.type === "divider" && <>{c("color", "Colour", "#e1e6ec")}{n("thickness", "Thickness", 1, 6, 1)}</>}
      {block.type === "spacer" && n("height", "Height (px)", 2, 40, 8)}
      {block.type === "emoji" && <>
        <div className="pp-field"><span>Emoji</span>
          <div className="emoji-pick" role="radiogroup" aria-label="Emoji">
            {EMOJIS.map(([v, name, ch]) => (
              <button key={v} type="button" role="radio" aria-checked={(p.emoji ?? "sun") === v} aria-label={name}
                className={(p.emoji ?? "sun") === v ? "on" : ""} disabled={disabled} onClick={() => onChange({ emoji: v })}>
                <span aria-hidden="true">{ch}</span><small>{name}</small>
              </button>
            ))}
          </div>
        </div>
        {n("size", "Size (px)", 12, 36, 20)}
      </>}
      {block.type === "social" && (() => {
        const urls = (p.urls ?? {}) as Record<string, string>;
        const chosen = (p.networks as string[] | undefined) ?? ["linkedin", "twitter"];
        const style = (p.style as string) ?? "buttons";
        const colors = (p.colors as string) ?? "accent";
        const seg = (k: string, cur: string, options: [string, string][]) => (
          <div className="seg">{options.map(([v, l]) => <button key={v} className={cur === v ? "on" : ""} disabled={disabled} onClick={() => onChange({ [k]: v })}>{l}</button>)}</div>
        );
        return <>
          <Field label="Style">{seg("style", style, [["official", "Official"], ["icons", "Icons"], ["buttons", "Buttons"], ["circles", "Round"], ["text", "Text"]])}</Field>
          {style === "official" ? (() => {
            const accent = brand?.accent_color || "#2878d0";
            const o = officialLook(p, accent);
            return <>
              <div className="pp-field"><span>Try a look</span></div>
              <div className="icon-presets">
                {ICON_PRESETS.map(([name, props]) => {
                  const look = officialLook({ ...p, ...props }, accent);
                  const on = look.variant === o.variant && look.frame === o.frame && look.tile === o.tile;
                  return (
                    <button key={name} type="button" className={on ? "on" : ""} disabled={disabled} onClick={() => onChange(props)} title={name}>
                      <span className="icon-preset-row">
                        {chosen.map((n) => <img key={n} alt="" width={18} height={18} src={`/icons/o/${n}/${look.variant}/${look.frame}/${look.tile}/20.png?v=${o.version}`} />)}
                      </span>
                      <small>{name}</small>
                    </button>
                  );
                })}
              </div>
              <Field label="Frame">{seg("frame", o.frame, [["none", "None"], ["circle", "Circle"], ["rounded", "Rounded"], ["square", "Square"], ["ring", "Ring"]])}</Field>
              {o.frame !== "none" && c("tile", o.frame === "ring" ? "Ring colour" : "Tile colour", o.frame === "ring" ? accent : "#eef1f5")}
              <Field label="Size">{seg("px", String(o.px), [["16", "16"], ["20", "20"], ["24", "24"], ["28", "28"]])}</Field>
              {n("gap", "Space between (px)", 0, 24, 8)}
              <Field label="Layout">{seg("direction", o.vertical ? "column" : "row", [["row", "In a row"], ["column", "Stacked"]])}</Field>
              <Field label="Align">{seg("align", o.align, [["left", "Left"], ["center", "Centre"], ["right", "Right"]])}</Field>
              <label className="check"><input type="checkbox" checked={o.labels} disabled={disabled} onChange={(e) => onChange({ labels: e.target.checked || undefined })} /> Show the platform's name beside each icon</label>
            </>;
          })() : <>
          <Field label="Colour">{seg("colors", colors, [["accent", "Brand"], ["network", "Each network's"], ["grey", "Grey"], ["custom", "Custom"]])}</Field>
          {colors === "custom" && c("color", "Custom colour", "#2878d0")}
          <Field label="Size">{seg("size", (p.size as string) ?? "small", [["small", "Small"], ["medium", "Medium"], ["large", "Large"]])}</Field>
          </>}
          {style === "icons" && <Field label="Icon shape">{seg("icon_shape", (p.icon_shape as string) ?? "circle", [["circle", "Round"], ["rounded", "Rounded"], ["square", "Square"]])}</Field>}
          {style === "icons" && info(<>Uploaded icons from the <Link to="/settings/brand">Brand kit</Link> are used where you have them; otherwise SignGuard's own.</>)}
          {chosen.includes("linkedin") && <Field label="LinkedIn opens">{seg("linkedin_from", p.linkedin_from === "person" ? "person" : "company", [["company", "Company page"], ["person", "Each person's profile"]])}</Field>}
          {p.linkedin_from === "person" && chosen.includes("linkedin") && info(<>Each person's LinkedIn profile from <Link to="/people">People</Link>; the company page for anyone without one.</>)}
          <div className="pp-field"><span>Networks and links</span></div>
          {NETWORKS.map(([key, label, field]) => {
            const on = chosen.includes(key);
            const brandUrl = field ? String(brand?.[field] ?? "") : "";
            return (
              <div key={key} className="pp-net">
                <label className="check"><input type="checkbox" checked={on} disabled={disabled}
                  onChange={(e) => onChange({ networks: e.target.checked ? NETWORKS.map((n) => n[0]).filter((x) => x === key || chosen.includes(x)) : chosen.filter((x) => x !== key) })} /> {label}</label>
                {on && <input value={urls[key] ?? ""} maxLength={300} disabled={disabled} aria-label={`${label} link`}
                  placeholder={brandUrl ? `${brandUrl} (Brand kit)` : "https://… (needed to show it)"}
                  onChange={(e) => onChange({ urls: { ...urls, [key]: e.target.value } }, `u-${key}`)} />}
              </div>
            );
          })}
        </>;
      })()}
      {block.type === "button" && <>{t("label", "Label", "Book a meeting")}
        <Field label="Opens"><div className="seg">
          {([["url", "A fixed link"], ["booking", "Each person's booking link"]] as const).map(([v, l]) => (
            <button key={v} type="button" className={(p.link_to === "booking" ? "booking" : "url") === v ? "on" : ""} disabled={disabled}
              onClick={() => onChange({ link_to: v === "booking" ? "booking" : undefined })}>{l}</button>
          ))}
        </div></Field>
        {p.link_to !== "booking" && t("url", "Link", "https://", "Must start with https://")}{c("color", "Colour", "#2878d0")}
        {info(p.link_to === "booking"
          ? <>Each person's own booking page (Bookings, Calendly…), set on <Link to="/people">People</Link> or by them. Left out for anyone without one.</>
          : p.url ? "Double-click the button on the canvas to change its label." : "Add a link: a button without one is left out of the email.")}</>}
      {block.type === "address" && <>
        <Field label="Address (optional fixed text)"><input value={String(p.text ?? "")} maxLength={200} disabled={disabled}
          placeholder={brand?.address ? `${brand.address} (Brand kit)` : "Type an address"} onChange={(e) => onChange({ text: e.target.value }, "text")} /></Field>
        {b("icon", "Map-pin icon")}{c("color", "Colour", "#5b6b7c")}
        {info(<>Empty uses the office address from the <Link to="/settings/brand">Brand kit</Link>. You can also double-click it on the canvas.</>)}</>}
      {block.type === "delegation" && <>
        {t("prefix", "Words before the name", "on behalf of")}
        {info("Shown only when someone sends with an approved delegation, e.g. \"on behalf of Arjun Rao, Finance Director\". The name and title fill in by themselves.")}</>}
      {block.type === "verification" && <>
        <Field label="Words before the code" hint="{{verify_url}} becomes your verify page's address">
          <input value={String(p.prefix ?? "")} maxLength={120} disabled={disabled} placeholder="Verify this email at {{verify_url}} with code"
            onChange={(e) => onChange({ prefix: e.target.value }, "prefix")} /></Field>
        {info("Shown only on external email. The code itself is added for each email; recipients check it on your public verify page.")}</>}
      {block.type === "banner" && info(<>Banners are set in <Link to="/campaigns">Campaigns</Link>.</>)}
      {block.type === "disclaimer" && info(<>Wording is set in <Link to="/disclaimers">Disclaimers</Link>.</>)}
      <div className="pp-common">
        {block.type !== "banner" && block.type !== "disclaimer" && block.type !== "divider" && block.type !== "spacer" && (
          <Field label="Position">
            <div className="seg">
              {([["left", "Left"], ["center", "Centre"], ["right", "Right"]] as const).map(([v, l]) => (
                <button key={v} className={((p.align as string) ?? "left") === v ? "on" : ""} disabled={disabled} onClick={() => onChange({ align: v === "left" ? undefined : v })}>{l}</button>
              ))}
            </div>
          </Field>
        )}
        <div className="pp-pair">
          {n("space_above", "Space above (px)", 0, 40, 0)}{n("space_below", "Space below (px)", 0, 40, 0)}
        </div>
        {block.type !== "banner" && block.type !== "disclaimer" && (
          <Field label="Show on">
            <div className="seg">
              {([["", "All emails"], ["new", "New emails"], ["replies", "Replies"]] as const).map(([v, l]) => (
                <button key={v} className={(p.show_on ?? "") === v ? "on" : ""} disabled={disabled} onClick={() => onChange({ show_on: v || undefined })}>{l}</button>
              ))}
            </div>
          </Field>
        )}
      </div>
      {!disabled && (
        <div className="pp-actions">
          <button className="secondary small" onClick={onDuplicate}>Duplicate</button>
          <button className="danger small" onClick={onDelete}>Delete element</button>
        </div>
      )}
    </div>
  );
}

function Checks({ report }: { report: ComplianceReport | null }) {
  if (!report) return <p className="sub pp">Checking…</p>;
  return (
    <div className="pp">
      <div className="pp-head"><strong>Brand and email checks</strong><ScoreBadge score={report.score} grade={report.grade} /></div>
      {report.issues.length === 0 && <p className="sub">No problems found.</p>}
      <ul className="pp-issues">
        {report.issues.map((i, k) => <li key={k}><SeverityBadge severity={i.severity} /><span>{i.message}{i.fix && <span className="pp-fix">How to fix: {i.fix}</span>}</span></li>)}
      </ul>
      {report.passed.length > 0 && <ul className="pp-passed">{report.passed.map((x) => <li key={x}>✓ {x}</li>)}</ul>}
    </div>
  );
}

// ---------------------------------------------------------------- quality: specific fixes

interface QualityFix { id: string; element: string; where: string; key: string; before: unknown; after: unknown; rule: string; why: string }
interface FixResult { fixes: QualityFix[]; design: AnyDesign; before: { score: number; grade: string }; after: { score: number; grade: string } }

/** Every check with how to fix it, and the corrections SignGuard can make itself. Applying puts the corrected
 * design in the editor as an unsaved change (Undo brings the old one back); it still needs approval as usual. */
function QualityDrawer({ design, report, readOnly, onApply, onClose }: {
  design: AnyDesign; report: ComplianceReport | null; readOnly: boolean; onApply: (d: AnyDesign) => void; onClose: () => void;
}) {
  const [result, setResult] = useState<FixResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api<FixResult>("/quality/fixes", { body: { design } })
      .then((r) => { setResult(r); setChosen(new Set(r.fixes.map((f) => f.id))); })
      .catch((e: Error) => setError(e.message));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const apply = async () => {
    setBusy(true);
    try { onApply((await api<FixResult>("/quality/fixes", { body: { design, only: [...chosen] } })).design); }
    catch (e) { setError((e as Error).message); setBusy(false); }
  };
  const show = (v: unknown) => (typeof v === "string" && /^#[0-9a-f]{3,6}$/i.test(v)
    ? <span className="swatch-text"><span className="swatch" style={{ background: v }} />{v}</span> : <code>{String(v === "" ? "empty" : v)}</code>);
  return (
    <Drawer title="Signature quality" onClose={onClose} width={640}
      footer={!readOnly && result && result.fixes.length > 0 ? (
        <div className="row tight">
          <button disabled={busy || chosen.size === 0} onClick={apply}>{busy ? "Applying…" : `Apply ${chosen.size} fix${chosen.size === 1 ? "" : "es"}`}</button>
          <span className="sub">Goes in as an unsaved change: Undo takes it back, and it still needs approval.</span>
        </div>) : undefined}>
      <ErrorNoteInline error={error} />
      {report && <Checks report={report} />}
      <div className="pp">
        <div className="pp-head"><strong>Fix automatically</strong>
          {result && result.fixes.length > 0 && <span className="sub">Score {result.before.score} → {result.after.score} if all are applied</span>}</div>
        {!result && !error && <p className="sub">Looking for fixes…</p>}
        {result && result.fixes.length === 0 && <p className="sub">Nothing SignGuard can fix by itself. Anything left above needs a decision from you.</p>}
        {result && result.fixes.length > 0 && (
          <ul className="fix-list">
            {result.fixes.map((f) => (
              <li key={f.id}><label className="check">
                <input type="checkbox" disabled={readOnly} checked={chosen.has(f.id)}
                  onChange={(e) => setChosen((c) => { const n = new Set(c); if (e.target.checked) n.add(f.id); else n.delete(f.id); return n; })} />
                <span><strong>{f.where}</strong> · {f.key.replace(/_/g, " ")}: {show(f.before)} → {show(f.after)}<span className="sub">{f.why}</span></span>
              </label></li>
            ))}
          </ul>
        )}
        {readOnly && result && result.fixes.length > 0 && <p className="sub">This signature can't be changed right now (waiting for approval, or you can't edit it).</p>}
      </div>
    </Drawer>
  );
}

function ErrorNoteInline({ error }: { error: string | null }) {
  return error ? <div className="note bad">{error}</div> : null;
}

// ---------------------------------------------------------------- preview

interface PreviewControls {
  people: Employee[]; previewAs: string; setPreviewAs: (v: string) => void;
  audience: "external" | "internal"; setAudience: (v: "external" | "internal") => void;
  onBehalf: string; setOnBehalf: (v: string) => void;
}

function PreviewControlsBar({ people, previewAs, setPreviewAs, audience, setAudience, onBehalf, setOnBehalf, children }: PreviewControls & { children?: ReactNode }) {
  return (
    <div className="pv-controls">
      <select value={previewAs} onChange={(e) => setPreviewAs(e.target.value)} aria-label="Preview as">
        {people.map((p) => <option key={p.email} value={p.email}>{p.name}{p.department ? ` · ${p.department}` : ""}</option>)}
      </select>
      <div className="seg" aria-label="Recipients">
        <button className={audience === "external" ? "on" : ""} onClick={() => setAudience("external")}>External</button>
        <button className={audience === "internal" ? "on" : ""} onClick={() => setAudience("internal")}>Internal</button>
      </div>
      <select value={onBehalf} onChange={(e) => setOnBehalf(e.target.value)} aria-label="On behalf of">
        <option value="">Not on behalf of anyone</option>
        {people.filter((p) => p.email !== previewAs).map((p) => <option key={p.email} value={p.email}>On behalf of {p.name}</option>)}
      </select>
      {children}
    </div>
  );
}

function PreviewPane({ open, onToggle, html, device, setDevice, conversation, setConversation, ...c }: PreviewControls & {
  open: boolean; onToggle: () => void; html: string; device: "desktop" | "mobile"; setDevice: (d: "desktop" | "mobile") => void;
  conversation: "new" | "reply"; setConversation: (v: "new" | "reply") => void;
}) {
  const [client, setClient] = useState<EmailClient>("designed");
  const [dark, setDark] = useState(false);
  const [picsOff, setPicsOff] = useState(false);
  const sim = useMemo(() => simulate(html, client, { dark, picturesOff: picsOff }), [html, client, dark, picsOff]);
  const narrow = device === "mobile" || sim.phone;
  const quoted = conversation === "reply"
    ? `<div style="margin-top:18px;padding-top:10px;border-top:1px solid #e1e6ec;color:#5b6b7c;font-size:13px"><b>From:</b> Alex Morgan &lt;alex@customer.example&gt;<br><b>Sent:</b> Monday 10:14<br><b>Subject:</b> Proposal<br><br>Hi, could you send the proposal over?<br>Thanks, Alex</div>`
    : "";
  return (
    <div className={`pv ${open ? "open" : ""}`}>
      <div className="pv-head">
        <button className="ghost small" onClick={onToggle} aria-expanded={open}>{open ? "▾" : "▸"} Preview as sent</button>
        {open && (
          <PreviewControlsBar {...c}>
            <div className="seg" aria-label="Email">
              <button className={conversation === "new" ? "on" : ""} onClick={() => setConversation("new")}>New email</button>
              <button className={conversation === "reply" ? "on" : ""} onClick={() => setConversation("reply")}>Reply</button>
            </div>
            <div className="seg" aria-label="Device">
              <button className={device === "desktop" ? "on" : ""} onClick={() => setDevice("desktop")}>Desktop</button>
              <button className={device === "mobile" ? "on" : ""} onClick={() => setDevice("mobile")}>Mobile</button>
            </div>
            <select value={client} onChange={(e) => setClient(e.target.value as EmailClient)} aria-label="Email app">
              {CLIENTS.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
            </select>
            {client !== "designed" && <>
              <label className="check"><input type="checkbox" checked={dark} onChange={(e) => setDark(e.target.checked)} /> Dark mode</label>
              <label className="check"><input type="checkbox" checked={picsOff} onChange={(e) => setPicsOff(e.target.checked)} /> Pictures off</label>
            </>}
          </PreviewControlsBar>
        )}
      </div>
      {open && (
        <div className="pv-body">
          <div className={`pv-mail ${narrow ? "mobile" : "desktop"}`}>
            <iframe sandbox={LINKS_ONLY} title="Signature as sent"
              srcDoc={`<!doctype html><html><head>${NEW_TAB}${sim.invertAll ? "<style>body{filter:invert(1) hue-rotate(180deg)}img{filter:invert(1) hue-rotate(180deg)}</style>" : ""}</head><body style="margin:16px;background:${sim.page.background};font:14px/1.5 Arial,sans-serif;color:${client === "designed" ? "#1d2733" : sim.page.color}"><p style="margin:0 0 14px">${conversation === "reply" ? "Hi Alex,<br>Here it is, attached.<br>Best," : "Hi Alex,<br>Thanks for your time today. The proposal is attached.<br>Best regards,"}</p>${sim.html}${quoted}</body></html>`} />
          </div>
          {client !== "designed" && (
            <ul className="pv-notes" aria-label={`How ${CLIENTS.find((c) => c.id === client)?.label} shows it`}>
              {sim.notes.map((n) => <li key={n}>{n}</li>)}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- HTML mode

/** A signature written in HTML before the designer existed. It keeps working as it is; it can't be
 *  edited here any more (SignGuard, like Exclaimer, designs signatures only in the designer). */
function OlderHtmlView({ rendered, report, canConvert, onConvert, ...c }: PreviewControls & {
  rendered: string; report: ComplianceReport | null; canConvert: boolean; onConvert: () => void;
}) {
  return (
    <div className="se-html">
      <div className="se-html-src">
        <div className="note info">
          This older signature was written in HTML.
          {canConvert ? <> <button className="link-button" onClick={onConvert}>Rebuild it in the designer</button></> : " An admin can rebuild it in the designer."}
        </div>
      </div>
      <div className="se-html-preview">
        <PreviewControlsBar {...c} />
        <div className="pv-mail desktop">
          <iframe sandbox={LINKS_ONLY} title="Signature as sent" srcDoc={`<!doctype html><html><head>${NEW_TAB}</head><body style="margin:16px;background:#fff">${rendered}</body></html>`} />
        </div>
        <Checks report={report} />
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- change design

/** The gallery, to restart a signature from a design. The result is a draft: nothing changes for anyone
 * until it's approved, and Undo brings the previous design back. */
function DesignPicker({ person, onClose, onPick }: { person: string; onClose: () => void; onPick: (d: AnyDesign) => void }) {
  const [items, setItems] = useState<{ id: string; name: string; description?: string; group?: string; design: AnyDesign; preview?: string }[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [look, setLook] = useState<PreviewLook>("desktop");
  useEffect(() => {
    (async () => {
      // One request for every design with its preview (dozens at once overloaded the server).
      setItems(await api<{ id: string; name: string; description?: string; group?: string; design: AnyDesign; preview: string }[]>(
        `/designer/starters?preview=true&person=${encodeURIComponent(person)}`));
    })().catch((e: Error) => setError(e.message));
  }, [person]);
  return (
    <Drawer title="Change design" onClose={onClose} width={900}>
      <div className="row tight" style={{ marginBottom: 6 }}>
        <span className="seg">{([["desktop", "Desktop"], ["mobile", "Phone"], ["dark", "Dark mode"]] as const).map(([v, l]) => (
          <button key={v} type="button" className={look === v ? "on" : ""} onClick={() => setLook(v)}>{l}</button>))}</span>
        <span className="sub">{look === "dark" ? "Approximate." : `Shown with ${person}'s details.`}</span>
      </div>
      {error && <div className="note bad">{error}</div>}
      {[...new Set(items.map((x) => x.group ?? "Layouts"))].map((g) => (
        <div key={g}>
          <h3 className="pick-group">{g === "Premium" ? "Premium designs" : g === "Gallery" ? "More designs" : g === "Classic" ? "Classic layouts" : g}</h3>
          <div className={g === "Premium" ? "gallery-big" : "pick-grid"}>
            {items.filter((x) => (x.group ?? "Layouts") === g).map((x) => g === "Premium" ? (
              <button key={x.id} className="gallery-card" onClick={() => onPick(x.design)}>
                <EmailPreview html={x.preview ?? ""} look={look} height={look === "mobile" ? 300 : 250} />
                <b>{x.name}</b>
                {x.description && <small className="pick-desc">{x.description}</small>}
              </button>
            ) : (
              <button key={x.id} className="pick" onClick={() => onPick(x.design)}>
                <SignatureThumb html={x.preview ?? ""} height={120} />
                <span>{x.name}</span>
                {x.description && <small className="pick-desc">{x.description}</small>}
              </button>
            ))}
          </div>
        </div>
      ))}
      {items.length === 0 && !error && <p className="sub">Loading designs…</p>}
    </Drawer>
  );
}
