import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, fmtDate, type Employee } from "../api";
import { Badge, Drawer, EmptyState, ErrorNote, ImageUpload, Page, SignaturePreview, Skeleton, StateBadge, Toggle, useAction, useConfirm, useLoad } from "../ui";
import type { TemplateRow } from "./Signatures";

interface Client {
  id: number; name: string; domains: string[]; logo_url: string; color: string; website: string; active: boolean; assignments: number;
}
interface Assignment {
  id: number; employee_id: number; employee_name: string; employee_email: string; employee_title: string;
  client_id: number; client_name: string; client_logo_url: string; client_domains: string[]; client_active: boolean;
  template_id: number; template_name: string; template_live: boolean; project: string; designation: string; email: string; phone: string;
  starts_on: string; ends_on: string | null; auto_use: boolean; status: string; state: string; note: string; decision_note: string;
  created_by: string; decided_by: string;
}
type Form = Omit<Assignment, "id" | "employee_name" | "employee_email" | "employee_title" | "client_name" | "client_logo_url" | "client_domains"
  | "client_active" | "template_name" | "template_live" | "status" | "state" | "decision_note" | "created_by" | "decided_by"> & { id?: number };

const STATE_TONE: Record<string, "good" | "warn" | "bad" | "neutral" | "info"> = {
  active: "good", pending: "warn", scheduled: "info", ended: "neutral", rejected: "bad", revoked: "neutral",
};
const STATE_TEXT: Record<string, string> = {
  active: "Active", pending: "Waiting for approval", scheduled: "Starts later", ended: "Ended", rejected: "Rejected", revoked: "Revoked",
};
const today = () => new Date().toISOString().slice(0, 10);

function useDebounced<T>(value: T, ms = 400): T {
  const [v, setV] = useState(value);
  useEffect(() => { const t = setTimeout(() => setV(value), ms); return () => clearTimeout(t); }, [value, ms]);
  return v;
}

export default function Clients({ me }: { me: Employee }) {
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") === "clients" ? "clients" : "assignments";
  return (
    <Page title="Clients" wide
      intro="People working for a client can use a client-specific signature: the client's logo and a designation approved for that client, for email to that client only. Their employee record never changes.">
      <nav className="tabs" role="tablist">
        <button role="tab" aria-selected={tab === "assignments"} className={tab === "assignments" ? "on" : ""} onClick={() => setParams({})}>Assignments</button>
        <button role="tab" aria-selected={tab === "clients"} className={tab === "clients" ? "on" : ""} onClick={() => setParams({ tab: "clients" })}>Clients</button>
      </nav>
      {tab === "clients" ? <ClientList me={me} /> : <Assignments me={me} />}
    </Page>
  );
}

// ---------------------------------------------------------------- assignments

function Assignments({ me }: { me: Employee }) {
  const list = useLoad(() => api<Assignment[]>("/client-assignments"));
  const clients = useLoad(() => api<Client[]>("/clients"));
  const [show, setShow] = useState("open");
  const [form, setForm] = useState<Form | null>(null);
  const [rejecting, setRejecting] = useState<Assignment | null>(null);
  const [reason, setReason] = useState("");
  const [ask, dialog] = useConfirm();
  const { run, busy, Notes } = useAction(() => list.reload());
  const canRequest = me.role === "admin" || me.role === "dept_admin";
  const isAdmin = me.role === "admin";
  const rows = (list.data ?? []).filter((a) => show === "all" || (show === "open" ? ["pending", "active", "scheduled"].includes(a.state) : a.state === show));
  const waiting = (list.data ?? []).filter((a) => a.status === "pending").length;
  const blank = (): Form => ({ employee_id: 0, client_id: clients.data?.find((c) => c.active)?.id ?? 0, template_id: 0, project: "", designation: "",
    email: "", phone: "", starts_on: today(), ends_on: null, auto_use: true, note: "" });

  return (
    <>
      <Notes />
      <ErrorNote error={list.error} />
      {waiting > 0 && show !== "pending" && <div className="note warn">{waiting} assignment{waiting > 1 ? "s are" : " is"} waiting for approval. <button className="link-button" onClick={() => setShow("pending")}>Show</button></div>}
      <div className="row between">
        <div className="seg" role="group" aria-label="Show">
          {[["open", "Current and waiting"], ["pending", "Waiting"], ["ended", "Ended"], ["all", "All"]].map(([k, label]) => (
            <button key={k} className={show === k ? "on" : ""} aria-pressed={show === k} onClick={() => setShow(k)}>{label}</button>
          ))}
        </div>
        {canRequest && <button disabled={!clients.data?.some((c) => c.active)} onClick={() => setForm(blank())}>New assignment</button>}
      </div>
      {clients.data && !clients.data.length && <div className="note info">Add a client first (Clients tab): its name, email domains and logo.</div>}
      {list.data === null ? <Skeleton lines={4} /> : rows.length === 0 ? (
        <EmptyState title="No assignments here" detail="An assignment lets one person use a client-specific signature for one client, with the designation approved for that client, between two dates." />
      ) : (
        <div className="assign-list">
          {rows.map((a) => (
            <article key={a.id} className="card assign-card">
              <div className="assign-logo">{a.client_logo_url ? <img src={a.client_logo_url} alt={a.client_name} /> : <span>{a.client_name.slice(0, 2)}</span>}</div>
              <div className="assign-main">
                <div className="row tight" style={{ margin: 0 }}>
                  <strong>{a.employee_name}</strong><span className="sub">for</span><strong>{a.client_name}</strong>
                  <Badge tone={STATE_TONE[a.state] ?? "neutral"}>{STATE_TEXT[a.state] ?? a.state}</Badge>
                  {!a.client_active && <Badge tone="bad">Client switched off</Badge>}
                  {!a.template_live && <Badge tone="warn">Signature not live</Badge>}
                </div>
                <dl className="assign-facts">
                  <div><dt>Designation</dt><dd><b>{a.designation || a.employee_title}</b>{a.designation && a.designation !== a.employee_title && <span className="sub"> (their title: {a.employee_title || "none"})</span>}</dd></div>
                  {a.project && <div><dt>Project</dt><dd>{a.project}</dd></div>}
                  <div><dt>Dates</dt><dd>{fmtDate(a.starts_on)} → {a.ends_on ? fmtDate(a.ends_on) : "no end date"}</dd></div>
                  <div><dt>Signature</dt><dd>{a.template_name}{a.auto_use ? " · used automatically for this client's email" : " · only when picked"}</dd></div>
                  <div><dt>For email to</dt><dd>{a.client_domains.join(", ")}</dd></div>
                  {(a.email || a.phone) && <div><dt>Contact shown</dt><dd>{[a.email, a.phone].filter(Boolean).join(" · ")}</dd></div>}
                </dl>
                {a.note && <p className="sub">Note: {a.note}</p>}
                {a.decision_note && <p className="sub">{a.status === "rejected" ? "Rejected" : "Decision"}: {a.decision_note} ({a.decided_by})</p>}
                <p className="sub" style={{ margin: 0 }}>Requested by {a.created_by}</p>
              </div>
              <div className="assign-actions">
                {isAdmin && a.status === "pending" && (a.created_by !== me.email ? <>
                  <button className="small" disabled={busy} onClick={() => run(() => api(`/client-assignments/${a.id}/decide`, { body: { decision: "approve" } }), "Approved.")}>Approve</button>
                  <button className="secondary small" onClick={() => { setRejecting(a); setReason(""); }}>Reject</button>
                </> : <span className="sub">Another admin approves your request</span>)}
                {canRequest && a.status !== "revoked" && <button className="secondary small" onClick={() => setForm({ ...a })}>Change</button>}
                {canRequest && <button className="ghost small" onClick={() => run(() => api(`/client-assignments/${a.id}/duplicate`, { method: "POST" }), "Copied as a new request.")}>Duplicate</button>}
                {isAdmin && !["revoked", "rejected"].includes(a.status) && <button className="link-button danger" onClick={async () => (await ask({
                  title: `Stop ${a.employee_name}'s ${a.client_name} signature now?`, detail: "It stops at once and is kept for the audit trail.", confirm: "Revoke", danger: true }))
                  && run(() => api(`/client-assignments/${a.id}/revoke`, { method: "POST" }), "Revoked.")}>Revoke</button>}
              </div>
            </article>
          ))}
        </div>
      )}
      {form && <AssignmentForm me={me} form={form} clients={clients.data ?? []} onClose={() => setForm(null)} onSaved={() => { setForm(null); list.reload(); }} />}
      {rejecting && (
        <Drawer title={`Reject ${rejecting.employee_name} for ${rejecting.client_name}`} onClose={() => setRejecting(null)} width={480}
          footer={<><button className="secondary" onClick={() => setRejecting(null)}>Cancel</button>
            <button disabled={!reason.trim() || busy} onClick={() => run(() => api(`/client-assignments/${rejecting.id}/decide`, { body: { decision: "reject", note: reason } }), "Rejected.").then((ok) => ok && setRejecting(null))}>Reject</button></>}>
          <label className="field">Why (the requester sees this)<textarea rows={4} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
        </Drawer>
      )}
      {dialog}
    </>
  );
}

function AssignmentForm({ me, form, clients, onClose, onSaved }: { me: Employee; form: Form; clients: Client[]; onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState<Form>(form);
  const people = useLoad(() => api<Employee[]>("/employees"));
  const sigs = useLoad(() => api<TemplateRow[]>("/templates").then((l) => l.filter((t) => t.kind === "client")));
  const { run, busy, Notes } = useAction();
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setF((x) => ({ ...x, [k]: v }));
  useEffect(() => { if (!f.template_id && sigs.data?.length) set("template_id", sigs.data.find((t) => t.live_version)?.id ?? sigs.data[0].id); }, [sigs.data]); // eslint-disable-line react-hooks/exhaustive-deps
  // Department admins request only for their own department (the server checks this too).
  const mine = (people.data ?? []).filter((p) => (p as Employee & { active?: boolean }).active !== false && (me.role === "admin" || p.department === me.department));
  const person = mine.find((p) => p.id === f.employee_id);
  const ready = !!(f.employee_id && f.client_id && f.template_id);
  const req = useDebounced(JSON.stringify({ ...f, id: undefined }));
  const preview = useLoad(() => (ready ? api<{ html: string; live: boolean; employee_title: string; shown_title: string }>("/client-assignments/preview", { body: JSON.parse(req) }) : Promise.resolve(null)), [req, ready]);
  const save = () => run(async () => {
    const body = { ...f, id: undefined, ends_on: f.ends_on || null };
    await api(f.id ? `/client-assignments/${f.id}` : "/client-assignments", { method: f.id ? "PUT" : "POST", body });
    onSaved();
  });
  return (
    <Drawer title={f.id ? "Change assignment" : "New client assignment"} onClose={onClose} width={1040}
      footer={<><span className="sub" style={{ marginRight: "auto" }}>{f.id ? "A change needs approval again." : "An admin approves it before it's used."}</span>
        <button className="secondary" onClick={onClose}>Cancel</button><button disabled={busy || !ready} onClick={save}>{f.id ? "Save and request approval" : "Request approval"}</button></>}>
      <Notes />
      <div className="editor-split">
        <div>
          <div className="form-grid">
            <label className="field">Person<select value={f.employee_id || ""} onChange={(e) => set("employee_id", Number(e.target.value))}>
              <option value="">Choose…</option>{mine.map((p) => <option key={p.id} value={p.id}>{p.name} · {p.job_title || "no title"}</option>)}</select></label>
            <label className="field">Client<select value={f.client_id || ""} onChange={(e) => set("client_id", Number(e.target.value))}>
              {clients.filter((c) => c.active || c.id === f.client_id).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
            <label className="field">Project (optional)<input value={f.project} maxLength={200} placeholder="Data Platform rebuild" onChange={(e) => set("project", e.target.value)} /></label>
            <label className="field">Designation for this client<input value={f.designation} maxLength={200} placeholder={person?.job_title || "AI Data Engineer"} onChange={(e) => set("designation", e.target.value)} />
              <small>Shown only in this client signature. {person ? `Their title stays "${person.job_title || "none"}".` : ""}</small></label>
            <label className="field">Email shown (optional)<input value={f.email} placeholder="Their own" onChange={(e) => set("email", e.target.value)} /></label>
            <label className="field">Phone shown (optional)<input value={f.phone} maxLength={50} placeholder="Their own" onChange={(e) => set("phone", e.target.value)} /></label>
            <label className="field">From<input type="date" value={f.starts_on} onChange={(e) => set("starts_on", e.target.value)} /></label>
            <label className="field">Until (optional)<input type="date" value={f.ends_on ?? ""} onChange={(e) => set("ends_on", e.target.value || null)} /></label>
            <label className="field span">Client signature<select value={f.template_id || ""} onChange={(e) => set("template_id", Number(e.target.value))}>
              {(sigs.data ?? []).map((t) => <option key={t.id} value={t.id}>{t.name}{t.live_version ? "" : " (not live yet)"}</option>)}</select>
              {sigs.data && !sigs.data.length && <small>No client-specific signature yet. In Signatures → New signature → Profiles, start from "Client-Specific" and approve it.</small>}</label>
            <div className="span"><Toggle checked={f.auto_use} onChange={(v) => set("auto_use", v)} label="Use it automatically when every outside recipient is at this client" /></div>
            <label className="field span">Note for the approver (optional)<input value={f.note} maxLength={500} onChange={(e) => set("note", e.target.value)} /></label>
          </div>
          <p className="sub">It's used only for email whose outside recipients are all at {clients.find((c) => c.id === f.client_id)?.domains.join(", ") || "the client's domains"}. Anyone else on the email, and it isn't.</p>
        </div>
        <div>
          <h3 style={{ marginTop: 0 }}>Preview</h3>
          <ErrorNote error={preview.error} />
          {preview.data ? <>
            <SignaturePreview html={preview.data.html} height={260} />
            {!preview.data.live && <div className="note warn">The signature isn't live yet: it must be approved before this assignment can be.</div>}
          </> : <p className="sub">Choose a person, a client and a signature.</p>}
        </div>
      </div>
    </Drawer>
  );
}

// ---------------------------------------------------------------- clients

interface ClientForm { id?: number; name: string; domains: string; logo_url: string; color: string; website: string; active: boolean }

function ClientList({ me }: { me: Employee }) {
  const list = useLoad(() => api<Client[]>("/clients"));
  const [form, setForm] = useState<ClientForm | null>(null);
  const [ask, dialog] = useConfirm();
  const { run, busy, Notes } = useAction(() => list.reload());
  const isAdmin = me.role === "admin";
  const sorted = useMemo(() => [...(list.data ?? [])].sort((a, b) => Number(b.active) - Number(a.active) || a.name.localeCompare(b.name)), [list.data]);
  const save = () => form && run(async () => {
    const body = { ...form, id: undefined };
    await api(form.id ? `/clients/${form.id}` : "/clients", { method: form.id ? "PUT" : "POST", body });
    setForm(null);
  }, "Saved.");
  return (
    <>
      <Notes />
      <ErrorNote error={list.error} />
      <div className="row between">
        <p className="sub" style={{ margin: 0 }}>Only admins add clients and their logos, so nobody can use a client's branding without approval.</p>
        {isAdmin && <button onClick={() => setForm({ name: "", domains: "", logo_url: "", color: "", website: "", active: true })}>New client</button>}
      </div>
      {list.data === null ? <Skeleton lines={3} /> : sorted.length === 0 ? <EmptyState title="No clients yet" detail="Add a client: its name, the email domains its people use, and its logo." /> : (
        <div className="client-grid">
          {sorted.map((c) => (
            <article key={c.id} className={`card client-card ${c.active ? "" : "off"}`} style={{ ["--client" as string]: c.color || "var(--line-strong)" }}>
              <div className="client-logo">{c.logo_url ? <img src={c.logo_url} alt={c.name} /> : <span className="sub">No logo</span>}</div>
              <div className="row between" style={{ margin: "8px 0 2px" }}><strong>{c.name}</strong>{c.active ? <StateBadge state="active" /> : <Badge>Switched off</Badge>}</div>
              <div className="sub">{c.domains.join(", ")}</div>
              {c.website && <div className="sub">{c.website}</div>}
              <div className="sub">{c.assignments} assignment{c.assignments === 1 ? "" : "s"}</div>
              {isAdmin && <div className="row" style={{ marginBottom: 0 }}>
                <button className="secondary small" onClick={() => setForm({ ...c, domains: c.domains.join(", ") })}>Edit</button>
                {c.assignments === 0 && <button className="link-button danger" onClick={async () => (await ask({ title: `Delete ${c.name}?`, confirm: "Delete", danger: true }))
                  && run(() => api(`/clients/${c.id}`, { method: "DELETE" }), "Deleted.")}>Delete</button>}
              </div>}
            </article>
          ))}
        </div>
      )}
      {form && (
        <Drawer title={form.id ? `Edit ${form.name}` : "New client"} onClose={() => setForm(null)} width={560}
          footer={<><button className="secondary" onClick={() => setForm(null)}>Cancel</button><button disabled={busy || !form.name.trim() || !form.domains.trim()} onClick={save}>Save</button></>}>
          <div className="form-grid">
            <label className="field span">Name<input value={form.name} maxLength={200} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
            <label className="field span">Email domains<input value={form.domains} placeholder="acme.com, acme.co.uk" onChange={(e) => setForm({ ...form, domains: e.target.value })} />
              <small>Client signatures are used only when every outside recipient is at one of these (subdomains count).</small></label>
            <label className="field span">Logo (https)<input value={form.logo_url} placeholder="https://" onChange={(e) => setForm({ ...form, logo_url: e.target.value })} />
              <ImageUpload label="Upload logo" crop="free" onUploaded={(u) => setForm({ ...form, logo_url: u })} /></label>
            {form.logo_url && <div className="span client-logo big"><img src={form.logo_url} alt="Logo preview" /></div>}
            <label className="field">Brand colour<input type="color" value={form.color || "#1f62c9"} onChange={(e) => setForm({ ...form, color: e.target.value })} /></label>
            <label className="field">Website (optional)<input value={form.website} placeholder="https://" onChange={(e) => setForm({ ...form, website: e.target.value })} /></label>
            <div className="span"><Toggle checked={form.active} onChange={(v) => setForm({ ...form, active: v })} label="Active (switched off: no client signature for it is used)" /></div>
          </div>
        </Drawer>
      )}
      {dialog}
    </>
  );
}
