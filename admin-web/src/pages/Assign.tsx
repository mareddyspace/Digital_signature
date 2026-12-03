import { useMemo, useState } from "react";
import { api, type Employee } from "../api";
import { ErrorNote } from "../ui";
import { PeoplePicker } from "./Rules";

export type Audience = "external" | "internal" | "any";
export interface AssignPolicy {
  id: number; name: string; template_id: number; template_name?: string | null; recipient_type: string; people: string; assignment?: boolean;
  departments?: string; recipient_domains?: string; message_type?: string; enabled?: boolean; starts_at?: string | null; ends_at?: string | null;
}

/** The rule that gives everyone their signature for this kind of email (no departments, people or domains). */
export function everyoneRule(policies: AssignPolicy[], audience: "internal" | "external"): AssignPolicy | undefined {
  return policies.filter((p) => !p.assignment && p.enabled !== false && p.recipient_type === audience && !p.departments && !p.people
    && !p.recipient_domains && !p.starts_at && !p.ends_at && (p.message_type ?? "any") === "any").at(-1);
}
export const AUDIENCE_TEXT: Record<Audience, string> = { external: "People outside the company", internal: "Colleagues", any: "Everyone" };

const list = (v: string) => v.split(",").map((x) => x.trim().toLowerCase()).filter(Boolean);

/** Who has this signature through an "Assign" rule, per audience. */
export function assignedTo(policies: AssignPolicy[], templateId: number, audience: Audience): string[] {
  return policies.filter((p) => p.assignment && p.template_id === templateId && p.recipient_type === audience).flatMap((p) => list(p.people));
}

/** POST /policies/assign. template_id null takes the people out of their assignment for that audience. */
export function assign(emails: string[], templateId: number | null, audience: Audience) {
  return api<{ rule: AssignPolicy | null; removed_from: string[]; live: boolean | null }>("/policies/assign",
    { body: { emails, template_id: templateId, recipient_type: audience } });
}

/** Give a signature to named people. It becomes a rule above the department rules (see Rules). */
export default function AssignDialog({ template, people, policies, onClose, onDone }: {
  template: { id: number; name: string; live_version: number | null };
  people: Employee[]; policies: AssignPolicy[]; onClose: () => void; onDone: (message: string) => void;
}) {
  const [who, setWho] = useState<"everyone" | "people">("everyone");
  const [audience, setAudience] = useState<Audience>("external");
  const orgAudience: "internal" | "external" = audience === "internal" ? "internal" : "external";
  const nowForEveryone = everyoneRule(policies, orgAudience);
  const alreadyEveryone = nowForEveryone?.template_id === template.id;
  const current = useMemo(() => assignedTo(policies, template.id, audience), [policies, template.id, audience]);
  const [chosen, setChosen] = useState<Record<Audience, string[] | undefined>>({ external: undefined, internal: undefined, any: undefined });
  const picked = chosen[audience] ?? current;
  const setPicked = (v: string[]) => setChosen((c) => ({ ...c, [audience]: v }));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const added = picked.filter((e) => !current.includes(e));
  const removed = current.filter((e) => !picked.includes(e));

  const save = async () => {
    setBusy(true); setError(null);
    if (who === "everyone") {
      try {
        await api("/policies/default", { body: { template_id: template.id, recipient_type: orgAudience } });
        onDone(`“${template.name}” is now everyone's signature for ${AUDIENCE_TEXT[orgAudience].toLowerCase()}.` +
          (nowForEveryone?.template_name && !alreadyEveryone ? ` It replaces “${nowForEveryone.template_name}”.` : "") +
          " Department rules and people assigned by name still get their own.");
      } catch (e) { setError((e as Error).message); setBusy(false); }
      return;
    }
    try {
      const moved: string[] = [];
      if (added.length) moved.push(...(await assign(added, template.id, audience)).removed_from.filter((n) => !n.includes(`Assigned: ${template.name} (`)));
      if (removed.length) await assign(removed, null, audience);
      const parts = [
        added.length ? `${added.length} ${added.length === 1 ? "person gets" : "people get"} “${template.name}” for ${AUDIENCE_TEXT[audience].toLowerCase()}` : "",
        removed.length ? `${removed.length} removed (the other rules decide for them again)` : "",
        moved.length ? `moved from: ${moved.join(", ")}` : "",
      ].filter(Boolean);
      onDone(parts.join("; ") + "." + (template.live_version ? "" : " This signature isn't live yet, so nobody gets it until it's approved."));
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  return (
    <>
      <div className="drawer-backdrop" onClick={onClose} />
      <div className="modal" role="dialog" aria-modal="true" aria-label={`Assign ${template.name}`}>
        <div className="drawer-head"><h2>Assign “{template.name}”</h2><button className="icon" aria-label="Close" onClick={onClose}>✕</button></div>
        <div className="drawer-body">
          {!template.live_version && <div className="note warn">This signature isn't live yet. Approve it first, then assign it.</div>}
          <div className="field">Who gets it
            <div className="seg" role="group" aria-label="Who gets it" style={{ marginTop: 6 }}>
              <button type="button" className={who === "everyone" ? "on" : ""} aria-pressed={who === "everyone"} onClick={() => { setWho("everyone"); if (audience === "any") setAudience("external"); }}>Everyone in the organisation</button>
              <button type="button" className={who === "people" ? "on" : ""} aria-pressed={who === "people"} onClick={() => setWho("people")}>Chosen people</button>
            </div>
          </div>
          <div className="field">Used for emails to
            <div className="seg" role="group" aria-label="Used for emails to" style={{ marginTop: 6 }}>
              {(Object.keys(AUDIENCE_TEXT) as Audience[]).filter((a) => who === "people" || a !== "any").map((a) => (
                <button key={a} type="button" className={audience === a ? "on" : ""} aria-pressed={audience === a} onClick={() => setAudience(a)}>
                  {a === "internal" ? "Colleagues (internal)" : a === "external" ? "People outside the company (external)" : AUDIENCE_TEXT[a]}
                </button>
              ))}
            </div>
          </div>
          {who === "everyone" ? (
            <p className="sub">
              {alreadyEveryone ? <>This is already everyone's signature for {AUDIENCE_TEXT[orgAudience].toLowerCase()}.</>
                : <>Everyone gets this signature on email to {AUDIENCE_TEXT[orgAudience].toLowerCase()}{nowForEveryone?.template_name ? <>, instead of “{nowForEveryone.template_name}”</> : null}. Department rules and people assigned by name keep their own signature.</>}
            </p>
          ) : (
            <>
              <p className="sub" style={{ marginTop: 0 }}>The people you choose get this signature ahead of the department rules. Someone assigned here is taken out of any other assignment for the same emails.</p>
              <PeoplePicker label="People" hint={current.length ? `${current.length} assigned now.` : "Nobody is assigned yet. Search, then click a name to add it."} people={people} chosen={picked}
                onAdd={(e) => setPicked([...picked, e])} onRemove={(e) => setPicked(picked.filter((x) => x !== e))} />
            </>
          )}
          <ErrorNote error={error} />
        </div>
        <div className="drawer-foot">
          <button className="secondary" onClick={onClose}>Cancel</button>
          {who === "people" && !added.length && !removed.length && <span className="sub" style={{ marginRight: "auto" }}>Add at least one person to save.</span>}
          <button onClick={save} disabled={busy || !template.live_version || (who === "everyone" ? alreadyEveryone : !added.length && !removed.length)}>{busy ? "Saving…" : "Save assignment"}</button>
        </div>
      </div>
    </>
  );
}
