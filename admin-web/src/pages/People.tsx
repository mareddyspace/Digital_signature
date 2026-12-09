import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError, download, fmt, type Employee, type SignatureResult } from "../api";
import { AdjustPhoto, Badge, Drawer, ErrorNote, ImageUpload, Page, SignaturePreview, useLoad } from "../ui";
import { assign, AUDIENCE_TEXT, type AssignPolicy, type Audience } from "./Assign";

const ROLE_TEXT: Record<string, string> = { admin: "Administrator", dept_admin: "Department admin", auditor: "Auditor", employee: "Employee" };

export default function People({ me }: { me: Employee }) {
  const { data, error, reload } = useLoad(() => api<Employee[]>("/employees"));
  const [syncing, setSyncing] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [syncError, setSyncError] = useState<string | null>(null);
  const [held, setHeld] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [dept, setDept] = useState("");
  const [incomplete, setIncomplete] = useState(false);
  const [open, setOpen] = useState<Employee | null>(null);

  // A sync that would deactivate an unusually large share of people is held back by the
  // server (409); the admin sees why and can apply it deliberately.
  const sync = async (force = false) => {
    setSyncing(true); setSyncError(null); setNotice(null); setHeld(null);
    try {
      const r = await api<{ created: number; updated: number; deactivated: number; renamed?: number }>(
        `/directory/sync${force ? "?force=true" : ""}`, { body: {} });
      setNotice(`Directory synced: ${r.created} added, ${r.updated} updated, ${r.renamed ?? 0} with a new email address, ${r.deactivated} removed.`);
      reload();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) setHeld(e.message);
      else setSyncError((e as Error).message);
    } finally { setSyncing(false); }
  };

  const departments = useMemo(() => [...new Set((data ?? []).map((e) => e.department).filter(Boolean))].sort(), [data]);
  const rows = (data ?? []).filter((e) =>
    `${e.name} ${e.email} ${e.job_title}`.toLowerCase().includes(query.toLowerCase()) &&
    (!dept || e.department === dept) && (!incomplete || e.data_issues.length > 0));
  const issues = (data ?? []).filter((e) => e.data_issues.length).length;

  return (
    <Page
      title="People"
      intro="Everyone SignGuard creates signatures for, synced from your directory. Signatures use these details, so a gap here shows up in that person's email."
      actions={me.role === "admin" && <span className="row tight">
        <button className="ghost" title="Each person's assigned signature (for outside recipients) as Outlook signature files, with a list of who got which"
          onClick={() => download("/signatures/export", "SignGuard signatures by person.zip", { scope: "all", recipient: "external" }).catch((e) => setSyncError((e as Error).message))}>
          Download everyone's signatures</button>
        <button className="secondary" onClick={() => sync()} disabled={syncing}>{syncing ? "Syncing…" : "Sync directory"}</button>
      </span>}
    >
      <ErrorNote error={error ?? syncError} />
      {held && (
        <div className="note bad row between" role="alert">
          <span>{held.replace(" To apply it anyway, use Sync directory on the People page and confirm.", "")}</span>
          <span className="row tight">
            <button className="secondary" onClick={() => setHeld(null)}>Cancel</button>
            <button className="danger" onClick={() => sync(true)} disabled={syncing}>Apply anyway</button>
          </span>
        </div>
      )}
      {notice && <div className="note good" role="status">{notice}</div>}
      <div className="toolbar">
        <input className="search" placeholder="Search name, email or title" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Search people" />
        <select value={dept} onChange={(e) => setDept(e.target.value)} aria-label="Department">
          <option value="">All departments</option>
          {departments.map((d) => <option key={d} value={d}>{d}</option>)}
        </select>
        <label className="check"><input type="checkbox" checked={incomplete} onChange={(e) => setIncomplete(e.target.checked)} /> Incomplete details only ({issues})</label>
        <span className="spacer" />
        <span className="sub">{rows.length} of {data?.length ?? 0}</span>
      </div>
      <div className="card flush table-wrap">
        <table>
          <thead><tr><th>Name</th><th>Job title</th><th>Department</th><th>Phone</th><th>SignGuard role</th><th>Directory details</th></tr></thead>
          <tbody>
            {rows.map((e) => (
              <tr key={e.id} className={`clickable ${open?.id === e.id ? "selected" : ""}`} onClick={() => setOpen(e)} tabIndex={0} onKeyDown={(k) => k.key === "Enter" && setOpen(e)}>
                <td><strong>{e.name}</strong><div className="sub">{e.email}</div></td>
                <td>{e.job_title || <span className="sub">–</span>}</td>
                <td>{e.department || <span className="sub">–</span>}</td>
                <td className="nowrap">{e.phone || <span className="sub">–</span>}</td>
                <td>{ROLE_TEXT[e.role] ?? e.role}</td>
                <td>{e.data_issues.length ? e.data_issues.map((i) => <Badge key={i} tone="warn">{i}</Badge>) : <Badge tone="good">Complete</Badge>}</td>
              </tr>
            ))}
            {rows.length === 0 && <tr><td colSpan={6} className="sub">Nobody matches.</td></tr>}
          </tbody>
        </table>
      </div>
      {open && <PersonDrawer person={open} everyone={data ?? []} canEdit={me.role === "admin"} onClose={() => setOpen(null)}
        onSaved={(p) => { setOpen(p); reload(); }} />}
    </Page>
  );
}

const initials = (name: string) => name.split(" ").map((x) => x[0]).slice(0, 2).join("").toUpperCase();
type EditableField = keyof Pick<Employee, "job_title" | "phone" | "mobile" | "office_location" | "city" | "country" | "pronouns" | "credentials" | "personal_linkedin" | "booking_url">;
const EDITABLE: [EditableField, string, string?][] = [
  ["job_title", "Job title"], ["phone", "Phone"], ["mobile", "Mobile"],
  ["office_location", "Office", "e.g. Tower B, Floor 4"], ["city", "City"], ["country", "Country"],
  ["pronouns", "Pronouns", "e.g. she/her"], ["credentials", "Credentials", "e.g. MBA, PMP"],
  ["personal_linkedin", "LinkedIn profile", "https://www.linkedin.com/in/…"], ["booking_url", "Booking link", "https://… (Bookings, Calendly)"],
];
/** Kept only in SignGuard: the directory never fills these. */
const PROFILE = new Set(["pronouns", "credentials", "personal_linkedin", "booking_url"]);
const MAX_LEN: Record<string, number> = { job_title: 200, office_location: 200, city: 100, country: 100, pronouns: 40, credentials: 100, personal_linkedin: 300, booking_url: 300 };

function PersonDrawer({ person, everyone, canEdit, onClose, onSaved }: {
  person: Employee; everyone: Employee[]; canEdit: boolean; onClose: () => void; onSaved: (p: Employee) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const local = person.local_fields ?? [];
  // A field the directory fills can't be changed here; one that is empty, or was filled in SignGuard, can.
  const fromDirectory = (f: string) => !PROFILE.has(f) && !!person[f as keyof Employee] && !local.includes(f);
  const startEdit = () => { setForm({ ...Object.fromEntries(EDITABLE.map(([f]) => [f, String(person[f] ?? "")])), photo_url: person.photo_url ?? "" }); setError(null); setEditing(true); };
  const save = async () => {
    const keys = [...EDITABLE.map(([f]) => f as string), "photo_url"];
    const body = Object.fromEntries(keys.filter((f) => !fromDirectory(f) && form[f] !== (person[f as keyof Employee] ?? "")).map((f) => [f, form[f]]));
    if (Object.keys(body).length === 0) { setEditing(false); return; }
    setSaving(true); setError(null);
    try { onSaved(await api<Employee>(`/employees/${person.id}/details`, { method: "PUT", body })); setEditing(false); }
    catch (e) { setError((e as Error).message); }
    finally { setSaving(false); }
  };
  const [external, setExternal] = useState<SignatureResult | null>(null);
  const [internal, setInternal] = useState<SignatureResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    const colleague = everyone.find((e) => e.email !== person.email)?.email ?? person.email;
    setExternal(null); setInternal(null); setError(null);
    const test = (recipients: string[]) => api<SignatureResult>("/policies/test", { body: { sender_email: person.email, recipients } });
    Promise.all([test(["someone@customer.example"]), test([colleague])])
      .then(([x, i]) => { setExternal(x); setInternal(i); })
      .catch((e: Error) => setError(e.message));
  }, [person, everyone, refresh]);

  const field = (label: string, value: string, missing?: boolean, key?: string) => (
    <div><dt>{label}</dt><dd>{value || <span className={missing ? "missing" : "sub"}>{missing ? "Missing: left out of the signature" : "–"}</span>}
      {value && key && local.includes(key) && <> <Badge>Added in SignGuard</Badge></>}</dd></div>
  );
  const sig = (label: string, r: SignatureResult | null) => (
    <div className="section">
      <div className="section-head"><h3 style={{ margin: 0 }}>{label}</h3>
        {r && (r.template_name ? <span className="sub"><Link to={`/signatures`}>{r.template_name}</Link> via {r.policy_name}</span> : <Badge tone="bad">No signature</Badge>)}
      </div>
      {r ? <SignaturePreview html={r.html} height={230} /> : <p className="sub">Loading…</p>}
    </div>
  );
  return (
    <Drawer title={person.name} onClose={onClose} width={680}>
      <ErrorNote error={error} />
      {editing ? (
        <div className="section">
          {EDITABLE.map(([f, label, hint]) => (
            <label key={f} className="field">{label}
              <input value={form[f] ?? ""} maxLength={MAX_LEN[f] ?? 50} disabled={fromDirectory(f) || saving} placeholder={hint}
                onChange={(e) => setForm((x) => ({ ...x, [f]: e.target.value }))} />
              {fromDirectory(f) && <small className="sub">From your directory. Change it in Microsoft 365 or Google Workspace.</small>}
            </label>
          ))}
          <div className="field">Photo
            <div className="photo-edit">
              {form.photo_url ? <img src={form.photo_url} alt={`${person.name}'s photo`} className="photo-thumb" /> : <span className="photo-thumb empty" aria-hidden="true">{initials(person.name)}</span>}
              {fromDirectory("photo_url") ? <small className="sub">From your directory.</small> : (
                <span className="row tight">
                  <ImageUpload crop="circle" disabled={saving} onUploaded={(url) => setForm((x) => ({ ...x, photo_url: url }))} />
                  {form.photo_url && <AdjustPhoto url={form.photo_url} disabled={saving} onUploaded={(url) => setForm((x) => ({ ...x, photo_url: url }))} />}
                  {form.photo_url && <button type="button" className="link-button" disabled={saving} onClick={() => setForm((x) => ({ ...x, photo_url: "" }))}>Remove photo</button>}
                </span>
              )}
            </div>
            <small className="sub">Square PNG or JPEG, up to 512 KB. Signatures with a Photo element show it.</small>
          </div>
          <p className="hint">Used only where your directory has no value.</p>
          <div className="row tight">
            <button className="secondary" onClick={() => setEditing(false)} disabled={saving}>Cancel</button>
            <button onClick={save} disabled={saving}>{saving ? "Saving…" : "Save details"}</button>
          </div>
        </div>
      ) : (
        <>
          <div className="photo-edit">
            {person.photo_url ? <img src={person.photo_url} alt={`${person.name}'s photo`} className="photo-thumb" /> : <span className="photo-thumb empty" aria-hidden="true">{initials(person.name)}</span>}
            <span className="sub">{person.photo_url ? (local.includes("photo_url") ? <>Photo uploaded in SignGuard</> : "Photo from your directory") : "No photo: the Photo element is left out of this person's signature."}
              {canEdit && !fromDirectory("photo_url") && <> <button className="link-button" onClick={startEdit}>{person.photo_url ? "Change" : "Upload a photo"}</button></>}</span>
          </div>
          <dl className="facts">
            {field("Email", person.email)}
            {field("Job title", person.job_title, true, "job_title")}
            {field("Department", person.department, true)}
            {field("Phone", person.phone, true, "phone")}
            {field("Mobile", person.mobile, false, "mobile")}
            {field("Office", [person.office_location, person.city, person.country].filter(Boolean).join(", "), false, local.includes("office_location") ? "office_location" : local.includes("city") ? "city" : "country")}
            {field("Pronouns", person.pronouns ?? "")}
            {field("Credentials", person.credentials ?? "")}
            {field("LinkedIn profile", person.personal_linkedin ?? "")}
            {field("Booking link", person.booking_url ?? "")}
            {field("Manager", person.manager_email)}
            {field("Last synced", fmt(person.synced_at))}
          </dl>
          <p className="hint">From your directory. {canEdit
            ? <><button className="link-button" onClick={startEdit}>Edit details</button></>
            : "Change them in Microsoft 365 or Google Workspace."}</p>
        </>
      )}
      {canEdit && <AssignPanel person={person} onChanged={() => setRefresh((n) => n + 1)} />}
      {sig("To people outside the company", external)}
      {sig("To colleagues", internal)}
      <p className="hint"><Link to="/rules?tab=tester">Open the rules tester</Link> to try other recipients or delegated mailboxes.</p>
    </Drawer>
  );
}

/** Pick a signature for this person directly (an "Assign" rule), or leave it to the rules. */
function AssignPanel({ person, onChanged }: { person: Employee; onChanged: () => void }) {
  const templates = useLoad(() => api<{ id: number; name: string; live_version: number | null }[]>("/templates"));
  const policies = useLoad(() => api<AssignPolicy[]>("/policies"));
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ good: boolean; text: string } | null>(null);
  const me = person.email.toLowerCase();
  const current = (a: Audience) => (policies.data ?? []).find((p) => p.assignment && p.recipient_type === a
    && p.people.split(",").map((x) => x.trim().toLowerCase()).includes(me))?.template_id ?? 0;
  const change = async (a: Audience, templateId: number) => {
    setBusy(true); setMsg(null);
    try {
      await assign([me], templateId || null, a);
      const t = templates.data?.find((x) => x.id === templateId);
      setMsg({ good: true, text: t ? `${person.name} now gets “${t.name}” for ${AUDIENCE_TEXT[a].toLowerCase()}.${t.live_version ? "" : " It isn't live yet, so it applies once approved."}`
        : `${person.name} is back on the ordinary rules for ${AUDIENCE_TEXT[a].toLowerCase()}.` });
      policies.reload(); onChanged();
    } catch (e) { setMsg({ good: false, text: (e as Error).message }); }
    finally { setBusy(false); }
  };
  return (
    <div className="section">
      <h3 style={{ margin: "0 0 8px" }}>Assign a signature</h3>
      <div className="assign-grid">
        {(["external", "internal"] as Audience[]).map((a) => (
          <label key={a} className="field">{AUDIENCE_TEXT[a]}
            <select value={current(a)} disabled={busy || !templates.data || !policies.data} onChange={(e) => change(a, Number(e.target.value))}>
              <option value={0}>Decided by the rules</option>
              {(templates.data ?? []).map((t) => <option key={t.id} value={t.id}>{t.name}{t.live_version ? "" : " (not live)"}</option>)}
            </select>
          </label>
        ))}
      </div>
      {msg && <div className={`note ${msg.good ? "good" : "bad"}`}>{msg.text}</div>}
    </div>
  );
}
