import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, fmt, type AiVariant, type Design, type Employee } from "../api";
import { Badge, Drawer, ErrorNote, Page, ScoreBadge, SignaturePreview, SignatureThumb, StateBadge, useLoad } from "../ui";
import AssignDialog from "./Assign";
import { KINDS, KindBadge, type Kind } from "../profiles";
import { CopyActions, CopyMenu } from "../CopyActions";
import { DownloadMenu, ImportDialog, LiveCheck } from "../signatureFiles";
import { download } from "../api";

export interface TemplateRow {
  id: number;
  name: string;
  description: string;
  live_version: number | null;
  live_html: string | null;
  integrity: boolean | null;
  latest: { id: number; number: number; status: string; html: string; created_by: string; created_at: string; design: Design | null } | null;
  /** Which of the four signature profiles this is. */
  kind?: Kind;
  kind_label?: string;
}

interface Policy { id: number; name: string; template_id: number; enabled: boolean; priority: number; recipient_type: string; people: string; assignment?: boolean }
interface Score { template_id: number; score: number; grade: string }

type Filter = "all" | "live" | "draft" | "pending";

export default function Signatures({ me }: { me: Employee }) {
  const templates = useLoad(() => api<TemplateRow[]>("/templates"));
  const policies = useLoad(() => api<Policy[]>("/policies"));
  const scores = useLoad(() => api<Score[]>("/compliance/templates").catch(() => [] as Score[]));
  const [previews, setPreviews] = useState<Record<number, string>>({});
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [profile, setProfile] = useState<Kind | "all">("all");
  const [view, setView] = useState<"large" | "compact">("large");
  const [params, setParams] = useSearchParams();
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [assigning, setAssigning] = useState<TemplateRow | null>(null);
  const [details, setDetails] = useState<TemplateRow | null>(null);
  const [importing, setImporting] = useState(false);
  const employees = useLoad(() => api<Employee[]>("/employees").catch(() => [] as Employee[]));
  const canEdit = me.role === "admin" || me.role === "dept_admin";
  const canAssign = me.role === "admin";
  const creating = params.get("new");
  const navigate = useNavigate();

  // Render every signature for the signed-in person (no banner or disclaimer, so the design is clear),
  // all in one request: one request per signature used to queue up for several seconds.
  useEffect(() => {
    const ids = (templates.data ?? []).filter((t) => t.live_html ?? t.latest?.html).map((t) => t.id);
    if (!ids.length) return;
    api<{ previews: Record<string, string> }>("/templates/previews", { body: { employee_email: me.email, template_ids: ids } })
      .then((r) => setPreviews(Object.fromEntries(Object.entries(r.previews).map(([k, v]) => [Number(k), v]))))
      .catch(() => undefined);
  }, [templates.data, me.email]);

  const usedBy = useMemo(() => {
    const m: Record<number, Policy[]> = {};
    (policies.data ?? []).forEach((p) => { (m[p.template_id] ??= []).push(p); });
    return m;
  }, [policies.data]);
  const scoreOf = (id: number) => scores.data?.find((s) => s.template_id === id);

  const rows = (templates.data ?? []).filter((t) => {
    if (profile !== "all" && (t.kind ?? "full") !== profile) return false;
    const q = query.trim().toLowerCase();
    if (q && !`${t.name} ${t.description}`.toLowerCase().includes(q)) return false;
    const status = t.latest?.status;
    if (filter === "live") return !!t.live_version;
    if (filter === "draft") return status === "draft";
    if (filter === "pending") return status === "pending";
    return true;
  });
  const pending = (templates.data ?? []).filter((t) => t.latest?.status === "pending").length;

  const duplicate = async (t: TemplateRow) => {
    setError(null);
    try {
      // The server picks a free name ("… (copy 2)") and copies the live version, or the draft if it was never live.
      const copy = await api<TemplateRow>(`/templates/${t.id}/duplicate`, { body: {} });
      navigate(`/signatures/${copy.id}`);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <Page
      title="Signatures"
      intro="Every signature design in your organisation. Rules decide who gets which one; each change is approved before it reaches email."
      actions={<span className="row tight">
        <button className="ghost" title="Every signature as SignGuard files (to import elsewhere) and HTML, in one zip"
          onClick={() => download("/templates-export.zip", "SignGuard signatures.zip").catch((e) => setError((e as Error).message))}>Export all</button>
        {canEdit && <button className="secondary" onClick={() => setImporting(true)}>Import</button>}
        {canEdit && <button onClick={() => setParams({ new: "layout" })}>New signature</button>}
      </span>}
    >
      <ErrorNote error={templates.error ?? error} />
      {notice && <div className="note good">{notice}</div>}
      {pending > 0 && filter !== "pending" && (
        <div className="note warn">{pending} signature change{pending > 1 ? "s are" : " is"} waiting for approval. <button className="link-button" onClick={() => setFilter("pending")}>Show</button></div>
      )}

      <div className="toolbar">
        <input className="search" placeholder="Search signatures" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Search signatures" />
        <div className="seg" role="group" aria-label="Filter">
          {(["all", "live", "draft", "pending"] as Filter[]).map((f) => (
            <button key={f} className={filter === f ? "on" : ""} onClick={() => setFilter(f)}>
              {{ all: "All", live: "Live", draft: "Drafts", pending: "Awaiting approval" }[f]}
            </button>
          ))}
        </div>
        <select value={profile} onChange={(e) => setProfile(e.target.value as Kind | "all")} aria-label="Profile">
          <option value="all">All profiles</option>
          {KINDS.map(([k, label]) => <option key={k} value={k}>{label} ({(templates.data ?? []).filter((t) => (t.kind ?? "full") === k).length})</option>)}
        </select>
        <span className="spacer" />
        <div className="seg" role="group" aria-label="View">
          <button className={view === "large" ? "on" : ""} onClick={() => setView("large")}>Large</button>
          <button className={view === "compact" ? "on" : ""} onClick={() => setView("compact")}>Compact</button>
        </div>
      </div>

      {view === "large" ? (
        <div className="sig-list">
          {rows.map((t) => {
            const rules = usedBy[t.id] ?? [];
            const sc = scoreOf(t.id);
            return (
              <article key={t.id} className="sig-row">
                <Link to={`/signatures/${t.id}`} className="sig-row-preview" aria-label={`Edit ${t.name}`}>
                  <SignatureThumb html={previews[t.id] ?? ""} height={150} />
                  {canEdit && <span className="sig-row-hover">Edit design</span>}
                </Link>
                <div className="sig-row-main">
                  <div className="sig-row-title">
                    <Link to={`/signatures/${t.id}`}><h2>{t.name}</h2></Link>
                    <KindBadge kind={t.kind} />
                    <Status t={t} />
                  </div>
                  {t.description && <p className="sub">{t.description}</p>}
                  <dl className="sig-meta">
                    <div><dt>Used by</dt><dd>
                      {rules.length ? rules.map((r) => (
                        <Link key={r.id} to={`/rules?edit=${r.id}`} className={`rule-chip ${r.enabled ? "" : "off"}`}>{r.name}</Link>
                      )) : <span className="sub">No rule sends this signature</span>}
                    </dd></div>
                    <div><dt>Editor</dt><dd>{t.latest?.design ? "Designer" : "Older HTML (preview only)"}</dd></div>
                    <div><dt>Last change</dt><dd>{t.latest ? <>{t.latest.created_by} · {fmt(t.latest.created_at)}</> : "–"}</dd></div>
                    <div><dt>Checks</dt><dd>
                      {sc ? <ScoreBadge score={sc.score} grade={sc.grade} /> : <span className="sub">{t.live_version ? "–" : "Scored once live"}</span>}
                      {t.integrity === true && <Badge tone="good">Sealed</Badge>}
                      {t.integrity === false && <Badge tone="bad">Tampered: blocked</Badge>}
                    </dd></div>
                  </dl>
                </div>
                <div className="sig-row-actions">
                  <Link to={`/signatures/${t.id}`} className="btn secondary small">{canEdit ? "Edit" : "View"}</Link>
                  <CopyMenu html={previews[t.id] ?? ""} name={t.name} />
                  <button className="ghost small" aria-label={`Details of ${t.name}`} onClick={() => setDetails(t)}>Details</button>
                  {canAssign && <button className="ghost small" aria-label={`Assign ${t.name}`} onClick={() => { setNotice(null); setAssigning(t); }}>Assign</button>}
                  {canEdit && t.latest?.design && <button className="ghost small" aria-label={`Duplicate ${t.name}`} onClick={() => duplicate(t)}>Duplicate</button>}
                  <Link to={`/rules?template=${t.id}`} className="btn ghost small" aria-label={`Rules using ${t.name}`}>Rules</Link>
                </div>
              </article>
            );
          })}
          {rows.length === 0 && <div className="empty">No signatures match.</div>}
        </div>
      ) : (
        <table>
          <thead><tr><th>Signature</th><th>Status</th><th>Used by</th><th>Brand score</th><th>Last change</th><th /></tr></thead>
          <tbody>
            {rows.map((t) => {
              const sc = scoreOf(t.id);
              return (
                <tr key={t.id} className="clickable" onClick={() => navigate(`/signatures/${t.id}`)}>
                  <td><strong>{t.name}</strong> <KindBadge kind={t.kind} /><div className="sub">{t.latest?.design ? "Designer" : "Older HTML (preview only)"}</div></td>
                  <td><Status t={t} /></td>
                  <td>{(usedBy[t.id] ?? []).length || <span className="sub">None</span>}</td>
                  <td>{sc ? <ScoreBadge score={sc.score} grade={sc.grade} /> : "–"}</td>
                  <td className="sub">{t.latest ? fmt(t.latest.created_at) : "–"}</td>
                  <td className="actions"><CopyMenu html={previews[t.id] ?? ""} name={t.name} />{canEdit && t.latest?.design && <button className="ghost small" aria-label={`Duplicate ${t.name}`} onClick={(e) => { e.stopPropagation(); duplicate(t); }}>Duplicate</button>}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}

      {details && (
        <SignatureDetails t={details} me={me} people={employees.data ?? [me]} rules={usedBy[details.id] ?? []} score={scoreOf(details.id)} canEdit={canEdit} canAssign={!!canAssign}
          onClose={() => setDetails(null)} onAssign={() => { setAssigning(details); setDetails(null); }} onDuplicate={() => duplicate(details)} />
      )}
      {importing && (
        <ImportDialog me={me} people={employees.data ?? []} onClose={() => setImporting(false)}
          onSaved={(id) => { setImporting(false); navigate(`/signatures/${id}`); }} />
      )}
      {assigning && (
        <AssignDialog template={assigning} people={employees.data ?? []} policies={policies.data ?? []}
          onClose={() => setAssigning(null)}
          onDone={(m) => { setAssigning(null); setNotice(m); policies.reload(); }} />
      )}

      {creating && canEdit && (
        <NewSignature me={me} start={creating === "ai" ? "ai" : creating === "copy" ? "copy" : "layout"} templates={templates.data ?? []}
          onClose={() => setParams({})} onCreated={(id) => navigate(`/signatures/${id}`)} />
      )}
    </Page>
  );
}

function Status({ t }: { t: TemplateRow }) {
  const s = t.latest?.status;
  return (
    <span className="row tight">
      {t.live_version ? <Badge tone="good">Live · v{t.live_version}</Badge> : <Badge>Not live</Badge>}
      {s && s !== "live" && s !== "retired" && <StateBadge state={s === "pending" ? "pending" : s} />}
    </span>
  );
}

type Start = "layout" | "ai" | "copy";

function NewSignature({ me, start, templates, onClose, onCreated }: {
  me: Employee; start: Start; templates: TemplateRow[]; onClose: () => void; onCreated: (id: number) => void;
}) {
  const [mode, setMode] = useState<Start>(start);
  const [name, setName] = useState("");
  const [starters, setStarters] = useState<{ id: string; name: string; description?: string; group?: string; category?: string; kind?: Kind; design: Design; html?: string; preview?: string }[]>([]);
  const [picked, setPicked] = useState<string>("modern-corporate");
  const [category, setCategory] = useState("All");
  const [large, setLarge] = useState<string | null>(null);
  const [prompt, setPrompt] = useState("");
  const [variants, setVariants] = useState<(AiVariant & { preview?: string })[]>([]);
  const [pickedAi, setPickedAi] = useState(0);
  const [engine, setEngine] = useState("");
  // Only designer signatures can be copied: a copy of an older HTML one couldn't be edited.
  const copyable = templates.filter((t) => t.latest?.design);
  const [copyFrom, setCopyFrom] = useState<number>(copyable[0]?.id ?? 0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Suggestions learned from the signatures you've approved (read-only: picking one still makes a draft copy).
  const recs = useLoad(() => api<{ basis: string; items: { id: string; name: string; score: number; reasons: string[]; preview?: string }[] }>(
    `/recommendations?department=${encodeURIComponent(me.department ?? "")}&limit=4`).catch(() => ({ basis: "", items: [] })));

  const render = (html: string) =>
    api<{ html: string }>("/templates/preview", { body: { html, employee_email: me.email, with_extras: false } }).then((r) => r.html);

  useEffect(() => {
    (async () => {
      // One request: the server compiles every design and fills in your details (previews included).
      setStarters(await api<{ id: string; name: string; description?: string; group?: string; category?: string; design: Design; html: string; preview: string }[]>("/designer/starters?preview=true"));
    })().catch((e: Error) => setError(e.message));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const generate = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ engine: string; variants: AiVariant[] }>("/ai/signature", { body: { prompt } });
      setEngine(r.engine);
      setPickedAi(0);
      setVariants(await Promise.all(r.variants.map(async (v) => ({ ...v, preview: await render(v.html) }))));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  /** The name, numbered if a signature already has it ("Compact Pro 2"). */
  const unique = (base: string) => {
    const taken = new Set(templates.map((t) => t.name));
    let own = base;
    for (let i = 2; taken.has(own); i++) own = `${base} ${i}`;
    return own;
  };

  const create = async (starterId?: string) => {
    setBusy(true);
    setError(null);
    try {
      let body: { name: string; html: string; design?: Design; description?: string; kind?: Kind };
      if (mode === "layout") {
        const s = starters.find((x) => x.id === (starterId ?? picked)) ?? starters[0];
        if (!s?.html) throw new Error("That design couldn't be loaded. Pick another, or reopen this window.");
        // Your own copy: the gallery design itself never changes.
        body = { name: unique(name.trim() || s.name), html: s.html!, design: s.design, description: `From the ${s.name} design`, kind: s.kind ?? "full" };
      } else if (mode === "ai") {
        const v = variants[pickedAi];
        body = { name: unique(name.trim() || "AI signature"), html: v.html, design: v.design, description: `Created from: ${prompt.slice(0, 200)}` };
      } else {
        const t = copyable.find((x) => x.id === copyFrom)!;
        body = { name: unique(name.trim() || `${t.name} (copy)`), html: (t.latest?.html ?? t.live_html)!, design: t.latest?.design ?? undefined, description: t.description, kind: t.kind ?? "full" };
      }
      const t = await api<TemplateRow>("/templates", { body });
      onCreated(t.id);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  // A name is optional everywhere: without one the design's (or copied signature's) name is used.
  const ready = mode === "layout" ? starters.length > 0 : mode === "ai" ? variants.length > 0 : !!copyFrom;
  const waiting = mode === "layout" ? (starters.length ? "" : "Loading designs…")
    : mode === "ai" ? (variants.length ? "" : "Describe the signature and click Generate first.") : (copyFrom ? "" : "Choose a signature to copy.");

  return (
    <>
      <div className="drawer-backdrop" onClick={onClose} />
      <div className="modal" role="dialog" aria-modal="true" aria-label="New signature">
        <div className="drawer-head"><h2>New signature</h2><button className="icon" aria-label="Close" onClick={onClose}>✕</button></div>
        <div className="drawer-body">
          <label className="field">Name<input autoFocus value={name} placeholder="Optional: e.g. Sales external" onChange={(e) => setName(e.target.value)} /></label>
          <div className="tabs" style={{ marginTop: 16 }} role="tablist">
            {([["layout", "Start from a layout"], ["ai", "Describe it (AI)"], ...(copyable.length ? [["copy", "Copy a signature"]] : [])] as [Start, string][]).map(([k, label]) => (
              <button key={k} role="tab" aria-selected={mode === k} className={mode === k ? "on" : ""} onClick={() => setMode(k)}>{label}</button>
            ))}
          </div>
          <ErrorNote error={error} />
          {mode === "layout" && (
            <>
              <p className="sub" style={{ margin: "12px 0 6px" }}>Pick a design, then edit your own copy: the gallery designs themselves never change.</p>
              {category === "All" && !!recs.data?.items.length && starters.length > 0 && (
                <div className="recs">
                  <h3 className="pick-group">Recommended <span className="sub">{recs.data.basis === "approved" ? "from the signatures you've approved" : "by brand checks (nothing approved yet to learn from)"}</span></h3>
                  <div className="pick-grid">
                    {recs.data.items.filter((r) => starters.some((s) => s.id === r.id)).map((r) => (
                      <div key={r.id} className={`pick-card ${picked === r.id ? "on" : ""}`}>
                        <button className={`pick ${picked === r.id ? "on" : ""}`} onClick={() => setPicked(r.id)} aria-pressed={picked === r.id}>
                          <SignatureThumb html={r.preview ?? starters.find((s) => s.id === r.id)?.preview ?? ""} height={120} />
                          <span>{r.name} <Badge tone="info">{r.score}% match</Badge></span>
                          {r.reasons.map((x) => <small key={x} className="pick-desc">{x}</small>)}
                        </button>
                        <div className="pick-actions">
                          <button type="button" className="link-button" disabled={busy} onClick={() => create(r.id)}>Edit a copy</button>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
              <div className="chips" role="group" aria-label="Category">
                {["All", ...new Set(starters.map((s) => s.category ?? "Other"))].map((c) => (
                  <button key={c} type="button" className={category === c ? "on" : ""} aria-pressed={category === c} onClick={() => setCategory(c)}>{c}</button>
                ))}
              </div>
              {[...new Set(starters.map((s) => s.group ?? "Layouts"))].filter((g) => starters.some((s) => (s.group ?? "Layouts") === g && (category === "All" || s.category === category))).map((g) => (
                <div key={g}>
                  <h3 className="pick-group">{g === "Premium" ? "Premium designs" : g === "Gallery" ? "More designs" : g === "Classic" ? "Classic layouts" : g}</h3>
                  <div className="pick-grid">
                    {starters.filter((s) => (s.group ?? "Layouts") === g && (category === "All" || s.category === category)).map((s) => (
                      <div key={s.id} className={`pick-card ${picked === s.id ? "on" : ""}`}>
                        <button className={`pick ${picked === s.id ? "on" : ""}`} onClick={() => setPicked(s.id)} aria-pressed={picked === s.id}>
                          <SignatureThumb html={s.preview ?? ""} height={120} />
                          <span>{s.name}</span>
                          {s.category && <small className="pick-cat">{s.category}</small>}
                          {s.description && <small className="pick-desc">{s.description}</small>}
                        </button>
                        <div className="pick-actions">
                          <button type="button" className="link-button" onClick={() => setLarge(s.id)}>Preview</button>
                          <button type="button" className="link-button" disabled={busy} onClick={() => create(s.id)}>Edit a copy</button>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              ))}
              {starters.length === 0 && !error && <p className="sub">Loading designs…</p>}
            </>
          )}
          {mode === "ai" && (
            <>
              <label className="field">Describe the signature
                <textarea rows={3} value={prompt} placeholder="Modern two-column for Sales with photo, LinkedIn and a Book a demo button" onChange={(e) => setPrompt(e.target.value)} />
              </label>
              <div className="row"><button className="secondary" onClick={generate} disabled={busy || prompt.trim().length < 3}>{busy ? "Designing…" : variants.length ? "Generate again" : "Generate designs"}</button>
                {engine && <span className="sub">{engine === "claude" ? "Designed by Claude" : "Built-in design rules (set ANTHROPIC_API_KEY to use Claude)"}</span>}</div>
              <div className="pick-grid">
                {variants.map((v, i) => (
                  <button key={v.name} className={`pick ${pickedAi === i ? "on" : ""}`} onClick={() => setPickedAi(i)} aria-pressed={pickedAi === i}>
                    <SignatureThumb html={v.preview ?? ""} height={120} />
                    <span>{v.name} <ScoreBadge score={v.compliance.score} /></span>
                  </button>
                ))}
              </div>
            </>
          )}
          {mode === "copy" && (
            <label className="field">Signature to copy
              <select value={copyFrom} onChange={(e) => setCopyFrom(Number(e.target.value))}>
                {copyable.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </select>
            </label>
          )}
        </div>
        {large && (() => {
          const s = starters.find((x) => x.id === large);
          return s ? (
            <div className="pick-large" role="dialog" aria-label={`${s.name} preview`}>
              <div className="drawer-head"><h3 style={{ margin: 0 }}>{s.name} <small className="sub">· {s.category}</small></h3><button className="icon" aria-label="Close preview" onClick={() => setLarge(null)}>✕</button></div>
              <SignaturePreview html={s.preview ?? ""} height={320} />
              <div className="row" style={{ justifyContent: "flex-end", gap: 8 }}>
                <button className="secondary" onClick={() => { setPicked(s.id); setLarge(null); }}>Select</button>
                <button disabled={busy} onClick={() => create(s.id)}>Edit a copy</button>
              </div>
            </div>
          ) : null;
        })()}
        <div className="drawer-foot">
          <button className="secondary" onClick={onClose}>Cancel</button>
          {waiting && <span className="sub" style={{ marginRight: "auto" }}>{waiting}</span>}
          <button onClick={() => create()} disabled={busy || !ready}>{busy ? "Creating…" : mode === "layout" ? "Edit a copy" : "Create and open"}</button>
        </div>
      </div>
    </>
  );
}

// ---------------------------------------------------------------- one signature, everything about it

interface Usage { people: { email: string; name: string; department: string; cases: string[] }[]; cases: string[] }
interface Version { id: number; number: number; status: string; created_by: string; created_at: string; decided_by: string | null; decided_at: string | null; note?: string }
const CASE_LABEL: Record<string, string> = { external_new: "Outside · new", external_reply: "Outside · reply", internal_new: "Colleagues · new", internal_reply: "Colleagues · reply" };

/** Which of the four profiles a signature is; editors can change it (the server refuses changes that would break rules or client assignments). */
function ProfilePicker({ t, canEdit }: { t: TemplateRow; canEdit: boolean }) {
  const [kind, setKind] = useState<Kind>(t.kind ?? "full");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  if (!canEdit) return <KindBadge kind={kind} />;
  const change = async (k: Kind) => {
    setMsg(null);
    try {
      const r = await api<TemplateRow>(`/templates/${t.id}/profile`, { method: "PUT", body: { kind: k } });
      setKind(r.kind ?? k);
      setMsg({ ok: true, text: "Saved. Its checks apply from the next submit." });
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  };
  return (
    <span className="profile-pick">
      <select value={kind} onChange={(e) => change(e.target.value as Kind)} aria-label="Profile">
        {KINDS.map(([k, label, hint]) => <option key={k} value={k} title={hint}>{label}</option>)}
      </select>
      {msg && <span className={msg.ok ? "sub" : "note bad"} role={msg.ok ? "status" : "alert"}>{msg.text}</span>}
    </span>
  );
}

function SignatureDetails({ t, me, people: everyone, rules, score, canEdit, canAssign, onClose, onAssign, onDuplicate }: {
  t: TemplateRow; me: Employee; people: Employee[]; rules: Policy[]; score?: Score; canEdit: boolean; canAssign: boolean;
  onClose: () => void; onAssign: () => void; onDuplicate: () => void;
}) {
  const usage = useLoad(() => api<Usage>(`/templates/${t.id}/usage`), [t.id]);
  const [cmp, setCmp] = useState<{ a: number; b: number } | null>(null);
  const versions = useLoad(() => api<Version[]>(`/templates/${t.id}/versions`), [t.id]);
  const [live, setLive] = useState<string | null>(null);
  const [draft, setDraft] = useState<string | null>(null);
  const draftNewer = !!t.latest && t.latest.status !== "live";
  useEffect(() => {
    const render = (html: string) => api<{ html: string }>("/templates/preview", { body: { html, employee_email: me.email } }).then((r) => r.html);
    if (t.live_html) render(t.live_html).then(setLive).catch(() => setLive(""));
    if (draftNewer && t.latest) render(t.latest.html).then(setDraft).catch(() => setDraft(""));
  }, [t, me.email, draftNewer]);
  const people = usage.data?.people ?? [];
  return (
    <Drawer title={t.name} onClose={onClose} width={760}
      footer={<div className="row tight">
        <Link to={`/signatures/${t.id}`} className="btn">{canEdit ? "Edit design" : "View design"}</Link>
        {canAssign && <button className="secondary" onClick={onAssign}>Assign to people</button>}
        {canEdit && t.latest?.design && <button className="secondary" onClick={onDuplicate}>Duplicate</button>}
        <Link to={`/rules?template=${t.id}`} className="btn ghost">Rules</Link>
      </div>}>
      {t.description && <p className="sub" style={{ marginTop: 0 }}>{t.description}</p>}
      <dl className="facts">
        <div><dt>Profile</dt><dd><ProfilePicker t={t} canEdit={canEdit} /></dd></div>
        <div><dt>Status</dt><dd><Status t={t} /></dd></div>
        <div><dt>Live version</dt><dd>{t.live_version ? `v${t.live_version}` : "Not live yet"}</dd></div>
        <div><dt>Checks</dt><dd>{score ? <ScoreBadge score={score.score} grade={score.grade} /> : <span className="sub">Scored once live</span>}
          {t.integrity === true && <> <Badge tone="good">Sealed</Badge></>}{t.integrity === false && <> <Badge tone="bad">Tampered: blocked</Badge></>}</dd></div>
        <div><dt>Editor</dt><dd>{t.latest?.design ? "Designer" : "Older HTML (preview only)"}</dd></div>
      </dl>

      <div className="section">
        <h3>{draftNewer ? "Live now" : "Preview"} <span className="sub">as {me.name} would send it</span></h3>
        {t.live_html ? (live === null ? <p className="sub">Loading…</p> : <>
          <SignaturePreview html={live} height={240} />
          <CopyActions signatureHtml={live} name={t.name} small plain={t.kind === "plain"} />
          <div className="row tight" style={{ marginTop: 8 }}>
            <DownloadMenu name={t.name} formats={["htm", "outlook", "html", "txt", "json"]}
              path={(f) => `/templates/${t.id}/export?format=${f}${f === "json" ? "" : `&person=${encodeURIComponent(me.email)}`}`} />
            <span className="sub">Filled in with your details; the SignGuard file keeps the design for import.</span>
          </div>
          <h3 className="section">Live check</h3>
          <p className="sub" style={{ marginTop: 0 }}>Opens every picture and link in this signature as it's sent: broken images, stretched or blurry logos, dark-mode problems, dead links, mismatched icons and missing details.</p>
          <LiveCheck templateId={t.id} people={everyone} defaultPerson={me.email} />
        </>) : <p className="sub">Not live yet: nobody gets this signature until it's approved.</p>}
      </div>
      {draftNewer && (
        <div className="section">
          <h3>Newer version v{t.latest!.number} <StateBadge state={t.latest!.status} /></h3>
          {draft === null ? <p className="sub">Loading…</p> : <SignaturePreview html={draft} height={240} />}
          <p className="sub">{t.latest!.status === "pending" ? "Waiting for approval; people get it once it's approved." : "A draft: submit it for approval when it's ready."}</p>
        </div>
      )}

      <div className="section">
        <h3>Who gets it now <span className="sub">{usage.data ? `${people.length} ${people.length === 1 ? "person" : "people"}` : ""}</span></h3>
        <p className="sub">{rules.length ? <>Rules that pick it: {rules.map((r) => <Link key={r.id} to={`/rules?edit=${r.id}`} className={`rule-chip ${r.enabled ? "" : "off"}`}>{r.name}</Link>)}</> : "No rule picks it."}</p>
        {usage.error ? <ErrorNote error={usage.error} /> : !usage.data ? <p className="sub">Working it out…</p> : people.length === 0 ? (
          <p className="note warn">Nobody gets this signature right now{t.live_version ? ": an earlier rule wins for everyone, or no rule uses it." : " (it isn't live)."}</p>
        ) : (
          <table className="table compact">
            <thead><tr><th>Person</th><th>Department</th><th>When</th></tr></thead>
            <tbody>{people.slice(0, 100).map((p) => (
              <tr key={p.email}><td>{p.name}<div className="sub">{p.email}</div></td><td>{p.department || <span className="sub">–</span>}</td>
                <td>{p.cases.map((c) => <Badge key={c}>{CASE_LABEL[c] ?? c}</Badge>)}</td></tr>
            ))}</tbody>
          </table>
        )}
      </div>

      <div className="section">
        <h3>Versions</h3>
        {!versions.data ? <p className="sub">Loading…</p> : (
          <ol className="version-list">
            {versions.data.map((v) => (
              <li key={v.id}><b>v{v.number}</b> <StateBadge state={v.status} /> <span className="sub">by {v.created_by}, {fmt(v.created_at)}
                {v.decided_by && <> · {v.status === "rejected" ? "rejected" : "approved"} by {v.decided_by}{v.decided_at ? `, ${fmt(v.decided_at)}` : ""}</>}</span>
                {v.note && <div className="sub">Reason: {v.note}</div>}</li>
            ))}
          </ol>
        )}
        {versions.data && versions.data.length > 1 && (
          <CompareVersions templateId={t.id} versions={versions.data} value={cmp} onChange={setCmp} />
        )}
      </div>
    </Drawer>
  );
}

interface Comparison {
  a: { number: number; status: string; score: number; grade: string; preview: string; created_by: string };
  b: { number: number; status: string; score: number; grade: string; preview: string; created_by: string };
  changes: { kind: "added" | "removed" | "changed" | "moved" | "same"; text: string }[];
}

/** Two versions side by side, and what changed between them element by element. */
function CompareVersions({ templateId, versions, value, onChange }: {
  templateId: number; versions: Version[]; value: { a: number; b: number } | null; onChange: (v: { a: number; b: number } | null) => void;
}) {
  const pick = value ?? { a: versions[1].id, b: versions[0].id };
  const [open, setOpen] = useState(false);
  const result = useLoad(() => (open ? api<Comparison>(`/templates/${templateId}/compare?a=${pick.a}&b=${pick.b}`) : Promise.resolve(null)), [open, pick.a, pick.b]);
  const label = (id: number) => { const v = versions.find((x) => x.id === id); return v ? `v${v.number} (${v.status})` : ""; };
  const mark = { added: "+", removed: "−", changed: "~", moved: "↔", same: "=" };
  return (
    <div className="compare">
      <div className="row tight">
        <strong>Compare</strong>
        <select aria-label="Older version" value={pick.a} onChange={(e) => onChange({ ...pick, a: Number(e.target.value) })}>
          {versions.map((v) => <option key={v.id} value={v.id}>{label(v.id)}</option>)}</select>
        <span>with</span>
        <select aria-label="Newer version" value={pick.b} onChange={(e) => onChange({ ...pick, b: Number(e.target.value) })}>
          {versions.map((v) => <option key={v.id} value={v.id}>{label(v.id)}</option>)}</select>
        {!open && <button className="secondary small" onClick={() => setOpen(true)}>Compare</button>}
      </div>
      {open && (result.error ? <ErrorNote error={result.error} /> : !result.data ? <p className="sub">Comparing…</p> : (
        <>
          <ul className="change-list">
            {result.data.changes.map((c, i) => <li key={i} className={`chg ${c.kind}`}><span aria-hidden="true">{mark[c.kind]}</span> {c.text}</li>)}
          </ul>
          <div className="compare-grid">
            {([result.data.a, result.data.b]).map((v, i) => (
              <div key={i}>
                <div className="row tight"><b>v{v.number}</b> <StateBadge state={v.status} /> <ScoreBadge score={v.score} grade={v.grade} /></div>
                <SignaturePreview html={v.preview} height={200} />
              </div>
            ))}
          </div>
        </>
      ))}
    </div>
  );
}

