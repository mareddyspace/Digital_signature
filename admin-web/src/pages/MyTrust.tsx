import { useState } from "react";
import { Link } from "react-router-dom";
import { CopyActions } from "../CopyActions";
import { KINDS, KindBadge, type Kind } from "../profiles";
import { DownloadMenu } from "../signatureFiles";
import { api, download, fmt, type Delegation, type Employee, type Permission } from "../api";
import { AdjustPhoto, Badge, ErrorNote, ImageUpload, Page, PERMISSION_TEXT, SignaturePreview, SignatureThumb, StateBadge, flagText, photoFile, useLoad } from "../ui";

interface MyTrustData {
  me: { name: string; email: string; job_title: string; department: string };
  signature_external: string;
  signature_internal: string;
  signature_for_mail_apps: string;
  who_can_send_as_me: Permission[];
  delegations: Delegation[];
}

export default function MyTrust() {
  const { data, error, reload } = useLoad(() => api<MyTrustData>("/me/trust"));
  return (
    <Page title="My signature" intro="Your signature, and everyone who can send email as you.">
      <ErrorNote error={error} />
      {data && (
        <>
          <InstallInOutlook html={data.signature_for_mail_apps} />
          <OutlookSignatures email={data.me.email} />
          <MyDetails onSaved={reload} />
          <h2 className="section">Who can send as me</h2>
          {data.who_can_send_as_me.length === 0 ? (
            <div className="empty">Nobody else has access to your mailbox.</div>
          ) : (
            <div className="card flush table-wrap"><table>
              <thead><tr><th>Person</th><th>Access</th><th>Granted</th><th>Last used</th><th>Status</th></tr></thead>
              <tbody>
                {data.who_can_send_as_me.map((p) => (
                  <tr key={p.id}>
                    <td><strong>{p.trustee_name}</strong><div className="sub">{p.trustee}</div></td>
                    <td>{PERMISSION_TEXT[p.type] ?? p.type}</td>
                    <td>{fmt(p.granted_at)}</td>
                    <td>{p.last_used ? fmt(p.last_used) : "Never"}</td>
                    <td>{p.flags.length ? p.flags.map((f) => <Badge key={f} tone="bad">{flagText(f)}</Badge>) : <Badge tone="good">Approved</Badge>}</td>
                  </tr>
                ))}
              </tbody>
            </table></div>
          )}
          <p className="sub">Don't recognise someone? Tell your IT team. To give someone time-limited access, use <Link to="/delegations">Delegations</Link>.</p>

          <h2 className="section">My delegations</h2>
          {data.delegations.length === 0 ? (
            <div className="empty">No delegations.</div>
          ) : (
            <div className="card flush table-wrap"><table>
              <thead><tr><th>Who sends</th><th>For whom</th><th>Until</th><th>Status</th></tr></thead>
              <tbody>
                {data.delegations.map((d) => (
                  <tr key={d.id}>
                    <td>{d.delegate_name}</td>
                    <td>{d.owner_name}</td>
                    <td>{fmt(d.ends_at)}</td>
                    <td><StateBadge state={d.state} /></td>
                  </tr>
                ))}
              </tbody>
            </table></div>
          )}

          <h2 className="section">My signatures</h2>
          <div className="two">
            <div><h3>To people outside the company</h3><SignaturePreview html={data.signature_external} /></div>
            <div><h3>To colleagues</h3><SignaturePreview html={data.signature_internal} height={120} /></div>
          </div>
        </>
      )}
    </Page>
  );
}

const STEPS: Record<string, { name: string; steps: string[] }> = {
  web: { name: "Outlook on the web", steps: [
    "Click Copy signature above.",
    "Open outlook.office.com, then Settings (gear icon) → Account → Signatures.",
    "Click + New signature, name it SignGuard, click in the box and press Ctrl + V.",
    "Under Select default signatures, choose SignGuard for new messages and for replies/forwards. Click Save.",
  ] },
  newOutlook: { name: "New Outlook for Windows", steps: [
    "Click Copy signature above.",
    "In Outlook, Settings (gear icon) → Account → Signatures.",
    "Click + New signature, name it SignGuard and press Ctrl + V in the box.",
    "Choose SignGuard as the default for new messages and replies/forwards. Click Save.",
  ] },
  classic: { name: "Classic Outlook", steps: [
    "Click Copy signature above.",
    "In Outlook, File → Options → Mail → Signatures…",
    "Click New, name it SignGuard, click in the edit box and press Ctrl + V.",
    "Pick SignGuard for New messages and Replies/forwards, then OK.",
  ] },
};

interface Assigned {
  id: number; name: string; description: string; audiences: string[]; fits_this_email: boolean; html: string;
  kind?: Kind; client?: { name: string; project: string; designation: string; domains: string[]; ends_on: string | null } | null; why_not?: string;
}
interface MyAssignment { id: number; client_name: string; client_logo_url: string; project: string; designation: string; employee_title: string;
  starts_on: string; ends_on: string | null; state: string; status: string; decision_note: string; client_domains: string[] }

const OUTLOOK_STEPS = {
  classic: { name: "Classic Outlook (Windows)", steps: [
    "Download all of them below, then close Outlook.",
    "Press Windows + R, type %APPDATA%\\Microsoft\\Signatures and press Enter.",
    "Copy the .htm and .txt files from the download into that folder.",
    "Open Outlook: Insert → Signature now lists each one by name.",
  ] },
  web: { name: "New Outlook and Outlook on the web", steps: [
    "Click Copy signature next to one of your signatures below.",
    "In Outlook: Settings → Account → Signatures → + New signature.",
    "Type its name, press Ctrl + V, then Save. Repeat for each signature.",
    "Insert → Signature now lists them. (Microsoft doesn't let apps add these for you.)",
  ] },
  mac: { name: "Outlook for Mac", steps: [
    "Click Copy signature next to one of your signatures below.",
    "Outlook → Settings → Signatures → +, name it, press Cmd + V, save.",
  ] },
};

/** Every signature assigned to me, each ready to copy, so they can all go into Outlook's Insert → Signature list. */
function OutlookSignatures({ email }: { email: string }) {
  const [app, setApp] = useState<keyof typeof OUTLOOK_STEPS>("classic");
  const [err, setErr] = useState<string | null>(null);
  // Drawn twice: colleague signatures for an email to a colleague at your own domain (no recipients, or only
  // yourself, counts as outside), outside ones for an email outside.
  const colleague = `signguard.colleague@${email.split("@")[1] ?? ""}`;
  const list = useLoad(async () => {
    const [inside, outside] = await Promise.all([
      api<{ signatures: Assigned[] }>("/addin/signatures", { body: { recipients: [colleague] } }),
      api<{ signatures: Assigned[] }>("/addin/signatures", { body: { recipients: ["someone@outside.example"] } }),
    ]);
    const byId = new Map<number, Assigned>();
    for (const s of [...inside.signatures, ...outside.signatures]) {
      const had = byId.get(s.id);
      if (!had || (!had.html && s.html)) byId.set(s.id, s);
    }
    return [...byId.values()].sort((a, b) => a.name.localeCompare(b.name));
  }, [colleague]);
  return (
    <div className="card outlook-sigs">
      <div className="install-head">
        <div>
          <h2 className="section" style={{ margin: 0 }}>Your signatures in Outlook</h2>
          <p className="sub" style={{ margin: "4px 0 0" }}>Every signature assigned to you, with your details. Add them to Outlook's <b>Insert → Signature</b> list.</p>
        </div>
        <button className="secondary" disabled={!list.data?.length}
          onClick={() => { setErr(null); download("/me/signatures/outlook.zip", "My SignGuard signatures for Outlook.zip").catch((e) => setErr((e as Error).message)); }}>
          Download all for classic Outlook (.zip)</button>
      </div>
      <ErrorNote error={err ?? list.error} />
      <div className="seg" role="tablist" aria-label="Outlook version">
        {Object.entries(OUTLOOK_STEPS).map(([k, v]) => (
          <button key={k} role="tab" aria-selected={app === k} className={app === k ? "on" : ""} onClick={() => setApp(k as keyof typeof OUTLOOK_STEPS)}>{v.name}</button>
        ))}
      </div>
      <ol className="steps">{OUTLOOK_STEPS[app].steps.map((s) => <li key={s}>{s}</li>)}</ol>
      {list.data === null ? <p className="sub">Loading your signatures…</p> : list.data.length === 0 ? (
        <p className="sub">No live signature is assigned to you yet. Ask your admin.</p>
      ) : KINDS.filter(([k]) => list.data!.some((s) => (s.kind ?? "full") === k)).map(([k, label, hint]) => (
        <section key={k}>
          <h3 className="kind-group">{label} <span className="sub" style={{ textTransform: "none", letterSpacing: 0 }}>· {hint}</span></h3>
          <div className="outlook-sig-list">
            {list.data!.filter((s) => (s.kind ?? "full") === k).map((s) => (
              <article key={s.id} className="outlook-sig">
                <div className="row between" style={{ margin: 0 }}>
                  <strong>{s.name}</strong>
                  <span className="row tight" style={{ margin: 0 }}><KindBadge kind={s.kind} />
                    {s.client ? <Badge tone="warn">{s.client.name}</Badge> : s.audiences.map((a) => <Badge key={a}>{a === "internal" ? "Colleagues" : "Outside"}</Badge>)}</span>
                </div>
                {s.client && <p className="sub" style={{ margin: 0 }}>As <b>{s.client.designation || "your title"}</b>{s.client.project ? ` on ${s.client.project}` : ""} · only for email to {s.client.domains.join(", ")}{s.client.ends_on ? ` · until ${fmt(s.client.ends_on).split(",")[0]}` : ""}</p>}
                <SignatureThumb html={s.html} height={130} />
                <CopyActions signatureHtml={s.html} name={s.name} small plain={s.kind === "plain"} />
              </article>
            ))}
          </div>
        </section>
      ))}
      <MyClientAssignments />
      <p className="sub">The SignGuard button in a new Outlook email also lists all of these and puts the one you pick into that email.</p>
    </div>
  );
}

/** My own client assignments, every status: what's approved, waiting or ended. */
function MyClientAssignments() {
  const list = useLoad(() => api<MyAssignment[]>("/me/client-assignments"));
  if (!list.data?.length) return null;
  const text: Record<string, string> = { active: "Active", pending: "Waiting for approval", scheduled: "Starts later", ended: "Ended", rejected: "Rejected", revoked: "Revoked" };
  return (
    <div className="my-assignments">
      <h3 className="kind-group">Your client assignments</h3>
      <ul className="tight-list">
        {list.data.map((a) => (
          <li key={a.id}><b>{a.client_name}</b>{a.project ? ` · ${a.project}` : ""} · as <b>{a.designation || a.employee_title}</b> · {text[a.state] ?? a.state}
            {a.decision_note && a.status === "rejected" ? ` (${a.decision_note})` : ""}</li>
        ))}
      </ul>
      <p className="sub">Your employee profile isn't changed by these. Client signatures are used only for email to that client.</p>
    </div>
  );
}

/** Copy the signature (formatted, or its HTML) so a person can paste it into their mail app's signature settings. */
function InstallInOutlook({ html }: { html: string }) {
  const [app, setApp] = useState<keyof typeof STEPS>("web");
  return (
    <div className="card install">
      <div className="install-head">
        <div>
          <h2 className="section" style={{ margin: 0 }}>Use it in Outlook</h2>
          <p className="sub" style={{ margin: "4px 0 0" }}>Copy it into Outlook's signature settings.</p>
        </div>
        <DownloadMenu name="My signature" label="Outlook files" path={(f) => `/me/signature/export?format=${f}`} />
      </div>
      <CopyActions signatureHtml={html} name="My signature" showSource />
      <div className="seg" role="tablist" aria-label="Outlook version">
        {Object.entries(STEPS).map(([key, v]) => (
          <button key={key} role="tab" aria-selected={app === key} className={app === key ? "on" : ""} onClick={() => setApp(key as keyof typeof STEPS)}>{v.name}</button>
        ))}
      </div>
      <ol className="install-steps">{STEPS[app].steps.map((s) => <li key={s}>{s}</li>)}</ol>
      <p className="sub">This copy has no per-email verification code; that needs the SignGuard Outlook add-in.</p>
    </div>
  );
}

type Details = Employee & { editable: string[]; from_directory: string[] };
const FIELD_TEXT: Record<string, string> = {
  job_title: "Job title", phone: "Phone", mobile: "Mobile", photo_url: "Photo", office_location: "Office", city: "City", country: "Country",
  pronouns: "Pronouns", credentials: "Credentials", personal_linkedin: "LinkedIn profile", booking_url: "Booking link",
};
const HINT: Record<string, string> = { pronouns: "e.g. she/her", credentials: "e.g. MBA, PMP", personal_linkedin: "https://www.linkedin.com/in/…", booking_url: "https://…" };

/** The person's own signature details; fields an admin opened for self-service can be filled in here. */
function MyDetails({ onSaved }: { onSaved: () => void }) {
  const d = useLoad(() => api<Details>("/me/details"));
  const [form, setForm] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ good: boolean; text: string } | null>(null);
  if (!d.data) return null;
  const me = d.data;
  const canEdit = (f: string) => me.editable.includes(f) && !me.from_directory.includes(f);
  const value = (f: string) => form[f] ?? String(me[f as keyof Employee] ?? "");
  const changed = me.editable.filter((f) => f !== "photo_url" && canEdit(f) && form[f] !== undefined && form[f] !== String(me[f as keyof Employee] ?? ""));
  const photoAction = async (fn: () => Promise<unknown>, text: string) => {
    setBusy(true); setMsg(null);
    try { await fn(); setMsg({ good: true, text }); d.reload(); onSaved(); }
    catch (e) { setMsg({ good: false, text: (e as Error).message }); }
    finally { setBusy(false); }
  };
  const removePhoto = () => photoAction(() => api("/me/details", { method: "PUT", body: { photo_url: "" } }), "Photo removed.");
  const save = async () => {
    setBusy(true); setMsg(null);
    try {
      await api(`/me/details`, { method: "PUT", body: Object.fromEntries(changed.map((f) => [f, form[f]])) });
      setForm({}); setMsg({ good: true, text: "Saved. Your signature uses it from your next email." });
      d.reload(); onSaved();
    } catch (e) { setMsg({ good: false, text: (e as Error).message }); }
    finally { setBusy(false); }
  };
  return (
    <div className="card section">
      <h2 style={{ margin: 0 }}>Your details</h2>
      <p className="sub" style={{ marginTop: 4 }}>What your signature shows. Most of it comes from your company directory{me.editable.length ? "; where the directory has nothing, you can fill in the fields below." : "."}
        {" "}The design, logo, colours, fonts and disclaimers are set by your company and can't be changed here.</p>
      <div className="form-grid">
        {(["job_title", "phone", "mobile", "office_location", "city", "country", "pronouns", "credentials", "personal_linkedin", "booking_url"] as const).map((f) => (
          <label key={f} className="field">{FIELD_TEXT[f]}
            <input value={value(f)} disabled={!canEdit(f) || busy} maxLength={f === "job_title" || f === "office_location" ? 200 : f === "booking_url" || f === "personal_linkedin" ? 300 : f === "pronouns" ? 40 : 100}
              onChange={(e) => setForm((x) => ({ ...x, [f]: e.target.value }))} placeholder={canEdit(f) ? HINT[f] ?? "Not set" : ""} />
            <small className="sub">{me.from_directory.includes(f) ? "From your company directory" : canEdit(f) ? "You can fill this in" : "Ask your admin"}</small>
          </label>
        ))}
      </div>
      <div className="field" style={{ marginTop: 12 }}>Photo
        <div className="photo-edit">
          {me.photo_url ? <img src={me.photo_url} alt="Your photo" className="photo-thumb" /> : <span className="photo-thumb empty" aria-hidden="true">{me.name.split(" ").map((x) => x[0]).slice(0, 2).join("")}</span>}
          {canEdit("photo_url") ? (
            <span className="row tight">
              <ImageUpload crop="circle" disabled={busy} label={me.photo_url ? "Change photo" : "Upload photo"}
                upload={async (f) => (await api<{ photo_url: string }>("/me/photo", { body: await photoFile(f) })).photo_url}
                onUploaded={() => { setMsg({ good: true, text: "Photo saved. Your signature uses it from your next email." }); d.reload(); onSaved(); }} />
              {me.photo_url && <AdjustPhoto url={me.photo_url} disabled={busy}
                upload={async (f) => (await api<{ photo_url: string }>("/me/photo", { body: await photoFile(f) })).photo_url}
                onUploaded={() => { setMsg({ good: true, text: "Photo saved. Your signature uses it from your next email." }); d.reload(); onSaved(); }} />}
              {me.photo_url && <button type="button" className="link-button" disabled={busy} onClick={() => removePhoto()}>Remove</button>}
            </span>
          ) : <small className="sub">{me.from_directory.includes("photo_url") ? "From your company directory" : "Ask your admin"}</small>}
        </div>
      </div>
      {me.editable.some((f) => f !== "photo_url") && <div className="row tight" style={{ marginTop: 12 }}><button onClick={save} disabled={busy || changed.length === 0}>{busy ? "Saving…" : "Save details"}</button></div>}
      {msg && <div className={`note ${msg.good ? "good" : "bad"}`}>{msg.text}</div>}
    </div>
  );
}
