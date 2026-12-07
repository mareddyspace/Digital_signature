import "./FreeformStudio.css";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type DragEvent, type ReactNode } from "react";
import Moveable from "react-moveable";
import Selecto from "selecto";
import { api, type BlockType, type Brand, type Design, type DesignBlock, type Employee, type FreeNode, type FreeformDesign } from "../api";
import { BlockProps, BlockView, ColorInput, Field, InlineText, LABEL, num } from "./SignatureEditor";

/** Elements the freeform toolbox offers: type, name, default size, extra props. */
type NodeType = FreeNode["type"];
const PALETTE: { group: string; items: { type: NodeType; label: string; w: number; h: number; props?: Record<string, unknown> }[] }[] = [
  { group: "Person", items: [
    { type: "name", label: "Name", w: 260, h: 26 }, { type: "title", label: "Job title", w: 260, h: 24 },
    { type: "contact", label: "Contact fields", w: 260, h: 80 }, { type: "photo", label: "Photo", w: 72, h: 72 },
    { type: "delegation", label: "On behalf of", w: 300, h: 22 },
  ] },
  { group: "Brand", items: [
    { type: "logo", label: "Logo", w: 120, h: 44 }, { type: "address", label: "Address", w: 260, h: 22 },
    { type: "social", label: "Social icons", w: 200, h: 30, props: { style: "icons", colors: "network", networks: ["linkedin", "twitter", "facebook"] } },
    { type: "image", label: "Image", w: 160, h: 90 }, { type: "qr", label: "QR code", w: 96, h: 96, props: { kind: "card" } },
  ] },
  { group: "Content", items: [
    { type: "text", label: "Text", w: 240, h: 24, props: { text: "Your text" } }, { type: "button", label: "Button", w: 150, h: 40 },
    { type: "emoji", label: "Emoji", w: 32, h: 32 }, { type: "feedback", label: "Feedback", w: 340, h: 34 },
    { type: "table", label: "Table", w: 360, h: 80, props: { rows: 3, cols: 2, header: true, cells: [["Office", "Hours"], ["Hyderabad", "9:00 to 18:00"], ["{{phone}}", ""]] } },
  ] },
  { group: "Shapes and layout", items: [
    { type: "shape", label: "Rectangle", w: 200, h: 80, props: { shape: "rect", background: "#eef2f7" } },
    { type: "shape", label: "Circle", w: 60, h: 60, props: { shape: "circle", background: "#2878d0" } },
    { type: "shape", label: "Line", w: 200, h: 8, props: { shape: "line", thickness: 1, color: "#c9d2dc" } },
    { type: "container", label: "Container", w: 300, h: 120, props: { background: "#f4f7fb", padding: 12, radius: 6 } },
  ] },
  { group: "Placed by rules", items: [
    { type: "verification", label: "Verification code", w: 360, h: 24 },
    { type: "banner", label: "Campaign banner", w: 520, h: 60 }, { type: "disclaimer", label: "Disclaimers", w: 520, h: 40 },
  ] },
];
const ROTATABLE = new Set<NodeType>(["image", "logo", "photo", "shape", "qr"]);
const BOXES = new Set<NodeType>(["container", "group"]);
const TEXTY = new Set<NodeType>(["text", "name", "title", "address", "button"]);
const DROP_KEY = "application/x-signguard-free";
/** Email-safe fonts (match designer.SAFE_FONTS). */
const FONTS = ["Arial, Helvetica, sans-serif", "Helvetica, Arial, sans-serif", "Verdana, Geneva, sans-serif", "Tahoma, Geneva, sans-serif",
  "'Segoe UI', Arial, sans-serif", "Georgia, 'Times New Roman', serif", "'Times New Roman', Times, serif", "'Trebuchet MS', Arial, sans-serif", "Calibri, Arial, sans-serif"];

let seq = 0;
const nid = () => `n${Date.now().toString(36)}${(seq++).toString(36)}`;
const label = (n: FreeNode) => n.type === "table" ? "Table" : n.type === "qr" ? "QR code" : n.type === "shape" ? ({ rect: "Rectangle", circle: "Circle", line: "Line" } as Record<string, string>)[String(n.props.shape ?? "rect")] ?? "Shape"
  : n.type === "container" ? "Container" : n.type === "group" ? "Group" : LABEL[n.type] ?? n.type;

// ---------------------------------------------------------------- tree helpers (pure)

/** The node list at a path of container/group ids ("" = the signature itself). */
function listAt(nodes: FreeNode[], path: string[]): FreeNode[] {
  let list = nodes;
  for (const id of path) list = list.find((n) => n.id === id)?.children ?? [];
  return list;
}
function setListAt(nodes: FreeNode[], path: string[], next: FreeNode[]): FreeNode[] {
  if (!path.length) return next;
  const [head, ...rest] = path;
  return nodes.map((n) => (n.id === head ? { ...n, children: setListAt(n.children ?? [], rest, next) } : n));
}
function cloneFresh(n: FreeNode, dx = 0, dy = 0): FreeNode {
  return { ...n, id: nid(), x: n.x + dx, y: n.y + dy, props: { ...n.props }, children: n.children?.map((c) => cloneFresh(c)) };
}
/** Width available inside a container/group at `path`. */
function innerWidth(d: FreeformDesign, path: string[]): number {
  let w = d.settings.width, list = d.nodes;
  for (const id of path) {
    const n = list.find((x) => x.id === id);
    if (!n) break;
    w = n.w - (n.type === "container" ? 2 * num(n.props.padding, 0) : 0);
    list = n.children ?? [];
  }
  return w;
}

// clipboard shared across signatures in this browser tab
let clipboard: FreeNode[] = [];

/** A reusable block saved in SignGuard: nodes placed from its own top-left corner. */
interface SavedBlock { id: number; name: string; nodes: FreeNode[]; w: number; h: number; created_by: string }

interface Props {
  design: FreeformDesign; brand: Brand | null; person?: Employee; readOnly: boolean; canUpload: boolean;
  onChange: (d: FreeformDesign, key?: string) => void;
  /** Replace without an undo step (text boxes growing to fit their text). */
  onPatch: (d: FreeformDesign) => void;
  onPersonPhoto: (url: string) => void;
  problems: string[];
  lockBar?: ReactNode; preview?: ReactNode;
}

export default function FreeformStudio({ design, brand, person, readOnly, canUpload, onChange, onPatch, onPersonPhoto, problems, lockBar, preview }: Props) {
  const s = design.settings;
  const [path, setPath] = useState<string[]>([]); // the container/group being edited inside
  const [selected, setSelected] = useState<string[]>([]);
  const [editing, setEditing] = useState<string | null>(null);
  const [snap, setSnap] = useState(true);
  const [showGrid, setShowGrid] = useState(true);
  // Outlines: a frame round every element and container, as in a layout view. Never part of the email.
  const [outlines, setOutlines] = useState(() => { try { return localStorage.getItem("sg.outlines") !== "0"; } catch { return true; } });
  useEffect(() => { try { localStorage.setItem("sg.outlines", outlines ? "1" : "0"); } catch { /* storage unavailable */ } }, [outlines]);
  const [zoom, setZoom] = useState(1);
  const [side, setSide] = useState<"props" | "layers">("props");
  const canvasRef = useRef<HTMLDivElement>(null);
  const moveableRef = useRef<Moveable>(null);
  const [targets, setTargets] = useState<HTMLElement[]>([]);

  // ---- reusable blocks (shared by everyone who edits signatures)
  const [blocks, setBlocks] = useState<SavedBlock[]>([]);
  const [blockTick, setBlockTick] = useState(0);
  const [blockName, setBlockName] = useState<string | null>(null);
  const [blockNote, setBlockNote] = useState("");
  useEffect(() => { api<SavedBlock[]>("/blocks").then(setBlocks).catch(() => setBlocks([])); }, [blockTick]);

  const scope = listAt(design.nodes, path);
  const scopeW = innerWidth(design, path);
  const sel = scope.filter((n) => selected.includes(n.id));
  const one = sel.length === 1 ? sel[0] : null;

  // Keep the selection inside the current scope and pointing at nodes that exist.
  useEffect(() => { setSelected((ids) => ids.filter((id) => scope.some((n) => n.id === id))); }, [design, path]); // eslint-disable-line react-hooks/exhaustive-deps

  // ---- changes
  const setScope = (next: FreeNode[], key = "") => onChange({ ...design, nodes: setListAt(design.nodes, path, next.map((n, i) => ({ ...n, z: i }))) }, key);
  const patchNodes = (patches: Record<string, Partial<FreeNode>>, key = "") => setScope(scope.map((n) => (patches[n.id] ? { ...n, ...patches[n.id] } : n)), key);
  const setProps = (id: string, p: Record<string, unknown>, key = "") => setScope(scope.map((n) => (n.id === id ? { ...n, props: { ...n.props, ...p } } : n)), key ? `${id}:${key}` : "");
  const setSettings = (p: Partial<FreeformDesign["settings"]>, key = "") => onChange({ ...design, settings: { ...s, ...p } }, key);

  const nextFreeY = () => scope.reduce((m, n) => Math.max(m, n.y + n.h), 0) + (scope.length ? 8 : 0);
  const add = (item: (typeof PALETTE)[number]["items"][number], x?: number, y?: number) => {
    if (readOnly) return;
    const w = Math.min(item.w, scopeW);
    const node: FreeNode = {
      id: nid(), type: item.type, x: Math.max(0, Math.min(x ?? 0, scopeW - w)), y: Math.max(0, y ?? nextFreeY()),
      w, h: item.h, rot: 0, z: scope.length, props: { ...(item.props ?? {}) }, ...(BOXES.has(item.type) ? { children: [] } : {}),
    };
    setScope([...scope, node]);
    setSelected([node.id]);
  };
  // A block goes in as one group (Ctrl+Shift+G takes it apart); it's a copy, so editing it here
  // never changes the saved block or other signatures.
  const insertBlock = (b: SavedBlock) => {
    if (readOnly) return;
    if (b.w > scopeW) { setBlockNote(`"${b.name}" is ${b.w} px wide; only ${scopeW} px fit here.`); return; }
    const g: FreeNode = { id: nid(), type: "group", x: 0, y: nextFreeY(), w: b.w, h: b.h, rot: 0, z: scope.length, props: {},
      children: b.nodes.map((n) => cloneFresh(n)) };
    setScope([...scope, g]);
    setSelected([g.id]);
    setBlockNote("");
  };
  const saveBlock = async () => {
    const name = (blockName ?? "").trim();
    if (!name || !sel.length) return;
    try {
      await api("/blocks", { body: { name, nodes: sel.map((n) => structuredClone(n)) } });
      setBlockName(null); setBlockNote(`Saved "${name}". It's under Saved blocks for every signature.`); setBlockTick((t) => t + 1);
    } catch (e) { setBlockNote(`Couldn't save the block: ${(e as Error).message}`); }
  };
  const deleteBlock = async (b: SavedBlock) => {
    try { await api(`/blocks/${b.id}`, { method: "DELETE" }); setBlockTick((t) => t + 1); setBlockNote(`Deleted "${b.name}". Signatures that use it keep their copy.`); }
    catch (e) { setBlockNote((e as Error).message); }
  };
  const blockSaver = !readOnly && (blockName === null ? (
    <button className="secondary small" onClick={() => setBlockName("")}>Save as block</button>
  ) : (
    <span className="row tight ff-save-block">
      <input autoFocus value={blockName} maxLength={100} placeholder="Block name" aria-label="Block name"
        onChange={(e) => setBlockName(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") saveBlock(); if (e.key === "Escape") setBlockName(null); }} />
      <button className="small" disabled={!blockName.trim()} onClick={saveBlock}>Save</button>
      <button className="link-button" onClick={() => setBlockName(null)}>Cancel</button>
    </span>
  ));

  const remove = () => { if (sel.length && !readOnly) { setScope(scope.filter((n) => !selected.includes(n.id))); setSelected([]); } };
  const duplicate = () => {
    if (!sel.length || readOnly) return;
    const copies = sel.map((n) => cloneFresh(n, 12, 12));
    setScope([...scope, ...copies]);
    setSelected(copies.map((c) => c.id));
  };
  const copy = () => {
    clipboard = sel.map((n) => structuredClone(n));
    try { localStorage.setItem("sg-freeform-clipboard", JSON.stringify(clipboard)); } catch { /* storage may be off */ }
  };
  const paste = () => {
    if (readOnly) return;
    let items = clipboard;
    if (!items.length) { try { items = JSON.parse(localStorage.getItem("sg-freeform-clipboard") ?? "[]"); } catch { items = []; } }
    if (!items.length) return;
    const copies = items.map((n) => cloneFresh(n, 16, 16)).map((n) => ({ ...n, x: Math.min(n.x, Math.max(0, scopeW - n.w)), w: Math.min(n.w, scopeW) }));
    setScope([...scope, ...copies]);
    setSelected(copies.map((c) => c.id));
  };
  const reorder = (how: "forward" | "backward" | "front" | "back") => {
    if (!sel.length || readOnly) return;
    let list = [...scope];
    const ids = new Set(selected);
    if (how === "front") list = [...list.filter((n) => !ids.has(n.id)), ...list.filter((n) => ids.has(n.id))];
    else if (how === "back") list = [...list.filter((n) => ids.has(n.id)), ...list.filter((n) => !ids.has(n.id))];
    else {
      const step = how === "forward" ? 1 : -1;
      const order = how === "forward" ? [...list.keys()].reverse() : [...list.keys()];
      for (const i of order) {
        const j = i + step;
        if (ids.has(list[i].id) && j >= 0 && j < list.length && !ids.has(list[j].id)) [list[i], list[j]] = [list[j], list[i]];
      }
    }
    setScope(list);
  };
  const group = () => {
    if (sel.length < 2 || readOnly) return;
    const x = Math.min(...sel.map((n) => n.x)), y = Math.min(...sel.map((n) => n.y));
    const w = Math.max(...sel.map((n) => n.x + n.w)) - x, h = Math.max(...sel.map((n) => n.y + n.h)) - y;
    const g: FreeNode = { id: nid(), type: "group", x, y, w, h, rot: 0, z: 0, props: {}, children: sel.map((n) => ({ ...n, x: n.x - x, y: n.y - y })) };
    const first = scope.findIndex((n) => selected.includes(n.id));
    const rest = scope.filter((n) => !selected.includes(n.id));
    rest.splice(Math.min(first, rest.length), 0, g);
    setScope(rest);
    setSelected([g.id]);
  };
  const ungroup = () => {
    if (!one || !BOXES.has(one.type) || readOnly) return;
    const pad = one.type === "container" ? num(one.props.padding, 0) : 0;
    const kids = (one.children ?? []).map((c) => ({ ...c, x: c.x + one.x + pad, y: c.y + one.y + pad }));
    const i = scope.indexOf(one);
    const next = [...scope];
    // A container keeps its box as a rectangle behind what it held; a group just dissolves.
    next.splice(i, 1, ...(one.type === "container" ? [{ ...one, type: "shape" as const, children: undefined, props: { ...one.props, shape: "rect" } }] : []), ...kids);
    setScope(next);
    setSelected(kids.map((k) => k.id));
  };
  // What "align" lines elements up against: each other, the canvas (or the container being edited),
  // or the element picked first.
  const [alignTo, setAlignTo] = useState<"selection" | "canvas" | "first">("selection");
  const align = (how: "left" | "center" | "right" | "top" | "middle" | "bottom") => {
    if (!sel.length || readOnly) return;
    const first = scope.find((n) => n.id === selected[0]);
    const to = sel.length === 1 ? "canvas" : alignTo;
    const box = to === "canvas" ? { x: 0, y: 0, r: scopeW, b: Math.max(...scope.map((n) => n.y + n.h)) }
      : to === "first" && first ? { x: first.x, y: first.y, r: first.x + first.w, b: first.y + first.h }
      : { x: Math.min(...sel.map((n) => n.x)), y: Math.min(...sel.map((n) => n.y)), r: Math.max(...sel.map((n) => n.x + n.w)), b: Math.max(...sel.map((n) => n.y + n.h)) };
    const p: Record<string, Partial<FreeNode>> = {};
    for (const n of sel) {
      p[n.id] = how === "left" ? { x: box.x } : how === "right" ? { x: box.r - n.w } : how === "center" ? { x: Math.round((box.x + box.r - n.w) / 2) }
        : how === "top" ? { y: box.y } : how === "bottom" ? { y: box.b - n.h } : { y: Math.round((box.y + box.b - n.h) / 2) };
    }
    patchNodes(p);
  };
  const distribute = (axis: "x" | "y") => {
    if (sel.length < 3 || readOnly) return;
    const size = axis === "x" ? "w" : "h";
    const sorted = [...sel].sort((a, b) => a[axis] - b[axis]);
    const start = sorted[0][axis], end = sorted[sorted.length - 1][axis] + sorted[sorted.length - 1][size];
    const gap = (end - start - sorted.reduce((t, n) => t + n[size], 0)) / (sorted.length - 1);
    let at = start;
    const p: Record<string, Partial<FreeNode>> = {};
    for (const n of sorted) { p[n.id] = { [axis]: Math.round(at) }; at += n[size] + gap; }
    patchNodes(p);
  };
  // Place the selection one after another with an exact gap, in their current order.
  const [gap, setGap] = useState(8);
  const stack = (axis: "x" | "y") => {
    if (sel.length < 2 || readOnly) return;
    const size = axis === "x" ? "w" : "h";
    const sorted = [...sel].sort((a, b) => a[axis] - b[axis]);
    let at = sorted[0][axis];
    const p: Record<string, Partial<FreeNode>> = {};
    for (const n of sorted) { p[n.id] = { [axis]: Math.round(at) }; at += n[size] + gap; }
    patchNodes(p);
  };
  // Tidy up: line up left edges that are nearly the same, then move anything that overlaps down to
  // sit "gap" px below what it overlaps; backgrounds stretch to keep covering what they covered.
  const tidy = () => {
    if (readOnly) return;
    const ids = sel.length > 1 ? new Set(sel.map((n) => n.id)) : new Set(scope.map((n) => n.id));
    const isBack = (b: FreeNode) => (b.type === "shape" && b.props.shape !== "line") || BOXES.has(b.type);
    const items = scope.filter((n) => ids.has(n.id) && !isBack(n) && !(n.type === "shape" && n.props.shape === "line"));
    const backs = scope.filter((b) => isBack(b) && ids.has(b.id));
    const within = (b: FreeNode, n: FreeNode) => n.x >= b.x - 1 && n.y >= b.y - 1 && n.x + n.w <= b.x + b.w + 1 && n.y + n.h <= b.y + b.h + 1;
    const covers = new Map(backs.map((b) => [b.id, items.filter((n) => within(b, n)).map((n) => n.id)]));
    const pad = new Map(backs.map((b) => { const kids = items.filter((n) => within(b, n)); return [b.id, kids.length ? b.y + b.h - Math.max(...kids.map((n) => n.y + n.h)) : 0]; }));
    const next = new Map(items.map((n) => [n.id, { ...n }]));
    // 1. Left edges within 6 px of each other become one edge.
    const lefts = [...new Set(items.map((n) => n.x))].sort((a, b) => a - b);
    const snap = new Map<number, number>();
    for (const x of lefts) { const near = [...snap.values()].find((v) => Math.abs(v - x) <= 6); snap.set(x, near ?? x); }
    for (const n of next.values()) n.x = snap.get(n.x) ?? n.x;
    // 2. Top to bottom: nothing overlaps what's already placed.
    const placed: FreeNode[] = [];
    for (const n of [...next.values()].sort((a, b) => a.y - b.y || a.x - b.x)) {
      let moved = true;
      while (moved) {
        moved = false;
        for (const q of placed) {
          if (n.x < q.x + q.w && n.x + n.w > q.x && n.y < q.y + q.h && n.y + n.h > q.y) { n.y = q.y + q.h + gap; moved = true; }
        }
      }
      placed.push(n);
    }
    const p: Record<string, Partial<FreeNode>> = {};
    for (const n of next.values()) p[n.id] = { x: n.x, y: n.y };
    for (const b of backs) {
      const kids = (covers.get(b.id) ?? []).map((id) => next.get(id)!).filter(Boolean);
      if (kids.length) p[b.id] = { h: Math.max(b.h, Math.max(...kids.map((n) => n.y + n.h)) + (pad.get(b.id) ?? 0) - b.y) };
    }
    patchNodes(p);
  };
  // Move the logo to a standard spot and shift everything else out of its way.
  const placeLogo = (spot: LogoSpot) => {
    if (!one || one.type !== "logo" || readOnly) return;
    const logo = one, others = scope.filter((n) => n.id !== logo.id);
    const top = others.length ? Math.min(...others.map((n) => n.y)) : 0;
    const bottom = others.length ? Math.max(...others.map((n) => n.y + n.h)) : 0;
    const left = others.length ? Math.min(...others.map((n) => n.x)) : 0;
    const p: Record<string, Partial<FreeNode>> = {};
    const shiftDown = (by: number) => others.forEach((n) => { p[n.id] = { y: n.y + by }; });
    if (spot === "top-left" || spot === "top-centre") {
      p[logo.id] = { x: spot === "top-left" ? left : Math.round((scopeW - logo.w) / 2), y: 0 };
      shiftDown(Math.max(0, logo.h + gap * 2 - top));
    } else if (spot === "footer") {
      const rest = others.filter((n) => !["verification", "banner", "disclaimer"].includes(n.type));
      const end = rest.length ? Math.max(...rest.map((n) => n.y + n.h)) : bottom;
      p[logo.id] = { x: left, y: end + gap * 2 };
      others.filter((n) => n.y >= end - 1 && !rest.includes(n)).forEach((n) => { p[n.id] = { y: n.y + logo.h + gap * 3 }; });
    } else if (spot === "left" || spot === "right") {
      // Beside the details: the logo takes a column, the details keep the rest of the width.
      const details = others.filter((n) => !["verification", "banner", "disclaimer"].includes(n.type) && n.y < (bottom + top) / 2 + 80);
      const dTop = details.length ? Math.min(...details.map((n) => n.y)) : 0, dBottom = details.length ? Math.max(...details.map((n) => n.y + n.h)) : logo.h;
      const col = logo.w + gap * 3;
      p[logo.id] = { x: spot === "left" ? 0 : scopeW - logo.w, y: Math.max(0, Math.round((dTop + dBottom - logo.h) / 2)) };
      for (const n of details) {
        const x = spot === "left" ? Math.max(n.x, col) : n.x;
        p[n.id] = { x, w: Math.max(40, Math.min(n.w, (spot === "left" ? scopeW : scopeW - col) - x)) };
      }
    } else {
      // In a panel: a soft tinted box with padding and rounded corners around the logo.
      setProps(logo.id, { background: "#f4f7fb", pad: 10, radius: 8, border_width: 1, border_color: "#e1e6ec" });
      return;
    }
    patchNodes(p);
  };
  // Elements that overlap by accident (not something on a background): outlined in red while editing.
  const overlapping = useMemo(() => {
    const isBack = (b: FreeNode) => (b.type === "shape" && b.props.shape !== "line") || BOXES.has(b.type);
    const out = new Set<string>();
    const items = scope.filter((n) => !(n.type === "shape" && n.props.shape === "line"));
    for (let i = 0; i < items.length; i++) for (let j = i + 1; j < items.length; j++) {
      const a = items[i], b = items[j];
      const ix = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x), iy = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
      if (ix <= 2 || iy <= 2) continue;
      const inside = (o: FreeNode, n: FreeNode) => isBack(o) && n.x >= o.x - 1 && n.y >= o.y - 1 && n.x + n.w <= o.x + o.w + 1 && n.y + n.h <= o.y + o.h + 1;
      if (inside(a, b) || inside(b, a)) continue;
      out.add(a.id); out.add(b.id);
    }
    return out;
  }, [scope]);
  const nudge = (dx: number, dy: number) => {
    if (!sel.length || readOnly) return;
    patchNodes(Object.fromEntries(sel.map((n) => [n.id, { x: Math.max(0, Math.min(n.x + dx, scopeW - n.w)), y: Math.max(0, n.y + dy) }])), "nudge");
  };

  // ---- keyboard (only while this studio is on screen; typing in fields is left alone)
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName) || t.isContentEditable || editing) return;
      const mod = e.ctrlKey || e.metaKey, k = e.key.toLowerCase();
      const step = e.shiftKey ? 10 : 1;
      if (mod && k === "c") { if (sel.length) { e.preventDefault(); copy(); } }
      else if (mod && k === "x") { if (sel.length) { e.preventDefault(); copy(); remove(); } }
      else if (mod && k === "v") { e.preventDefault(); paste(); }
      else if (mod && k === "d") { e.preventDefault(); duplicate(); }
      else if (mod && k === "a") { e.preventDefault(); setSelected(scope.filter((n) => !n.props.locked).map((n) => n.id)); }
      else if (mod && k === "g") { e.preventDefault(); if (e.shiftKey) ungroup(); else group(); }
      else if (mod && (e.key === "]" || e.key === "}")) { e.preventDefault(); reorder(e.shiftKey ? "front" : "forward"); }
      else if (mod && (e.key === "[" || e.key === "{")) { e.preventDefault(); reorder(e.shiftKey ? "back" : "backward"); }
      else if (e.key === "Delete" || e.key === "Backspace") { if (sel.length) { e.preventDefault(); remove(); } }
      else if (e.key === "ArrowLeft") { if (sel.length) { e.preventDefault(); nudge(-step, 0); } }
      else if (e.key === "ArrowRight") { if (sel.length) { e.preventDefault(); nudge(step, 0); } }
      else if (e.key === "ArrowUp") { if (sel.length) { e.preventDefault(); nudge(0, -step); } }
      else if (e.key === "ArrowDown") { if (sel.length) { e.preventDefault(); nudge(0, step); } }
      else if (e.key === "Enter" && one && TEXTY.has(one.type) && !readOnly) { e.preventDefault(); setEditing(one.id); }
      else if (e.key === "Enter" && one && BOXES.has(one.type)) { e.preventDefault(); setPath([...path, one.id]); setSelected([]); }
      else if (e.key === "Escape") { if (selected.length) setSelected([]); else if (path.length) { setSelected([path[path.length - 1]]); setPath(path.slice(0, -1)); } }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  });

  // ---- Moveable targets follow the selection
  useLayoutEffect(() => {
    const root = canvasRef.current;
    if (!root) return;
    setTargets(selected.map((id) => root.querySelector<HTMLElement>(`[data-ff="${CSS.escape(id)}"]`)).filter((x): x is HTMLElement => !!x));
  }, [selected, design, path, editing]);
  useEffect(() => { moveableRef.current?.updateRect(); }, [design, zoom]);

  // ---- rubber-band selection on empty canvas
  const targetsRef = useRef<HTMLElement[]>([]);
  targetsRef.current = targets;
  const selectedRef = useRef<string[]>([]);
  selectedRef.current = selected;
  useEffect(() => {
    const root = canvasRef.current;
    if (!root || readOnly) return;
    const wrap = root.parentElement as HTMLElement; // the grey area around the signature starts a box too
    const selecto = new Selecto({
      container: wrap, rootContainer: wrap, dragContainer: wrap,
      selectableTargets: [".ff-scope > .ff-node:not(.locked)"], hitRate: 0, selectByClick: true, selectFromInside: false, toggleContinueSelect: ["shift"],
    });
    selecto.on("dragStart", (e) => {
      const t = e.inputEvent.target as HTMLElement;
      // Clicks on a selected element or a handle belong to Moveable; inside a text being typed, to the text.
      if (t.closest(".ff-editing") || (!e.inputEvent.shiftKey && (moveableRef.current?.isMoveableElement(t) || targetsRef.current.some((x) => x === t || x.contains(t))))) e.stop();
    });
    selecto.on("selectEnd", (e) => {
      let ids = (e.selected as HTMLElement[]).map((x) => x.dataset.ff!).filter(Boolean);
      if (e.inputEvent?.shiftKey) {
        // Shift adds to (or removes from) what's already selected.
        const cur = selectedRef.current;
        const clicked = ((e.inputEvent.target as HTMLElement).closest("[data-ff]") as HTMLElement | null)?.dataset.ff;
        ids = e.isDragStart || !clicked ? [...new Set([...cur, ...ids])] : cur.includes(clicked) ? cur.filter((x) => x !== clicked) : [...cur, clicked];
        setSelected(ids);
        return;
      }
      setSelected(ids);
      if (e.isDragStart && ids.length) {
        e.inputEvent.preventDefault();
        moveableRef.current?.waitToChangeTarget().then(() => moveableRef.current?.dragStart(e.inputEvent));
      }
    });
    return () => selecto.destroy();
  }, [readOnly, path]);

  // ---- committing gestures: Moveable moves the elements; on release the design takes the new box
  const commitFrom = (els: (HTMLElement | SVGElement)[], key: string) => {
    const p: Record<string, Partial<FreeNode>> = {};
    for (const el of els as HTMLElement[]) {
      const id = el.dataset.ff!;
      const n = scope.find((x) => x.id === id);
      if (!n) continue;
      const rot = /rotate\((-?[\d.]+)deg\)/.exec(el.style.transform)?.[1];
      const v = (css: string, d: number) => { const f = parseFloat(css); return Number.isFinite(f) ? Math.round(f) : d; };
      const w = Math.max(4, Math.min(v(el.style.width, n.w), scopeW));
      p[id] = {
        x: Math.max(0, Math.min(v(el.style.left, n.x), scopeW - w)), y: Math.max(0, v(el.style.top, n.y)),
        w, h: Math.max(1, v(el.style.height, n.h)),
        ...(rot !== undefined && ROTATABLE.has(n.type) ? { rot: Math.round(parseFloat(rot)) } : {}),
      };
    }
    patchNodes(p, key);
  };

  // ---- text boxes grow to fit their text (no undo step)
  const onMeasured = useCallback((id: string, height: number) => {
    const n = listAt(design.nodes, path).find((x) => x.id === id);
    // Only real growth (3 px or more), so opening a signature never changes it by rounding.
    if (!n || readOnly || height < n.h + 3) return;
    // If the taller box would now run into elements below it, move those down by the same amount
    // (as text pushes the next line down), so growing text never creates an overlap.
    const h = Math.ceil(height), bottom = n.y + n.h, grow = h - n.h;
    const below = (x: FreeNode) => x.id !== id && x.y >= bottom - 1 && x.x < n.x + n.w && x.x + x.w > n.x;
    const hits = listAt(design.nodes, path).some((x) => below(x) && x.y < n.y + h);
    // A shape or container behind it (a card background) stretches by the same amount, so it still covers everything.
    const behind = (x: FreeNode) => x.id !== id && (x.type === "shape" || BOXES.has(x.type)) && x.z < n.z
      && x.x <= n.x && x.x + x.w >= n.x + n.w && x.y <= n.y && x.y + x.h >= bottom - 1;
    onPatch({ ...design, nodes: setListAt(design.nodes, path, listAt(design.nodes, path).map((x) =>
      x.id === id ? { ...x, h } : hits && below(x) ? { ...x, y: x.y + grow } : hits && behind(x) ? { ...x, h: x.h + grow } : x)) });
  }, [design, path, readOnly, onPatch]);

  // ---- drop from the toolbox at the pointer
  const onDrop = (e: DragEvent) => {
    const raw = e.dataTransfer.getData(DROP_KEY);
    if (!raw || readOnly) return;
    e.preventDefault();
    const item = PALETTE.flatMap((g) => g.items)[Number(raw)];
    const scopeEl = canvasRef.current?.querySelector<HTMLElement>(".ff-scope");
    if (!item || !scopeEl) return;
    const r = scopeEl.getBoundingClientRect();
    const g = snap ? s.grid : 1;
    const x = Math.round((e.clientX - r.left) / zoom / g) * g, y = Math.round((e.clientY - r.top) / zoom / g) * g;
    add(item, x, y);
  };

  const fakeSettings = useMemo(() => ({ ...s, layout: "freeform", rows: [], divider: false }) as unknown as Design["settings"], [s]);
  const scopeBox = path.length ? (() => { // absolute offset of the scope inside the signature
    let x = 0, y = 0, list = design.nodes;
    for (const id of path) { const n = list.find((m) => m.id === id); if (!n) break; const pad = n.type === "container" ? num(n.props.padding, 0) : 0; x += n.x + pad; y += n.y + pad; list = n.children ?? []; }
    return { x, y };
  })() : { x: 0, y: 0 };
  const height = Math.max(120, ...design.nodes.map((n) => n.y + n.h)) + 24;

  return (
    <div className="se-body ff-body">
      <aside className="se-toolbox ff-toolbox" aria-label="Elements">
        {PALETTE.map((g, gi) => (
          <div key={g.group} className="tb-group">
            <div className="tb-title">{g.group}</div>
            <div className="ff-tiles">
              {g.items.map((item, ii) => {
                const index = PALETTE.slice(0, gi).reduce((t, x) => t + x.items.length, 0) + ii;
                return (
                  <button key={item.label} className="ff-tile" disabled={readOnly} draggable={!readOnly} title={`Add ${item.label}: click, or drag onto the signature`}
                    onDragStart={(e) => { e.dataTransfer.setData(DROP_KEY, String(index)); e.dataTransfer.effectAllowed = "copy"; }}
                    onClick={() => add(item)}>{item.label}</button>
                );
              })}
            </div>
          </div>
        ))}
        {(blocks.length > 0 || !readOnly) && (
          <div className="tb-group">
            <div className="tb-title">Saved blocks</div>
            {blocks.length === 0 ? <p className="ff-note">Select elements, then "Save as block" to reuse them in any signature.</p> : (
              <div className="ff-blocks">
                {blocks.map((b) => (
                  <span key={b.id} className="ff-block">
                    <button className="ff-tile" disabled={readOnly} title={`Insert ${b.name} (${b.w}×${b.h} px)`} onClick={() => insertBlock(b)}>{b.name}</button>
                    {!readOnly && <button className="icon" aria-label={`Delete block ${b.name}`} title="Delete block (signatures keep their copy)" onClick={() => deleteBlock(b)}>✕</button>}
                  </span>
                ))}
              </div>
            )}
            {blockNote && <p className="ff-note" role="status">{blockNote}</p>}
          </div>
        )}
      </aside>

      <section className="se-center">
        {lockBar}
        <div className="ff-bar">
          {path.length > 0 && (
            <span className="ff-crumbs">
              <button className="link-button" onClick={() => { setPath([]); setSelected([]); }}>Signature</button>
              {path.map((id, i) => <span key={id}> › <button className="link-button" onClick={() => { setPath(path.slice(0, i + 1)); setSelected([]); }}>{label(listAt(design.nodes, path.slice(0, i)).find((n) => n.id === id)!)}</button></span>)}
              <span className="sub"> (Esc to go back out)</span>
            </span>
          )}
          <span className="header-spacer" />
          <label className="check"><input type="checkbox" checked={snap} onChange={(e) => setSnap(e.target.checked)} /> Snap</label>
          <label className="check"><input type="checkbox" checked={showGrid} onChange={(e) => setShowGrid(e.target.checked)} /> Grid</label>
          <label className="check" title="Show a frame round every element and container (not in the email)"><input type="checkbox" checked={outlines} onChange={(e) => setOutlines(e.target.checked)} /> Outlines</label>
          <select value={zoom} onChange={(e) => setZoom(Number(e.target.value))} aria-label="Zoom">
            {[0.75, 1, 1.25, 1.5].map((z) => <option key={z} value={z}>{Math.round(z * 100)}%</option>)}
          </select>
        </div>
        <div className="ff-wrap" onDragOver={(e) => { if (!readOnly && e.dataTransfer.types.includes(DROP_KEY)) e.preventDefault(); }} onDrop={onDrop}>
          <div ref={canvasRef} className={`ff-canvas ${showGrid ? "grid" : ""} ${outlines ? "outlines" : ""}`}
            style={{ width: s.width * zoom + 2, height: height * zoom, ["--grid" as string]: `${s.grid * zoom}px` }}>
            <div className="ff-sig" style={{ width: s.width, height, transform: `scale(${zoom})`, background: s.background || "#fff", fontFamily: s.font, fontSize: s.font_size, color: s.text_color }}>
              <NodeList nodes={design.nodes} path={path} depth={0} s={fakeSettings} brand={brand} person={person} editing={editing} selected={selected} overlapping={overlapping}
                onEnter={(id) => { if (!readOnly) { setPath([...path, id]); setSelected([]); } }}
                onEdit={(id) => { if (!readOnly) { setSelected([id]); setEditing(id); } }}
                onDoneEditing={() => setEditing(null)} onText={setProps} onMeasured={onMeasured} />
              {path.length > 0 && <div className="ff-scope-outline" style={{ left: scopeBox.x, top: scopeBox.y, width: scopeW }} />}
            </div>
            {!readOnly && (
              <Moveable ref={moveableRef} target={targets} zoom={1 / zoom} origin={false}
                draggable resizable rotatable={!!one && ROTATABLE.has(one.type)} keepRatio={!!one && (["photo", "logo", "image", "qr"].includes(one.type) || one.props.shape === "circle")}
                throttleDrag={0} throttleResize={0} throttleRotate={snap ? 15 : 0}
                snappable={snap} snapGridWidth={snap ? s.grid : 0} snapGridHeight={snap ? s.grid : 0} isDisplaySnapDigit snapThreshold={5}
                snapDirections={{ top: true, left: true, bottom: true, right: true, center: true, middle: true }}
                elementSnapDirections={{ top: true, left: true, bottom: true, right: true, center: true, middle: true }}
                elementGuidelines={[...(canvasRef.current?.querySelectorAll<HTMLElement>(".ff-scope > .ff-node") ?? [])].filter((x) => !selected.includes(x.dataset.ff!))}
                verticalGuidelines={path.length ? [] : [0, (s.width * zoom) / 2, s.width * zoom]}
                onDrag={(e) => { e.target.style.left = `${e.left}px`; e.target.style.top = `${e.top}px`; }}
                onDragEnd={(e) => { if (e.isDrag) commitFrom([e.target], "drag"); }}
                onDragGroup={(e) => e.events.forEach((ev) => { ev.target.style.left = `${ev.left}px`; ev.target.style.top = `${ev.top}px`; })}
                onDragGroupEnd={(e) => { if (e.isDrag) commitFrom(e.targets, "drag"); }}
                onResize={(e) => { e.target.style.width = `${e.width}px`; e.target.style.height = `${e.height}px`; e.target.style.left = `${e.drag.left}px`; e.target.style.top = `${e.drag.top}px`; }}
                onResizeEnd={(e) => { if (e.isDrag) commitFrom([e.target], "resize"); }}
                onResizeGroup={(e) => e.events.forEach((ev) => { ev.target.style.width = `${ev.width}px`; ev.target.style.height = `${ev.height}px`; ev.target.style.left = `${ev.drag.left}px`; ev.target.style.top = `${ev.drag.top}px`; })}
                onResizeGroupEnd={(e) => { if (e.isDrag) commitFrom(e.targets, "resize"); }}
                onRotate={(e) => { e.target.style.transform = `rotate(${e.rotation}deg)`; }}
                onRotateEnd={(e) => { if (e.isDrag) commitFrom([e.target], "rotate"); }}
                onClickGroup={(e) => { const t = e.inputTarget as HTMLElement; const el = t.closest<HTMLElement>("[data-ff]"); if (el) setSelected([el.dataset.ff!]); }}
              />
            )}
          </div>
          {problems.length > 0 && <div className="ff-problems">{problems.map((p, i) => <div key={i} className="note warn">{p}</div>)}</div>}
        </div>
        {preview}
      </section>

      <aside className="se-props">
        <div className="tabs compact-tabs" role="tablist">
          <button role="tab" aria-selected={side === "props"} className={side === "props" ? "on" : ""} onClick={() => setSide("props")}>Properties</button>
          <button role="tab" aria-selected={side === "layers"} className={side === "layers" ? "on" : ""} onClick={() => setSide("layers")}>Layers</button>
        </div>
        {side === "layers" ? (
          <Layers nodes={scope} selected={selected} disabled={readOnly}
            onSelect={(id, add) => setSelected(add ? (selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id]) : [id])}
            onToggleLock={(id) => setProps(id, { locked: !scope.find((n) => n.id === id)?.props.locked })} onReorder={reorder} />
        ) : sel.length > 1 ? (
          <div className="pp">
            <div className="pp-head"><strong>{sel.length} elements</strong><button className="link-button" onClick={() => setSelected([])}>Done</button></div>
            <AlignTools onAlign={align} onDistribute={distribute} count={sel.length} disabled={readOnly}
              alignTo={alignTo} setAlignTo={setAlignTo} gap={gap} setGap={setGap} onStack={stack} onTidy={tidy} />
            {!readOnly && <div className="pp-actions wrap">
              <button className="secondary small" onClick={group}>Group (Ctrl+G)</button>
              <button className="secondary small" onClick={duplicate}>Duplicate</button>
              <button className="danger small" onClick={remove}>Delete</button>
              {blockSaver}
            </div>}
          </div>
        ) : one ? (
          <div className="pp ff-pp">
            <Geometry node={one} disabled={readOnly} maxW={scopeW} onChange={(p, key) => patchNodes({ [one.id]: p }, key)} />
            <AlignTools onAlign={align} onDistribute={distribute} count={1} disabled={readOnly} />
            {one.type === "logo" && !readOnly && <LogoPlacement onPlace={placeLogo} />}
            {one.type === "shape" || BOXES.has(one.type) ? (
              <BoxProps node={one} disabled={readOnly} onChange={(p, k) => setProps(one.id, p, k)}
                onEnter={() => { setPath([...path, one.id]); setSelected([]); }} onUngroup={ungroup} />
            ) : one.type === "table" ? (
              <TableProps node={one} disabled={readOnly} onChange={(p, k) => setProps(one.id, p, k)} />
            ) : one.type === "qr" ? (
              <QrProps node={one} disabled={readOnly} onChange={(p, k) => setProps(one.id, p, k)} />
            ) : (
              <BlockProps block={{ id: one.id, type: one.type as BlockType, row: "", col: 0, props: one.props } as DesignBlock} brand={brand} disabled={readOnly}
                person={person} canUpload={canUpload} onPersonPhoto={onPersonPhoto}
                onChange={(p, k) => setProps(one.id, p, k)} onDelete={remove} onDuplicate={duplicate} onDone={() => setSelected([])} />
            )}
            {one.type !== "shape" && !BOXES.has(one.type) && <StyleProps node={one} disabled={readOnly} onChange={(p, k) => setProps(one.id, p, k)} />}
            {!readOnly && (
              <div className="pp-actions wrap">
                <button className="secondary small" onClick={() => reorder("front")} title="Ctrl+Shift+]">Bring to front</button>
                <button className="secondary small" onClick={() => reorder("back")} title="Ctrl+Shift+[">Send to back</button>
                {(one.type === "shape" || BOXES.has(one.type)) && <button className="danger small" onClick={remove}>Delete</button>}
                {blockSaver}
              </div>
            )}
          </div>
        ) : (
          <>
            {!readOnly && <div className="pp" style={{ paddingBottom: 0 }}>
              <div className="pp-field"><span>Layout</span>
                <p className="ff-note">{overlapping.size ? `${overlapping.size} elements overlap (outlined in red).` : "Nothing overlaps."} Tidy up lines up nearly-equal left edges and puts {gap} px between anything that overlaps.</p>
                <span className="row tight"><button className="secondary small" onClick={tidy}>Tidy up layout</button>
                  <label className="ff-gap">Gap <input type="number" min={0} max={48} value={gap} onChange={(e) => setGap(Math.max(0, Math.min(48, Number(e.target.value) || 0)))} /> px</label></span>
              </div>
            </div>}
            <SignatureSettings s={s} disabled={readOnly} onChange={setSettings} />
          </>
        )}
      </aside>
    </div>
  );
}

// ---------------------------------------------------------------- canvas nodes

interface NodeListProps {
  nodes: FreeNode[]; path: string[]; depth: number; s: Design["settings"]; brand: Brand | null; person?: Employee; editing: string | null; selected: string[]; overlapping?: Set<string>;
  onEnter: (id: string) => void; onEdit: (id: string) => void; onDoneEditing: () => void;
  onText: (id: string, p: Record<string, unknown>, key: string) => void; onMeasured: (id: string, h: number) => void;
}

/** Elements at one level. Only the level being edited (the scope) can be selected and moved. */
function NodeList(props: NodeListProps) {
  const { nodes, path, depth } = props;
  const inScope = path.length === depth;
  return (
    <div className={inScope ? "ff-scope" : "ff-level"}>
      {nodes.map((n) => <NodeView key={n.id} node={n} inScope={inScope} {...props} />)}
    </div>
  );
}

function NodeView({ node: n, inScope, ...p }: NodeListProps & { node: FreeNode; inScope: boolean }) {
  const contentRef = useRef<HTMLDivElement>(null);
  const texty = TEXTY.has(n.type) || ["contact", "delegation", "verification", "social", "feedback", "table"].includes(n.type);
  useEffect(() => {
    const el = contentRef.current;
    if (!el || !texty) return;
    const ro = new ResizeObserver(() => p.onMeasured(n.id, el.scrollHeight + 2 * num(n.props.margin, 0)));
    ro.observe(el);
    return () => ro.disconnect();
  }, [n.id, texty, p.onMeasured]); // eslint-disable-line react-hooks/exhaustive-deps
  const style = { left: n.x, top: n.y, width: n.w, height: n.h, transform: n.rot ? `rotate(${n.rot}deg)` : undefined, zIndex: n.z };
  const cls = `ff-node ${n.props.locked ? "locked" : ""} ${p.editing === n.id ? "ff-editing" : ""} ${inScope && p.selected.includes(n.id) ? "sel" : ""} ${inScope && p.overlapping?.has(n.id) ? "ff-overlap" : ""} t-${n.type}`;
  const tag = <span className="ff-tag">{label(n)}</span>;
  if (n.type === "container" || n.type === "group") {
    const pad = n.type === "container" ? num(n.props.padding, 0) : 0;
    const bw = num(n.props.border_width, 0);
    return (
      <div className={cls} data-ff={inScope ? n.id : undefined} style={{ ...style,
        background: n.type === "container" ? String(n.props.background || "transparent") : undefined,
        border: bw ? `${bw}px solid ${String(n.props.border_color || p.s.accent)}` : undefined, borderRadius: num(n.props.radius, 0), boxSizing: "border-box" }}
        onDoubleClick={(e) => { if (inScope) { e.stopPropagation(); p.onEnter(n.id); } }}>
        <span className="ff-kind">{n.type === "group" ? "Group" : "Container"}</span>{tag}
        <div className="ff-inner" style={{ left: pad - bw, top: pad - bw, right: pad - bw, bottom: pad - bw }}>
          <NodeList {...p} nodes={n.children ?? []} depth={p.depth + 1} path={p.path[p.depth] === n.id ? p.path : []} />
        </div>
      </div>
    );
  }
  if (n.type === "shape") {
    const kind = String(n.props.shape ?? "rect");
    const bw = num(n.props.border_width, 0);
    const look = kind === "line"
      ? (n.h > n.w ? { borderLeft: `${num(n.props.thickness, 1)}px solid ${String(n.props.color || "#c9d2dc")}`, height: "100%", width: 0 }
        : { borderTop: `${num(n.props.thickness, 1)}px solid ${String(n.props.color || "#c9d2dc")}`, height: 0, marginTop: Math.floor(n.h / 2) })
      : { width: "100%", height: "100%", boxSizing: "border-box" as const, background: String(n.props.background || "transparent"),
          border: bw ? `${bw}px solid ${String(n.props.border_color || p.s.accent)}` : undefined,
          borderRadius: kind === "circle" ? "50%" : num(n.props.radius, 0) };
    return <div className={cls} data-ff={inScope ? n.id : undefined} style={style}><div style={look} />{tag}</div>;
  }
  // Every other element: its own box (outer space, background, border, inner space, typography),
  // with the content at what's left of the width. Matches freeform.py's _leaf.
  const margin = num(n.props.margin, 0), pad = num(n.props.pad, 0), bw = num(n.props.border_width, 0);
  const inner = Math.max(4, n.w - 2 * (margin + pad + bw));
  const props = { ...n.props, ...(n.type === "logo" || n.type === "image" ? { width: inner } : n.type === "photo" ? { size: Math.max(16, Math.min(inner, n.h - 2 * (margin + pad + bw))) } : {}) };
  const block = { id: n.id, type: n.type as BlockType, row: "", col: 0, props } as DesignBlock;
  const fam = String(n.props.font_family ?? "");
  const box: CSSProperties = {
    background: (n.props.background as string) || undefined, border: bw ? `${bw}px solid ${String(n.props.border_color || p.s.accent)}` : undefined,
    borderRadius: num(n.props.radius, 0) || undefined, padding: pad || undefined, minHeight: Math.max(1, n.h - 2 * margin), boxSizing: "border-box",
    fontFamily: fam ? FONTS.find((f) => f.toLowerCase().startsWith(fam.toLowerCase())) ?? undefined : undefined,
    lineHeight: Number(n.props.line_height) >= 1 ? Number(n.props.line_height) : undefined,
    letterSpacing: num(n.props.letter_spacing, 0) || undefined,
    textTransform: (["uppercase", "lowercase", "capitalize"].includes(String(n.props.text_transform)) ? n.props.text_transform : undefined) as CSSProperties["textTransform"],
    textAlign: (n.props.text_align === "center" || n.props.text_align === "right" ? n.props.text_align : undefined) as CSSProperties["textAlign"],
  };
  return (
    <div className={cls} data-ff={inScope ? n.id : undefined} style={{ ...style, height: undefined, minHeight: n.h, padding: margin || undefined }}
      onDoubleClick={(e) => { if (inScope && TEXTY.has(n.type)) { e.stopPropagation(); p.onEdit(n.id); } }}>
      <div ref={contentRef} className="ff-content" style={box}>
        {n.type === "table" ? <TableView node={n} s={p.s} />
          : n.type === "qr" ? <QrView node={n} size={inner} person={p.person} />
          : p.editing === n.id
            ? <InlineText block={block} s={p.s} person={p.person} brand={p.brand} onChange={(patch, key) => p.onText(n.id, patch, key)} onDone={p.onDoneEditing} />
            : <BlockView block={block} s={p.s} brand={p.brand} person={p.person} />}
      </div>
      {tag}
    </div>
  );
}

// ---------------------------------------------------------------- side panels

function Geometry({ node, disabled, maxW, onChange }: { node: FreeNode; disabled: boolean; maxW: number; onChange: (p: Partial<FreeNode>, key: string) => void }) {
  const f = (k: "x" | "y" | "w" | "h" | "rot", label: string, lo: number, hi: number) => (
    <Field label={label}><input type="number" min={lo} max={hi} value={node[k]} disabled={disabled || (k === "rot" && !ROTATABLE.has(node.type))}
      onChange={(e) => onChange({ [k]: Math.max(lo, Math.min(hi, Number(e.target.value) || 0)) }, k)} /></Field>
  );
  return (
    <>
      <div className="pp-head"><strong>{label(node)}</strong></div>
      <div className="ff-geo">{f("x", "X", 0, maxW)}{f("y", "Y", 0, 1600)}{f("w", "Width", 4, maxW)}{f("h", "Height", 1, 1600)}{f("rot", "Rotation°", -180, 180)}</div>
      {!ROTATABLE.has(node.type) && <p className="ff-note">Rotation is for pictures and shapes: email apps can't rotate text.</p>}
    </>
  );
}

function AlignTools({ onAlign, onDistribute, count, disabled, alignTo, setAlignTo, gap, setGap, onStack, onTidy }: {
  onAlign: (h: "left" | "center" | "right" | "top" | "middle" | "bottom") => void; onDistribute: (a: "x" | "y") => void; count: number; disabled: boolean;
  alignTo?: "selection" | "canvas" | "first"; setAlignTo?: (v: "selection" | "canvas" | "first") => void;
  gap?: number; setGap?: (v: number) => void; onStack?: (a: "x" | "y") => void; onTidy?: () => void;
}) {
  return (
    <div className="pp-field"><span>{count > 1 ? "Align" : "Align on the canvas"}</span>
      {count > 1 && setAlignTo && (
        <div className="seg" style={{ marginBottom: 6 }} role="group" aria-label="Align to">
          {([["selection", "To each other"], ["canvas", "To canvas"], ["first", "To first picked"]] as const).map(([v, l]) => (
            <button key={v} type="button" className={alignTo === v ? "on" : ""} disabled={disabled} onClick={() => setAlignTo(v)}>{l}</button>
          ))}
        </div>
      )}
      <div className="ff-align">
        {([["left", "⇤ Left"], ["center", "↔ Centre"], ["right", "⇥ Right"], ["top", "⤒ Top"], ["middle", "↕ Middle"], ["bottom", "⤓ Bottom"]] as const).map(([k, l]) => (
          <button key={k} className="secondary small" disabled={disabled} onClick={() => onAlign(k)}>{l}</button>
        ))}
        {count > 2 && <>
          <button className="secondary small" disabled={disabled} onClick={() => onDistribute("x")}>Space evenly ↔</button>
          <button className="secondary small" disabled={disabled} onClick={() => onDistribute("y")}>Space evenly ↕</button>
        </>}
      </div>
      {count > 1 && onStack && setGap && (
        <div className="ff-align" style={{ marginTop: 6 }}>
          <label className="ff-gap">Gap <input type="number" min={0} max={48} value={gap} disabled={disabled} onChange={(e) => setGap(Math.max(0, Math.min(48, Number(e.target.value) || 0)))} /> px</label>
          <button className="secondary small" disabled={disabled} onClick={() => onStack("y")} title="One under another, this many px apart">Stack ↕</button>
          <button className="secondary small" disabled={disabled} onClick={() => onStack("x")} title="Side by side, this many px apart">Row ↔</button>
          {onTidy && <button className="secondary small" disabled={disabled} onClick={onTidy}>Tidy up</button>}
        </div>
      )}
    </div>
  );
}

type LogoSpot = "top-left" | "top-centre" | "left" | "right" | "footer" | "panel";
/** Professional places for the logo; the rest of the signature moves to make room. */
function LogoPlacement({ onPlace }: { onPlace: (spot: LogoSpot) => void }) {
  return (
    <div className="pp-field"><span>Logo placement</span>
      <div className="ff-align">
        {([["top-left", "Top left"], ["top-centre", "Top centre"], ["left", "Beside details (left)"], ["right", "Beside details (right)"], ["footer", "Footer"], ["panel", "In a panel"]] as const).map(([k, l]) => (
          <button key={k} type="button" className="secondary small" onClick={() => onPlace(k)}>{l}</button>
        ))}
      </div>
    </div>
  );
}

function BoxProps({ node, disabled, onChange, onEnter, onUngroup }: { node: FreeNode; disabled: boolean; onChange: (p: Record<string, unknown>, key?: string) => void; onEnter: () => void; onUngroup: () => void }) {
  const p = node.props;
  const n = (k: string, label: string, lo: number, hi: number) => (
    <Field label={label}><input type="number" min={lo} max={hi} value={num(p[k], 0)} disabled={disabled} onChange={(e) => onChange({ [k]: Number(e.target.value) }, k)} /></Field>
  );
  const line = node.type === "shape" && p.shape === "line";
  return (
    <>
      {node.type === "shape" && (
        <Field label="Shape"><div className="seg">
          {([["rect", "Rectangle"], ["circle", "Circle"], ["line", "Line"]] as const).map(([v, l]) => (
            <button key={v} className={(p.shape ?? "rect") === v ? "on" : ""} disabled={disabled} onClick={() => onChange({ shape: v })}>{l}</button>
          ))}
        </div></Field>
      )}
      {line ? <>
        <Field label="Colour"><ColorInput value={String(p.color ?? "")} fallback="#c9d2dc" disabled={disabled} onChange={(v) => onChange({ color: v }, "color")} /></Field>
        {n("thickness", "Thickness (px)", 1, 12)}
      </> : node.type !== "group" && <>
        <Field label="Background"><ColorInput value={String(p.background ?? "")} fallback="#ffffff" disabled={disabled} onChange={(v) => onChange({ background: v }, "bg")} /></Field>
        <div className="pp-pair">{n("border_width", "Border (px)", 0, 12)}{node.type !== "shape" || p.shape !== "circle" ? n("radius", "Corners (px)", 0, 200) : null}</div>
        {num(p.border_width, 0) > 0 && <Field label="Border colour"><ColorInput value={String(p.border_color ?? "")} fallback="#2878d0" disabled={disabled} onChange={(v) => onChange({ border_color: v }, "bc")} /></Field>}
        {node.type === "container" && n("padding", "Inner space (px)", 0, 40)}
      </>}
      {node.type === "shape" && !line && <p className="ff-note">A shape behind other elements becomes their background in email. Rounded corners and circles show square in older Outlook for Windows.</p>}
      {BOXES.has(node.type) && (
        <div className="pp-actions wrap">
          <button className="secondary small" onClick={onEnter}>Edit inside (double-click)</button>
          {!disabled && <button className="secondary small" onClick={onUngroup}>{node.type === "group" ? "Ungroup (Ctrl+Shift+G)" : "Take elements out"}</button>}
        </div>
      )}
    </>
  );
}

function Layers({ nodes, selected, disabled, onSelect, onToggleLock, onReorder }: {
  nodes: FreeNode[]; selected: string[]; disabled: boolean;
  onSelect: (id: string, add: boolean) => void; onToggleLock: (id: string) => void; onReorder: (h: "forward" | "backward" | "front" | "back") => void;
}) {
  return (
    <div className="pp">
      <div className="pp-head"><strong>Layers</strong><span className="sub">Top is in front</span></div>
      {nodes.length === 0 && <p className="sub">Nothing here yet.</p>}
      <ul className="ff-layers">
        {[...nodes].reverse().map((n) => (
          <li key={n.id} className={selected.includes(n.id) ? "on" : ""}>
            <button className="ff-layer" onClick={(e) => onSelect(n.id, e.shiftKey || e.ctrlKey || e.metaKey)}>
              {label(n)}{n.type === "text" ? `: ${String(n.props.text ?? "").slice(0, 18)}` : ""}{n.children ? ` (${n.children.length})` : ""}
            </button>
            <button className="icon" disabled={disabled} aria-label={n.props.locked ? "Unlock" : "Lock"} title={n.props.locked ? "Locked: can't be selected on the canvas" : "Lock"} onClick={() => onToggleLock(n.id)}>{n.props.locked ? "🔒" : "🔓"}</button>
          </li>
        ))}
      </ul>
      {!disabled && selected.length > 0 && (
        <div className="pp-actions wrap">
          <button className="secondary small" onClick={() => onReorder("forward")}>Forward</button>
          <button className="secondary small" onClick={() => onReorder("backward")}>Backward</button>
        </div>
      )}
    </div>
  );
}

function SignatureSettings({ s, disabled, onChange }: { s: FreeformDesign["settings"]; disabled: boolean; onChange: (p: Partial<FreeformDesign["settings"]>, key?: string) => void }) {
  return (
    <div className="pp">
      <div className="pp-head"><strong>Signature</strong><span className="sub">Select an element to edit it</span></div>
      <div className="pp-pair">
        <Field label="Width (px)"><input type="number" min={280} max={700} step={10} value={s.width} disabled={disabled} onChange={(e) => onChange({ width: Number(e.target.value) }, "w")} /></Field>
        <Field label="Grid (px)"><input type="number" min={1} max={40} value={s.grid} disabled={disabled} onChange={(e) => onChange({ grid: Number(e.target.value) }, "grid")} /></Field>
      </div>
      <Field label="Font"><select value={s.font} disabled={disabled} onChange={(e) => onChange({ font: e.target.value })}>{FONTS.map((f) => <option key={f} value={f}>{f.split(",")[0].replace(/'/g, "")}</option>)}</select></Field>
      <Field label="Text size"><input type="number" min={10} max={16} value={s.font_size} disabled={disabled} onChange={(e) => onChange({ font_size: Number(e.target.value) }, "fs")} /></Field>
      <Field label="Text colour"><ColorInput value={s.text_color} fallback="#1f2933" disabled={disabled} onChange={(v) => onChange({ text_color: v || "#1f2933" }, "tc")} /></Field>
      <Field label="Accent colour"><ColorInput value={s.accent} fallback="#2878d0" disabled={disabled} onChange={(v) => onChange({ accent: v || "#2878d0" }, "ac")} /></Field>
      <Field label="Background"><ColorInput value={s.background} fallback="#ffffff" disabled={disabled} onChange={(v) => onChange({ background: v }, "bg")} /></Field>
      <p className="ff-note">Shortcuts: arrows move (Shift: 10 px), Ctrl+C / V / X / D, Ctrl+G group, Ctrl+Shift+G ungroup, Ctrl+] / [ layer order, Delete, Ctrl+Z / Y.</p>
    </div>
  );
}

// ---------------------------------------------------------------- tables, QR codes, element style

type Cells = string[][];
const cellsOf = (n: FreeNode): Cells => (Array.isArray(n.props.cells) ? (n.props.cells as unknown[]).map((r) => (Array.isArray(r) ? r.map((c) => String(c ?? "")) : [])) : []);

function TableView({ node, s }: { node: FreeNode; s: Design["settings"] }) {
  const p = node.props;
  const rows = Math.max(1, Math.min(12, num(p.rows, 2))), cols = Math.max(1, Math.min(12, num(p.cols, 2)));
  const cells = cellsOf(node), widths = Array.isArray(p.col_widths) ? (p.col_widths as number[]) : [];
  const bw = num(p.cell_border, 1), bc = String(p.cell_border_color || "#d6dee8"), cp = num(p.cell_padding, 6), fs = num(p.font_size, s.font_size - 1);
  const head = p.header !== false;
  return (
    <table style={{ width: "100%", borderCollapse: "collapse" }}>
      <tbody>
        {Array.from({ length: rows }, (_, r) => (
          <tr key={r}>
            {Array.from({ length: cols }, (_, c) => {
              const bg = r === 0 && head && p.header_background ? String(p.header_background) : p.stripe && r % 2 === (head ? 1 : 0) ? String(p.stripe) : undefined;
              return <td key={c} style={{ width: widths[c] ? `${widths[c]}%` : undefined, padding: cp, fontSize: fs, verticalAlign: "top", border: bw ? `${bw}px solid ${bc}` : undefined, fontWeight: r === 0 && head ? 700 : undefined, background: bg, whiteSpace: "pre-wrap" }}>
                {cells[r]?.[c] || "\u00a0"}
              </td>;
            })}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function QrView({ node, size, person }: { node: FreeNode; size: number; person?: Employee }) {
  const p = node.props;
  const [src, setSrc] = useState("");
  const kind = String(p.kind ?? "card"), url = String(p.url ?? ""), color = String(p.color ?? "#111111").replace("#", "");
  useEffect(() => {
    const q = new URLSearchParams({ kind, url, email: person?.email ?? "", color, size: String(Math.min(800, size * 2)) });
    api<{ src: string }>(`/designer/qr-src?${q}`).then((r) => setSrc(r.src.replace(/^https?:\/\/[^/]+/, ""))).catch(() => setSrc(""));
  }, [kind, url, color, size, person?.email]);
  if (!src) return <div className="ff-qr-empty" style={{ width: size, height: size }}>{kind === "url" ? "QR: type a link" : kind === "website" ? "QR: set a website in the Brand kit" : "QR code"}</div>;
  return <img src={src} width={size} height={size} alt="QR code" style={{ display: "block" }} />;
}

function TableProps({ node, disabled, onChange }: { node: FreeNode; disabled: boolean; onChange: (p: Record<string, unknown>, key?: string) => void }) {
  const p = node.props;
  const rows = Math.max(1, Math.min(12, num(p.rows, 2))), cols = Math.max(1, Math.min(12, num(p.cols, 2)));
  const cells = cellsOf(node);
  const setCell = (r: number, c: number, v: string) => {
    const next = Array.from({ length: rows }, (_, i) => Array.from({ length: cols }, (_, j) => (i === r && j === c ? v : cells[i]?.[j] ?? "")));
    onChange({ cells: next }, `cell-${r}-${c}`);
  };
  const n = (k: string, label: string, lo: number, hi: number, d: number) => (
    <Field label={label}><input type="number" min={lo} max={hi} value={num(p[k], d)} disabled={disabled} onChange={(e) => onChange({ [k]: Math.max(lo, Math.min(hi, Number(e.target.value) || lo)) }, k)} /></Field>
  );
  return (
    <>
      <div className="pp-pair">{n("rows", "Rows", 1, 12, 2)}{n("cols", "Columns", 1, 12, 2)}</div>
      <div className="pp-field"><span>Cells</span>
        <div className="ff-cells" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}>
          {Array.from({ length: rows }, (_, r) => Array.from({ length: cols }, (_, c) => (
            <input key={`${r}-${c}`} value={cells[r]?.[c] ?? ""} disabled={disabled} aria-label={`Row ${r + 1}, column ${c + 1}`} placeholder={r === 0 ? "Heading" : ""}
              onChange={(e) => setCell(r, c, e.target.value)} />
          )))}
        </div>
        <small>Fields such as {"{{phone}}"} or {"{{email}}"} fill in for each person.</small>
      </div>
      <label className="check"><input type="checkbox" checked={p.header !== false} disabled={disabled} onChange={(e) => onChange({ header: e.target.checked })} /> First row is a heading</label>
      <div className="pp-pair">{n("cell_padding", "Cell space (px)", 0, 24, 6)}{n("cell_border", "Lines (px)", 0, 6, 1)}</div>
      <Field label="Line colour"><ColorInput value={String(p.cell_border_color ?? "")} fallback="#d6dee8" disabled={disabled} onChange={(v) => onChange({ cell_border_color: v }, "cbc")} /></Field>
      <Field label="Heading background"><ColorInput value={String(p.header_background ?? "")} fallback="#f4f7fb" disabled={disabled} onChange={(v) => onChange({ header_background: v }, "hb")} /></Field>
      <Field label="Stripe every other row"><ColorInput value={String(p.stripe ?? "")} fallback="#fafbfc" disabled={disabled} onChange={(v) => onChange({ stripe: v }, "st")} /></Field>
      {n("font_size", "Text size", 9, 20, 12)}
    </>
  );
}

function QrProps({ node, disabled, onChange }: { node: FreeNode; disabled: boolean; onChange: (p: Record<string, unknown>, key?: string) => void }) {
  const p = node.props;
  const kind = String(p.kind ?? "card");
  return (
    <>
      <Field label="The code opens"><div className="seg">
        {([["card", "Contact card"], ["website", "Website"], ["url", "A link"]] as const).map(([v, l]) => (
          <button key={v} className={kind === v ? "on" : ""} disabled={disabled} onClick={() => onChange({ kind: v })}>{l}</button>
        ))}
      </div></Field>
      {kind === "url" && <Field label="Link" hint="Must start with https://"><input value={String(p.url ?? "")} disabled={disabled} placeholder="https://" onChange={(e) => onChange({ url: e.target.value }, "url")} /></Field>}
      <Field label="Colour"><ColorInput value={String(p.color ?? "")} fallback="#111111" disabled={disabled} onChange={(v) => onChange({ color: v }, "qc")} /></Field>
      <Field label="Alt text"><input value={String(p.alt ?? "")} disabled={disabled} placeholder="QR code" onChange={(e) => onChange({ alt: e.target.value }, "alt")} /></Field>
      <p className="ff-note">{kind === "card" ? "Each person gets a code with their own name, title, phone and email; scanning saves them as a contact." : kind === "website" ? "Opens the website from the Brand kit." : "Opens the same link for everyone."} Keep it at least 80 px so phones can read it.</p>
    </>
  );
}

function StyleProps({ node, disabled, onChange }: { node: FreeNode; disabled: boolean; onChange: (p: Record<string, unknown>, key?: string) => void }) {
  const p = node.props;
  const n = (k: string, label: string, lo: number, hi: number, step = 1) => (
    <Field label={label}><input type="number" min={lo} max={hi} step={step} value={Number(p[k] ?? 0) || ""} placeholder="0" disabled={disabled}
      onChange={(e) => onChange({ [k]: e.target.value === "" ? undefined : Math.max(lo, Math.min(hi, Number(e.target.value))) }, k)} /></Field>
  );
  const texty = node.type !== "image" && node.type !== "logo" && node.type !== "photo" && node.type !== "qr";
  return (
    <details className="ff-style" open>
      <summary>Style</summary>
      {texty && <>
        <Field label="Font"><select value={String(p.font_family ?? "")} disabled={disabled} onChange={(e) => onChange({ font_family: e.target.value || undefined })}>
          <option value="">Signature's font</option>
          {FONTS.map((f) => <option key={f} value={f.split(",")[0].replace(/'/g, "")}>{f.split(",")[0].replace(/'/g, "")}</option>)}
        </select></Field>
        <div className="pp-pair">{n("line_height", "Line height", 1, 3, 0.1)}{n("letter_spacing", "Letter spacing (px)", -2, 12)}</div>
        <Field label="Letters"><div className="seg">
          {([["", "As typed"], ["uppercase", "UPPER"], ["capitalize", "Title"]] as const).map(([v, l]) => (
            <button key={v} className={(p.text_transform ?? "") === v ? "on" : ""} disabled={disabled} onClick={() => onChange({ text_transform: v || undefined })}>{l}</button>
          ))}
        </div></Field>
      </>}
      <Field label="Align inside its box"><div className="seg">
        {([["", "Left"], ["center", "Centre"], ["right", "Right"]] as const).map(([v, l]) => (
          <button key={v} className={(p.text_align ?? "") === v ? "on" : ""} disabled={disabled} onClick={() => onChange({ text_align: v || undefined })}>{l}</button>
        ))}
      </div></Field>
      <Field label="Background"><ColorInput value={String(p.background ?? "")} fallback="#ffffff" disabled={disabled} onChange={(v) => onChange({ background: v || undefined }, "bg")} /></Field>
      <div className="pp-pair">{n("border_width", "Border (px)", 0, 12)}{n("radius", "Corners (px)", 0, 60)}</div>
      {num(p.border_width, 0) > 0 && <Field label="Border colour"><ColorInput value={String(p.border_color ?? "")} fallback="#2878d0" disabled={disabled} onChange={(v) => onChange({ border_color: v }, "bc")} /></Field>}
      <div className="pp-pair">{n("pad", "Inner space (px)", 0, 40)}{n("margin", "Outer space (px)", 0, 40)}</div>
    </details>
  );
}
