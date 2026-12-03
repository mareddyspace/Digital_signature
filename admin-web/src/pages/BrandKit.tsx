import { useEffect, useState } from "react";
import { api, fmt, type Brand, type Employee } from "../api";
import { LOGO_VERSIONS } from "./SignatureEditor";
import { AdjustPhoto, ErrorNote, ImageUpload, Page, ScoreBadge, Toggle, useAction, useLoad } from "../ui";

type Report = { template_id: number; name: string; version: number; score: number; grade: string; issues: { severity: string; message: string }[] };

const SOCIAL: [keyof Brand, string][] = [
  ["linkedin_url", "LinkedIn"], ["twitter_url", "X (Twitter)"], ["facebook_url", "Facebook"],
  ["instagram_url", "Instagram"], ["youtube_url", "YouTube"],
];

/** Networks whose icon can be uploaded, with where each publishes its official icon. */
const ICONS: [string, string, string][] = [
  ["linkedin", "LinkedIn", "https://brand.linkedin.com/"], ["youtube", "YouTube", "https://www.youtube.com/howyoutubeworks/resources/brand-resources/"],
  ["instagram", "Instagram", "https://about.meta.com/brand/resources/instagram/"], ["facebook", "Facebook", "https://about.meta.com/brand/resources/facebook/"],
  ["twitter", "X", "https://about.x.com/en/who-we-are/brand-toolkit"], ["whatsapp", "WhatsApp", "https://about.meta.com/brand/resources/whatsapp/"],
  ["website", "Website", ""],
];
/** Each platform's official colour icon (one per platform). */
const ICON_VERSIONS: [string, string][] = [["", "Icon"]];

export default function BrandKit({ me }: { me: Employee }) {
  const brand = useLoad(() => api<Brand>("/brand"));
  const reports = useLoad(() => api<Report[]>("/compliance/templates"));
  const [form, setForm] = useState<Brand | null>(null);
  const { run, busy, Notes } = useAction(() => reports.reload());
  const isAdmin = me.role === "admin";

  useEffect(() => { if (brand.data) setForm(brand.data); }, [brand.data]);
  if (!form) return <Page title="Brand kit"><ErrorNote error={brand.error} /></Page>;

  const set = <K extends keyof Brand>(k: K, v: Brand[K]) => setForm({ ...form, [k]: v });
  const text = (k: keyof Brand, label: string, placeholder = "", type = "text") => (
    <label className="field">{label}
      <input type={type} value={String(form[k] ?? "")} placeholder={placeholder} disabled={!isAdmin}
        onChange={(e) => set(k, (type === "number" ? Number(e.target.value) : e.target.value) as never)} />
    </label>
  );
  const colour = (k: "primary_color" | "secondary_color" | "accent_color", label: string) => (
    <label className="field">{label}
      <span className="color-field">
        <input type="color" value={form[k]} disabled={!isAdmin} onChange={(e) => set(k, e.target.value)} aria-label={label} />
        <input value={form[k]} disabled={!isAdmin} maxLength={7} onChange={(e) => set(k, e.target.value)} />
      </span>
    </label>
  );
  const save = () => {
    const { fonts: _f, updated_by: _u, updated_at: _a, ...body } = form; // eslint-disable-line @typescript-eslint/no-unused-vars
    void _f; void _u; void _a;
    return run(async () => { const b = await api<Brand>("/brand", { method: "PUT", body }); setForm(b); }, "Brand kit saved. Signatures use it from the next email.");
  };
  const palette = [form.primary_color, form.secondary_color, form.accent_color, ...form.palette.split(",").map((c) => c.trim()).filter(Boolean)];

  return (
    <Page
      title="Brand kit"
      intro="One place for logo, colours, fonts and links. Templates pull these in as placeholders, and every template is checked against these rules."
      actions={isAdmin && <button onClick={save} disabled={busy}>Save brand kit</button>}
    >
      <Notes />
      {!isAdmin && <div className="note warn">Only admins can change the brand kit.</div>}
      <div className="two-wide">
        <div>
          <div className="card">
            <h2>Identity</h2>
            <div className="form-grid">
              {text("company_name", "Company name")}
              {text("website", "Website", "https://www.example.com")}
              {text("logo_url", "Logo URL (https, PNG or JPG)", "https://cdn.example.com/logo.png")}
              {isAdmin && <div className="field-actions"><ImageUpload crop="free" onUploaded={(url) => set("logo_url", url)} />{form.logo_url && <AdjustPhoto shape="free" label="Crop logo" url={form.logo_url} onUploaded={(url) => set("logo_url", url)} />}<span className="sub">or upload one; SignGuard hosts it for email</span></div>}
              {text("logo_width", "Logo width (px)", "", "number")}
              <label className="field span">Office address
                <input value={form.address} disabled={!isAdmin} onChange={(e) => set("address", e.target.value)} />
              </label>
            </div>
            {form.logo_url && (
              <div className="logo-preview"><img src={form.logo_url} alt="Logo preview" width={form.logo_width} /></div>
            )}
            <h3 style={{ marginTop: 18 }}>Logo versions</h3>
            <p className="sub">Other versions your company provides. A signature's Logo element can use any of them (Properties → Version); where one isn't uploaded, the main logo is used. Upload PNGs with a transparent background, at least twice as wide as they're shown.</p>
            <div className="icon-uploads">
              {LOGO_VERSIONS.map(([v, label]) => {
                const url = form.logo_variants?.[v];
                const set_ = (u: string | undefined) => { const next = { ...(form.logo_variants ?? {}) }; if (u) next[v] = u; else delete next[v]; setForm({ ...form, logo_variants: next }); };
                return (
                  <div key={v} className={`icon-upload ${v === "dark" ? "on-dark" : ""}`}>
                    {url ? <img src={url} alt={`${label} logo`} style={{ maxWidth: 90, maxHeight: 40 }} /> : <span className="sub" style={{ width: 90 }}>Not uploaded</span>}
                    <span><b>{label}</b></span>
                    {isAdmin && <ImageUpload crop="free" label={url ? "Replace" : "Upload"} onUploaded={(u) => set_(u)} />}
                    {isAdmin && url && <button type="button" className="link-button" onClick={() => set_(undefined)}>Remove</button>}
                  </div>
                );
              })}
            </div>
          </div>
          <div className="card">
            <h2>Colours and type</h2>
            <div className="form-grid">
              {colour("primary_color", "Primary")}
              {colour("secondary_color", "Secondary (text)")}
              {colour("accent_color", "Accent")}
              <label className="field">More approved colours
                <input value={form.palette} placeholder="#eaf3ff, #f4b400" disabled={!isAdmin} onChange={(e) => set("palette", e.target.value)} />
              </label>
              <label className="field">Brand font
                <select value={form.font_family} disabled={!isAdmin} onChange={(e) => set("font_family", e.target.value)}>
                  {form.fonts.map((f) => <option key={f} value={f}>{f.split(",")[0].replace(/'/g, "")}</option>)}
                </select>
              </label>
              {text("max_width", "Maximum width (px)", "", "number")}
            </div>
            <div className="swatches" aria-label="Approved palette">
              {palette.map((c, i) => <span key={`${c}-${i}`} className="swatch" style={{ background: c }} title={c}><span>{c}</span></span>)}
            </div>
            <p className="sample" style={{ fontFamily: form.font_family, color: form.secondary_color }}>
              <b style={{ color: form.primary_color }}>Priya Sharma</b> · Executive Assistant
            </p>
          </div>
          <div className="card">
            <h2>Social links</h2>
            <div className="form-grid">{SOCIAL.map(([k, label]) => <div key={k}>{text(k, label, "https://")}</div>)}</div>
            <h3 style={{ marginTop: 18 }}>Official icons</h3>
            <p className="sub">Download each platform's official icon files from its brand page (the link beside it) and upload them here as PNG, 96 px or larger: the platform's normal colour icon. Signatures with the "Official" icon style then use them, unaltered. Platforms ask that their logos aren't recoloured or redrawn, so SignGuard only frames them. Until a file is uploaded, SignGuard's own letter mark is shown.</p>
            <table className="icon-table">
              <thead><tr><th>Platform</th>{ICON_VERSIONS.map(([, v]) => <th key={v}>{v}</th>)}</tr></thead>
              <tbody>
                {ICONS.map(([n, label, page]) => (
                  <tr key={n}>
                    <th scope="row">{label}{page && <a href={page} target="_blank" rel="noreferrer">Brand page ↗</a>}</th>
                    {ICON_VERSIONS.map(([suffix, version]) => {
                      const key = `${n}${suffix}`;
                      const url = form.icon_images?.[key];
                      return (
                        <td key={key}>
                          <div className={`icon-cell${suffix === "_white" ? " dark" : ""}`}>
                            {url ? <img src={url} alt={`${label} ${version.toLowerCase()} icon`} width={24} height={24} />
                              : <span className="icon-empty" title="Not uploaded">–</span>}
                            {isAdmin && (
                              <span className="icon-acts">
                                <ImageUpload label={url ? "Replace" : "Upload"} onUploaded={(u) => setForm({ ...form, icon_images: { ...(form.icon_images ?? {}), [key]: u } })} />
                                {url && <button type="button" className="link-button" aria-label={`Remove ${label} ${version.toLowerCase()} icon`}
                                  onClick={() => { const next = { ...(form.icon_images ?? {}) }; delete next[key]; setForm({ ...form, icon_images: next }); }}>Remove</button>}
                              </span>
                            )}
                          </div>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="sub" style={{ marginTop: 6 }}>One icon per platform: the normal colour one. Remember to click <b>Save</b> after uploading.</p>
            <p className="sub">Social blocks hide networks without a link.</p>
          </div>
        </div>
        <div>
          <div className="card">
            <h2>Compliance rules</h2>
            <Toggle label="Every template must include the logo" checked={form.require_logo} disabled={!isAdmin} onChange={(v) => set("require_logo", v)} />
            <Toggle label="Block submitting signatures that score below the minimum or have a check error" checked={form.enforce_compliance} disabled={!isAdmin} onChange={(v) => set("enforce_compliance", v)} />
            <label className="field">Minimum score: {form.min_compliance_score}
              <input type="range" min={0} max={100} step={5} value={form.min_compliance_score} disabled={!isAdmin} onChange={(e) => set("min_compliance_score", Number(e.target.value))} />
            </label>
            <p className="sub">Checks: email-safe HTML, required fields, brand colours and font, logo, width, readability and contrast, image alt text, secure links, verification code.</p>
            <p className="sub">Last changed by {form.updated_by} · {fmt(form.updated_at)}</p>
          </div>
          <div className="card">
            <h2>Live templates</h2>
            <ErrorNote error={reports.error} />
            <table>
              <thead><tr><th>Template</th><th>Score</th><th>Top issue</th></tr></thead>
              <tbody>
                {reports.data?.map((r) => (
                  <tr key={r.template_id}>
                    <td>{r.name}<div className="sub">version {r.version}</div></td>
                    <td><ScoreBadge score={r.score} grade={r.grade} /></td>
                    <td className="sub">{r.issues[0]?.message ?? "None"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="sub">Scores reflect the saved brand kit.</p>
          </div>
        </div>
      </div>
    </Page>
  );
}
