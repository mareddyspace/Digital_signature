/**
 * Signature files: download a signature in the format an email app needs, and import existing signatures.
 * The server builds every file (routers/sigio.py), so what you download is exactly what SignGuard sends.
 */
import { useRef, useState } from "react";
import { api, download, type Employee } from "./api";
import { Badge, Drawer, ErrorNote, ScoreBadge, SignaturePreview } from "./ui";

export const FORMATS = [
  { id: "htm", label: "Outlook signature (.htm)", hint: "Outlook's own signature file" },
  { id: "outlook", label: "Outlook files (.zip)", hint: ".htm and plain-text .txt, as Outlook keeps them" },
  { id: "html", label: "HTML page (.html)", hint: "Opens in a browser; copy from there into any mail app" },
  { id: "txt", label: "Plain text (.txt)", hint: "For plain-text emails" },
  { id: "json", label: "SignGuard file (.json)", hint: "Keeps the design, to import again" },
] as const;
export type FormatId = (typeof FORMATS)[number]["id"];

/** A "Download" button with a short menu of formats. `path(format)` gives the API path for one. */
export function DownloadMenu({ path, name, formats = ["htm", "outlook", "html", "txt"], label = "Download", small }: {
  path: (format: FormatId) => string; name: string; formats?: FormatId[]; label?: string; small?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const get = async (f: FormatId) => {
    setOpen(false); setMsg(null);
    try {
      await download(path(f), `${name}.${f === "outlook" ? "zip" : f}`);
      setMsg({ ok: true, text: "Downloaded." });
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  };
  return (
    <span className="dl-menu">
      <button type="button" className={`ghost ${small ? "small" : ""}`} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)}>{label} ▾</button>
      {open && (
        <div className="menu" role="menu" onMouseLeave={() => setOpen(false)}>
          {FORMATS.filter((f) => formats.includes(f.id)).map((f) => (
            <button key={f.id} type="button" role="menuitem" className="menu-item" onClick={() => get(f.id)}>
              <strong>{f.label}</strong><span className="sub">{f.hint}</span>
            </button>
          ))}
        </div>
      )}
      {msg && <span className={msg.ok ? "sub" : "note bad"} role={msg.ok ? "status" : "alert"}>{msg.ok ? "✓ " : ""}{msg.text}</span>}
    </span>
  );
}

interface ImportResult {
  name: string; html: string; design: unknown; removed: string[]; warnings: string[]; placeholders: string[];
  duplicate_of: { id: number; name: string } | null; pictures: number; preview: string;
  compliance: { score: number; grade: string; issues: { severity: string; message: string }[] };
}

function readAsBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(",", 2)[1] ?? "");
    r.onerror = () => reject(new Error("The file couldn't be read"));
    r.readAsDataURL(file);
  });
}

/** Import an existing signature: a file (.htm, .html, an Outlook Signatures zip, a SignGuard .json) or
 * pasted HTML. Shows the cleaned result and what was removed before anything is saved. */
export function ImportDialog({ me, people, onClose, onSaved }: {
  me: Employee; people: Employee[]; onClose: () => void; onSaved: (id: number) => void;
}) {
  const fileRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [text, setText] = useState("");
  const [person, setPerson] = useState(me.email);
  const [result, setResult] = useState<ImportResult | null>(null);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const body = async () => ({
    filename: file?.name ?? "pasted.html",
    data_base64: file ? await readAsBase64(file) : "",
    text: file ? "" : text,
    person_email: person,
  });
  const preview = async () => {
    setBusy(true); setError(null); setResult(null);
    try {
      const r = await api<ImportResult>("/templates/import/preview", { body: await body() });
      setResult(r);
      setName((n) => n || r.name);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };
  const save = async () => {
    setBusy(true); setError(null);
    try {
      const t = await api<{ id: number }>("/templates/import", { body: { ...(await body()), name: name.trim() } });
      onSaved(t.id);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };
  const ready = !!file || text.trim().length > 0;

  return (
    <Drawer title="Import a signature" onClose={onClose} width={820}
      footer={<div className="row tight">
        <button className="secondary" onClick={onClose}>Cancel</button>
        <button className="secondary" disabled={!ready || busy} onClick={preview}>{busy && !result ? "Checking…" : "Check and preview"}</button>
        <button disabled={!result || busy || !name.trim() || !!result.duplicate_of} onClick={save}>Save as a draft</button>
      </div>}>
      <p className="sub" style={{ marginTop: 0 }}>
        An Outlook signature file (<b>.htm</b>), the zip of an Outlook <b>Signatures</b> folder (pictures included), an HTML file,
        a SignGuard export, or HTML you paste. SignGuard cleans it for email first and shows you what it removed.
        Nothing is saved until you choose <b>Save as a draft</b>, and a draft goes through approval like any other change.
      </p>
      <div className="form-grid">
        <label>File
          <input ref={fileRef} type="file" accept=".htm,.html,.zip,.json,.txt" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setResult(null); }} />
        </label>
        <label>Whose details are in it
          <select value={person} onChange={(e) => { setPerson(e.target.value); setResult(null); }}>
            <option value="">Nobody's (keep the text as it is)</option>
            {people.map((p) => <option key={p.email} value={p.email}>{p.name} ({p.email})</option>)}
          </select>
          <span className="sub">Their name, email, title and phone numbers become fields that fill in for everyone.</span>
        </label>
      </div>
      {!file && (
        <label className="block">Or paste the signature's HTML
          <textarea rows={5} value={text} onChange={(e) => { setText(e.target.value); setResult(null); }} placeholder="<table>…</table>" />
        </label>
      )}
      {file && <p className="sub">Chosen: <b>{file.name}</b> <button className="link-button" onClick={() => { setFile(null); if (fileRef.current) fileRef.current.value = ""; }}>Remove</button></p>}
      <ErrorNote error={error} />
      {result && (
        <div className="import-result">
          {result.duplicate_of && <div className="note warn">This signature is already in SignGuard as <b>{result.duplicate_of.name}</b>; it won't be imported twice.</div>}
          <div className="row tight" style={{ margin: "8px 0" }}>
            <ScoreBadge score={result.compliance.score} grade={result.compliance.grade} />
            <Badge tone={result.design ? "good" : "info"}>{result.design ? "Editable in the designer" : "Kept as HTML (preview and approve only)"}</Badge>
            {result.pictures > 0 && <Badge>{result.pictures} picture{result.pictures > 1 ? "s" : ""} stored</Badge>}
            {result.placeholders.length > 0 && <Badge tone="good">Fills in: {result.placeholders.join(", ")}</Badge>}
          </div>
          <h3 className="section">Preview (with your details)</h3>
          <SignaturePreview html={result.preview} height={220} />
          {result.removed.length > 0 && (
            <><h3 className="section">Removed for safety and email support</h3>
              <ul className="tight-list">{result.removed.map((r) => <li key={r}>{r}</li>)}</ul></>
          )}
          {result.warnings.length > 0 && (
            <><h3 className="section">Check these</h3>
              <ul className="tight-list">{result.warnings.map((w) => <li key={w}>{w}</li>)}</ul></>
          )}
          <label className="block">Name<input value={name} onChange={(e) => setName(e.target.value)} maxLength={200} /></label>
        </div>
      )}
    </Drawer>
  );
}

interface LiveIssue { severity: "critical" | "warning" | "info"; check: string; message: string; fix: string; where: string }
interface LiveReport { issues: LiveIssue[]; checked: { images: number; links: number }; summary: Record<string, number>; version: number; person: string }

/** Live check: the signature as one person sends it, with every picture opened and every link requested
 * by the server (routers/quality.py, livecheck.py). Shows each real problem, where it is and how to fix it. */
export function LiveCheck({ templateId, people, defaultPerson }: { templateId: number; people: Employee[]; defaultPerson: string }) {
  const [person, setPerson] = useState(defaultPerson);
  const [report, setReport] = useState<LiveReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async () => {
    setBusy(true); setError(null);
    try { setReport(await api<LiveReport>("/quality/live", { body: { template_id: templateId, employee_email: person, version: "latest" } })); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };
  const tone = { critical: "bad", warning: "warn", info: "info" } as const;
  return (
    <div className="live-check">
      <div className="row tight">
        <select value={person} onChange={(e) => { setPerson(e.target.value); setReport(null); }} aria-label="Check as">
          {people.map((p) => <option key={p.email} value={p.email}>{p.name}</option>)}
        </select>
        <button className="secondary small" disabled={busy} onClick={run}>{busy ? "Checking pictures and links…" : "Run live check"}</button>
      </div>
      <ErrorNote error={error} />
      {report && (
        <>
          <p className="sub">Version {report.version} as {report.person} sends it: {report.checked.images} picture{report.checked.images === 1 ? "" : "s"} opened,
            {" "}{report.checked.links} link{report.checked.links === 1 ? "" : "s"} requested.</p>
          {report.issues.length === 0 ? <div className="note good">No problems found.</div> : (
            <ul className="live-issues">
              {report.issues.map((i, n) => (
                <li key={n}>
                  <Badge tone={tone[i.severity]}>{i.severity === "critical" ? "Broken" : i.severity === "warning" ? "Fix" : "Tip"}</Badge>
                  <div><strong>{i.message}</strong>{i.where && <code className="where">{i.where}</code>}<div className="sub">{i.fix}</div></div>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}
