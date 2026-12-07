import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { api, fmtDate, type Employee } from "../api";
import {
  Badge, Drawer, EmailPreview, EmptyState, ErrorNote, ImageUpload, Page, Skeleton, StateBadge, Toggle,
  photoFile, useAction, useConfirm, useLoad, type PreviewLook,
} from "../ui";

// ---------------------------------------------------------------- types

interface Catalogue {
  occasions: Record<string, string>; tones: Record<string, string>; languages: string[];
  placeholders: Record<string, string>; engine: "claude" | "built-in";
  can_manage: boolean; can_approve: boolean; approval_mode: string;
  categories: Record<string, string[]>; to_someone: string[]; favourite_templates: number[];
}
interface Wording { subject: string; message: string; fixes?: string[] }
interface OTemplate {
  id: number; name: string; occasion: string; occasion_label: string; tone: string; language: string;
  subject: string; message: string; variants: Wording[]; signature_template_id: number | null; signature_name: string | null;
  signature_live: boolean; image_url: string; image_alt: string; cta_text: string; cta_url: string;
  departments: string; people: string; status: string; decision_note: string; created_by: string; updated_by: string;
  submitted_by: string; decided_by: string; updated_at: string; uses: number; fixes?: string[];
}
interface Person { id: number; name: string; email: string; job_title: string; department: string }
interface Composed {
  subject: string; message: string; message_html: string; signature_html: string; html: string;
  signature_template?: string | null; fixes: string[]; warnings: string[]; usable?: boolean;
  blocking?: string[]; ready?: boolean; choices?: { id: number; name: string }[]; recipient_type?: string;
}
interface Sent {
  id: number; recipients: string; cc: string; subject: string; status: "sending" | "sent" | "failed"; error: string;
  attempts: number; created_at: string; sent_at: string | null; can_retry: boolean; verification_code: string; signature_name: string;
}
interface MailStatus { configured: boolean; help: string; permission: string }
interface Run {
  id: number; occasion: string; occasion_label: string; tone: string; language: string; prompt: string; notes: string;
  engine: string; variants: Wording[]; favourite: boolean; created_at: string;
}
interface CalItem {
  key: string; date: string; occasion: string; label: string; years: number | null; title: string;
  employee: (Person & { manager_email: string }) | null; day_id?: number; countries?: string;
  suggestions: { id: number; name: string }[]; schedules: number[];
}
interface Schedule {
  id: number; template_id: number; template_name: string; occasion: string; occasion_label: string; sender_email: string;
  day: string; honoree_id: number | null; honoree_name: string; recipients: string; note: string; status: string; due?: boolean;
}
interface Day { id: number; name: string; occasion: string; day: string; yearly: boolean; countries: string; template_id: number | null }
interface DatesRow { id: number; name: string; email: string; department: string; birthday: string; joined_on: string | null; wedding_anniversary: string; celebrate: boolean }

// Each occasion's colour and mark: the tiles and calendar use them.
const LOOK: Record<string, [string, string]> = {
  birthday: ["🎂", "#e8590c"], work_anniversary: ["🏅", "#1f62c9"], wedding_anniversary: ["💍", "#c2255c"],
  festival: ["🪔", "#d9480f"], onboarding: ["👋", "#0c8599"], promotion: ["🚀", "#5f3dc4"], achievement: ["🏆", "#b08900"],
  farewell: ["🌅", "#e67700"], retirement: ["🌿", "#2b8a3e"], congratulations: ["🎉", "#d6336c"],
  customer_appreciation: ["🤝", "#1971c2"], announcement: ["📣", "#364fc7"],
  meeting_follow_up: ["📝", "#0b7285"], business_introduction: ["💼", "#495057"], marketing: ["📈", "#c92a2a"],
  professional: ["✉️", "#1864ab"], custom: ["✍️", "#7048e8"],
};
const mark = (o: string) => LOOK[o]?.[0] ?? "✉️";
const hue = (o: string) => LOOK[o]?.[1] ?? "#1f62c9";

function useCatalogue() {
  return useLoad(() => api<Catalogue>("/occasions/catalogue"));
}

/** Waits until the inputs stop changing, then loads (previews follow typing without a request per key). */
function useDebounced<T>(value: T, ms = 400): T {
  const [v, setV] = useState(value);
  useEffect(() => { const t = setTimeout(() => setV(value), ms); return () => clearTimeout(t); }, [value, ms]);
  return v;
}

// ---------------------------------------------------------------- page

type Tab = "write" | "library" | "auto" | "calendar" | "dates" | "mine" | "settings";

export default function Occasions({ me }: { me: Employee }) {
  const cat = useCatalogue();
  const [params, setParams] = useSearchParams();
  const c = cat.data;
  const tabs: [Tab, string, boolean][] = [
    ["write", "Write a message", true], ["library", "Template library", true], ["auto", "Automatic", !!c?.can_manage],
    ["calendar", "Calendar", !!c?.can_manage], ["dates", "People's dates", !!c?.can_manage],
    ["mine", "My occasions", true], ["settings", "Settings", me.role === "admin"],
  ];
  const tab = (tabs.find(([k, , ok]) => ok && k === params.get("tab"))?.[0]) ?? "write";
  const go = (t: Tab, extra: Record<string, string> = {}) => setParams({ tab: t, ...extra });

  return (
    <Page title="Occasions" wide
      intro="Birthday, anniversary, festival and announcement emails: wording written for the occasion, a matching signature, and a preview before anything is sent. You always send the email yourself.">
      <ErrorNote error={cat.error} />
      <nav className="tabs" role="tablist">
        {tabs.filter(([, , ok]) => ok).map(([k, label]) => (
          <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => go(k)}>{label}</button>
        ))}
      </nav>
      {!c ? <Skeleton lines={6} /> : (
        <>
          {tab === "write" && <Studio cat={c} me={me} />}
          {tab === "library" && <Library cat={c} me={me} />}
          {tab === "auto" && c.can_manage && <AutoRules me={me} />}
          {tab === "calendar" && c.can_manage && <Calendar cat={c} />}
          {tab === "dates" && c.can_manage && <PeopleDates />}
          {tab === "mine" && <Mine onOpen={(id) => go("write", { schedule: String(id) })} />}
          {tab === "settings" && me.role === "admin" && <Settings />}
        </>
      )}
    </Page>
  );
}

// ---------------------------------------------------------------- shared pieces

function OccasionTiles({ cat, value, onPick, counts }: { cat: Catalogue; value: string; onPick: (o: string) => void; counts?: Record<string, number> }) {
  const groups = Object.entries(cat.categories ?? { "": Object.keys(cat.occasions) });
  return (
    <div role="radiogroup" aria-label="Purpose">
      {groups.map(([group, keys]) => (
        <div key={group}>
          {group && <div className="occ-group">{group}</div>}
          <div className="occ-tiles">
            {keys.filter((k) => cat.occasions[k]).map((k) => (
              <button key={k} type="button" role="radio" aria-checked={value === k} className={`occ-tile ${value === k ? "on" : ""}`}
                style={{ ["--occ" as string]: hue(k) }} onClick={() => onPick(k)}>
                <span className="occ-mark" aria-hidden="true">{mark(k)}</span>
                <span className="occ-label">{cat.occasions[k]}</span>
                {counts && <span className="occ-count">{counts[k] ? `${counts[k]} template${counts[k] > 1 ? "s" : ""}` : "No templates"}</span>}
              </button>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

function PersonPicker({ value, onChange, label = "Who it's about" }: { value: Person | null; onChange: (p: Person | null) => void; label?: string }) {
  const [q, setQ] = useState("");
  const dq = useDebounced(q, 250);
  const found = useLoad(() => (dq.trim() ? api<Person[]>(`/occasions/people?q=${encodeURIComponent(dq.trim())}`) : Promise.resolve([])), [dq]);
  if (value) {
    return (
      <div className="field">{label}
        <div className="person-chip"><span className="avatar">{value.name.split(" ").map((w) => w[0]).slice(0, 2).join("")}</span>
          <span><strong>{value.name}</strong><span className="sub">{[value.job_title, value.department].filter(Boolean).join(" · ")}</span></span>
          <button className="link-button" onClick={() => onChange(null)}>Change</button></div>
      </div>
    );
  }
  return (
    <div className="field person-search">{label}
      <input value={q} placeholder="Search a colleague by name or email" onChange={(e) => setQ(e.target.value)} aria-label={label} />
      {q.trim() && (found.data?.length ? (
        <ul className="person-results" role="listbox">
          {found.data.map((p) => (
            <li key={p.id}><button type="button" role="option" aria-selected={false} onClick={() => { onChange(p); setQ(""); }}>
              <strong>{p.name}</strong> <span className="sub">{[p.job_title, p.department].filter(Boolean).join(" · ")}</span>
            </button></li>
          ))}
        </ul>
      ) : found.data && <div className="sub">No one found. For a customer or someone outside, type their name below instead.</div>)}
    </div>
  );
}

function LookSwitch({ look, setLook }: { look: PreviewLook; setLook: (l: PreviewLook) => void }) {
  return (
    <div className="seg" role="group" aria-label="Preview">
      {([["desktop", "Desktop"], ["mobile", "Phone"], ["dark", "Dark mode"]] as [PreviewLook, string][]).map(([k, t]) => (
        <button key={k} type="button" className={look === k ? "on" : ""} aria-pressed={look === k} onClick={() => setLook(k)}>{t}</button>
      ))}
    </div>
  );
}

/** The email as the recipient opens it: header lines, then the message and the signature. */
function MailWindow({ from, to, subject, html, look, height = 520, children }: { from: string; to: string; subject: string; html: string; look: PreviewLook; height?: number; children?: ReactNode }) {
  return (
    <div className="mail-window">
      <div className="mail-head">
        <div><span>From</span>{from}</div>
        <div><span>To</span>{to || <em className="sub">Recipients you add in Outlook</em>}</div>
        <div className="mail-subject"><span>Subject</span>{subject || <em className="sub">No subject yet</em>}</div>
      </div>
      <EmailPreview html={html} look={look} height={height} />
      {children}
    </div>
  );
}

function Notices({ fixes, warnings }: { fixes?: string[]; warnings?: string[] }) {
  return (
    <>
      {!!fixes?.length && <div className="note info" role="status"><strong>Fixed automatically:</strong> {fixes.join("; ")}.</div>}
      {warnings?.map((w) => <div key={w} className="note warn">{w}</div>)}
    </>
  );
}

function Placeholders({ cat, onInsert }: { cat: Catalogue; onInsert: (p: string) => void }) {
  return (
    <div className="chips" aria-label="Insert a detail">
      {Object.entries(cat.placeholders).map(([k, d]) => (
        <button key={k} type="button" className="chip small" title={d} onClick={() => onInsert(`{{${k}}}`)}>{k.replace(/_/g, " ")}</button>
      ))}
    </div>
  );
}

/** AI (or ready-made) wording: three variations to pick from. Every run goes into the person's prompt history. */
function WordingGenerator({ cat, occasion, onPick, compact, onOccasion }: {
  cat: Catalogue; occasion: string; onPick: (w: Wording, all: Wording[], runId: number | null) => void; compact?: boolean;
  onOccasion?: (o: string) => void;
}) {
  const [tone, setTone] = useState("warm");
  const [language, setLanguage] = useState("English");
  const [notes, setNotes] = useState("");
  const [prompt, setPrompt] = useState("");
  const [result, setResult] = useState<{ engine: string; variants: Wording[]; notice: string; run_id: number | null } | null>(null);
  const [showHistory, setShowHistory] = useState<"" | "recent" | "starred">("");
  const [historyTick, setHistoryTick] = useState(0);
  const history = useLoad(() => (showHistory ? api<Run[]>(`/occasions/history${showHistory === "starred" ? "?favourites=true" : ""}`) : Promise.resolve([])), [showHistory, historyTick]);
  const { run, busy, Notes } = useAction();
  const custom = occasion === "custom";
  const generate = () => run(async () => {
    setResult(await api("/occasions/generate", { body: { occasion, tone, language, notes, prompt: custom ? prompt : "", count: 3 } }));
    setHistoryTick((n) => n + 1);
  });
  const star = (r: Run) => run(async () => { await api(`/occasions/history/${r.id}/favourite`, { method: "PUT", body: { favourite: !r.favourite } }); setHistoryTick((n) => n + 1); });
  const forget = (r: Run) => run(async () => { await api(`/occasions/history/${r.id}`, { method: "DELETE" }); setHistoryTick((n) => n + 1); });
  const reuse = (r: Run) => {
    onOccasion?.(r.occasion);
    setTone(r.tone); setLanguage(r.language); setNotes(r.notes); setPrompt(r.prompt);
    setResult({ engine: r.engine, variants: r.variants, notice: "", run_id: r.id });
    setShowHistory("");
  };
  useEffect(() => setResult((r) => (r && r.run_id ? r : null)), [occasion]);
  return (
    <div className={`wording ${compact ? "compact" : ""}`}>
      {custom && (
        <label className="field">What should the email say?
          <textarea rows={3} value={prompt} maxLength={1000} placeholder="e.g. Thank our logistics partner for delivering the server racks two days early, and ask for a call about next quarter"
            onChange={(e) => setPrompt(e.target.value)} />
        </label>
      )}
      <div className="form-grid">
        <label className="field">Tone<select value={tone} onChange={(e) => setTone(e.target.value)}>
          {Object.entries(cat.tones).map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select></label>
        <label className="field">Language<select value={language} onChange={(e) => setLanguage(e.target.value)}>
          {cat.languages.map((l) => <option key={l}>{l}</option>)}</select></label>
        <label className="field span">Anything to mention (optional)<input value={notes} maxLength={500} placeholder="e.g. led the Q3 launch; loves cricket"
          onChange={(e) => setNotes(e.target.value)} /></label>
      </div>
      <div className="row">
        <button type="button" onClick={generate} disabled={busy || (custom && !prompt.trim())}>
          {busy ? "Writing…" : result ? "↻ Regenerate" : cat.engine === "claude" ? "✨ Write with AI" : "Suggest wording"}</button>
        <span className="sub">{cat.engine === "claude" ? "Written by Claude, then checked and tidied by SignGuard." : "AI isn't set up (no ANTHROPIC_API_KEY): ready-made English wording is used, and custom prompts give a blank starting point."}</span>
      </div>
      <div className="row">
        <button type="button" className={`link-button ${showHistory === "recent" ? "on" : ""}`} onClick={() => setShowHistory(showHistory === "recent" ? "" : "recent")}>Recent prompts</button>
        <button type="button" className={`link-button ${showHistory === "starred" ? "on" : ""}`} onClick={() => setShowHistory(showHistory === "starred" ? "" : "starred")}>★ Starred</button>
      </div>
      {showHistory && (
        <div className="prompt-history">
          {history.data === null ? <Skeleton lines={2} /> : history.data.length === 0 ? (
            <div className="sub">{showHistory === "starred" ? "Nothing starred yet. Star a prompt in Recent to keep it." : "No prompts yet. What you generate shows here."}</div>
          ) : history.data.map((r) => (
            <div key={r.id} className="prompt-run">
              <button type="button" className="icon star" aria-pressed={r.favourite} aria-label={r.favourite ? "Unstar" : "Star"} onClick={() => star(r)}>{r.favourite ? "★" : "☆"}</button>
              <span className="prompt-run-text"><strong>{r.occasion_label}</strong>{" · "}{cat.tones[r.tone] ?? r.tone}{r.language !== "English" ? ` · ${r.language}` : ""}
                {(r.prompt || r.notes) && <span className="sub">{r.prompt || r.notes}</span>}
                <span className="sub">{fmtDate(r.created_at)}{r.engine === "claude" ? " · AI" : " · ready-made"}</span></span>
              <button type="button" className="small secondary" onClick={() => reuse(r)}>Use again</button>
              <button type="button" className="icon" aria-label="Remove from history" onClick={() => forget(r)}>✕</button>
            </div>
          ))}
        </div>
      )}
      <Notes />
      {result?.notice && <div className="note warn">{result.notice}</div>}
      {result && (
        <div className="variations">
          {result.variants.map((v, i) => (
            <button key={i} type="button" className="variation" onClick={() => onPick(v, result.variants, result.run_id ?? null)}>
              <span className="variation-n">Option {i + 1}</span>
              <strong>{v.subject}</strong>
              <span className="variation-body">{v.message}</span>
              {!!v.fixes?.length && <span className="sub">Fixed: {v.fixes.join("; ")}</span>}
              <span className="variation-use">Use this</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- write a message

function Studio({ cat, me }: { cat: Catalogue; me: Employee }) {
  const [params] = useSearchParams();
  const scheduleId = Number(params.get("schedule")) || null;
  const schedule = useLoad(() => (scheduleId ? api<Schedule[]>("/occasions/mine").then((l) => l.find((s) => s.id === scheduleId) ?? null) : Promise.resolve(null)), [scheduleId]);
  const [occasion, setOccasion] = useState("birthday");
  const templates = useLoad(() => api<OTemplate[]>(`/occasions/templates?occasion=${occasion}`), [occasion]);
  const usableList = (templates.data ?? []).filter((t) => t.status === "approved");
  const [templateId, setTemplateId] = useState<number | null>(null);
  const [person, setPerson] = useState<Person | null>(null);
  const [name, setName] = useState("");
  const [title, setTitle] = useState("");
  const [festival, setFestival] = useState("");
  const [when, setWhen] = useState("");
  const [years, setYears] = useState("");
  const [to, setTo] = useState("");
  const [subject, setSubject] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [look, setLook] = useState<PreviewLook>("desktop");
  const [copied, setCopied] = useState("");
  const [choice, setChoice] = useState<number | null>(null);
  const [runId, setRunId] = useState<number | null>(null);
  const [favs, setFavs] = useState<number[]>(cat.favourite_templates ?? []);
  const [cc, setCc] = useState("");
  const mail = useLoad(() => api<MailStatus>("/mail/status"));
  const [sentTick, setSentTick] = useState(0);
  const sentList = useLoad(() => api<Sent[]>("/mail/sent"), [sentTick]);
  const [sending, setSending] = useState(false);
  const [sendResult, setSendResult] = useState<{ ok: boolean; text: string } | null>(null);
  const toSomeone = (cat.to_someone ?? ["customer_appreciation"]).includes(occasion);

  // Opened from "My occasions": the prepared message.
  useEffect(() => {
    const s = schedule.data;
    if (!s) return;
    setOccasion(s.occasion); setTemplateId(s.template_id); setTo(s.recipients);
    setWhen(s.day); setSubject(null); setMessage(null);
  }, [schedule.data]);
  useEffect(() => {
    if (templateId && !usableList.some((t) => t.id === templateId) && templates.data && !schedule.data) setTemplateId(null);
    if (!templateId && usableList.length) setTemplateId(usableList[0].id);
  }, [templates.data]); // eslint-disable-line react-hooks/exhaustive-deps

  const t = usableList.find((x) => x.id === templateId) ?? null;
  const sorted = [...usableList].sort((a, b) => Number(favs.includes(b.id)) - Number(favs.includes(a.id)));
  const toggleFav = async (id: number) => {
    const on = !favs.includes(id);
    setFavs((f) => (on ? [...f, id] : f.filter((x) => x !== id)));
    try { await api(`/occasions/templates/${id}/favourite`, { method: "PUT", body: { favourite: on } }); }
    catch { setFavs((f) => (on ? f.filter((x) => x !== id) : [...f, id])); }
  };
  const request = useDebounced(JSON.stringify({
    template_id: templateId, occasion, subject, message, honoree_id: person?.id ?? null, honoree_name: person ? "" : name,
    honoree_title: person ? "" : title, festival_name: festival, occasion_date: when || null, years: years ? Number(years) : null,
    recipients: to.split(/[;,\s]+/).filter(Boolean), schedule_id: scheduleId, choice,
  }));
  const preview = useLoad(() => api<Composed>("/occasions/compose", { body: JSON.parse(request) }), [request]);

  const pickTemplate = (id: number | null) => { setTemplateId(id); setSubject(null); setMessage(null); setRunId(null); };
  const shownSubject = subject ?? t?.subject ?? "";
  const shownMessage = message ?? t?.message ?? "";

  const recipients = to.split(/[;,\s]+/).filter(Boolean);
  const send = async () => {
    setSending(true); setSendResult(null);
    try {
      const r = await api<Sent>("/occasions/send", { body: { ...JSON.parse(request), cc: cc.split(/[;,\s]+/).filter(Boolean), run_id: runId } });
      setSendResult(r.status === "sent"
        ? { ok: true, text: `Sent to ${r.recipients}${r.cc ? `, cc ${r.cc}` : ""}. Microsoft accepted it for delivery; it's in your Sent Items.` }
        : { ok: false, text: `Not sent: ${r.error}` });
      setSentTick((n) => n + 1);
    } catch (e) { setSendResult({ ok: false, text: `Not sent: ${(e as Error).message}` }); }
    finally { setSending(false); }
  };
  const retry = async (id: number) => {
    try { await api(`/mail/sent/${id}/retry`, { method: "POST" }); } catch { /* the list shows the result */ }
    setSentTick((n) => n + 1);
  };

  const copy = async () => {
    const p = preview.data;
    if (!p || !p.ready) return;
    try {
      const text = `${p.message}\n\n`;
      await navigator.clipboard.write([new ClipboardItem({
        "text/html": new Blob([p.html], { type: "text/html" }), "text/plain": new Blob([text], { type: "text/plain" }),
      })]);
      setCopied("Approved and copied. Paste it into a new email, then add the subject.");
      api("/occasions/used", { body: t ? { template_id: t.id, schedule_id: scheduleId } : { run_id: runId } }).catch(() => undefined);
    } catch {
      setCopied("Your browser didn't allow copying. Select the preview and copy it instead.");
    }
  };

  return (
    <div className="studio">
      <section className="studio-pane">
        <h2>1. Purpose</h2>
        {schedule.data && <div className="note info">Prepared by HR for {fmtDate(schedule.data.day)}{schedule.data.honoree_name ? `: ${schedule.data.honoree_name}` : ""}{schedule.data.note ? `. ${schedule.data.note}` : ""}</div>}
        <OccasionTiles cat={cat} value={occasion} onPick={(o) => { setOccasion(o); pickTemplate(null); }} />
        <h2>2. Template</h2>
        {templates.data === null ? <Skeleton lines={2} /> : usableList.length ? (
          <div className="tpl-pick">
            {sorted.map((x) => (
              <div key={x.id} className="tpl-row">
                <button type="button" className={`tpl-option ${x.id === templateId ? "on" : ""}`} onClick={() => pickTemplate(x.id)}>
                  {x.image_url ? <img src={x.image_url} alt="" /> : <span className="tpl-mark" style={{ background: hue(x.occasion) }}>{mark(x.occasion)}</span>}
                  <span><strong>{x.name}</strong><span className="sub">{x.signature_name ? `Signature: ${x.signature_name}` : "Your usual signature"}{x.cta_text ? ` · Button: ${x.cta_text}` : ""}</span></span>
                </button>
                <button type="button" className="icon star" aria-pressed={favs.includes(x.id)} aria-label={favs.includes(x.id) ? `Unstar ${x.name}` : `Star ${x.name}`}
                  onClick={() => toggleFav(x.id)}>{favs.includes(x.id) ? "★" : "☆"}</button>
              </div>
            ))}
            <button type="button" className={`tpl-option ${templateId === null ? "on" : ""}`} onClick={() => pickTemplate(null)}>
              <span className="tpl-mark plain">✎</span><span><strong>My own words</strong><span className="sub">Your usual signature, no image</span></span>
            </button>
          </div>
        ) : <EmptyState title={`No approved ${cat.occasions[occasion].toLowerCase()} templates shared with you yet`} detail="You can still write your own message below." />}
      </section>

      <section className="studio-pane">
        <h2>3. Details</h2>
        {toSomeone || occasion === "announcement" ? null : (
          <PersonPicker value={person} onChange={setPerson} />
        )}
        {!person && (
          <div className="form-grid">
            <label className="field">{toSomeone ? "Who it's to" : "Or type a name"}<input value={name} placeholder={toSomeone ? "Their full name" : ""} onChange={(e) => setName(e.target.value)} /></label>
            {occasion !== "announcement" && <label className="field">Their title (optional)<input value={title} onChange={(e) => setTitle(e.target.value)} /></label>}
          </div>
        )}
        <div className="form-grid">
          {occasion === "festival" && <label className="field">Festival or day<input value={festival} placeholder="Diwali" onChange={(e) => setFestival(e.target.value)} /></label>}
          <label className="field">Date<input type="date" value={when} onChange={(e) => setWhen(e.target.value)} /></label>
          {occasion === "work_anniversary" && <label className="field">Years<input type="number" min={1} max={80} value={years} placeholder={person ? "From joining date" : ""} onChange={(e) => setYears(e.target.value)} /></label>}
          <label className="field span">To<input value={to} placeholder="name@company.com, another@company.com" onChange={(e) => setTo(e.target.value)} /></label>
          <label className="field span">Cc (optional)<input value={cc} placeholder="name@company.com" onChange={(e) => setCc(e.target.value)} /></label>
        </div>
        <h2>4. Wording</h2>
        <details className="gen-box" open={occasion === "custom" || !usableList.length || undefined}>
          <summary>{cat.engine === "claude" ? "✨ Write new wording with AI" : "Suggest other wording"}</summary>
          <WordingGenerator cat={cat} occasion={occasion} compact onOccasion={(o) => { if (o !== occasion) { setOccasion(o); setTemplateId(null); } }}
            onPick={(w, _all, id) => { setSubject(w.subject); setMessage(w.message); setRunId(id); }} />
        </details>
        <label className="field">Subject<input value={shownSubject} onChange={(e) => setSubject(e.target.value)} /></label>
        <label className="field">Message<textarea rows={9} value={shownMessage} onChange={(e) => setMessage(e.target.value)} /></label>
        <Placeholders cat={cat} onInsert={(p) => setMessage(`${shownMessage}${shownMessage.endsWith(" ") || !shownMessage ? "" : " "}${p}`)} />
        {t && t.variants.length > 0 && (
          <div className="row"><span className="sub">Other approved wording:</span>
            {t.variants.map((v, i) => <button key={i} type="button" className="chip small" onClick={() => { setSubject(v.subject); setMessage(v.message); }}>Option {i + 2}</button>)}
            {(subject !== null || message !== null) && <button type="button" className="link-button" onClick={() => { setSubject(null); setMessage(null); }}>Back to the template's wording</button>}
          </div>
        )}
      </section>

      <section className="studio-pane preview-pane">
        <div className="row between"><h2 style={{ margin: 0 }}>5. Preview</h2><LookSwitch look={look} setLook={setLook} /></div>
        <ErrorNote error={preview.error} />
        <MailWindow from={`${me.name} <${me.email}>`} to={to} subject={preview.data?.subject ?? ""} html={preview.data?.html ?? ""} look={look} />
        {preview.data && <Notices fixes={preview.data.fixes} warnings={preview.data.warnings} />}
        {preview.data && (
          <div className="row">
            <span className="sub">Signature: <strong>{preview.data.signature_template ?? "none"}</strong></span>
            {!!preview.data.choices?.length && (
              <label className="field inline">Use another
                <select value={choice ?? ""} onChange={(e) => setChoice(e.target.value ? Number(e.target.value) : null)}>
                  <option value="">{t?.signature_name ? `Template's (${t.signature_name})` : "The usual one"}</option>
                  {preview.data.choices.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select></label>
            )}
          </div>
        )}
        <div className="send-box">
          <strong>6. Approve and send</strong>
          {preview.data && (preview.data.ready ? (
            <div className="note good" role="status">Ready: subject, message and signature passed SignGuard's checks.</div>
          ) : (
            <div className="note bad" role="alert"><strong>Fix before sending:</strong>
              <ul>{(preview.data.blocking ?? []).map((b) => <li key={b}>{b}</li>)}{!preview.data.signature_html && <li>No signature applies to this email</li>}</ul></div>
          ))}
          {mail.data && !mail.data.configured && <div className="note warn">Sending from SignGuard isn't set up: {mail.data.help}</div>}
          <div className="row">
            <button type="button" onClick={send} disabled={sending || !preview.data?.ready || !recipients.length || !mail.data?.configured}
              title={!recipients.length ? "Add who it's to" : !preview.data?.ready ? "Fix what's listed above first" : ""}>
              {sending ? "Sending…" : "Approve and send"}</button>
            <span className="sub">From your own mailbox ({me.email}), with your signature{preview.data?.recipient_type === "external" ? " and a verification code" : ""}.</span>
          </div>
          {sendResult && <div className={`note ${sendResult.ok ? "good" : "bad"}`} role="status">{sendResult.text}</div>}
          {!!sentList.data?.length && (
            <details className="sent-list" open={sentList.data.some((x) => x.status === "failed")}>
              <summary>Sent from SignGuard ({sentList.data.length})</summary>
              <ul>{sentList.data.slice(0, 10).map((x) => (
                <li key={x.id}>
                  <Badge tone={x.status === "sent" ? "good" : x.status === "failed" ? "bad" : "neutral"}>{x.status === "sent" ? "Sent" : x.status === "failed" ? "Failed" : "Sending"}</Badge>{" "}
                  <strong>{x.subject}</strong> <span className="sub">to {x.recipients} · {fmtDate(x.sent_at ?? x.created_at)}{x.attempts > 1 ? ` · ${x.attempts} tries` : ""}</span>
                  {x.status === "failed" && <div className="sub">{x.error} {x.can_retry && <button type="button" className="link-button" onClick={() => retry(x.id)}>Try again</button>}</div>}
                </li>
              ))}</ul>
            </details>
          )}
          <details className="other-ways"><summary>Other ways to send</summary>
            <p>In Outlook: open a new email, choose <b>SignGuard</b> on the ribbon, then <b>Occasions</b>. The panel checks the message again and puts it into the email; you press Send.</p>
            <div className="row">
              <button type="button" className="secondary" onClick={copy} disabled={!preview.data?.ready}>Approve and copy</button>
              {copied && <span className="sub" role="status">{copied}</span>}
            </div>
          </details>

        </div>
      </section>
    </div>
  );
}

// ---------------------------------------------------------------- library

const BLANK: Omit<OTemplate, "id" | "occasion_label" | "signature_name" | "signature_live" | "status" | "decision_note" | "created_by" | "updated_by" | "submitted_by" | "decided_by" | "updated_at" | "uses"> = {
  name: "", occasion: "birthday", tone: "warm", language: "English", subject: "", message: "", variants: [],
  signature_template_id: null, image_url: "", image_alt: "", cta_text: "", cta_url: "", departments: "", people: "",
};
type Draft = typeof BLANK & { id?: number; status?: string };

function Library({ cat, me }: { cat: Catalogue; me: Employee }) {
  const list = useLoad(() => api<OTemplate[]>("/occasions/templates"));
  const [filter, setFilter] = useState("all");
  const [edit, setEdit] = useState<Draft | null>(null);
  const [rejecting, setRejecting] = useState<OTemplate | null>(null);
  const [reason, setReason] = useState("");
  const [ask, dialog] = useConfirm();
  const { run, busy, Notes } = useAction(() => list.reload());
  const rows = (list.data ?? []).filter((t) => filter === "all" || (filter === "pending" ? t.status === "pending" : t.occasion === filter));
  const counts = useMemo(() => (list.data ?? []).reduce<Record<string, number>>((m, t) => ({ ...m, [t.occasion]: (m[t.occasion] ?? 0) + 1 }), {}), [list.data]);
  const pending = (list.data ?? []).filter((t) => t.status === "pending").length;
  const ownWork = (t: OTemplate) => [t.created_by, t.updated_by, t.submitted_by].includes(me.email);
  const canApprove = (t: OTemplate) => cat.can_approve && t.status === "pending" && !(cat.approval_mode === "two_admins" && ownWork(t));
  // The starter library: one draft per occasion that isn't in the library yet.
  const missing = Object.keys(cat.occasions).filter((k) => !counts[k]).length;
  const addStarters = () => run(async () => {
    const r = await api<{ added: OTemplate[] }>("/occasions/templates/starters", { method: "POST" });
    return r;
  }, "Starter templates added as drafts. Review each one, then submit it for approval.");

  return (
    <>
      <Notes />
      <ErrorNote error={list.error} />
      <div className="row between">
        <div className="chips">
          <button className={`chip ${filter === "all" ? "selected" : ""}`} onClick={() => setFilter("all")}>All</button>
          {cat.can_manage && <button className={`chip ${filter === "pending" ? "selected" : ""}`} onClick={() => setFilter("pending")}>Waiting for approval{pending ? ` (${pending})` : ""}</button>}
          {Object.entries(cat.occasions).filter(([k]) => counts[k]).map(([k, label]) => (
            <button key={k} className={`chip ${filter === k ? "selected" : ""}`} onClick={() => setFilter(k)}>{mark(k)} {label}</button>
          ))}
        </div>
        {cat.can_manage && <span className="row tight">
          {missing > 0 && <button className="secondary" disabled={busy} onClick={addStarters}>Add starter templates ({missing})</button>}
          <button onClick={() => setEdit({ ...BLANK })}>New template</button>
        </span>}
      </div>
      {list.data === null ? <Skeleton lines={4} /> : rows.length === 0 ? (
        <EmptyState title={cat.can_manage ? "No templates here yet" : "No occasion templates are shared with you yet"}
          detail={cat.can_manage ? "Start with the starter library (one ready-made template per occasion, with a greeting banner in your brand colour), or create your own." : "HR adds templates here once they're approved. You can still write your own message."}
          action={cat.can_manage ? <span className="row tight">
            <button disabled={busy} onClick={addStarters}>Add the starter library</button>
            <button className="secondary" onClick={() => setEdit({ ...BLANK })}>New template</button>
          </span> : undefined} />
      ) : (
        <div className="occ-grid">
          {rows.map((t) => (
            <article key={t.id} className="card occ-card" style={{ ["--occ" as string]: hue(t.occasion) }}>
              <div className="occ-card-art">{t.image_url ? <img src={t.image_url} alt={t.image_alt} /> : <span aria-hidden="true">{mark(t.occasion)}</span>}</div>
              <div className="row between" style={{ margin: "12px 0 4px" }}>
                <strong>{t.name}</strong><StateBadge state={t.status} />
              </div>
              <div className="sub">{t.occasion_label} · {cat.tones[t.tone] ?? t.tone} · {t.language}</div>
              <p className="occ-subject">{t.subject || <em>No subject</em>}</p>
              <p className="occ-excerpt">{t.message}</p>
              <div className="details">
                <span>{t.signature_name ? `Signature: ${t.signature_name}${t.signature_live ? "" : " (not live)"}` : "Sender's usual signature"}</span>
                <span>{t.departments || t.people ? `For ${[t.departments, t.people && `${t.people.split(",").length} people`].filter(Boolean).join(", ")}` : "For everyone"}</span>
                <span>Used {t.uses} time{t.uses === 1 ? "" : "s"}</span>
              </div>
              {t.status === "rejected" && t.decision_note && <div className="note bad">Rejected: {t.decision_note}</div>}
              {cat.can_manage && (
                <div className="row">
                  {t.status !== "pending" && <button className="secondary small" onClick={() => setEdit({ ...t })}>Edit</button>}
                  <button className="secondary small" onClick={() => run(() => api(`/occasions/templates/${t.id}/duplicate`, { method: "POST" }), "Copied as a new draft.")}>Duplicate</button>
                  {(t.status === "draft" || t.status === "rejected") && <button className="small" disabled={busy} onClick={() => run(() => api(`/occasions/templates/${t.id}/submit`, { method: "POST" }), cat.approval_mode === "off" ? "Approved (approval is switched off)." : "Sent for approval.")}>Submit for approval</button>}
                  {t.status === "pending" && <button className="secondary small" onClick={() => run(() => api(`/occasions/templates/${t.id}/withdraw`, { method: "POST" }), "Withdrawn to draft.")}>Withdraw</button>}
                  {canApprove(t) && <>
                    <button className="small" onClick={() => run(() => api(`/occasions/templates/${t.id}/decide`, { body: { decision: "approve" } }), "Approved. People it's shared with can use it now.")}>Approve</button>
                    <button className="secondary small" onClick={() => { setRejecting(t); setReason(""); }}>Reject</button>
                  </>}
                  {t.status === "pending" && cat.can_approve && !canApprove(t) && <span className="sub">Another admin approves your own work.</span>}
                  <button className="link-button danger" onClick={async () => (await ask({ title: `Delete "${t.name}"?`, detail: "Templates with calendar days or past messages can't be deleted; edit them instead.", confirm: "Delete", danger: true }))
                    && run(() => api(`/occasions/templates/${t.id}`, { method: "DELETE" }), "Deleted.")}>Delete</button>
                </div>
              )}
            </article>
          ))}
        </div>
      )}
      {rejecting && (
        <Drawer title={`Reject "${rejecting.name}"`} onClose={() => setRejecting(null)} width={480}
          footer={<><button className="secondary" onClick={() => setRejecting(null)}>Cancel</button>
            <button disabled={!reason.trim() || busy} onClick={() => run(() => api(`/occasions/templates/${rejecting.id}/decide`, { body: { decision: "reject", note: reason } }), "Rejected; the author sees your reason.").then((ok) => ok && setRejecting(null))}>Reject</button></>}>
          <label className="field">Why (the author sees this)<textarea rows={4} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
        </Drawer>
      )}
      {edit && <TemplateEditor cat={cat} draft={edit} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); list.reload(); }} />}
      {dialog}
    </>
  );
}

function TemplateEditor({ cat, draft, onClose, onSaved }: { cat: Catalogue; draft: Draft; onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState<Draft>(draft);
  const sigs = useLoad(() => api<{ id: number; name: string; live: boolean }[]>("/occasions/signatures"));
  const [sample, setSample] = useState("Ana Silva");
  const [look, setLook] = useState<PreviewLook>("desktop");
  const [saveOthers, setSaveOthers] = useState(true);
  const { run, busy, Notes } = useAction();
  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setF((x) => ({ ...x, [k]: v }));
  const body = { ...f, id: undefined, status: undefined };
  const req = useDebounced(JSON.stringify({ template: { ...body, name: body.name || "Preview" }, honoree_name: sample, festival_name: f.occasion === "festival" ? "Diwali" : "" }));
  const preview = useLoad(() => api<Composed>("/occasions/preview", { body: JSON.parse(req) }), [req]);
  const save = () => run(async () => {
    await api(f.id ? `/occasions/templates/${f.id}` : "/occasions/templates", { method: f.id ? "PUT" : "POST", body });
    onSaved();
  });
  const wasApproved = draft.status === "approved";

  return (
    <Drawer title={f.id ? `Edit: ${draft.name}` : "New occasion template"} onClose={onClose} width={1180}
      footer={<><span className="sub" style={{ marginRight: "auto" }}>{wasApproved ? "Saving makes this a draft again: it isn't used until it's re-approved." : "Saved as a draft. Submit it for approval from the library."}</span>
        <button className="secondary" onClick={onClose}>Cancel</button><button onClick={save} disabled={busy || !f.name.trim()}>Save draft</button></>}>
      <Notes />
      <div className="editor-split">
        <div>
          <div className="form-grid">
            <label className="field">Name<input value={f.name} placeholder="Birthday, warm (Sales)" onChange={(e) => set("name", e.target.value)} /></label>
            <label className="field">Occasion<select value={f.occasion} onChange={(e) => set("occasion", e.target.value)}>
              {Object.entries(cat.occasions).map(([k, l]) => <option key={k} value={k}>{mark(k)} {l}</option>)}</select></label>
          </div>
          <details className="gen-box" open={!f.subject && !f.message}>
            <summary>{cat.engine === "claude" ? "✨ Write the wording with AI" : "Suggest wording"}</summary>
            <WordingGenerator cat={cat} occasion={f.occasion} onPick={(w, all) => setF((x) => ({
              ...x, subject: w.subject, message: w.message,
              variants: saveOthers ? all.filter((o) => o !== w).map(({ subject, message }) => ({ subject, message })) : x.variants,
            }))} />
            <Toggle checked={saveOthers} onChange={setSaveOthers} label="Keep the other options as alternatives people can switch to" />
          </details>
          <label className="field">Subject<input value={f.subject} onChange={(e) => set("subject", e.target.value)} /></label>
          <label className="field">Message<textarea rows={8} value={f.message} onChange={(e) => set("message", e.target.value)} /></label>
          <Placeholders cat={cat} onInsert={(p) => set("message", `${f.message}${f.message && !f.message.endsWith(" ") ? " " : ""}${p}`)} />
          {f.variants.length > 0 && (
            <div className="alt-list">
              <h3>Alternative wording ({f.variants.length})</h3>
              {f.variants.map((v, i) => (
                <div key={i} className="alt-item"><strong>{v.subject}</strong><span className="sub">{v.message.slice(0, 120)}{v.message.length > 120 ? "…" : ""}</span>
                  <button className="link-button" onClick={() => set("variants", f.variants.filter((_, n) => n !== i))}>Remove</button></div>
              ))}
            </div>
          )}
          <h3>Look</h3>
          <div className="form-grid">
            <label className="field">Signature under the message<select value={f.signature_template_id ?? ""} onChange={(e) => set("signature_template_id", e.target.value ? Number(e.target.value) : null)}>
              <option value="">The sender's usual signature</option>
              {sigs.data?.map((s) => <option key={s.id} value={s.id}>{s.name}{s.live ? "" : " (not live)"}</option>)}</select>
              <small>Make a festive signature in Signatures, approve it, then choose it here.</small></label>
            <label className="field">Greeting image (https)<input value={f.image_url} placeholder="https://" onChange={(e) => set("image_url", e.target.value)} />
              <ImageUpload label="Upload image" crop="free" upload={async (file) => (await api<{ url: string }>("/occasions/images", { body: await photoFile(file) })).url} onUploaded={(u) => set("image_url", u)} /></label>
            {f.image_url && <label className="field span">Describe the image (alt text)<input value={f.image_alt} placeholder="Balloons and a birthday cake" onChange={(e) => set("image_alt", e.target.value)} /></label>}
            <label className="field">Button text (optional)<input value={f.cta_text} maxLength={60} placeholder="See the team photos" onChange={(e) => set("cta_text", e.target.value)} /></label>
            <label className="field">Button link<input value={f.cta_url} placeholder="https://" onChange={(e) => set("cta_url", e.target.value)} /></label>
          </div>
          <h3>Who can use it</h3>
          <div className="form-grid">
            <label className="field">Departments (blank = everyone)<input value={f.departments} placeholder="Sales, HR" onChange={(e) => set("departments", e.target.value)} /></label>
            <label className="field">People (emails)<input value={f.people} placeholder="name@company.com, …" onChange={(e) => set("people", e.target.value)} /></label>
          </div>
        </div>
        <div className="editor-preview">
          <div className="row between"><label className="field" style={{ flex: 1 }}>Preview for<input value={sample} onChange={(e) => setSample(e.target.value)} /></label><LookSwitch look={look} setLook={setLook} /></div>
          <ErrorNote error={preview.error} />
          <MailWindow from="You" to="" subject={preview.data?.subject ?? ""} html={preview.data?.html ?? ""} look={look} height={560} />
          {preview.data && <Notices fixes={preview.data.fixes} warnings={preview.data.warnings} />}
        </div>
      </div>
    </Drawer>
  );
}

// ---------------------------------------------------------------- calendar and scheduling

function Calendar({ cat }: { cat: Catalogue }) {
  const [days, setDays] = useState(30);
  const cal = useLoad(() => api<{ items: CalItem[] }>(`/occasions/calendar?days=${days}`), [days]);
  const schedules = useLoad(() => api<Schedule[]>("/occasions/schedules"));
  const dayList = useLoad(() => api<Day[]>("/occasions/days"));
  const approved = useLoad(() => api<OTemplate[]>("/occasions/templates").then((l) => l.filter((t) => t.status === "approved")));
  const [planning, setPlanning] = useState<CalItem | null>(null);
  const [dayForm, setDayForm] = useState<Partial<Day> | null>(null);
  const [ask, dialog] = useConfirm();
  const reload = () => { cal.reload(); schedules.reload(); dayList.reload(); };
  const { run, busy, Notes } = useAction(reload);
  const byDate = useMemo(() => {
    const m = new Map<string, CalItem[]>();
    for (const i of cal.data?.items ?? []) m.set(i.date, [...(m.get(i.date) ?? []), i]);
    return [...m.entries()];
  }, [cal.data]);
  const waiting = (schedules.data ?? []).filter((s) => s.status === "scheduled");

  return (
    <>
      <Notes />
      <div className="row between">
        <div className="seg" role="group" aria-label="How far ahead">
          {[14, 30, 60, 90].map((d) => <button key={d} className={days === d ? "on" : ""} aria-pressed={days === d} onClick={() => setDays(d)}>Next {d} days</button>)}
        </div>
        <button className="secondary" onClick={() => setDayForm({ occasion: "festival", yearly: false })}>Add a festival or company day</button>
      </div>
      <ErrorNote error={cal.error} />
      <div className="cal-layout">
        <div>
          {cal.data === null ? <Skeleton lines={5} /> : byDate.length === 0 ? (
            <EmptyState title="Nothing coming up" detail="Add birthdays and joining dates in People's dates, or a festival or company day." />
          ) : byDate.map(([date, items]) => (
            <div key={date} className="cal-day">
              <div className="cal-date"><span>{new Date(`${date}T00:00`).toLocaleDateString(undefined, { weekday: "short" })}</span>
                <strong>{new Date(`${date}T00:00`).getDate()}</strong><span>{new Date(`${date}T00:00`).toLocaleDateString(undefined, { month: "short" })}</span></div>
              <div className="cal-items">
                {items.map((i) => (
                  <div key={i.key} className="cal-item" style={{ ["--occ" as string]: hue(i.occasion) }}>
                    <span className="cal-mark" aria-hidden="true">{mark(i.occasion)}</span>
                    <div className="cal-text">
                      <strong>{i.title}</strong>
                      <span className="sub">{i.label}{i.years ? ` · ${i.years} year${i.years > 1 ? "s" : ""}` : ""}{i.employee ? ` · ${[i.employee.job_title, i.employee.department].filter(Boolean).join(", ")}` : ""}{i.countries ? ` · ${i.countries}` : ""}</span>
                    </div>
                    {i.schedules.length ? <Badge tone="good">Scheduled</Badge> : i.suggestions.length ? (
                      <button className="small" onClick={() => setPlanning(i)}>Schedule a message</button>
                    ) : <span className="sub">No approved {cat.occasions[i.occasion]?.toLowerCase()} template</span>}
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
        <aside>
          <div className="card">
            <h2>Waiting to be sent ({waiting.length})</h2>
            <p className="sub">Each waits in the sender's Outlook panel on its day. SignGuard never sends it.</p>
            {waiting.length === 0 ? <p className="sub">None.</p> : waiting.map((s) => (
              <div key={s.id} className="sched-row">
                <span>{mark(s.occasion)}</span>
                <span><strong>{s.honoree_name || s.template_name}</strong><span className="sub">{fmtDate(s.day)} · by {s.sender_email}</span></span>
                <button className="link-button danger" onClick={async () => (await ask({ title: "Remove this scheduled message?", confirm: "Remove", danger: true }))
                  && run(() => api(`/occasions/schedules/${s.id}`, { method: "DELETE" }), "Removed.")}>Remove</button>
              </div>
            ))}
            {(schedules.data ?? []).filter((s) => s.status !== "scheduled").slice(0, 8).map((s) => (
              <div key={s.id} className="sched-row done"><span>{mark(s.occasion)}</span>
                <span><strong>{s.honoree_name || s.template_name}</strong><span className="sub">{fmtDate(s.day)} · {s.sender_email}</span></span><StateBadge state={s.status} /></div>
            ))}
          </div>
          <div className="card">
            <h2>Festival and company days</h2>
            {dayList.data?.length ? dayList.data.map((d) => (
              <div key={d.id} className="sched-row"><span>{mark(d.occasion)}</span>
                <span><strong>{d.name}</strong><span className="sub">{fmtDate(d.day)}{d.yearly ? " · every year" : ""}{d.countries ? ` · ${d.countries}` : ""}</span></span>
                <button className="link-button" onClick={() => setDayForm(d)}>Edit</button></div>
            )) : <p className="sub">None yet. Festivals that move each year (Diwali, Eid) need a date each year; fixed days can repeat.</p>}
          </div>
        </aside>
      </div>
      {planning && <ScheduleDrawer item={planning} templates={approved.data ?? []} onClose={() => setPlanning(null)} onDone={() => { setPlanning(null); reload(); }} />}
      {dayForm && (
        <DayDrawer cat={cat} day={dayForm} templates={approved.data ?? []} busy={busy} onClose={() => setDayForm(null)}
          onSave={(d) => run(() => api(d.id ? `/occasions/days/${d.id}` : "/occasions/days", { method: d.id ? "PUT" : "POST", body: { ...d, template_id: d.template_id || null, id: undefined } }), "Saved.").then((ok) => ok && setDayForm(null))}
          onDelete={dayForm.id ? () => run(() => api(`/occasions/days/${dayForm.id}`, { method: "DELETE" }), "Deleted.").then((ok) => ok && setDayForm(null)) : undefined} />
      )}
      {dialog}
    </>
  );
}

function ScheduleDrawer({ item, templates, onClose, onDone }: { item: CalItem; templates: OTemplate[]; onClose: () => void; onDone: () => void }) {
  const options = templates.filter((t) => t.occasion === item.occasion);
  const [templateId, setTemplateId] = useState(item.suggestions[0]?.id ?? options[0]?.id ?? 0);
  const [senders, setSenders] = useState(item.employee?.manager_email ?? "");
  const [recipients, setRecipients] = useState(item.employee?.email ?? "");
  const [day, setDay] = useState(item.date);
  const [note, setNote] = useState("");
  const { run, busy, Notes } = useAction();
  const save = () => run(async () => {
    await api("/occasions/schedules", { body: {
      template_id: templateId, sender_emails: senders.split(/[;,\s]+/).filter(Boolean), day, honoree_id: item.employee?.id ?? null,
      honoree_name: item.employee ? "" : item.title, recipients, note,
    } });
    onDone();
  });
  return (
    <Drawer title={`${mark(item.occasion)} ${item.title}: ${item.label}`} onClose={onClose} width={560}
      footer={<><button className="secondary" onClick={onClose}>Cancel</button><button onClick={save} disabled={busy || !templateId || !senders.trim()}>Schedule</button></>}>
      <Notes />
      <p className="sub">On the day, the message waits in each sender's Outlook panel (and under My occasions), filled in and ready to review. They edit it if they like and send it themselves.</p>
      <div className="form-grid">
        <label className="field span">Template<select value={templateId} onChange={(e) => setTemplateId(Number(e.target.value))}>
          {options.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</select></label>
        <label className="field span">Who sends it (emails)<input value={senders} placeholder="manager@company.com" onChange={(e) => setSenders(e.target.value)} />
          <small>{item.employee?.manager_email ? "Suggested: their manager, from the directory." : "Each person listed gets it in their panel."}</small></label>
        <label className="field">Day<input type="date" value={day} onChange={(e) => setDay(e.target.value)} /></label>
        <label className="field">To (filled in for the sender)<input value={recipients} onChange={(e) => setRecipients(e.target.value)} /></label>
        <label className="field span">Note to the sender (optional)<input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} /></label>
      </div>
    </Drawer>
  );
}

function DayDrawer({ cat, day, templates, busy, onClose, onSave, onDelete }: {
  cat: Catalogue; day: Partial<Day>; templates: OTemplate[]; busy: boolean; onClose: () => void; onSave: (d: Partial<Day>) => void; onDelete?: () => void;
}) {
  const [d, setD] = useState<Partial<Day>>(day);
  return (
    <Drawer title={d.id ? `Edit ${day.name}` : "Add a festival or company day"} onClose={onClose} width={520}
      footer={<>{onDelete && <button className="link-button danger" style={{ marginRight: "auto" }} onClick={onDelete}>Delete</button>}
        <button className="secondary" onClick={onClose}>Cancel</button><button disabled={busy || !d.name?.trim() || !d.day} onClick={() => onSave(d)}>Save</button></>}>
      <div className="form-grid">
        <label className="field span">Name<input value={d.name ?? ""} placeholder="Diwali" onChange={(e) => setD({ ...d, name: e.target.value })} /></label>
        <label className="field">Occasion<select value={d.occasion} onChange={(e) => setD({ ...d, occasion: e.target.value })}>
          {Object.entries(cat.occasions).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
        <label className="field">Date<input type="date" value={d.day ?? ""} onChange={(e) => setD({ ...d, day: e.target.value })} /></label>
        <div className="span"><Toggle checked={!!d.yearly} onChange={(v) => setD({ ...d, yearly: v })} label="Same date every year" /></div>
        <label className="field">Countries (blank = everyone)<input value={d.countries ?? ""} placeholder="India" onChange={(e) => setD({ ...d, countries: e.target.value })} /></label>
        <label className="field">Suggested template<select value={d.template_id ?? ""} onChange={(e) => setD({ ...d, template_id: e.target.value ? Number(e.target.value) : null })}>
          <option value="">Any approved one</option>{templates.filter((t) => t.occasion === d.occasion).map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</select></label>
      </div>
    </Drawer>
  );
}

// ---------------------------------------------------------------- people's dates (HR)

function PeopleDates() {
  const list = useLoad(() => api<DatesRow[]>("/occasions/dates"));
  const [q, setQ] = useState("");
  const [edits, setEdits] = useState<Record<number, { birthday: string; joined_on: string }>>({});
  const [csv, setCsv] = useState("");
  const [result, setResult] = useState<{ updated: number; errors: string[] } | null>(null);
  const { run, busy, Notes } = useAction(() => list.reload());
  const rows = (list.data ?? []).filter((r) => !q || `${r.name} ${r.email} ${r.department}`.toLowerCase().includes(q.toLowerCase()));
  const val = (r: DatesRow) => edits[r.id] ?? { birthday: r.birthday, joined_on: r.joined_on ?? "" };
  const change = (r: DatesRow, k: "birthday" | "joined_on", v: string) => setEdits({ ...edits, [r.id]: { ...val(r), [k]: v } });
  const save = (r: DatesRow) => run(async () => {
    const v = val(r);
    await api(`/occasions/dates/${r.id}`, { method: "PUT", body: { birthday: v.birthday, joined_on: v.joined_on || null } });
    const next = { ...edits }; delete next[r.id]; setEdits(next);
  }, `Saved ${r.name}.`);
  const importCsv = () => run(async () => { setResult(await api("/occasions/dates/import", { body: { csv } })); setCsv(""); });

  return (
    <>
      <Notes />
      <ErrorNote error={list.error} />
      <div className="two">
        <div className="card">
          <div className="row between"><h2 style={{ margin: 0 }}>Birthdays and joining dates</h2>
            <input value={q} placeholder="Search" aria-label="Search people" onChange={(e) => setQ(e.target.value)} style={{ maxWidth: 220 }} /></div>
          <p className="sub">Only the day and month of a birthday are kept, never the year. Wedding anniversaries appear only when the person adds and shares their own. People who opted out never appear in the calendar.</p>
          {list.data === null ? <Skeleton lines={5} /> : (
            <div className="table-wrap"><table>
              <thead><tr><th>Person</th><th>Birthday (MM-DD)</th><th>Joined</th><th>Wedding anniversary</th><th /></tr></thead>
              <tbody>{rows.map((r) => {
                const v = val(r);
                const dirty = !!edits[r.id];
                return (
                  <tr key={r.id}>
                    <td><strong>{r.name}</strong><div className="sub">{r.department}{r.celebrate ? "" : " · opted out"}</div></td>
                    <td><input value={v.birthday} placeholder="03-14" maxLength={5} style={{ width: 80 }} aria-label={`${r.name} birthday`} onChange={(e) => change(r, "birthday", e.target.value)} /></td>
                    <td><input type="date" value={v.joined_on} aria-label={`${r.name} joining date`} onChange={(e) => change(r, "joined_on", e.target.value)} /></td>
                    <td>{r.wedding_anniversary || <span className="sub">Not shared</span>}</td>
                    <td>{dirty && <button className="small" disabled={busy} onClick={() => save(r)}>Save</button>}</td>
                  </tr>
                );
              })}</tbody>
            </table></div>
          )}
        </div>
        <div className="card">
          <h2>Import from a spreadsheet</h2>
          <p className="sub">A CSV file with the columns <code>email</code>, <code>birthday</code>, <code>joined_on</code>. Dates as YYYY-MM-DD or DD/MM/YYYY; birthdays may be MM-DD. Empty cells leave what's stored.</p>
          <input type="file" accept=".csv,text/csv" aria-label="CSV file" onChange={async (e) => { const file = e.target.files?.[0]; if (file) setCsv(await file.text()); }} />
          <textarea rows={8} value={csv} placeholder={"email,birthday,joined_on\npriya.sharma@contoso.com,03-14,2021-06-01"} onChange={(e) => setCsv(e.target.value)} style={{ width: "100%", marginTop: 8, fontFamily: "var(--mono)", fontSize: 12 }} />
          <div className="row"><button disabled={busy || !csv.trim()} onClick={importCsv}>Import</button></div>
          {result && <div className={`note ${result.errors.length ? "warn" : "good"}`}>{result.updated} updated.{result.errors.length ? ` ${result.errors.length} line(s) skipped:` : ""}
            {result.errors.length > 0 && <ul>{result.errors.map((e) => <li key={e}>{e}</li>)}</ul>}</div>}
        </div>
      </div>
    </>
  );
}

// ---------------------------------------------------------------- my occasions (everyone)

function Mine({ onOpen }: { onOpen: (scheduleId: number) => void }) {
  const mine = useLoad(() => api<Schedule[]>("/occasions/mine"));
  const dates = useLoad(() => api<{ birthday: string; joined_on: string | null; wedding_anniversary: string; wedding_shared: boolean; celebrate: boolean }>("/occasions/me/dates"));
  const [form, setForm] = useState<{ wedding_anniversary: string; wedding_shared: boolean; celebrate: boolean } | null>(null);
  useEffect(() => { if (dates.data) setForm({ wedding_anniversary: dates.data.wedding_anniversary, wedding_shared: dates.data.wedding_shared, celebrate: dates.data.celebrate }); }, [dates.data]);
  const { run, busy, Notes } = useAction(() => { mine.reload(); dates.reload(); });

  return (
    <div className="two">
      <div className="card">
        <h2>Prepared for you</h2>
        <p className="sub">Messages HR asked you to send. Open one to review it, or use the SignGuard panel in Outlook to put it straight into an email.</p>
        <Notes />
        {mine.data === null ? <Skeleton lines={3} /> : mine.data.length === 0 ? <p className="sub">Nothing right now.</p> : mine.data.map((s) => (
          <div key={s.id} className={`sched-row big ${s.due ? "due" : ""}`}>
            <span className="cal-mark" style={{ ["--occ" as string]: hue(s.occasion) }}>{mark(s.occasion)}</span>
            <span><strong>{s.occasion_label}{s.honoree_name ? `: ${s.honoree_name}` : ""}</strong>
              <span className="sub">{s.due ? "Due " : "On "}{fmtDate(s.day)}{s.note ? ` · ${s.note}` : ""}</span></span>
            <span className="row" style={{ margin: 0 }}>
              <button className="small" onClick={() => onOpen(s.id)}>Open</button>
              <button className="link-button" onClick={() => run(() => api(`/occasions/schedules/${s.id}/status`, { body: { status: "dismissed" } }), "Dismissed.")}>Dismiss</button>
            </span>
          </div>
        ))}
      </div>
      <div className="card">
        <h2>My dates</h2>
        {!dates.data || !form ? <Skeleton lines={3} /> : (
          <>
            <p className="sub">Birthday: <b>{dates.data.birthday || "not set"}</b> · Joined: <b>{dates.data.joined_on ? fmtDate(dates.data.joined_on) : "not set"}</b> (kept by HR).</p>
            <div className="form-grid">
              <label className="field">Wedding anniversary (MM-DD, optional)<input value={form.wedding_anniversary} placeholder="11-30" maxLength={5} onChange={(e) => setForm({ ...form, wedding_anniversary: e.target.value })} /></label>
            </div>
            <Toggle checked={form.wedding_shared} disabled={!form.wedding_anniversary} onChange={(v) => setForm({ ...form, wedding_shared: v })} label="Share it with HR so colleagues can send wishes" />
            <Toggle checked={form.celebrate} onChange={(v) => setForm({ ...form, celebrate: v })} label="Include me in the occasion calendar" />
            {!form.celebrate && <p className="sub">You won't appear in the calendar for any occasion.</p>}
            <div className="row"><button disabled={busy} onClick={() => run(() => api("/occasions/me/dates", { method: "PUT", body: form }), "Saved.")}>Save</button></div>
          </>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- settings (admins)

function Settings() {
  const s = useLoad(() => api<{ managers: string[] }>("/occasions/settings"));
  const [value, setValue] = useState<string | null>(null);
  const { run, busy, Notes } = useAction(() => s.reload());
  const text = value ?? s.data?.managers.join(", ") ?? "";
  return (
    <div className="card" style={{ maxWidth: 720 }}>
      <h2>Occasion managers</h2>
      <p className="sub">People who run occasions (usually HR): the template library, birthdays and joining dates, festival days, the calendar and scheduling. Admins always can. Only admins approve templates.</p>
      <Notes />
      <label className="field">Emails<textarea rows={3} value={text} placeholder="hr@company.com" onChange={(e) => setValue(e.target.value)} /></label>
      <div className="row"><button disabled={busy} onClick={() => run(() => api("/occasions/settings", { method: "PUT", body: { managers: text.split(/[;,\s]+/).filter(Boolean) } }), "Saved.").then((ok) => ok && setValue(null))}>Save</button></div>
    </div>
  );
}

// ---------------------------------------------------------------- automatic emails

type AutoKind = "birthday" | "work_anniversary" | "meeting_reminder";
interface AutoRule {
  id: number; name: string; kind: AutoKind; kind_label: string; template_id: number; template_name: string | null; template_approved: boolean;
  sender_email: string; send_time: string; utc_offset_minutes: number; hours_before: number; external_only: boolean; departments: string;
  enabled: boolean; status: string; decision_note: string; created_by: string; updated_by: string; decided_by: string;
  last_run_at: string | null; last_error: string; recent: Sent[];
}
interface AutoList { rules: AutoRule[]; mail: MailStatus; approval_mode: string; wake_up: boolean }
const KIND_TEXT: Record<AutoKind, string> = { birthday: "Birthdays", work_anniversary: "Work anniversaries", meeting_reminder: "Meeting reminders" };
const BLANK_RULE = { name: "", kind: "birthday" as AutoKind, template_id: 0, sender_email: "", send_time: "09:00", utc_offset_minutes: 330,
  hours_before: 24, external_only: true, departments: "" };

/** Rules SignGuard follows on its own: birthday and anniversary emails on the day, reminders before meetings. */
function AutoRules({ me }: { me: Employee }) {
  const [tick, setTick] = useState(0);
  const list = useLoad(() => api<AutoList>("/autosend/rules"), [tick]);
  const [edit, setEdit] = useState<(typeof BLANK_RULE & { id?: number }) | null>(null);
  const templates = useLoad(() => (edit ? api<OTemplate[]>(`/occasions/templates?occasion=${edit.kind}`) : Promise.resolve([])), [edit?.kind]);
  const [runOut, setRunOut] = useState("");
  const { run, busy, Notes } = useAction(() => setTick((n) => n + 1));
  const save = () => run(async () => {
    if (!edit) return;
    const { id, ...body } = edit;
    await api(id ? `/autosend/rules/${id}` : "/autosend/rules", { method: id ? "PUT" : "POST", body });
    setEdit(null);
  });
  const act = (r: AutoRule, path: string, body?: unknown, method = "POST") => run(async () => { await api(`/autosend/rules/${r.id}${path}`, { method, body }); });
  const runNow = () => run(async () => {
    const o = await api<{ sent: number; failed: number; errors: { rule: string; error: string }[] }>("/autosend/run", { method: "POST" });
    setRunOut(`Sent ${o.sent}, failed ${o.failed}.${o.errors.length ? " " + o.errors.map((e) => `${e.rule}: ${e.error}`).join(" ") : ""}`);
  });
  const d = list.data;
  return (
    <div className="auto-rules">
      <div className="row between">
        <p className="sub" style={{ margin: 0 }}>Approve a rule once; SignGuard then sends on its own, from the right mailbox, with the signature, and never twice.</p>
        <span className="row tight">
          {me.role === "admin" && <button className="secondary" disabled={busy} onClick={runNow}>Run now</button>}
          <button disabled={busy} onClick={() => setEdit({ ...BLANK_RULE, sender_email: me.email })}>New rule</button>
        </span>
      </div>
      {runOut && <div className="note info" role="status">{runOut}</div>}
      <Notes />
      {d && !d.mail.configured && <div className="note warn">Sending isn't set up: {d.mail.help}</div>}
      {d && !d.wake_up && <div className="note warn">The free server sleeps when nobody uses it, so automatic emails go out only while it's awake. To send on time, set AUTOSEND_TICK_SECRET in Render and the same value as the GitHub secret SIGNGUARD_TICK_SECRET (the "Automatic emails" workflow then wakes it every 30 minutes).</div>}
      {list.error && <ErrorNote error={list.error} />}
      {d && d.rules.length === 0 && <EmptyState title="No automatic emails yet" detail="Start with birthdays: pick an approved birthday template and the company mailbox they come from." />}
      {d?.rules.map((r) => (
        <div key={r.id} className="card auto-rule">
          <div className="row between">
            <span><strong>{r.name}</strong> <span className="sub">{KIND_TEXT[r.kind]}</span></span>
            <span className="row tight"><StateBadge state={r.status} />
              <Toggle checked={r.enabled} disabled={busy || r.status !== "approved"} label={r.enabled ? "On" : "Off"} onChange={(v) => act(r, "/enabled", { enabled: v }, "PUT")} /></span>
          </div>
          <p className="sub">{r.kind === "meeting_reminder"
            ? `${r.hours_before} h before each meeting, from the organiser to ${r.external_only ? "attendees outside the company" : "every attendee"}`
            : `On the day at ${r.send_time} (UTC${r.utc_offset_minutes >= 0 ? "+" : "−"}${Math.floor(Math.abs(r.utc_offset_minutes) / 60)}:${String(Math.abs(r.utc_offset_minutes) % 60).padStart(2, "0")}), from ${r.sender_email} to the person`}
            {" · "}{r.departments ? `Departments: ${r.departments}` : "Everyone"} · Template: {r.template_name ?? "missing"}{!r.template_approved && " (not approved)"}</p>
          {r.decision_note && <div className="sub">Note: {r.decision_note}</div>}
          {r.last_error && <div className="note bad">{r.last_error}</div>}
          <div className="row tight">
            {(r.status === "draft" || r.status === "rejected") && <button className="small" disabled={busy} onClick={() => act(r, "/submit")}>Submit for approval</button>}
            {r.status === "pending" && me.role === "admin" && <>
              <button className="small" disabled={busy} onClick={() => act(r, "/decide", { decision: "approve" })}>Approve</button>
              <button className="small danger" disabled={busy} onClick={() => { const note = window.prompt("Why is it rejected?") ?? ""; if (note.trim()) act(r, "/decide", { decision: "reject", note }); }}>Reject</button>
            </>}
            <button className="small secondary" disabled={busy || r.status === "pending"} onClick={() => setEdit({ id: r.id, name: r.name, kind: r.kind, template_id: r.template_id, sender_email: r.sender_email,
              send_time: r.send_time, utc_offset_minutes: r.utc_offset_minutes, hours_before: r.hours_before, external_only: r.external_only, departments: r.departments })}>Edit</button>
            <button className="small ghost" disabled={busy} onClick={() => act(r, "", undefined, "DELETE")}>Delete</button>
          </div>
          {r.kind !== "meeting_reminder" && <Upcoming id={r.id} />}
          {r.recent.length > 0 && (
            <details><summary>Last emails ({r.recent.length})</summary>
              <ul className="sent-list-plain">{r.recent.map((x) => (
                <li key={x.id}><Badge tone={x.status === "sent" ? "good" : "bad"}>{x.status === "sent" ? "Sent" : "Failed"}</Badge> {x.subject} <span className="sub">to {x.recipients} · {fmtDate(x.sent_at ?? x.created_at)}</span>
                  {x.error && <div className="sub">{x.error}</div>}</li>))}</ul>
            </details>
          )}
        </div>
      ))}
      {edit && (
        <Drawer title={edit.id ? "Edit automatic email" : "New automatic email"} onClose={() => setEdit(null)}
          footer={<div className="row tight"><button disabled={busy || !edit.name.trim() || !edit.template_id} onClick={save}>{busy ? "Saving…" : "Save as draft"}</button>
            <span className="sub">An admin approves it before anything is sent.</span></div>}>
          <label className="field">Name<input value={edit.name} placeholder="e.g. Birthday wishes" onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></label>
          <label className="field">Kind<select value={edit.kind} onChange={(e) => setEdit({ ...edit, kind: e.target.value as AutoKind, template_id: 0 })}>
            {(Object.keys(KIND_TEXT) as AutoKind[]).map((k) => <option key={k} value={k}>{KIND_TEXT[k]}</option>)}</select></label>
          <label className="field">Template<select value={edit.template_id} onChange={(e) => setEdit({ ...edit, template_id: Number(e.target.value) })}>
            <option value={0}>Choose…</option>
            {(templates.data ?? []).map((t) => <option key={t.id} value={t.id}>{t.name}{t.status !== "approved" ? ` (${t.status})` : ""}</option>)}</select>
            {templates.data && !templates.data.length && <span className="sub">No {KIND_TEXT[edit.kind].toLowerCase()} template yet: make one in the Template library.</span>}</label>
          {edit.kind === "meeting_reminder" ? (
            <>
              <label className="field">Hours before the meeting<input type="number" min={1} max={168} value={edit.hours_before} onChange={(e) => setEdit({ ...edit, hours_before: Number(e.target.value) })} /></label>
              <Toggle checked={edit.external_only} onChange={(v) => setEdit({ ...edit, external_only: v })} label="Only attendees outside the company" />
              <p className="sub">Read from Outlook calendars (Microsoft Graph permission Calendars.Read). Sent from the meeting's organiser, one email per attendee.</p>
            </>
          ) : (
            <>
              <label className="field">From (company mailbox)<input value={edit.sender_email} placeholder="admin@vknowtech.ai" onChange={(e) => setEdit({ ...edit, sender_email: e.target.value })} /></label>
              <label className="field">Time of day<input type="time" value={edit.send_time} onChange={(e) => setEdit({ ...edit, send_time: e.target.value })} /></label>
              <label className="field">Time zone<select value={edit.utc_offset_minutes} onChange={(e) => setEdit({ ...edit, utc_offset_minutes: Number(e.target.value) })}>
                {[[330, "India (UTC+5:30)"], [0, "UTC / London (winter)"], [60, "Central Europe (UTC+1)"], [240, "Dubai (UTC+4)"], [480, "Singapore (UTC+8)"], [-300, "New York (UTC−5)"], [-480, "California (UTC−8)"]].map(([v, l]) =>
                  <option key={v} value={v}>{l}</option>)}</select></label>
            </>
          )}
          <label className="field">{edit.kind === "meeting_reminder" ? "Whose meetings" : "Whose dates"}: departments (comma-separated, empty = everyone)<input value={edit.departments} onChange={(e) => setEdit({ ...edit, departments: e.target.value })} /></label>
        </Drawer>
      )}
    </div>
  );
}

function Upcoming({ id }: { id: number }) {
  const [open, setOpen] = useState(false);
  const data = useLoad(() => (open ? api<{ name: string; date: string; years: number | null; already_sent: boolean }[]>(`/autosend/rules/${id}/upcoming?days=30`) : Promise.resolve(null)), [open]);
  return (
    <details onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}><summary>Next 30 days</summary>
      {!data.data ? <p className="sub">Loading…</p> : data.data.length === 0 ? <p className="sub">Nobody in the next 30 days (or their dates aren't in People's dates).</p> : (
        <ul className="sent-list-plain">{data.data.map((u) => <li key={`${u.name}${u.date}`}>{fmtDate(u.date)} · {u.name}{u.years ? ` (${u.years} years)` : ""}{u.already_sent && <span className="sub"> · sent</span>}</li>)}</ul>
      )}
    </details>
  );
}
