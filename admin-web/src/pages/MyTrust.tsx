import { useState } from "react";
import { Link } from "react-router-dom";
import { api, fmt, type Delegation, type Employee, type Permission } from "../api";
import { AdjustPhoto, Badge, ErrorNote, ImageUpload, Page, PERMISSION_TEXT, SignaturePreview, StateBadge, flagText, photoFile, useLoad } from "../ui";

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

/** Copy the signature (formatted) so a person can paste it into their mail app's signature settings once. */
function InstallInOutlook({ html }: { html: string }) {
  const [app, setApp] = useState<keyof typeof STEPS>("web");
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  const copy = async () => {
    const plain = new DOMParser().parseFromString(html, "text/html").body.innerText;
    try {
      await navigator.clipboard.write([new ClipboardItem({
        "text/html": new Blob([html], { type: "text/html" }),
        "text/plain": new Blob([plain], { type: "text/plain" }),
      })]);
      setState("copied");
    } catch {
      // Older browsers: copy the rendered signature through a hidden, selected element.
      const box = document.createElement("div");
      box.innerHTML = html;
      box.style.cssText = "position:fixed;left:-9999px;top:0";
      document.body.appendChild(box);
      const range = document.createRange();
      range.selectNodeContents(box);
      const sel = window.getSelection();
      sel?.removeAllRanges();
      sel?.addRange(range);
      const ok = document.execCommand("copy");
      sel?.removeAllRanges();
      box.remove();
      setState(ok ? "copied" : "failed");
    }
  };
  return (
    <div className="card install">
      <div className="install-head">
        <div>
          <h2 className="section" style={{ margin: 0 }}>Use it in Outlook</h2>
          <p className="sub" style={{ margin: "4px 0 0" }}>Copy your signature once and paste it into Outlook's signature settings. Copy again whenever your details change.</p>
        </div>
        <button onClick={copy}>{state === "copied" ? "✓ Copied" : "Copy signature"}</button>
      </div>
      {state === "failed" && <div className="note bad" role="alert">Your browser blocked copying. Select the signature below with the mouse and press Ctrl + C.</div>}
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
      <p className="sub" style={{ marginTop: 4 }}>What your signature shows. Most of it comes from your company directory{me.editable.length ? "; where the directory has nothing, you can fill in the fields below." : "."}</p>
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
