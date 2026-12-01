import { useState } from "react";
import { api, download, fmt, type AuditEvent } from "../api";
import { ErrorNote, ListSearch, Page, breakable, matches, useLoad } from "../ui";

// Labels match the sidebar names; values are action prefixes recorded by the backend.
const GROUPS = [
  ["", "Everything"],
  ["template.", "Signatures"],
  ["policy.", "Rules and assignments"],
  ["campaign.", "Campaigns"],
  ["disclaimer.", "Disclaimers"],
  ["brand.", "Brand kit"],
  ["delegation.", "Delegations"],
  ["permission", "Mailbox access"],
  ["verify.", "Verification checks"],
  ["integrity.", "Integrity"],
  ["signature.", "Signature warnings"],
  ["directory.", "Directory sync"],
  ["employee.", "People details"],
  ["auth.", "Sign-in and roles"],
  ["email.", "Emails sent"],
  ["deployment.", "Deployments"],
  ["automation.", "Automation"],
  ["approval.", "Approval setting"],
  ["settings.", "Other settings"],
  ["asset.", "Images"],
];

/** Readable detail values: lists joined, old/new pairs as "old → new", other objects as JSON. */
function detailText(v: unknown): string {
  if (Array.isArray(v)) return v.map(detailText).join(", ");
  if (v && typeof v === "object") {
    const o = v as Record<string, unknown>;
    if ("old" in o && "new" in o && Object.keys(o).length === 2) return `${detailText(o.old) || "(empty)"} → ${detailText(o.new) || "(empty)"}`;
    return Object.entries(o).map(([k, x]) => `${k}: ${detailText(x)}`).join("; ");
  }
  return String(v);
}

export default function AuditLog() {
  const [action, setAction] = useState("");
  const list = useLoad(() => api<AuditEvent[]>(`/audit?limit=300${action ? `&action=${encodeURIComponent(action)}` : ""}`), [action]);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const all = list.data ?? [];
  const rows = all.filter((a) => matches(query, a.actor, a.action, a.target_type, a.target_id, detailText(a.details)));

  return (
    <Page
      title="Audit log"
      intro="Every change, approval, delegation and verification check. Entries can't be edited or deleted."
      actions={
        <button className="secondary" onClick={() => download(`/audit.csv${action ? `?action=${encodeURIComponent(action)}` : ""}`, "signguard-audit.csv").catch((e) => setError(e.message))}>
          Export CSV
        </button>
      }
    >
      <ErrorNote error={list.error ?? error} />
      <div className="chips">
        {GROUPS.map(([value, label]) => (
          <button key={value} className={`chip ${action === value ? "selected" : ""}`} onClick={() => setAction(value)}>{label}</button>
        ))}
      </div>
      <ListSearch value={query} onChange={setQuery} placeholder="Search who, what or details" shown={rows.length} total={all.length} />
      <div className="card flush table-wrap"><table className="addr-table">
        <thead><tr><th>When</th><th>Who</th><th>Action</th><th>On</th><th>Details</th></tr></thead>
        <tbody>
          {list.data && rows.length === 0 && <tr><td colSpan={5} className="empty">{query ? "Nothing matches your search." : "No entries yet."}</td></tr>}
          {rows.map((a) => (
            <tr key={a.id}>
              <td className="nowrap">{fmt(a.created_at)}</td>
              <td>{breakable(a.actor)}</td>
              <td><code>{a.action}</code></td>
              <td>{a.target_type} {a.target_id}</td>
              <td className="details">
                {Object.entries(a.details).filter(([, v]) => v !== null && v !== "").map(([k, v]) => (
                  <span key={k}>{k}: {detailText(v)}</span>
                ))}
              </td>
            </tr>
          ))}
        </tbody>
      </table></div>
    </Page>
  );
}
