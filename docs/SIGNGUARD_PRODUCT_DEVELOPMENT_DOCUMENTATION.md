# SignGuard — product development documentation

Living record of what SignGuard does, what was added or changed, how each part was tested and what is still open.
Update it with every change: add the feature, the tests you actually ran and their real results.

- Last updated: 1 Dec 2026
- Repository: `mareddyspace/Digital_signature`
- Last pushed commit: `bc2d53f` (docs). Sections 4.20–4.24 are on the development PC, not yet committed.

**Status words used in this document**

| Word | Meaning |
|---|---|
| Verified (live) | Tested against the real Microsoft 365 tenant `vknowtech.ai` |
| Verified (app) | Tested by clicking through the running app (backend + admin web on the development PC) and checking the backend's answer |
| Verified (automated) | Covered by an automated test that was run and passed |
| Not run | Not tested yet. Never read "not run" as working |

---

## 1. What SignGuard is

An email signature management platform for Microsoft 365 (and Google Workspace), modelled on Exclaimer and CodeTwo, with a security focus: every approved signature is sealed, external email carries a verification code anyone can check, and send-as access is reviewed.

| Part | Technology | Folder |
|---|---|---|
| API | FastAPI, SQLAlchemy 2, pydantic v2, Alembic | `backend/` |
| Admin web | React, Vite, TypeScript, MSAL browser | `admin-web/` |
| Outlook add-in | Office.js, XML manifest, event-based activation | `outlook-addin/` |
| Database | SQLite locally, PostgreSQL in production | — |

## 2. Configuration

| Variable | Purpose | Default |
|---|---|---|
| `AUTH_MODE` | `dev` (pick a sample person, local only) or `entra` (Microsoft sign-in) | `dev` |
| `DATABASE_URL` | Database connection | `sqlite:///./signguard.db` |
| `DIRECTORY_SOURCE` | `sample`, `graph` (Microsoft 365) or `google` | `sample` |
| `ENTRA_TENANT_ID`, `ENTRA_API_CLIENT_ID`, `ENTRA_API_AUDIENCE`, `ENTRA_SPA_CLIENT_ID` | Microsoft sign-in (IDs only, not secrets) | — |
| `ENTRA_API_CLIENT_SECRET` | Graph directory sync. Typed at run time with `Read-Host`; never stored in files | — |
| `BOOTSTRAP_ADMINS` | Emails that become admin on first sign-in | — |
| `INTERNAL_DOMAINS` | Domains treated as internal recipients | `contoso.com` |
| `CODE_SECRET` | Key for integrity seals and verification codes. Must be set in production | development value |

Database changes are applied with an explicit step before the server starts: `python -m app.migrate` (`--check` reports without changing anything). The server refuses to start if a migration is pending.

## 3. Feature list

### Completed and verified

| Area | Feature | How it was verified |
|---|---|---|
| Foundation | Alembic migrations as an explicit deployment step; startup refuses if a migration is pending | Automated (`test_migrations.py`, run with Alembic 1.20.1) |
| Foundation | Directory sync safety: refuses an empty directory (502); holds back a sync that would remove more than 20% and more than 5 people (409, can be forced) | Automated (`test_directory.py`) |
| Sign-in | Microsoft Entra ID sign-in for admin web and API: tenant keys, audience, issuer, tenant ID, scope; identity by object ID; app roles Admin, DepartmentAdmin, Auditor | Automated (22 backend + 17 frontend tests); **live**: sign-in to tenant `vknowtech.ai` reached SignGuard on 27 Nov 2026 |
| Sign-in | Stay signed in across tabs and browser restarts (MSAL cache moved to localStorage; sign-out clears it) | Type check only. Browser retest in Microsoft mode: not run |
| Directory | Microsoft Graph sync (application permission `User.Read.All`) | **Live**: imported `admin@vknowtech.ai` with its object ID on 27 Nov 2026 |
| Signatures | Template library, visual designer, HTML editor, version history, checks (brand, accessibility, Outlook-safe HTML) | Automated + app |
| Signatures | Emoji element limited to sun, night and cloud | Automated (`test_emoji_element_offers_only_sun_night_cloud`) |
| Signatures | **Duplicate on the server** (new) — copies the live version (or the draft if never live), picks a free name, records `template.duplicated` | Automated + app (28 Nov: duplicated "Short internal" → "Short internal (copy)", draft v1) |
| Approvals | **Approval setting** (new) — two admins (default), one admin, or off; audited | Automated + app (see 6.3) |
| Rules | **Named people, exceptions, recipient domains, start/end dates** (new) | Automated + app (see 6.2) |
| Rules | Rules tester that explains each condition, including the new ones | App (28 Nov) |
| Outlook | "Copy to Outlook" on My signature: copies HTML and plain text, step tabs for Outlook on the web, new Outlook, classic Outlook | App (copy button). **Paste into real Outlook and send: not run** |
| UI | "Seal" design system: navy app bar, grouped navigation, settings gear, Ctrl+K "Go to" palette, sentence-case tables, phone and tablet layouts | App at 1440, ~1100 and 375 px wide |
| UI | In-app confirm dialog instead of the browser's `confirm()` (rules, banners, disclaimers, editor) | App (deleted a rule through it) |
| UI | Loading placeholders (`Skeleton`) and empty states (`EmptyState`) | Approval card uses Skeleton; others not yet adopted |

### Pending

| Priority | Feature | Blocked by |
|---|---|---|
| High | Real Outlook test: paste the copied signature in Outlook on the web and send to an outside address | The user's mailbox session (MFA code goes to the manager's phone) |
| High | Outlook add-in (event-based, Nested App Authentication) for one test user | Manager approval for a tenant change; HTTPS hosting |
| High | Production hosting (Render + PostgreSQL) | Hosting decision; until then links in signatures point to localhost |
| Medium | Per-person details editor (CodeTwo "User Details Editor"): admins fill in missing phone or title without changing Entra ID | Not built |
| High | Shared mailbox signatures (`ReadWriteMailbox` + `SupportsSharedFolders`) | A tenant with a shared mailbox; decision on the wider permission |
| Medium | Groups as rule senders (Entra ID groups), profile photos, delta sync | Needs `GroupMember.Read.All`; not requested yet |
| Medium | Server-side signatures (transport rule / connector) for mobile and every client | Hosting + tenant change |
| Low | Use `Skeleton`/`EmptyState` on every list page | — |
| Low | Signature designer on phones (works, but cramped; Exclaimer and CodeTwo are desktop-only too) | — |

## 4. Changes since f51d62a

### 4.1 Rule conditions: named people, exceptions, recipient domains, dates

**Why.** Exclaimer and CodeTwo let a rule target specific people, skip specific people, apply only to certain recipient domains and run between dates. SignGuard only had departments, recipient type and email type, so "a VIP signature for Fabrikam" or "a December holiday signature" was impossible.

**How it works.** A rule matches when all of these hold, checked top to bottom (first match wins):
1. The rule is on, and today is inside its dates (if any).
2. The sender is not in *Except these people*.
3. Senders: no departments and no people means everyone; otherwise the sender's department **or** their email is listed. Delegated email follows the mailbox owner.
4. Recipient type and email type match as before.
5. If *Only to these domains* is set, at least one recipient is in a listed domain; subdomains count (`eu.fabrikam.com` matches `fabrikam.com`; `notfabrikam.com` does not).

Input is cleaned on the server: emails and domains are lower-cased and de-duplicated, a leading `@` is removed, and a bad email, bad domain or end-before-start is refused with 422. Times are stored in UTC.

The automatic "shadowed rule" check treats a rule narrowed by people, domains, exceptions or dates as not covering others, so it does not wrongly report a later rule as unreachable.

**Files.** `backend/app/models.py`, `backend/app/signature.py` (`policy_matches_sender`, `match_policy`), `backend/app/automation.py` (`_covers`), `backend/app/routers/admin.py` (`PolicyIn` validators, `policy_out`), `admin-web/src/pages/Rules.tsx` (editor steps, `PeoplePicker`, list columns, tester), `admin-web/src/styles.css`.

**API.** `GET/POST/PUT /api/policies` gain `people`, `exclude_people`, `recipient_domains` (comma-separated strings), and `starts_at`, `ends_at` (ISO dates, or null). Existing clients that leave them out keep the old behaviour.

**Database.** Migration `0003_rule_conditions` adds five columns to `signature_policies`. Every new column is empty or null by default, so existing rules match exactly as before. The downgrade removes them.

### 4.2 Approval setting

**Why.** Two-admin approval was fixed. A tenant with one admin (like the test tenant) could never publish a change. Exclaimer and CodeTwo make approval optional.

**How it works.** Settings → Automation & approvals → Signature approvals:
- **Two admins** (default, recommended): nobody approves their own change.
- **One admin**: any admin approves, including their own change.
- **No approval**: submitting publishes immediately. The version is still sealed and checked, and recorded as `template.approved` with the note "approval switched off".

Switching away from two admins asks for confirmation on the page. Every change is recorded as `approval.mode_changed` (before → after), and the audit log has an "Approval setting" filter. The editor's buttons and messages follow the setting ("Publish" when approval is off).

**Files.** `backend/app/automation.py` (`APPROVAL_MODES`, `approval_mode`, `set_approval_mode`), `backend/app/routers/admin.py` (`/settings/approval`, `_make_live`, `submit`, `decide`), `admin-web/src/pages/Automation.tsx`, `SignatureEditor.tsx`, `AuditLog.tsx`, `App.tsx`.

**API.** `GET /api/settings/approval` (any reader), `PUT /api/settings/approval` `{ "mode": "two_admins" | "one_admin" | "off" }` (admins only).

**Database.** None: stored as the `approval.mode` row in the existing `settings` table. Missing means two admins.

### 4.3 Duplicate on the server

**Why.** The old Duplicate ran in the browser, failed with "name already exists" the second time, copied the draft rather than the live version, and left no "duplicated" audit entry.

**How it works.** `POST /api/templates/{id}/duplicate` with optional `{ "name": "…" }`. It copies the live version (or the latest version if never live) together with its designer layout into a new draft. Without a name it picks "X (copy)", then "X (copy 2)". Admins and department admins only.

**Files.** `backend/app/routers/admin.py`, `admin-web/src/pages/Signatures.tsx`.

### 4.4 Design system and UI fixes

- New app frame (navy app bar, settings gear, Ctrl+K "Go to" palette, grouped navigation, collapsing navigation at 1024–1279 px, drawer menu below 1024 px); Seal colour, type and spacing tokens; three overlapping style layers merged into one. Files: `App.tsx`, `styles.css`.
- `useConfirm` dialog replaces six `window.confirm` calls. File: `ui.tsx` and the pages that used it.
- `Skeleton` and `EmptyState` components (`ui.tsx`).
- Problems found and fixed in QA on 28 Nov 2026:

| Problem | Fix |
|---|---|
| Analytics: "External"/"Internal" labels drawn on top of each other; last two dates overlapping | Labels kept 14 px apart and above the axis; date next to the last one skipped |
| Status badges in lower case ("live", "sealed", "on") | Capitalised everywhere |
| "1 people have incomplete directory details" | "1 person has …" |
| Navigation links had no accessible name in the icon-only layout | `aria-label` and tooltip on every link; account button labelled |
| Four identical "Duplicate" buttons for screen readers | `aria-label="Duplicate <name>"` |
| Rules page crashed if the API returned a rule without the new fields (seen while the old backend was still running) | Rule fields read safely |
| People search list in the rule editor cut off at the bottom of the drawer | List flows in the page instead of floating |
| Phone: "Dev sign-in" pill wrapped onto two lines; tabs cut off; an odd number of stat tiles left an empty cell; a shadow strip at the left edge from the closed menu | Fixed in `styles.css` |
| Integrations page title didn't match its menu name | Both say "Integrations" |
| Texts said a second admin always approves | Now refer to the approval setting |
| Rules page broke in Vite after an edit (missing quote mark) | Fixed in minutes. Since then every change is type-checked before it is copied |

### 4.5 Outlook add-in: sign-in from Outlook, compose type, classic Outlook, honest usage figures (stage 1, 28 Nov 2026)

**Why.** The add-in could never work against a backend in Microsoft mode. It sent the developer header `X-Dev-User`, which that mode refuses. It also only ran from `https://localhost:3000`, treated forwards as replies, lacked the file classic Outlook needs, and simulator previews were counted as real Outlook use.

**What changed.**
- **Sign-in:** nested app authentication (NAA). The add-in reads `/api/auth/config` (public IDs only) and creates MSAL with `createNestablePublicClientApplication`. It gets a token for `access_as_user` silently and sends `Authorization: Bearer`. The task pane may show a Microsoft sign-in pop-up; event handlers never do. If a token can't be had, Outlook shows "SignGuard couldn't add your signature…" and the email is unaffected. Backends in dev mode still get `X-Dev-User`.
- **Compose type:** `getComposeTypeAsync` (Mailbox 1.10) gives new, reply or forward. Older clients fall back to the conversation ID.
- **One script for classic Outlook:** `serve.js` serves `/launchevent.js` as MSAL + `SIGNGUARD_ORIGIN` + the handlers, because classic Outlook's event runtime can't load modules.
- **Classic Outlook allow-list:** `serve.js` serves `/.well-known/microsoft-officeaddins-allowed.json`, listing that script.
- **Any public address:** `SIGNGUARD_ADDIN_URL` sets the address. `/manifest.xml` is served with it in place of `https://localhost:3000`.
- **Request source:** the add-in sends `client: "outlook"` and the Outlook simulator sends `client: "simulator"`. Each served signature records its `source`. Analytics, Home, Integrations and banner views count only `outlook`. Analytics says how many other signatures it left out.

**Files.** `outlook-addin/src/launchevent.js`, `outlook-addin/src/taskpane.js`, `outlook-addin/serve.js`, `outlook-addin/package.json` (adds `@azure/msal-browser`; until `npm install` runs, `serve.js` uses the copy in `admin-web/node_modules`), `backend/app/models.py`, `backend/app/signature.py`, `backend/app/routers/addin.py`, `backend/app/routers/integrations.py`, `backend/app/routers/platform.py`, `admin-web/src/pages/Compose.tsx`, `Home.tsx`, `Integrations.tsx`, `Analytics.tsx`.

**API.** `POST /api/addin/signature` accepts `client: "outlook" | "simulator"` (default `outlook`; any other value is refused with 422). `/api/analytics` totals gain `not_from_outlook`.

**Database.** Migration `0004_signature_event_source` adds `signature_events.source`. Existing rows become `unknown`, because none of them came from a real mailbox. Earlier banner view counts can't be split and are kept as they were.

**Not changed, on purpose.**
- Shared mailboxes need the add-in permission `ReadWriteMailbox` (more than today's `ReadWriteItem`) plus `SupportsSharedFolders`. That widens what the add-in may touch, so it waits until there is a shared mailbox to test with and an explicit decision.
- The legacy part of the manifest is untouched until `npm run validate` can be run on the PC.

**Tests.**
- Automated: `test_simulator_previews_do_not_count_as_outlook_use`; the migration downgrade test covers 0004. 79 passed in Claude's test copy, with Alembic 1.20.1.
- `node --check` on the three add-in scripts: passed.
- Not run yet: the add-in in real Outlook (stage 2).

### 4.6 Hosting on Render with PostgreSQL (28 Nov 2026)

**Why.** Outlook can only load the add-in from a public HTTPS address, so it can't come from your PC. Render's free web service also wipes its disk on every restart or sleep, so SQLite would lose all data there. The database moves to Render PostgreSQL.

**How it works.**
- `render.yaml` (Blueprint) creates a free Docker web service `signguard`. The values marked `sync: false` are entered in the Render dashboard: database address, Entra IDs, client secret, bootstrap admins, internal domains. `CODE_SECRET` is generated once by Render.
- **Database (changed 28 Nov):** Render allows one free PostgreSQL per workspace, and this workspace's (`nexusai-db`, created for NexusAI) already exists and holds NexusAI's data. On your decision, nothing was deleted. SignGuard has its own database, `signguard`, inside that instance, so the two projects' tables never mix. `DATABASE_URL` is the instance's Internal Database URL ending `/signguard`. **This instance expires on 9 Dec 2026** and is deleted 14 days later unless upgraded, which would take both projects' data with it.
- The container runs `python -m app.migrate` and then the server. The public address comes from Render's `RENDER_EXTERNAL_URL`.
- One service serves everything:
  - the API (`/api`);
  - the admin web (`/`);
  - the Outlook add-in (`/addin/…`), including the combined `/addin/launchevent.js`;
  - `/addin/manifest.xml`, rewritten for the Render address;
  - `/.well-known/microsoft-officeaddins-allowed.json`.
- Only named add-in files are served. Anything else under `/addin/` returns 404.
- The earlier public read-only demo Blueprint was replaced. Both would share the same free hours, and the demo used developer sign-in.

**Files.** `render.yaml`, `Dockerfile` (copies MSAL into the image; sets `ADDIN_DIR` and `MSAL_BUNDLE`), `backend/app/routers/outlook_files.py` (new), `backend/app/config.py` (`msal_bundle`), `backend/app/main.py`, `backend/tests/test_outlook_files.py` (new, 4 tests).

**Free-plan limits (Render's documentation, checked 28 Nov 2026).**
- The web service sleeps after 15 minutes without traffic and can take up to a minute to wake.
- The free database has 1 GB and expires 30 days after creation. It is deleted 14 days later unless upgraded.
- Upgrade both before real users depend on SignGuard.

**Tests.**
- All four migrations run on PostgreSQL 16 (`app.migrate`, then `--check` reports current).
- The full backend suite (83 tests) passed against PostgreSQL 16 as well as SQLite. Postgres held 25 employees and signature events tagged `outlook` and `simulator` afterwards.
- Not run yet: a Docker build, and a deployment on Render.

### 4.7 Check errors block submitting when enforcement is on; fewer Render rebuilds (28 Nov 2026)

**Check errors.** The plan said "block submitting a signature with check errors". Blocking always would have stopped internal signatures that leave out the email on purpose. Decision: with the brand kit's **Enforce compliance** switch on, a low score **or any check error** blocks submitting. With it off, nothing changes. Unsafe HTML was already always blocked. Files: `backend/app/routers/admin.py` (`submit_template`), `admin-web/src/pages/BrandKit.tsx` (switch label). Test: `test_enforced_compliance_blocks_any_error_even_with_a_high_score`. 85 backend tests passed in Claude's test copy.

**Render rebuilds.** `render.yaml` gains `buildFilter.ignoredPaths` (`docs/**`, `**/*.md`), so pushing only documentation no longer rebuilds and redeploys the service. Waking after 15 minutes idle (about 50 s or more) is part of the free plan and only a paid plan removes it. Not tested yet: a docs-only push skipping the deploy.

### 4.8 Microsoft 365 "Deploy signatures" renamed to "Export for PowerShell" (28 Nov 2026)

**Why.** It looked like a deployment and reported people as "done". In fact it only builds a file for `workers/deploy-outlook-signatures.ps1`, and that script can't set signatures while roaming signatures are on (Microsoft 365's default).

**What changed.**
- Choosing Microsoft 365 now says **Export signatures for PowerShell**, with the button **Create export** and a warning that nothing changes in Outlook until the script runs and that the add-in is the supported way.
- Each person's result is **Exported** (not "ok"), with the message "Exported. Nothing has changed in Outlook…", and the run is **Exported** (not "Completed").
- The history shows the mode as Export, Simulated or Live.
- The export file includes the exported people.
- Google Workspace is unchanged.

**Files.** `backend/app/deployments.py`, `backend/app/routers/integrations.py`, `admin-web/src/pages/Integrations.tsx`. **Tests:** `test_deployments` now checks for `exported`. 85 backend tests passed in Claude's test copy, and the type check passes on the PC.

### 4.9 No more simulated Google Workspace deployments (28 Nov 2026)

**Why.** Without a Google connection, "Deploy" ran a pretend deployment and listed people as done, which looked like a real result.

**What changed.**
- Deploying to Google Workspace without a connection is refused with 409 and "Google Workspace isn't connected…".
- The page shows that message and disables **Deploy**.
- The Google card says "Not connected: nothing can be sent to Gmail yet".
- Earlier simulated runs stay in the history, labelled "Simulated". No records were deleted.

**Files.** `backend/app/routers/integrations.py`, `admin-web/src/pages/Integrations.tsx`. **Tests:** `test_deployments` checks the refusal. 85 backend tests passed in Claude's test copy.

### 4.10 Audit of the whole product (29 Nov 2026)

A full audit compared SignGuard with Exclaimer and CodeTwo and traced the signature from creation to Outlook. Report: https://claude.ai/artifact/Tyjy6nzecicB1jAqGrbzZz. Main findings:
- The signature engine works end to end locally (create → submit → approve → rule → add-in API returns the right HTML and a code).
- It never reaches Outlook because the tenant steps are not done: SPA redirects, API consent unknown, add-in not deployed. No code fault was found in the Outlook path, but it has never run.
- "Approve" seemed broken because the default "two admins" mode can't work with one admin (both locally and in the tenant).
- The largest gap against both competitors is server-side signatures (phones, other apps).

### 4.11 Menu: Security group (Step 4, 29 Nov 2026)

Overview: Home, My signature, People. Signatures: unchanged. Security: Delegations, Mailbox access, Integrity. Insights: Analytics, Audit log. Links, roles, Ctrl+K and counts unchanged. **File:** `admin-web/src/App.tsx`. **Tests:** type check; browser (menu groups read from the page).

### 4.12 Approvals no longer dead-end (Phase A, 29 Nov 2026)

**Why.** With "two admins" and one admin, an admin's own submission could never be approved, rejected or taken back, and nothing said why.

**What changed.**
- `GET/PUT /api/settings/approval` also return `admins` (active admins). The editor and Automation & approvals warn when the mode is "two admins" and there are fewer than two.
- `POST /api/templates/{id}/withdraw`: the author or an admin takes a waiting version back to draft. Audited as `template.withdrawn`.
- Reject asks for a reason (optional). It's stored in the audit log as before. `GET /templates/{id}/versions` now returns it as `note`, shown to the author in the editor and in History.
- Submit's tooltip: "Make a change and save it to start a new version" (was "Save a draft first").

**Files.** `backend/app/routers/admin.py`, `admin-web/src/pages/SignatureEditor.tsx`, `admin-web/src/pages/Automation.tsx`. **Tests:** `test_approval_setting_reports_admin_count`, `test_author_can_withdraw_a_pending_change`, `test_rejection_reason_shows_in_version_history`; browser (6.6).

### 4.13 Outlook add-in: no empty signature (Phase B, 29 Nov 2026)

**Why.** When no rule matched, the add-in switched off the user's own Outlook signature and inserted nothing, so the email went out unsigned.

**What changed.** The user's own signature is switched off only once SignGuard returns HTML. With no HTML, Outlook shows "SignGuard has no signature for this email (reason). Your own Outlook signature is used." **File:** `outlook-addin/src/launchevent.js`. **Tests:** `node --check`; a mocked-Outlook run (no HTML → message only; HTML → message for warnings, disable, then insert). **Not run in real Outlook.**

### 4.14 Simpler Home (Step 5, 29 Nov 2026)

Three tiles at the top: New signature (hidden for auditors), Rules, Test a signature (Rules tester). Needs attention and Rollout stay. Removed: the five-number stats strip and the Recent security alerts table (alerts remain in Needs attention and the Audit log). **Files:** `admin-web/src/pages/Home.tsx`, `admin-web/src/styles.css`. **Tests:** type check, vitest, build; browser at 1366 px, ~800 px and 375 px; each tile's link.

### 4.15 Details editor (Step 6, 30 Nov 2026)

**Why.** A missing phone or job title in Entra ID left a gap in the signature, and the only fix was in Microsoft 365.

**How it works.**
- Migration `0005_local_details` adds `local_job_title`, `local_phone`, `local_mobile` to employees.
- `PUT /api/employees/{id}/details` (admins only) sets them. A field the directory already fills is refused with 409. Spaces are tidied, and an empty value clears the field.
- Directory sync uses the directory's value when it has one, otherwise the admin's value. The admin value stays stored as a fallback.
- `employee_out` returns `local_fields`, and the People panel marks those values "Added in SignGuard".
- Each change is audited as `employee.details_edited` with old and new values. Nothing is written to Entra ID.

**Files.** `backend/migrations/versions/0005_local_details.py`, `backend/app/models.py`, `backend/app/directory.py`, `backend/app/routers/admin.py`, `admin-web/src/api.ts`, `admin-web/src/pages/People.tsx`. **Tests:** `test_admin_fills_in_missing_details_and_sync_keeps_them`, `test_admin_can_clear_a_value_they_filled_in`; browser (6.7).

### 4.16 Outlook add-in manifest: requirement set 1.13 (30 Nov 2026)

**Why.** The manifest declared Mailbox 1.10 but uses events that need newer versions: recipients changed (1.11), send (1.12) and From changed (1.13). Microsoft's guidance is to declare the lowest version that supports the events used, and its sensitivity-label sample declares 1.13 for the same events. The legacy rule said `FormType="Edit"` next to a reading form. Microsoft's set-signature sample pairs the reading form with `FormType="Read"`, and modern Outlook ignores this legacy part anyway.

**What changed.** `VersionOverrides` → `bt:Sets DefaultMinVersion="1.13"`, and the legacy rule now uses `FormType="Read"`. **File:** `outlook-addin/manifest.xml`. **Tests:** `test_manifest_points_at_this_deployment` checks 1.13; the XML parses. Microsoft's validator: **"The manifest is valid."** (1 Dec, local `manifest.xml`; the live copy at `/addin/manifest.xml` is the same file with the Render address substituted). **Not run yet:** admin deployment in the tenant.

### 4.17 Assign a signature to people (30 Nov 2026)

**Why.** The only way to give someone a signature was writing a rule, and a hand-made rule could sit below a catch-all and never apply. The local "Kiran audit test" rule is below "Everyone to outside" for exactly this reason.

**How it works.**
- `POST /api/policies/assign` (admins) takes `{emails, template_id | null, recipient_type}`. Each signature and audience has one assignment rule, "Assigned: <signature> (<audience>)", listing its people.
- A new assignment rule is placed above every other rule.
- Assigning someone removes them from any other assignment for an overlapping audience. An assignment rule left with nobody is deleted, because a rule with no people would match everyone.
- `template_id: null` hands the people back to the ordinary rules.
- Unknown or inactive people are refused (422).
- A signature that isn't live is allowed, but rules skip it until it's approved, and the UI says so.
- Audited as `policy.assigned` / `policy.unassigned`, with the rules people were moved from.
- Migration `0006_assignment_rules` adds `signature_policies.assignment` (false for all existing rules).

**UI.** An "Assign" button on each signature (admins) opens a dialog with an audience choice and a people picker. Each person's panel has an "Assign a signature" choice for outside emails and for colleagues, including "Decided by the rules". The Rules list marks these rules "Assigned".

**Files.** `backend/migrations/versions/0006_assignment_rules.py`, `backend/app/models.py`, `backend/app/routers/admin.py`, `admin-web/src/pages/Assign.tsx` (new), `admin-web/src/pages/Signatures.tsx`, `admin-web/src/pages/People.tsx`, `admin-web/src/pages/Rules.tsx` (`PeoplePicker` exported, badge), `admin-web/src/styles.css`. **Tests:** `test_assign_signature_to_people`; browser (6.8).

### 4.18 Fixes from the interaction sweep (1 Dec 2026)

- **Delegations.** Approving never changes Exchange: the server records `exchange_state = "simulated"` everywhere, and `workers/apply-delegation.ps1` does the real change. The page said "Granted (simulated in dev)", which was wrong on the live site. It now says "Approved in SignGuard; not yet applied in Exchange".
- **Confirmations.** Revoke (Delegations) and Remove (Mailbox access) now ask first, like the other destructive actions.
- **Audit filters.** New groups: "People details" (`employee.`), "Sign-in and roles" (`auth.`), "Emails sent" (`email.`). "Rules" is renamed "Rules and assignments". Assignment events are `policy.*`, so they no longer appear under "Signature warnings".
- **Submit shows its blockers before the click.** The editor uses the preview's `problems` and, when the brand kit enforces compliance, the score and check errors. Submit is disabled with the reason, and a note lists what to fix.

**Files.** `admin-web/src/pages/Delegations.tsx`, `Permissions.tsx`, `AuditLog.tsx`, `SignatureEditor.tsx`, `backend/app/routers/admin.py` (action names).

### 4.19 Layout: wide tables and readable audit details (1 Dec 2026)

A scan of every page at 1366 px found three tables wider than the page: Mailbox access (Decision buttons hidden behind a scrollbar), Delegations and Audit log.
- Dates in Mailbox access and Delegations show without the time (the full time is in the tooltip). This uses the new `fmtDate` in `api.ts`.
- Email addresses break before the "@" (`breakable` in `ui.tsx`, tables with class `addr-table`).
- Long action names in the Audit log may wrap, and the Mailbox access actions wrap (`.row-actions`).
- Audit details printed objects as "[object Object]". They now read as lists, "old → new" pairs or `key: value`.

All pages were rescanned: none is wider than its container at 1366 px. The People-details audit filter shows "phone: (empty) → +91 80 4000 3003". **Files:** `admin-web/src/api.ts`, `ui.tsx`, `pages/Permissions.tsx`, `pages/Delegations.tsx`, `pages/AuditLog.tsx`, `styles.css`.

### 4.20 Outlook add-in: survives a sleeping server (1 Dec 2026)

**Why.** The free Render service sleeps after 15 minutes. Waking takes about 50 seconds, so the first email of the day could get "SignGuard couldn't add your signature".

**What changed.**
- `sgPost` retries a network error or a 5xx response up to twice, after 8 s and 15 s (about 25 s in all). It shows "SignGuard is starting up; your signature will be added in a moment." before retrying.
- The first request, for the sign-in settings (`/auth/config`), retries the same way.
- Sign-in and permission errors (401/403) are never retried.
- The notice is cleared once the signature is in.
- The task pane's Refresh retries too, with a status line.
- The code stays within ECMAScript 2016, as Microsoft requires for classic Outlook's event runtime (no async/await).

**Files.** `outlook-addin/src/launchevent.js`, `outlook-addin/src/taskpane.js`. **Tests:** `node --check`; a mocked-Outlook run of four cases (results in 6.9). Not run in real Outlook.

### 4.21 Automatic directory sync (1 Dec 2026)

A new Automation switch, "Sync people from the directory every 6 hours" (off by default). When on, the every-minute job runs `directory.sync` once 6 hours have passed since the last attempt.
- The attempt time is saved whatever the result, so a broken connection is retried at the next interval, not every minute.
- Sync's protections still apply: an empty directory is never applied, and a mass deactivation is held back.
- A failure is audited as `automation.directory_sync_failed`.
- On the free Render plan the job doesn't run while the service sleeps.

**Files.** `backend/app/automation.py`. **Test:** `test_automatic_directory_sync_runs_when_due_and_records_failures`.

### 4.22 Logo and image upload (1 Dec 2026)

**Why.** The logo and banner images had to be pasted as URLs from somewhere else.

**How it works.**
- `POST /api/assets` (admins) takes `{filename, data_base64}`. Only PNG, JPEG and GIF are accepted, detected from the file's bytes; SVG is refused because it can carry script. The limit is 512 KB, and the same image twice reuses the first address.
- Images are stored in the database (migration `0007_assets`) and served without sign-in at `/img/<id>.<ext>`, because email apps must load them. Responses use a one-year immutable cache and `nosniff`.
- The Brand kit's logo and a banner's image get an "Upload image" button that fills in the address.
- Banner images still need https, except SignGuard's own `/img/` addresses (local testing uses http).
- Audited as `asset.uploaded`.

**Files.** `backend/migrations/versions/0007_assets.py`, `backend/app/models.py` (`Asset`), `backend/app/routers/assets.py` (new), `backend/app/main.py`, `backend/app/routers/platform.py`, `admin-web/src/ui.tsx` (`ImageUpload`), `pages/BrandKit.tsx`, `pages/Campaigns.tsx`, `styles.css`. **Test:** `test_image_upload_is_served_publicly_and_checked`.

### 4.23 Employee self-service details (1 Dec 2026)

**Why.** Exclaimer lets employees fill in safe personal fields themselves; SignGuard needed an admin for every gap.

**How it works.**
- Admins choose which fields are open on Automation & approvals → Employee self-service (phone and mobile; off by default). This uses `GET/PUT /api/settings/self-service`.
- Job title can't be opened: it's an identity field kept with admins and the directory.
- Employees see "Your details" on My signature (`GET/PUT /api/me/details`) and can fill in an open field only while the directory has no value. A directory field is refused with 409, and a field that isn't open with 403.
- It uses the same storage and rule as the admin details editor (4.15), so directory sync keeps the value and the directory wins once it has one.
- Audited as `employee.details_edited` with `self_service: true`. New audit filters: "Other settings" and "Images".

**Files.** `backend/app/routers/admin.py` (`_apply_details` shared with the admin editor), `admin-web/src/pages/MyTrust.tsx`, `pages/Automation.tsx`, `pages/AuditLog.tsx`. **Test:** `test_employee_self_service_details`.

### 4.24 Signature editor: designer only, clearer states (1 Dec 2026)

**Why.** The owner decided SignGuard doesn't need an HTML editor. Exclaimer works the same way: signatures are created and edited in its designer only, and their HTML can't be edited. A review of the editor also found three unclear spots.

**What changed.**
- **No HTML editing.** "Write HTML" is removed from New signature, and the HTML tab from the editor. The editor's "switch to HTML" path is gone.
- **Older HTML signatures** (Full external, Finance external, Short internal and a local test one) keep working and stay live, unchanged. They open in a read-only "Preview" view with "rebuild it in the designer".
- "Copy a signature" and "Duplicate" are offered only for designer signatures, because a copy of an HTML one couldn't be edited. The list labels HTML ones "Older HTML (preview only)".
- The API is unchanged.
- **Conditional elements say when they appear:** "Only when sending on behalf of someone" (delegation) and "Only on email to people outside" (verification).
- **A disabled Submit says why:** "No changes to submit", "Unsaved changes" or "Fix the checks first".
- **The one-admin warning** only shows when there's a draft to submit or your own change is waiting.
- **"Guides" switch** (an idea from CodeTwo's option to turn off section borders): hides outlines, tags and empty-slot labels, to show the design as recipients see it.
- "Delete element" in the Properties pane and dragging an element off the canvas already existed, the same as Exclaimer.

**Submit investigation.** Submitting "Audit test signature" through the button worked (Pending, "Submitted. Another admin must approve it…"), then Withdraw returned it to draft. Submit is only greyed out when there's no saved draft or there are unsaved changes; both reasons now show.

**Files.** `admin-web/src/pages/SignatureEditor.tsx`, `SignatureEditor.css`, `Signatures.tsx`. **Tests:** type check; browser at 1366 px and tablet (New signature tabs, older HTML view, designer tabs, Guides on/off, hint text, conditional tags).

### 4.25 Editing that no longer dead-ends; people's photos (1 Dec 2026)

Reported after the 1 Dec deploy: fields in the designer weren't accessible, the signature's words couldn't be edited, and photo upload didn't work. Causes and fixes:

- **Locked signatures said why only at the top of the page.** A version waiting for approval disables every field; with "Two admins" and one admin it can never be approved. A bar above the canvas now says why, with **Withdraw to edit** (and a link to the approval settings when you are the only admin). People without an editing role see "View only".
- **Older HTML signatures could only be replaced by a starter.** `POST /api/designer/from-html` (`designer.from_html`) rebuilds one as designer elements: the same fields in the same order, its font, text size and colours, text lines (such as the Finance payment notice) as Text elements with their placeholders, banner and disclaimer at the end. Nothing is saved until Save draft; the live version stays until the new one is approved. Labels such as "Phone:" become the designer's own ("T").
- **Typing on the canvas.** Double-click (or Enter on a selected element) to type in a Text element or a Button's label; Esc or clicking outside finishes. Each burst of typing is one undo step. Name, title, contact details and photo are each person's own: the canvas says "From Sara's profile", and Properties links to People.
- **Undo/Redo recorded nothing in development.** The history update had a side effect that React runs twice; it is now pure. Ctrl+Z / Ctrl+Y also work while a Properties field has focus.
- **People's photos.** Microsoft directory sync brings no photos, so the Photo element was always empty. Admins upload one in the person's drawer on People (Change details → Photo); with "Photo" switched on in Automation → Employee self-service, people upload their own on My signature (`POST /api/me/photo`). Stored like other images (section 4.22) and used only while the directory has no photo; sync keeps it (`employees.local_photo_url`, migration 0008).
- **Logo from inside the designer.** The Logo element's properties can upload an image for this signature only, or go back to the Brand kit logo. Only admins can upload.

Not changed: banner and disclaimer wording is still edited in Campaigns and Disclaimers (Properties links there).

### 4.26 Rows and columns; every element editable; social link styles (1 Dec 2026)

Asked for: "an edit option for everything", placement in both directions, better social links.

- **Rows and columns.** A design is now rows (top to bottom), each with 1 to 4 columns side by side; any element goes in any column. A row's settings: number of columns, each column's width (% of the signature, or auto), horizontal and vertical alignment, a line between columns; move, add below, delete (undoable). Alt+Left/Right moves an element to the neighbouring column. Email can't position freely (Outlook ignores it), so this is the same table-based approach Exclaimer and CodeTwo use. Stored as `settings.rows` and `row`/`col` on each block; designs saved as "one column" or "two columns" convert automatically when read (`designer.normalize`); stored JSON and live HTML are untouched until the next save. Empty columns take no room in email.
- **Fixed text instead of each person's own** (empty = each person's own, as before): Name, Job title (then without the department), each contact field (links rebuilt from what's typed: `tel:` digits only, `mailto:` only for an address, a website only if it looks like one), Address. Double-click Name, Job title or Address on the canvas to type.
- **Wording:** contact labels (T, M, E, W, or hidden), the words before a delegate's name ("on behalf of"), the sentence before the verification code (`{{verify_url}}` allowed; the code is always added).
- **Social links:** styles Buttons, Round (short marks such as "in"; Outlook for Windows shows them square) and Text links; colours Brand, each network's own, Grey or Custom; three sizes; GitHub, WhatsApp and TikTok added. Each network can have a link typed for this signature; empty uses the Brand kit's. Networks without a Brand kit field appear only with a typed link; an unsafe link is dropped with its network.
- **Photo element:** "Upload <person>'s photo" saves it on the previewed person's profile (as on People).

Tests: rows and columns, typed text, rewording and social styles (3 tests).

### 4.27 Features from Exclaimer's designer (1 Dec 2026)

Compared with Exclaimer's Signature Designer (toolbox sections Text & Fields, Social Media, Social Feeds, Legal & Compliance, Tables, Images & Icons, Calendars, QR codes, Feedback; properties for fonts, hyperlinks, spacing, borders and backgrounds; support.exclaimer.com article 360052425951). Added:

- **Image element:** upload (or an https address), width, rounded corners, alt text, optional link. Left out of email until an image is set.
- **Every element:** space above and below (0–40 px) and **Show on: all emails / new emails only / replies and forwards only**. The server sets `is_new` / `is_reply` per email (the add-in already sends whether it's a reply); banner and disclaimer always show, because without their place SignGuard would add them at the end anyway.
- **Rows:** background colour and inner space.
- **Text:** bold, and an optional link (https or mailto) on the whole text.
- **Preview:** New email / Reply switch; the reply shows a quoted earlier message under the signature.
- **Feedback element** ("How did we do? Great / OK / Poor", question and answers editable). Each sender's links carry a token signed with `CODE_SECRET`, so answers can't be made up for someone else. Opening a link only shows a SignGuard page; the answer is stored when the recipient presses Send (mail security scanners open every link by themselves), with an optional comment. Repeats from the same address within 10 minutes are ignored. Report: Analytics → Feedback from recipients (`GET /api/feedback`). Table `feedback_responses`, migration 0009.
- **Position anywhere, without setting up columns first:** every element has Position Left / Centre / Right (in email: a nested table with `align`, which Outlook keeps). While dragging, a strip shows on each row's left and right edge; dropping there adds a column on that side holding the element (e.g. the logo top right beside the name; the new right column is right-aligned). At 4 columns it goes into the outermost column instead.
- **Starting layouts:** Logo beside details, Card with photo (background, feedback on replies only), Centred, in addition to Corporate, Modern two-column and Minimal.

Not added: QR codes (need an image generator; a later step), calendar booking (the Button element links to any booking page), social feeds, headline content above the email body.

### 4.28 Resize by dragging; colleagues recognised from the directory (1 Dec 2026)

- **Drag to resize** on the canvas: a selected Logo, Image or Photo has a handle on its corner (width or size, within each element's limits); the edge between two columns sets the left column's width (10–90 %); the signature's right edge sets its width (280–700 px, steps of 10). A label shows the value while dragging; each drag is one undo step.
- **Bug: internal email got the external signature** (reported from Outlook, emailing yourself). Who counts as a colleague came only from `INTERNAL_DOMAINS`, whose default is the sample `contoso.com`, so on the vknowtech.ai tenant every recipient was external. Now the domains of everyone active in the directory also count (`signature.internal_domains`; guests are never synced). `INTERNAL_DOMAINS` still adds extra domains. The Rules page shows the domains in use (`GET /api/settings/internal-domains`). Still true by design: a new email with no recipients yet gets the external signature, and it switches when recipients are added (OnMessageRecipientsChanged).

### 4.29 Freeform signatures, phase 1: format and email compiler (1 Dec 2026)

Approved plan (1 Dec): a freeform editor (place, drag, resize, rotate anywhere; containers, groups, layers, guides, snapping) next to rows and columns, which stays; react-moveable and selecto for the canvas handles; rotation for pictures and shapes only; built in phases.

Phase 1 (backend, `app/freeform.py`):
- **Format:** `{"mode": "freeform", "settings": {...}, "nodes": [...]}`; each node has x, y, w, h (px from its parent's top-left), rotation, layer (z) and props; containers (box with background, border, radius, padding) and groups hold children, nested up to 5 deep; at most 120 elements. Rotation is kept only for image, logo, photo, shape and QR; on text it is set to 0 (email can't rotate live text).
- **Compiler:** cuts the layout into horizontal bands (elements sharing vertical space), each band into columns, recursively, and writes nested tables with fixed widths, spacer cells for horizontal gaps and spacer rows for vertical gaps. Each element keeps its drawn width and height; longer content grows its box. A shape or container behind other elements becomes their cell background. `designer.normalize` / `compile_design` hand freeform designs to it, so preview, saved, published and Outlook output share one compiler.
- **What email can't do** (`freeform.problems`): elements that overlap or interlock without a shape behind them are shown one under the other in email; this is reported by `/api/designer/compile` (`layout_problems`) and blocks Submit (422).
- **Measured in a browser** (compiled HTML in a frame): every element's horizontal position matched the design exactly; vertical positions match when each box is as tall as its content (in the editor, text boxes will size to their content).
- Tests: freeform compile (columns, gaps, backgrounds, rotation rules) and overlaps blocking Submit, saving and reopening as freeform.

### 4.30 Audit of 2 Dec, step 1: freeform tested, deploy readiness (2 Dec 2026)

Audit: Claude Doc "SignGuard audit: Outlook recipients, publishing, Studio and full product (2 Dec 2026)", approved 2 Dec. Root causes found: Render ran code from commit 1e1be98 (nothing later deployed); on Render, internal domains came only from INTERNAL_DOMAINS (default contoso.com); the add-in retried for about 23 s while a sleeping free server takes about 50 s to wake; one-admin approvals dead-end; the live database expires 9 Dec.

**Freeform studio (phase 2), tested in the browser with real mouse and keyboard (local, 1366 px, 2 Dec):**

| Action | Result |
| --- | --- |
| Drag an element | Pass: logo 420,20 to 351,63 (with grid snapping); Properties and Undo follow |
| Resize with a corner handle | Pass: 120×44 to 168×72 |
| Rotate a picture | Pass: 30° (snaps in 15° steps); text can't be rotated |
| Undo ×3 (Ctrl+Z) | Pass: position, size and rotation restored; no longer marked Unsaved |
| Shift-click to select two | **Failed, fixed:** the selection library didn't know the current selection; Shift-click is now handled by SignGuard, and a selection box can start from the grey area around the signature |
| Group (Ctrl+G), copy and paste (Ctrl+C/V), delete, ungroup (Ctrl+Shift+G) | Pass: group of 2; copy pasted 16 px offset; ungroup restores exact positions |
| Overlap check | Pass: pasted copy overlapping the original is listed and Submit is disabled ("Fix the checks first") |
| Add from the toolbox, type on the canvas, nudge with Shift+arrows | Pass |
| Save draft and reopen | **Failed, fixed:** saving sent the rows-and-columns design (empty for freeform), so the server dropped the design. Now it sends whichever design is open; after the fix the moved logo (351,63) was stored and reopened exactly |

**Deploy readiness:**
- `GET /api/health` reports `build` (the commit on Render, from RENDER_GIT_COMMIT; "local" elsewhere), so it's visible which code answers Outlook.
- Add-in: up to 5 attempts over about 55 s (8, 12, 15, 20 s pauses) instead of about 23 s, for a free server waking up. Event script and task pane.

## 5. How to run the checks

In VS Code terminals on the development PC:

```
cd C:\Users\Gayathri\OneDrive\Desktop\signature\backend
.venv\Scripts\python -m pytest -q
.venv\Scripts\python -m app.migrate --check

cd C:\Users\Gayathri\OneDrive\Desktop\signature\admin-web
npx tsc --noEmit -p .
npm test
npm run build
```

## 6. Testing history

### 6.1 Automated tests

| Date | Suite | Where | Result |
|---|---|---|---|
| 26 Nov | Backend pytest | Development PC (Windows, Python 3.14) | 70 passed |
| 26 Nov | Frontend vitest | Development PC | 17 passed |
| 26 Nov | Production build (`npm run build`) | Development PC | Succeeded |
| 28 Nov | Backend pytest, including the new `test_rules_and_approvals.py` (5 tests) and the duplicate test | Claude's Linux test copy (Python 3.13, the PC's Alembic 1.20.1 and Mako); every source file checked identical to the PC by MD5 first | **78 passed** |
| 28 Nov | TypeScript check (`tsc --noEmit`) | Development PC folder | Passed (after the quote-mark fix) |
| 28 Nov | Backend pytest on PostgreSQL 16 (all 83 tests, incl. 4 new add-in hosting tests) | Claude's Linux test copy, PC's psycopg 3.3.9 | **83 passed** |
| 28 Nov | Backend pytest on the PC | Development PC | Not reported yet |
| 28 Nov | Frontend vitest and production build | Development PC | **Not run yet** (they can't run in Claude's environment: the PC's `node_modules` only has the Windows build of esbuild) |
| 29 Nov | Backend pytest (incl. Phase A tests) | Development PC | **88 passed** |
| 30 Nov | Frontend vitest and production build | Development PC | **17 passed**; build succeeded (one chunk over 500 kB: existing warning) |
| 30 Nov | Backend pytest after Step 6 (90 expected) | Development PC | Not reported in chat |
| 1 Dec | Outlook manifest validator (`npm run validate`, Microsoft's service) | Development PC | **"The manifest is valid."** Schema, launch events, send modes and the minimum requirement for VersionOverrides all passed |
| 1 Dec | Backend pytest after migration 0006, assignment and audit rename | Development PC | **91 passed** |
| 1 Dec | TypeScript check after 4.16–4.19 | Development PC folder | Passed |
| 1 Dec | Frontend vitest and production build | Development PC | **17 passed**; build succeeded (existing >500 kB chunk warning) |

### 6.2 App tests: rule conditions (28 Nov 2026, dev mode, PC backend after migration 0003)

Rule "QA Fabrikam VIP": Finance plus Sara Khan, except David Chen, external recipients in `fabrikam.com`, 28 Nov – 31 Dec 2026. It was created entirely through the editor and moved to the top. Results from `POST /api/policies/test` on the PC backend:

| Sender | Recipient | Expected | Actual |
|---|---|---|---|
| Sara Khan (Sales, named) | a@fabrikam.com | QA Fabrikam VIP | QA Fabrikam VIP ✔ |
| Sara Khan | a@northwind.com | Everyone to outside | Everyone to outside ✔ |
| David Chen (Finance, exception) | a@fabrikam.com | Finance to outside | Finance to outside ✔ |
| Arjun Rao (Finance) | a@eu.fabrikam.com | QA Fabrikam VIP | QA Fabrikam VIP ✔ |
| Arjun Rao | a@notfabrikam.com | Finance to outside | Finance to outside ✔ |
| Rahul Verma (Sales, not named) | a@fabrikam.com | Everyone to outside | Everyone to outside ✔ |

The rules tester showed "Senders ✕ Sender is in the exceptions" for David, then applied the next rule. The rule was then deleted through the new confirm dialog ("Rule deleted.", 4 rules left).

Screenshots: `screenshots/rule-editor-named-people.jpg`, `screenshots/rule-editor-recipient-domains.jpg`, `screenshots/rules-list-with-conditions.jpg`, `screenshots/confirm-dialog.jpg`.

### 6.3 App tests: approvals and duplicate (28 Nov 2026)

1. Switched to "One admin" through the on-page confirmation. The API returned `one_admin`, and the audit log has `approval.mode_changed` from `two_admins` to `one_admin` by meera.iyer@contoso.com.
2. Duplicated "Short internal" → "Short internal (copy)" (draft v1, `/signatures/5`).
3. Submitted. The page said "Submitted. An admin can now approve it.", and "Approve and publish" appeared for the same admin.
4. Approved. The API showed live v1, integrity sealed, status live. Audit: `template.duplicated`, `template.submitted`, `template.approved`.
5. Switched back to "Two admins". The API returned `two_admins`.

Screenshots: `screenshots/approval-setting.jpg`, `screenshots/editor-one-admin-approve.jpg`.

### 6.4 Page and layout review (28 Nov 2026)

Every page was opened at desktop (1440 px), mid width (~1100 px, icon navigation) and phone (375 px): Home, My signature, Signatures, signature editor, Rules (list, tester, coverage), Campaigns, Disclaimers, People, Delegations, Mailbox access, Analytics, Integrity, Audit log, Brand kit, Integrations, Automation & approvals. Problems found are in the table in 4.4. After the fixes, Home and the list pages were rechecked at 375 px. Screenshots: `screenshots/home-phone.jpg`, `screenshots/analytics-chart-labels.jpg`.

Not checked yet: the Outlook simulator (`/compose`) at phone size, and keyboard-only use of the signature designer.

### 6.5 Microsoft 365 live integration

| Test | Status | Result / reason |
|---|---|---|
| Microsoft sign-in to SignGuard (tenant `vknowtech.ai`) | Verified (live), 27 Nov | Sign-in reached SignGuard as admin@vknowtech.ai |
| Graph directory sync | Verified (live), 27 Nov | 1 user imported with object ID |
| Re-test sign-in after the localStorage change | Not run | Each sign-in needs an MFA code that goes to the manager's phone |
| Profile update → sync → signature shows new value | Not run | Needs a change in Entra ID and a second sync |
| Template publish → signature in a real Outlook mailbox | Not run | Needs the Outlook copy test or the add-in |
| New email, reply, forward in real Outlook | Not run | Rules for new/reply/forward are only tested in the rules tester and automated tests |
| Shared mailbox / send-as | Not run | Only tested with sample data (Delegations, Mailbox access); the test tenant has one mailbox |
| Outlook add-in: tenant setup (1 Dec 2026, done by the owner with the manager's admin account) | Done | SPA redirects on "SignGuard admin web" (5dc55dd6…): `https://signguard-7qwx.onrender.com/redirect.html` (was missing) and `brk-multihub://signguard-7qwx.onrender.com` added; localhost kept. API permission "SignGuard API → access_as_user" (Delegated) shown "Granted for vknowtech ai". Add-in uploaded in Microsoft 365 admin center → Integrated apps from `https://signguard-7qwx.onrender.com/addin/manifest.xml`, assigned to admin@vknowtech.ai only: "Deployed. It can take up to 72 hours for the app to appear." |
| Outlook add-in in a real mailbox (new, reply, forward, recipient change, delivered email) | Not run | Waiting for the add-in to appear in admin@vknowtech.ai's Outlook |
| Correction | — | On 30 Nov the live-site redirect was reported as registered because Microsoft's sign-in page opened without an error. That was wrong: it was missing until 1 Dec (the error only appears after signing in) |

### 6.6 App tests: approvals (29 Nov 2026, dev mode)

- Meera (the only admin) submitted "QA flow A". No Approve, Reject or Withdraw was shown before Phase A, which confirmed the dead end.
- Arjun submitted "QA flow B". Self-approval was refused (403), Meera approved it, and a rule for Kiran returned it from `/api/addin/signature` with code SG-2JUT-TKCJ.
- After Phase A, the one-admin warning showed in the editor and on Automation & approvals. Withdraw returned "QA phase A" to draft. Reject with "Please add the company website" showed the reason to the author and in History.
- Every page loaded as admin with no failed API calls.
- The QA signatures were removed afterwards with SQL on the PC. Audit entries were kept.

### 6.7 App tests: details editor (30 Nov 2026, dev mode, after migration 0005)

- On Kiran Patel, the job title (from the directory) was locked, while phone and mobile could be edited.
- A phone was saved through the form: "Added in SignGuard" was shown, and both signature previews included it.
- After a directory sync (8 updated), the phone was kept and his test signature still included it.
- Sara (employee) got 403. Overriding the directory job title got 409. Arjun (department admin) saw no edit link.
- The phone was cleared again through the form. Both changes are in the audit log with old and new values.

### 6.8 App tests: assignment and interaction sweep (30 Nov – 1 Dec 2026, dev mode, migration 0006)

**Assignment.** "Finance external" was assigned to Sara Khan for outside emails through the dialog. The note confirmed it, "Used by" listed "Assigned: Finance external (people outside)", and the rules tester gave her that signature through that rule. In her People panel the choice showed "Finance external". Choosing "Decided by the rules" removed the rule, and her previews returned to "Full external via Everyone to outside".

**Sweep** (every action was undone afterwards unless it creates history by design):

| Page | Tested | Result |
|---|---|---|
| Campaigns | Create "QA banner" → served in David's signature → edit headline → delete via confirm | Works |
| Disclaimers | Create from the "Data protection" preset → served in signature → edit → delete via confirm | Works (see the incident below) |
| Delegations | Request Meera→Kiran; self-approval 403; Kiran approves; signature says on behalf of Kiran; revoke | Works; revoke had no confirm → fixed (4.18) |
| Mailbox access | "Make time-limited" (request #3, then rejected as Rahul) | Works; Remove had no confirm → fixed. Remove is covered by `test_flows` |
| Brand kit | Turn on "require logo" and "enforce", save, then restore | Works; restored exactly |
| Signature editor | Submit of "Audit test signature" with enforcement on | Blocked: missing `{{email}}`, logo required. With enforcement off it can be submitted. (An earlier chat message wrongly said it could never be submitted.) |
| Integrations | Google deploy disabled with an explanation; Microsoft 365 "Create export" → 8/8 Exported; "Download export" JSON with 8 signatures | Works |
| My signature | Copy signature → one HTML clipboard item, "✓ Copied" | Works |
| Outlook simulator | Internal recipient → "Short internal" via "Everyone to colleagues" | Works |
| Public verification | Right recipient → verified; wrong recipient → "Code issued to someone else"; fake code → warning; loosely typed code accepted | Works |
| Rules | Switch off/on, move up/down, duplicate (opens a pre-filled copy), tester, coverage | Works (moving renumbers priorities to 10…50; order unchanged) |
| Other | Ctrl+K "audit" → Audit log; Run jobs now; an automation switch off/on; Analytics 7/30/90 days and table; Audit CSV export | Works; no failed API calls |

**Incident.** During the Disclaimers test, a script deleted the seeded "External confidentiality" disclaimer instead of the QA one. It was re-created through the API with the same name, text, priority (50), audience (external) and state (on), and confirmed in signatures again. Its ID changed from 1 to 3, and the audit log keeps both events.

### 6.9 Mocked-Outlook run of the add-in's retries (1 Dec 2026)

The real `launchevent.js` was run in Node with Office.js and `fetch` simulated (waits shortened):

| Case | Requests | What the user sees | Result |
|---|---|---|---|
| Server waking (two network errors, then fine) | 4 | "starting up" twice, then cleared; own signature off; SignGuard signature in | Signature inserted |
| Signature API answers 502 twice | 4 | Same | Signature inserted |
| 401 (sign-in refused) | 2 | "SignGuard couldn't add your signature…" at once | No retry |
| Server never answers | 3 | "starting up" twice, then the error message | Gives up after 3 tries |

## 7. Known limitations

- Signature links (verification page, banner click counting) point to `localhost` until SignGuard is hosted on a public HTTPS address.
- The copy-to-Outlook signature has no per-email verification code. That needs the add-in.
- Dev sign-in lets anyone act as anyone. It is refused on a public URL unless explicitly allowed.
- Approval mode "off" removes the human check. Seals and automatic checks still run, but nobody reviews the content.
- Rule dates are compared in UTC. The editor shows and accepts local time and converts.
- "Two admins" approval can't work with one admin. The app now warns about it, but a second admin (or "One admin") is needed.
- There is no "delete signature" in the app.
- Delegation approvals and Mailbox access removals are recorded in SignGuard only. Exchange changes need `workers/apply-delegation.ps1` (or a future worker with Exchange.ManageAsApp and a certificate).
- Automatic directory sync (4.21) only runs while the server is awake; on the free Render plan it sleeps after 15 minutes.

### 4.31 Signature Studio additions (2 Dec, "please add everything")

**Added**
- **Autosave:** two seconds after the last change. The header shows Saving…, Saved HH:MM, Unsaved changes, or Couldn't save with Retry. The button is now "Save now".
- **Per-element style (freeform):**
  - Typography: font, line height, letter spacing, upper/title case, alignment inside the box.
  - Box: background, border width and colour, corners, inner space and outer space.
  - These are compiled to table-cell styles in `freeform._leaf`, so they are email-safe: no classes and no `<style>`.
- **Table element:**
  - Up to 12×12 cells; cells can hold fields such as `{{phone}}`.
  - Options: heading row, heading background, row stripes, line width and colour, cell space, text size, column widths.
- **QR code element:** opens one of three things.
  - The person's contact card: a signed per-person vCard at `/qr/c/<token>.png`.
  - The Brand kit website.
  - A fixed https link, signed at `/qr/u/...png` so the address can't be tampered with.
  - The canvas shows the real code through `GET /api/designer/qr-src`.
- **Social "Icons" style:** round PNG images from `/icons/{network}/{colour}/{px}.png`.
  - They stay round in every email client, including older Outlook for Windows.
  - They are generic letter marks, not the networks' trademarked logos.
  - Available in both designers; it is the default for new freeform social elements.
- **Change to Freeform:** a button in the rows-and-columns designer.
  - It measures each element's on-screen position and turns rows with backgrounds into shapes.
  - It is one undo step.
- **Rotation:** QR codes can now be rotated.
- **New dependencies:** `segno` (QR) and `Pillow` (icons).

**Test results so far**
- TypeScript type check: passes.
- Backend module checks: styles, table and QR compile cleanly; the signed QR round-trips; `check_template` reports no problems.
- Icon PNGs were checked visually.
- Browser (local):
  - Icons route returns 200 image/png.
  - Adding a QR code shows the real contact-card code on the canvas.
  - Adding a table selects it and opens the Table panel with the starter cells.
  - Autosave PUT returned 200.
- **After the backend restart (12:00 to 12:12, local browser):**
  - QR address endpoint:
    - A https link gives a signed image address.
    - A `javascript:` link is refused (empty address).
    - The website option uses the Brand kit website.
    - An unknown person gets no contact-card address.
    - A tampered `/qr/u/` address returns 404; the genuine one returns 200 image/png.
  - Table: typing `{{email}}` in a cell shows on the canvas and autosave says "Saved". The email preview fills in the person's phone and email; heading row, lines and cell space match the canvas.
  - QR code: the email preview has the person's own `/qr/c/<token>.png`, and the element survives save and reload.
  - Style panel on the name:
    - Settings tried: background, 2 px border, 6 px corners, 6 px inner space, 2 px letter spacing, UPPER.
    - The canvas shows all of them, and the compiled email has them as cell styles: `bgcolor`, border, border-radius, letter-spacing, text-transform, padding. The content width shrinks to fit.
  - **Bug found and fixed: growing text now pushes elements below it down.**
    - Before: added inner space made the name box grow into the job title. That overlap blocked Submit.
    - Now: elements underneath move down by the same amount, and a card shape behind stretches to keep covering them.
    - Retest: inner space 24 grew the name from 52 to 72 px. Title, contact, social and verification moved down 20 px, the card went from 140 to 160 px, and no overlap was reported.
  - Typing values: Y on the job title and contact, and Height on the card shape, all applied.
  - Bring to front set z from 7 to 8 (the highest); Send to back set it to 0 (the lowest).
  - Shift-click in Layers selected 3 elements.
    - Align right gave all three the same right edge (540); align left gave the same left edge (20).
    - Space evenly ↕ gave equal gaps (7 px and 7 px). No overlaps.
  - Group (Ctrl+G) turned the 3 elements into one group.
  - Container → "Edit inside" showed the breadcrumb "Signature › Container". Text added there is nested inside the container; it saved, with no problems.
  - Drag-to-select from the grey area (simulated mouse) selected 4 elements.
  - Regular designer, social "Icons" style: three 20 px images load (`/icons/linkedin/2878d0/20.png` and the others).
  - Change to Freeform:
    - Template 8: all 9 elements landed within 1 px of their old positions, and Ctrl+Z restored the rows.
    - Template 7 was converted and autosaved, so it now opens as freeform. After a reload, Undo can't reverse a saved conversion.
    - Refinement: the measurement now uses the content edge rather than the old designer's 5 px selection outline.
- Testing note: the browser pane was hidden for part of the run, and hidden pages don't deliver resize notifications. Auto-height was retested with the tab in front.
- **Not verified:** the snap guides shown while dragging (they need a real mouse drag); real Outlook rendering of tables, QR codes and icon images (part of the Outlook rounds); pytest; `npm test`.

### 4.32 Recipients: aliases, organisation domains, reasons, send-time re-check (audit step 2, 2 Dec)

**Changed**
- **Aliases:** the directory sync also reads `proxyAddresses`. The `smtp:` entries and the user principal name, minus the main address, are stored in `employees.aliases` (migration **0010_aliases**). This needs no new Graph permission: `User.Read.All` already covers it.
- **Who counts as a colleague** (`signature.recipient_rules`):
  - A colleague's exact address or alias always counts.
  - The domain of every directory address and alias counts.
  - Domains an admin adds in SignGuard count.
  - `INTERNAL_DOMAINS` counts only when the variable is actually set, or with the sample directory. The old silent contoso.com default no longer applies to the real tenant.
  - Domains marked "outside" are removed from the list.
  - Optional subdomains switch.
  - Mixed recipients still get the external signature.
- **Every recipient gets a reason:** `recipient_checks` (email, internal, why) is returned by `/api/addin/signature` and `/api/policies/test`. The add-in response also carries `build`.
- **Admin:**
  - `GET/PUT /api/settings/recipients`: admin only, audited, validates domain names, and refuses a domain that is both added and excluded.
  - New Rules tab "Who counts as internal": a domain table showing where each comes from, plus the edit form.
  - The Rules tester's Result lists why each recipient counts as internal or external.
- **Outlook add-in:**
  - The task pane lists the reason for each recipient and the build number.
  - **Send-time re-check:** on Send, if the recipients or the From address changed since the signature was inserted, it asks once more (no retries) and replaces the signature. Any failure still lets the email go.

**Test results**
- pytest: **111 passed**. The new `test_aliases_subdomains_and_admin_domain_rules` covers:
  - parsing `proxyAddresses`;
  - an alias counts as a colleague, and alias domains count;
  - subdomains are off by default;
  - mixed recipients → external;
  - bad domain → 422; added-and-excluded → 422; non-admin → 403;
  - sources shown; subdomain reason; a colleague's own alias still counts when its domain is excluded; excluded-domain reason;
  - an added domain makes the add-in answer "internal" and include `build`.
- First run failed with 403: the PUT route used `require_role(ADMIN)` instead of `require_role(*ADMIN)`. Fixed.
- Browser (local):
  - The tab lists contoso.com "from the directory". Adding fabrikam.com in the form and saving showed "added in SignGuard" and updated the Rules summary line.
  - Tester: `buyer@fabrikam.com, ravi@gmail.com` → External, with a ✓/✕ reason for each address. `buyer@fabrikam.com` alone → All internal, "Short internal" via "Everyone to colleagues".
  - The test domain was then removed.
- Add-in JS parses cleanly. **Not yet tested in real Outlook:** the reasons panel and the send-time re-check. Both are part of the real Outlook round.

### 4.33 Outline view while editing (2 Dec)

Requested from a reference screenshot: a layout view with a frame round every container and element, and a label under the selected one.

**Regular designer (Guides on, the default)**
- Checkered canvas.
- Frames: purple round the signature, olive round rows, green inside columns, a light frame on each element.
- The selected element gets a blue frame and an uppercase name pill centred under it.
- Built from outlines and shadows only, so the layout doesn't move. Guides off shows the plain design.

**Freeform Studio**
- New "Outlines" checkbox beside Snap and Grid. It's on by default and remembered in the browser.
- Same colours: green for containers and groups, olive for shapes.
- The selected element gets a 2 px blue frame and an uppercase label under it, for example CONTAINER.

None of this reaches the email HTML.

**Tested in the browser (local)**
- Template 8: frames, checkered background, and a "NAME" pill on the selected name.
- Template 9: the canvas has the `outlines` class. The selected container's label shows "Container" in uppercase with a 2 px #5b6fd0 frame; labels on elements that aren't selected stay hidden.
- Type check passes.

### 4.34 Person details, gallery, canvas for every signature, self-send, links, Change design, photo cropping (2 Dec, written; NOT YET TESTED)

**Root causes found (before coding)**
- **"Not a real freeform editor":** the freeform canvas existed, but every existing and gallery signature opened in the rows-and-columns designer. The 2 Dec outline view (a checkered CSS background with frames) made that editor look like the reference screenshot. No signature is ever turned into an image.
- **Self-addressed email got a "basic" signature:** the recipient check is correct (your own address is a colleague), so the seeded rule "Everyone to colleagues → Short internal" (one line) applied.
- **Phone links:** they kept spaces (`tel:+91 80 4000 1001`).
- **Links that go nowhere:** nothing checked for them.
- **Social LinkedIn:** it could only link to the company page.
- **Basic look:** the three seeded templates are plain HTML from install, with no designer.

**Changed**
- **Person details** (migration **0011_person_details**):
  - From the directory, with SignGuard fallbacks: office, city, country (Graph `officeLocation`, `city`, `country`; no new permission).
  - SignGuard only: pronouns, credentials, personal LinkedIn, booking link (https only).
  - Name element: adds credentials and pronouns. Contact element: new Office, Booking link and LinkedIn profile items.
  - Admins edit on People; people edit when opened for self-service.
- **Gallery:** 12 designs (`designer.GALLERY`) following the Brand kit, grouped Designs / Freeform / Classic, with descriptions.
  - The button can open each person's booking link and is left out for anyone without one.
  - Fixed: the job title's colour was ignored.
  - Contact element has a text colour.
- **Signature details panel** (Signatures → Details): live and draft previews, who gets it now (`GET /api/templates/{id}/usage` runs everyone through the rules), rules, versions, actions.
- **Canvas for every signature:**
  - Rows-and-columns designs are measured on the page and opened in the freeform canvas: rows with a background become shapes, column lines become thin shapes.
  - Saved only once the user edits.
  - "Use the old rows-and-columns editor" is remembered per browser.
- **Email to yourself:**
  - When every recipient is the sender's own address or alias, the full (outside) signature is used by default, with the reason "your own address".
  - Setting: "Email only to yourself" on Rules → Who counts as internal.
- **Links:**
  - `tel:` links are rewritten to digits and "+" when rendering, so existing signatures are fixed without re-approval.
  - LinkedIn icon option "Each person's profile", falling back to the company page (`{{linkedin_link}}`).
  - New compliance rule: a link that goes nowhere (empty, `#`, or no scheme) is critical and always blocks Submit. A link to an empty Brand kit field is a warning.
- **Change design** (editor header): restart any signature, including the old HTML ones, from the gallery. It becomes a draft (live unchanged until approved) and is one undo step.
- **Photo cropping:** zoom, drag or arrow keys inside a round or square frame. Saved as a 400×400 JPEG. Used on People, My signature and the designer's Photo element, plus "Adjust photo" for an existing photo. GIFs aren't cropped.

**Test status:** TypeScript type check passes. pytest **116 passed**. The 8 new tests cover person details, the gallery (all 12 compile cleanly with score ≥ 80), the booking button, the job-title colour, the usage endpoint, self-send (default, setting and mixed), tel links, LinkedIn fallback, and dead links blocking Submit. **Not yet run:** browser checks and real Outlook. Pushed to Render at the owner's request before local testing.

### 4.35 Live findings, Official and Basic designs, website icon (2 Dec, afternoon)

**Live site checks** (signed in as admin@vknowtech.ai; build 70a391b)
- Rules: only the three from install. Directory: 1 person (admin@vknowtech.ai) with no title, department or phone. Organisation domains: vknowtech.ai, from the directory.
- Rules tester on live:
  - yourself → external, "your own address", Full external
  - colleague@vknowtech.ai → internal, Short internal
  - x@gmail.com → external, Full external
  - mixed → external
- **Root cause of the "basic" look:** the Brand kit was untouched since install (company "Contoso"; no logo, website, address or social links). Every link or icon without a destination is hidden by design.
- With the owner's approval:
  - Approvals set to **One admin** (confirmation dialog; audit-logged).
  - Brand kit filled from https://vknowtech.ai: VKNOWTECH AI, website, Kukatpally address, LinkedIn, YouTube, Instagram, Facebook, logo (the SignGuard-hosted copy).
  - Admin profile: phone +91 90100 91700 and office Kukatpally, Hyderabad, India (SignGuard values; nothing changed in Microsoft 365).
  - "Full external": Change design → Executive. It opened in the canvas as separate elements and autosaved as a draft (live unchanged).
- **Bug found and fixed:** the canvas measured a converted design at the browser pane's width (456 px instead of 560). It now measures at the signature's width.

**Owner's requirement** (supersedes the CodeTwo-style default)
- Colleagues and yourself → **full official** signature.
- Outside, including personal addresses → **basic**.
- Mixed → basic.

**Code**
- Gallery designs **Official (full)** (logo, all details, address, icons; LinkedIn uses each person's profile when they have one) and **Basic**.
- A **Website** social icon ("www"). Icons with 3-letter marks get a smaller font.
- Self-send setting wording: "Same as to colleagues / Same as to outside".

**Next, on live after deploy:** create "VKnowTech official" and "VKnowTech basic", approve them, point Everyone-to-colleagues → official and Everyone-to-outside → basic, set self → same as colleagues, verify in the tester and in real Outlook.

### 4.36 Live: official and basic signatures; better icons (2 Dec, late afternoon)

**On live** (build b46486f), with the owner's approval:
- Brand kit filled from vknowtech.ai. Admin profile phone and office set.
- Created **VKnowTech official** (id 5, Official design) and **VKnowTech basic** (id 6, Basic design) through New signature. Both opened in the canvas, separate elements, autosaved as drafts. Not live yet.
- Rendered HTML of the official draft, checked on live:
  - 9 links, all valid: https://vknowtech.ai; `tel:+919010091700`; `mailto:admin@vknowtech.ai`; LinkedIn, YouTube, Instagram and Facebook company pages; website icon.
  - 6 images (logo and 5 icons), all https with alt text.
  - Compliance 100, no issues.
- Canvas edits on live:
  - Unticked "Office" in contact details to remove the duplicated address line.
  - Typed Height and Y values to close the gap.
  - Autosave "Saved 04:19 PM"; no layout problems.
- **Found:**
  - At a narrow window (~800 px) the Studio's three panels overlap and the preview gets zero width. Needs a narrow-screen layout (to do).
  - The canvas showed "verify.contoso.com" sample text. Now uses this site's address.

**Icons** (owner: "the social media icons were too bad")
- SignGuard's own icons: bold lettering (white stroke) and a choice of shape (round / rounded / square, `?shape=`). Three-letter marks are smaller.
- **Upload the official icon per network** in Brand kit → Icons (stored in `brand_kit.icon_images`, migration **0012_icon_images**).
  - Rendered with the new inverted sections `{{^icon_x}}…{{/icon_x}}`: an uploaded icon replaces SignGuard's own; otherwise SignGuard's own is used.
  - Links go to each network's brand page. SignGuard does not draw the networks' logos itself.
- New test `test_uploaded_icons_replace_signguards_and_shapes_work`.

**Premium official design** (owner: "these are so basic")
- The Official design was rebuilt:
  - Larger logo (150 px) beside a divider.
  - Name 20 px in navy; company in the brand colour.
  - Contact lines with **round pictogram icons** (phone, mobile, envelope, globe, map pin) drawn by `icons.glyph` and served at `/icons/glyph/{kind}/{colour}/{px}.png`.
  - A **full-width band in the brand colour** with the website in white and white round social icons. Their marks use the brand colour via `?ink=`.
  - Then verification, banner and disclaimer.
- Contact element: new option "Labels look like: Letters / Round icons". Address element: "Map-pin icon".
- New test `test_official_design_uses_contact_icons_and_a_brand_band`. Not yet run or seen in a browser.
- **Cropping for logos and images:** the cropper has a "free" mode with frame choices Original / Wide 3:1 / 4:3 / Square, keeps transparency (PNG), and saves at the picture's own resolution up to 800 px wide (refused if over 512 KB). Used for the Brand kit logo ("Crop logo" for the current one) and for the Logo and Image elements ("Crop image").
- **Owner asked why Outlook shows only text:** the live rules still point at the install templates "Full external" and "Short internal", which are text-only HTML with no logo or icons. Fixed by approving VKnowTech official and basic and switching the rules (next step). Also noted: Outlook can hold back pictures in *received* mail from new senders until "Download pictures" is clicked. All SignGuard images are https and have alt text, so the text still reads.
- **Cropper bug found on live** (owner: "the photo was not dragged"). Reproduced with "Adjust photo" on the admin's picture (704×270 logo on white):
  - The dimming outside the circle was **white**, so on a white picture the frame was invisible.
  - The picture was held to the frame's edges: a real mouse drag moved it 85 px and then stopped.
  - **Fix:** dark dimming (55%) with a white ring, a "Drag to move" hint, free dragging (the picture only has to keep about 24 px inside the frame), and zoom from 40% to 400%. Gaps are white for photos and transparent for logos. Not yet re-tested on live; it needs the push.

### 4.37 Market comparison (2 Dec): how professional signatures look, internal vs external

Sources: Exclaimer handbook and support, CodeTwo user guide, HubSpot, G2, WiseStamp, Stripo.
- **Elements:** name, title, company, phone, email, logo are core. Headshot for client-facing roles. Social **icons** rather than text links. A contrasting footer band for icons and company information. One banner or CTA (booking link). HTML tables.
- **SignGuard:** has all of these. Outlook showed only text because the **live rules still point at the install templates** (text-only), not because of a missing capability.
- **Internal vs external:**
  - CodeTwo says internal mail doesn't need company information, a banner or a disclaimer.
  - "Internal recipients only" applies only when all recipients are internal, so mixed recipients get the external signature. SignGuard does the same.
  - The owner wants the emphasis reversed (full official internally and to yourself, basic externally); that's set through rules.
- **Not matched:** CodeTwo's cloud-mode message splitting (a separate copy per recipient group). It needs a server-side mail connector, which means a tenant change; not proposed now.
- **Added:** gallery design "Headshot and logo" (round photo, contact icons, logo on the right, brand band with address and social icons). The gallery now has 15 designs.

### 4.38 Premium official applied on live; bugs found in its HTML (2 Dec, 16:53)

- Live build a5bc281; `/icons/glyph/phone/2878d0/16.png` returns 200.
- VKnowTech official → Change design → Official (full): opened in the canvas (14 elements, including the band shape) and autosaved; no layout problems.
- Rendered HTML inspected on live:
  - no unfilled `{{…}}`;
  - 8 links all valid (website, tel, mailto, LinkedIn, YouTube, Instagram, Facebook);
  - 9 images (logo, 4 contact icons, 4 social icons);
  - compliance 95.
- **Bugs found:**
  1. The white social icons on the band had white marks (`ink=ffffff`), so they would show as blank circles in Outlook. Cause: inside an element, `accent` is the element's own colour when it has one. **Fix:** marks and contact or map-pin icons use the signature's brand colour (`s_accent`).
  2. False "low-contrast white text": the check ignored the band behind the text. **Fix:** `_text_on_background` walks the HTML and uses the nearest enclosing background.
  3. The canvas showed `{{website_label}}` literally in a text element. **Fix:** text on the canvas fills in fields as the email does.
- New test `test_band_icons_keep_a_visible_mark_and_white_text_on_a_band_is_fine`.
- After deploy, the live draft must be re-saved (or the design re-applied) so its stored HTML is recompiled.

### 4.39 Premium gallery redesign (2 Dec, evening)

**References studied:** Exclaimer's design guide and professional examples; Really Good Signatures examples.
- Rules adopted:
  - about 600 px wide, tables and inline styles;
  - logos ≤ 200 px wide; headshots around 100 px;
  - 2–3 colours; thin accent dividers;
  - avoid background colours (dark mode);
  - 3–4 icons; one CTA or banner;
  - disclaimer small and last.
- Patterns used: divider-led, logo-forward, colour edge or card.

**Why the old designs looked basic:**
- The 15 gallery layouts were one stack (name, title, contact) rearranged, in one font at the same sizes.
- No type hierarchy (no spaced capitals, light or heavy weights, serif, fine rules).
- Letter labels and letter icons.
- An empty Brand kit until today.
- A white-on-blue band that can fail in dark mode.

**Premium designs** (`freeform.PREMIUM`; freeform, so they open straight in the canvas with every element separate):

| Design | Layout | Type | Detail |
|---|---|---|---|
| Executive Luxury | logo, fine rule, stacked identity | Georgia; 24 px light name; spaced capitals title | grey icons, one-line contact |
| Modern Corporate | logo · vertical brand bar · details | Arial; bold name, capitals title | round contact icons, rounded social icons |
| Minimal Elegant | name, italic role, 40 px accent rule | Helvetica light | one line of contact, no logo |
| Creative Studio | colour edge, square photo, details | Trebuchet; 24 px bold name | square icons |
| Technology / SaaS | outlined rounded card | Segoe UI | inline icons, "Visit our website" button |
| Sales & Marketing | round photo, details, booking button | Arial | banner slot, network icons |
| Professional Profile | centred column | Arial; spaced capitals | logo at the foot |
| Brand Campaign | brand bar, details, tinted panel with CTA | Arial | website button, icons |

- Colours come only from the Brand kit (primary → accent, secondary → text). Dark grey or light tint only where needed.
- Buttons can now open the company website (`link_to: "website"`), left out when there is none.
- Gallery previews: **Desktop / Phone / Dark mode** (Change design). Phone = a 375 px screen showing the signature shrunk, as Apple Mail and Gmail do. Dark = full colour inversion with pictures restored (an approximation of Outlook.com and Apple Mail).

**Limits, stated plainly:**
- Outlook for Windows ignores `border-radius` (rounded card, rounded buttons and photo corners appear square).
- Outlook for Windows ignores `letter-spacing` in some versions.
- Gmail and Outlook for Windows apply their own dark-mode colour changes.
- Mobile layouts stay side-by-side and shrink: no stacking, because Outlook doesn't support media queries.

**Test (written):** `test_premium_gallery_eight_distinct_designs_compile_to_clean_email_html`:
- 8 designs, no layout problems, no Outlook problems, HTML < 20 KB, compliance ≥ 85, nothing blocking;
- every rendered link is https, mailto or tel;
- 8 different layouts; at least 4 fonts.

Not yet run.

**Live verification of 4.39** (build 2a00fcd, 17:20; signed in as admin@vknowtech.ai, Brand kit filled)
- All 8 premium designs, compiled and rendered on live with real data:
  - 0 layout problems; compliance 95–100; 4–12 KB;
  - every link https, mailto or tel; no unfilled fields;
  - 0–9 images each (Minimal Elegant is text-only by design).
- **Bug found:** in Change design, every premium card was squashed to 36 px with an empty preview. Cause: the cards are buttons, and buttons are a fixed height app-wide. **Fix:** `.gallery-card` sizes to its content. Injected into the live page to check: card 324 px, preview 248 px.
- Looked at on live: Executive Luxury, Modern Corporate, Minimal Elegant, Creative Studio, Technology / SaaS, Sales & Marketing render as designed.
- **Bug found:** stray separators when the person has no job title (the live admin has none): ", VKNOWTECH AI" (Minimal Elegant), "· VKNOWTECH AI" (Sales & Marketing, Professional Profile), "| VKNOWTECH AI" (job-title element with company). **Fix:** separators sit inside `{{#job_title}}…{{/job_title}}` (and `{{^job_title}}{{#department}}` for the company). New test `test_no_stray_separators_when_someone_has_no_job_title`.
- pytest **121 passed** (17:22), including `test_premium_gallery_eight_distinct_designs_compile_to_clean_email_html` (its first run) and the separator test.
- Not yet done: a received-email check in Outlook, Gmail and Apple Mail, and side-by-side screenshots of all 8 in Phone and Dark preview.

### 4.40 Alignment system and logo presentation (2 Dec, evening)

**Inspected first:** the canvas already had X/Y/W/H, align (to each other, or one element to its area), space evenly, nudge (1/10 px), grid snapping, smart guides with distances, groups, layers and undo. Missing were the reference point for aligning, exact gaps, automatic tidying, live overlap feedback, aspect lock for logos and images, logo versions and logo placements.

**Added (freeform canvas)**
- **Align to:** to each other / to the canvas (or the container being edited) / to the first element picked. A single element aligns to the canvas.
- **Exact gaps:** "Gap (px)" with **Stack ↕** and **Row ↔**, which place the selection one after another exactly that far apart, in their current order.
- **Tidy up** (for the selection, or the whole signature from the Signature panel):
  - left edges within 6 px become one edge;
  - top to bottom, anything overlapping what's already placed moves down to sit "gap" px below it;
  - background shapes and containers stretch to keep covering what they covered.
- **Live overlap warning:** accidental overlaps (not something on a background) get a red dashed outline while editing. The Signature panel says how many overlap.
- **Aspect lock:** resizing a logo, image, photo or QR code keeps its proportions.

**Added (logos)**
- **Logo versions in the Brand kit:** stacked, icon only, mono, for light backgrounds, for dark backgrounds.
  - Stored in `brand_kit.logo_variants` (migration **0013_logo_variants**); placeholders `{{logo_stacked}}`… .
  - Upload with the cropper (transparent PNG kept). The dark version is shown on a dark tile.
- **Logo element "Version":** compiled as `{{#logo_v}}…{{/logo_v}}{{^logo_v}}main logo{{/logo_v}}`, so a missing version falls back to the main logo.
- **Logo placement presets:** top left, top centre, beside details (left or right; the details are narrowed to fit), footer (above the verification, banner and disclaimer), and "in a panel" (soft tint, 10 px padding, 8 px corners, hairline border).
- **Never stretched:** email logos only ever get a width with `height:auto`. The canvas outlines a logo in amber, with an explanation, when its file is narrower than twice its shown width (soft on high-resolution screens).

**Email limits:** Outlook for Windows ignores rounded corners (the logo panel shows square there) and `max-width` on images; the width attribute keeps the size right.

**Tests:** `test_logo_versions_fall_back_to_the_main_logo_and_never_stretch`. Type check passes. Not yet run: pytest, browser checks.

### 4.41 Four new premium designs, drafted against the live compiler (2 Dec, 17:50)

- Reviewed the existing premium designs side by side on live, rendered in isolated frames with the real Brand kit: clean but sparse (loose spacing, weak hierarchy; the admin has no title or photo).
- Drafted four layouts directly against live `/api/designer/compile` and `/api/templates/preview`:
  - **Signature Bar:** brand-colour edge, 21 px name, spaced-capitals role in the brand colour, short rule, contact icons, logo and icons on the right.
  - **Logo Panel:** logo in a soft brand-tinted panel beside the details.
  - **Brand Header:** company band with the website, details in two columns, logo on the right.
  - **Executive Card:** outlined card, logo, fine divider, brand-colour base line.
- Live results after fixing two overlaps the compiler caught: 0 layout problems, compliance 100, 0 invalid links, 9–11 KB each.
- Added to `freeform.PREMIUM` (now 12). Checked locally: 0 problems, clean HTML.
- The premium-gallery test now expects all premium designs to have distinct layouts (≥ 12).

### 4.42 Art-directed signature set (16), from the owner's review (2 Dec, 18:00)

**Owner's critique, and what changed:**
- **Logo Panel:** the panel now hugs the logo (164×76, centred on the details) instead of a large empty box.
- **Brand Header:** the heavy blue bar is replaced by a 3 px brand rule, with spaced-capitals company and website above the name.
- **Centred Classic:** one connected column on an 8 px rhythm.
  - Bug fixed in the compiler: centred and right-aligned elements sat at the left in email, because the content was in a full-width inner table. Now a shrink-to-fit table placed with `align=` and `margin:0 auto` (Outlook honours `align`).
- **Split Columns:** three equal 176 px columns divided by hairlines, centred on one middle line.
- **CTA Showcase:** outlined button with an arrow; icons right-aligned.
- **New buttons:** `style` (filled, outline, pill) and `arrow`.
- **New concepts:** Executive Prestige (Georgia serif, hairline, one refined contact line), Monogram Identity (initials in a brand circle; new `{{initials}}` field), Asymmetric Modern, Tech Identity (Verdana, tinted strip), Personal Profile (photo, pill "Book a meeting" to the person's booking link), Campaign Signature (banner given pride of place, pill link home).
- Kept and refined: Signature Bar, Executive Card, Footer Band, Photo Spotlight, Compact Pro.
- **Checked locally:** all 16 have 0 layout problems, clean Outlook HTML, 9–11 KB.
- **Preview page:** `docs/signature-options.html`, also published privately as an artifact. Pictures are embedded as data URIs (the chat preview blocks remote images; that's why the first preview showed no icons). SignGuard's own icons are drawn by `icons.py`; the logo is the live hosted file.
- **Limits:**
  - Rounded corners (card, panel, pill, monogram circle) show square in older Outlook for Windows.
  - Campaign Signature shows its banner only while a campaign is live.
  - The live admin has no job title or photo; the logo stands in for the photo.
- **Not yet:** pytest; received-email test in Outlook and Gmail.

### 4.43 Switching signatures in Outlook; the owner's choice of designs (2 Dec, 18:10)

**Owner's choice**
- Internal (colleagues and yourself): 3 Executive Card goes in automatically, with 1 Executive Prestige and 4 Logo Panel available to switch to in Outlook.
- External: 5 Brand Header.
- All 16 designs to be available in SignGuard: they're in `freeform.PREMIUM`, in the Premium gallery once deployed.

**Switching in Outlook**
- **Setting** `addin.choices` (`GET/PUT /api/settings/outlook-choices`; admin only; audited; only live signatures).
- **Admin screen:** Rules → "Choices in Outlook", with one list for colleagues and one for people outside.
- **`signature.build(choice=…)`:** the chosen signature is used only if it's among the admin's choices for that kind of email (internal or external), is live, and its integrity seal is intact. Otherwise the rule's signature stays. The reason says "chosen in Outlook: …".
- The add-in response carries `choices` and `template_id`.
- **SignGuard panel:** "Use a different signature" buttons. The pick is kept in the email's session data (`sgChoice`) and sent with every later request for that email (recipient changes, send-time re-check).

**Test:** `test_people_can_switch_to_an_allowed_signature_in_outlook` covers: not offered → ignored; non-admin 403; unknown signature 422; offered → used, with the reason; internal choices don't apply to outside email. Type check and add-in JS parse pass. Not yet run: pytest, real Outlook.

**Preview pictures:** the owner reported "images were not included". The current `docs/signature-options.html` embeds all 49 pictures (logo, contact and social icons). The first file sent at 17:51 had none, because the chat preview blocks remote images.

### 4.44 Live setup of the owner's designs (2 Dec, 18:35, build 0dc1ffc)

**Done on live (owner's OK)**
- All 24 Premium designs (8 original + 16 new) are listed in the gallery.
- New signatures created from the Premium designs, submitted and approved (one-admin approval), each at version 1:
  - 7 "VKnowTech – Executive Card" (compliance 100)
  - 8 "VKnowTech – Executive Prestige" (95)
  - 9 "VKnowTech – Logo Panel" (100)
  - 10 "VKnowTech – Brand Header" (100)
  - All with 0 layout problems.
- Rules:
  - "Everyone to colleagues" → Executive Card.
  - "Everyone to outside" → Brand Header.
  - "Finance to outside" (install rule, priority 10) left unchanged: it still gives Finance staff "Finance external".
- Outlook choices: internal = 7, 8, 9; external = none.
- Recipient settings: `self_as` = internal.

**Checked through the live add-in endpoint (`/api/addin/signature`, as admin@vknowtech.ai)**
- Self-addressed → Executive Card, "email to yourself: your colleague signature"; choices = Executive Card, Executive Prestige, Logo Panel.
- Self-addressed with choice 9 → Logo Panel, "chosen in Outlook: VKnowTech – Logo Panel".
- someone@gmail.com → Brand Header; no choices.
- someone@gmail.com with choice 9 → Brand Header (choice ignored, as designed).

Not yet tested: real Outlook (insertion, panel buttons) and the received email's HTML.

### 4.45 Assigning a signature to everyone, link clicks in previews, sharper icons (3 Dec)

**Owner's report**
1. No way to make a signature the internal or external signature from Signatures.
2. "Save assignment" does nothing.
3. Social icons unclear; clicking them should open the accounts.

**Found on live**
1. The Assign dialog only handled named people.
2. "Save assignment" stays disabled until a person is picked from the search list, with no hint why. With someone picked, it saves (covered by existing tests).
3. The links in the HTML are correct: LinkedIn, YouTube, Instagram and Facebook all point to the Brand kit's VKnowTech accounts. But every preview frame in SignGuard used `sandbox=""`, which blocks link clicks, so nothing happened when clicked. The icons were 20 px images shown at 20 px, so they blurred on screens scaled to 125–150 %. Brand kit → Icons is empty, so SignGuard's own letter marks are used.

**Changes**
- `POST /api/policies/default {template_id, recipient_type: internal|external}` (admin, audited, live signatures only) sets the catch-all rule for that kind of email, or adds one. Department rules and named assignments above it still win.
- Assign dialog: "Who gets it: Everyone in the organisation / Chosen people", with "Colleagues (internal)" and "People outside the company (external)". It shows which signature it replaces. When nobody is picked it says "Add at least one person to save".
- Previews use `sandbox="allow-popups allow-popups-to-escape-sandbox"` plus `<base target="_blank">`, so links open in a new tab and scripts still can't run. Thumbnails are unchanged.
- Social and contact icons are now drawn at 3× the size in the HTML and shown at that size. Templates need no change.

**Tests:** `test_make_a_signature_everyones_signature_for_internal_or_external` and `test_icons_are_sharp_on_high_resolution_screens`. Type check passes.

### 4.46 Official social icon library, icon styles in every design, gallery categories (3 Dec)

**Research and the platforms' rules (decided with the owner)**
- Email clients don't show SVG (Outlook blocks it), so icons stay PNG, served at 3× and shown at a fixed size.
- Dark mode: classic Outlook for Windows inverts fully; the Gmail apps invert; Gmail web doesn't. Icons on a tile hold up best; plain black icons are the weakest.
- LinkedIn: use only approved assets, don't recreate the logo, [in] only in blue, black or white.
- Instagram: glyph only from Meta's files; any solid colour allowed.
- Facebook: blue, or white on dark.
- X: black or white.
- Consequences:
  - SignGuard doesn't draw or recolour platform logos.
  - The owner uploads the official files; SignGuard only frames them.
  - A "recolour every logo to the brand colour" style isn't offered.

**Root cause of "basic" icons:** Brand kit → Icons was empty, so SignGuard's own letter marks (Pillow default font) were shown.

**Built**
- Brand kit "Official icons": colour, black and white slot per platform (LinkedIn, YouTube, Instagram, Facebook, X, WhatsApp, Website), with links to the brand pages. Keys: `linkedin`, `linkedin_black`, `linkedin_white`; anything else is rejected.
- `GET /icons/o/{network}/{colour|black|white}/{none|circle|rounded|square|ring}/{tile}/{16–64}.png`:
  - takes the uploaded file and trims its empty margins, without recolouring;
  - places it in the frame, drawn at 3×; tiles are part of the PNG, so they stay round in Outlook;
  - if no file is uploaded, shows SignGuard's letter mark in matching colours;
  - `?v={{icon_v}}` (a hash of the Brand kit icons) makes email apps fetch replaced icons.
- Social element style **Official**:
  - Version: Colour, Black, White. On a dark tile the white version is forced, per LinkedIn, Facebook and X rules.
  - Frame: None, Circle, Rounded, Square, Ring. Tile or ring colour.
  - Size: 16, 20, 24 or 28 px. Spacing, row or stacked, left/centre/right, optional platform name beside each icon.
  - Seven one-click looks with live previews: Official colour, Black, White (dark bands), Soft circles, Soft rounded, Dark tiles, Accent ring.
  - Output is a table layout with fixed `width`/`height` and alt text "{company} on {platform}". Every icon is wrapped in a link to its profile (person's LinkedIn or the company page) and left out when there's no link.
- All 24 Premium designs use Official icons, each with its own look (`freeform.ICON_LOOKS`). The Gallery designs use them too (white version on brand bands). Classic layouts keep their text, button and round styles.
- New-signature gallery:
  - category filter (Executive, Corporate, Minimal, Creative, Technology, Sales & campaigns, Personal, …);
  - category tag on each card;
  - Preview (large), Select and "Edit a copy". Name is optional and defaults to the design name, numbered if taken. Gallery designs never change.

**Checked locally:**
- All 24 premium designs compile with official icons, 0 layout problems, 4–11 KB.
- Frames rendered and inspected by eye.
- The rendered HTML links each icon to the profile and drops networks with no link.
- Type check passes.

**Tests added:**
- `test_official_icons_use_the_uploaded_file_unaltered_in_a_frame`
- `test_gallery_designs_have_categories_and_premium_designs_use_official_icons`
- two band-icon tests updated for the white official version

**Not yet done:**
- Official files not uploaded yet: the owner downloads them from the brand pages.
- Real received-email tests (Outlook, Gmail, dark mode, images off) wait for the files and the Gmail address.

### 4.47 "Create and open" not working: gallery overloaded the server (3 Dec, 11:10)

**Owner's report:** the New signature button doesn't work.

**Reproduced on live (build 6e8af1e)**
- The window stayed empty: no categories, no cards, and the button disabled.
- The network log showed the gallery firing two requests per design (compile + preview), about 94 at once. Render answered one with **502**, `Promise.all` rejected, and the gallery never loaded, so the button stayed disabled.
- The editor's "Change design" window loaded the same way.

**Earlier the same day:** 12 more premium designs were added to Signatures as drafts (ids 12–23: Signature Bar, Footer Band, Centred Classic, Split Columns, CTA Showcase, Monogram Identity, Asymmetric Modern, Tech Identity, Personal Profile, Campaign Signature, Photo Spotlight, Compact Pro). Each compiles with 0 layout problems, compliance 95–100 and 4 official icons. The owner's own Brand Header draft (v2, 10:24) was left alone.

**Fix**
- `GET /api/designer/starters?preview=true[&person=email]` returns every design already compiled and filled in, in one request. A design that fails gets an empty preview instead of breaking the list.
- Both windows use it.
- "Edit a copy" reports a clear error if the chosen design couldn't be loaded.

**Test:** `test_gallery_comes_with_previews_in_one_request`. Type check passes.

### 4.48 Dialog buttons out of reach (3 Dec, 11:20, build 75a41cd)

**Owner's report:** the buttons still don't work.

**Found on live**
- The gallery now loads in 3.5 s with 47 designs, and the button is enabled.
- But `.modal` scrolled as one box, so Cancel / "Edit a copy" sat at y≈4714 px, below all 47 designs. Elements below the visible part were covered by the backdrop.
- The thumbnails also showed scrollbars, and the window scrolled sideways.

**Fix**
- Dialogs are now a flex column: the header and the buttons stay in view and only the middle scrolls. This applies to the New signature and Assign dialogs.
- Thumbnails use `scrolling="no"`.
- The gallery grid shrinks to the window, with no sideways scroll.

**Check:** the same CSS was injected on the live page. The buttons sat at y=620 in a 718 px window, and `elementFromPoint` hit the buttons themselves ("clickable"). Type check passes.

### 4.49 Clearer Brand kit icon uploads; "Create and open" without a name (3 Dec, 11:30)

**Owner's report:** the official icons section is "full stacked up, very confusing".

**Found on live:** each platform's three slots overflowed the two-column grid, so rows overlapped the next platform. The owner had already uploaded colour icons for LinkedIn, YouTube, Instagram, Facebook and Website.

**Fix**
- Rebuilt as a table: one row per platform (name + brand page link), with Colour, Black and White columns.
- Each cell shows a 24 px preview, Upload/Replace and Remove. The White column sits on a dark cell so white icons are visible.
- A note says Black and White are optional and reminds to Save.

**"Create and open" (AI and Copy tabs)**
- It was disabled until a name was typed, with no hint. The name is now optional everywhere: it defaults to the design name, "AI signature" or "<signature> (copy)", numbered if taken.
- A hint shows when the button can't be used yet ("Describe the signature and click Generate first", "Choose a signature to copy").

**Check:** type check passes.

### 4.50 One official icon per platform (3 Dec, 11:35)

**Owner's request:** remove the Black and White versions.

**Changes**
- Brand kit asks for one icon per platform (the colour icon).
- Editor: the Version choice and the Black / White looks are removed. Looks left: Official colour, Soft circles, Soft rounded, Dark tiles, Accent ring.
- `/icons/o/...` with black or white (used by dark tiles, brand bands and the black-icon designs) uses a black or white file if one was uploaded earlier, otherwise the colour icon. So no design falls back to letter marks once the colour icon is uploaded.

**Test:** the official-icon test now checks that a white request on a dark tile returns the uploaded colour icon. Type check passes.

### 4.49 All 16 designs in Signatures with the new logo and official icons (3 Dec, 12:05, build 0a8aacf)

**State found:** the owner had uploaded a new logo (PNG) and the official colour icons for LinkedIn, YouTube, Instagram, Facebook and Website. Twelve designs were already in Signatures as drafts with official icons (ids 12–23). The four from 2 Dec (7, 8, 9, 10) still used the old "icons" style. The owner had her own Brand Header draft (v2).

**Done**
- The owner's Brand Header draft was kept as its own signature: id 24, "VKnowTech – Brand Header (your draft, 3 Dec)".
- Executive Card, Executive Prestige, Logo Panel and Brand Header were reloaded from the current premium designs. Each has 0 layout problems, compliance 95–100 and 4 official icons.
- The auto-mode safety check stopped approving them without an explicit OK. After the owner's "Yes, approve all four", they were submitted and approved, each now live v2 with an intact seal.
- Checked by eye in an isolated frame: the new logo, contact glyphs and the official icons in soft rounded tiles (Executive Card) and soft circles (Brand Header).

**Live add-in endpoint**
- Email to colleagues → Executive Card (4 official icons); choices: Executive Card, Executive Prestige, Logo Panel.
- Email to outside → Brand Header (4 official icons).

**Not yet tested:** received email in Outlook and Gmail, including clicking each icon.

### 4.50 Locked signature in Outlook (3 Dec, 12:30)

**Owner's request:** once the signature is in an Outlook email, nobody should be able to change or edit it.

**What Outlook allows:** an add-in can't make part of an email body read-only, because there are no locked regions in Outlook's editor. The enforceable point is Send (the `OnMessageSend` event, `SendMode="PromptUser"`, already in the manifest).

**Built**
- `/api/addin/signature` returns `lock = {text, links}`:
  - `text` is the signature's words, letters and digits only, lower case (`signature.lock_text`);
  - `links` is every href in it.
- The add-in stores it in the email's session data (`sgLock`) when it inserts the signature.
- On Send, `sgLockCheck` reads the body HTML. It computes the same text (`sgLockText`: regex only, because Outlook for Windows runs the event file without a DOM) and checks that the signature text is there in full and every link is present.
- If something was changed or deleted, SignGuard fetches the approved signature, puts it back with `setSignatureAsync`, and stops the send with: "Your email signature is managed by SignGuard and can't be changed. The approved signature has been put back: check the email, then send it." Whatever is then sent carries the approved signature.
- If SignGuard can't be reached, or the email has no SignGuard signature, the email still goes (no outage blocks email).

**Checked locally (node, Office API stubbed, real compiled Executive Card)**
- Server and add-in text are identical.
- Allowed: untouched; Outlook markup (`MsoNormal`, `<o:p>`); no SignGuard signature.
- Caught: name edited, phone edited, LinkedIn link changed, signature deleted.

**Test:** `test_outlook_gets_a_lock_to_check_the_signature_is_unchanged_at_send`.

**Limits**
- People can still type into the signature while writing; the edit is undone at Send.
- Pictures (logo, icons) aren't compared, because Outlook may embed them.
- In a reply to colleagues, an identical older signature quoted lower down could satisfy the text check. Email going outside carries a per-email verification code, so it can't.
- The Outlook "Send anyway" button sends the restored signature.

**Not yet tested in real Outlook:** `setSignatureAsync` inside the Send handler.

### 4.51 "Only 3 social icons" (3 Dec, 12:40)

- **Checked on live:** all 16 VKnowTech signatures list LinkedIn, YouTube, Instagram and Facebook, and their HTML has all 4 official icons.
- **Cause:** the editor's "Try a look" sample buttons were hard-coded to show LinkedIn, YouTube and Instagram. They now show every network the social element uses.
- **Found at the same time:** the Brand kit's LinkedIn link had been changed to `https://www.linkedin.com/company/113362972/admin/page-posts/published/`, the page admins see when managing the company page. Reported to the owner rather than changed: Brand kit edits are hers.

### 4.52 Designs reviewed against WiseStamp's professional examples (3 Dec, 13:00)

**Source:** wisestamp.com/examples/professional-email-signature-examples: 27 layouts and the page's design rules.

**Their rules vs our designs**
- 2–3 columns at most: met.
- One CTA at most: met.
- Headshots 80–100 px: met (88–100).
- Height 150–200 px: met (66–208).
- Web-safe fonts, at most two weights: met.
- Inline images, no background images: met.
- Logos 150–200 px wide: **missed**. Our boxes were 116–156 px, and VKnowTech's wide logo rendered at about 115 px.
- Social icons: they suggest 1–3. We keep 4, the owner's choice; Exclaimer allows 3–5.
- Width: they suggest 300–400 px. Ours stay 560 px, within Exclaimer and CodeTwo's 600 px limit; phones scale it down.
- Background behind text: Footer Band, Executive Card, Logo Panel and Tech Identity use light panels. Noted as a dark-mode risk for the real tests.

**Changes**
- `freeform._grow_logos`: each premium logo grows towards 150–190 px from its own corner. A size is kept only if it overlaps nothing and `problems()` still finds the layout reproducible in email; otherwise it stays as drawn.
  - Result: 18 designs now have logos ≥150 px, for example Signature Bar 190, Brand Header 160, Executive Card 150.
  - Unchanged where the layout has no room: Footer Band, Tech Identity, Personal Profile, Campaign Signature, Tech/SaaS.
- Four new premium designs from their strongest layouts:
  - **Inline Social** (local business): headshot, name with the icons on the same line, one contact line, logo below.
  - **Logo Above** (branded business): a large logo leads, then an accent rule, name, stacked contacts and icons.
  - **Schedule a Call** (enterprise sales): headshot and details, logo and icons right, a full-width outline "Schedule a call" link.
  - **Headshot & Logo** (promotions): headshot left, details, a hairline divider, large logo and ringed icons right.
- Premium designs: 28, all with 0 layout problems.

**Test:** `test_premium_logos_are_readable_and_layouts_stay_intact`; premium count updated to 28.

**Visual check of the new designs:** waits for the deploy (they need the live image addresses).

### 4.53 Long explanation text removed from the admin site (3 Dec, 13:15)

**Owner's request:** remove the long explanatory text; keep the app clean. The full list was shown to the owner first and approved ("yes").

- **Removed (22):** sign-in role note; editor how-tos (rows/columns, Freeform, "Opened in the canvas", sealed versions, Change design, preview notes, photo, feedback, both social notes, banner, rebuild); Freeform canvas tip; Rules (by-department intro, internal-domains explanation, Choices in Outlook); Assign explanation; Brand kit checks list; Integrity HMAC note; Signatures Details intro.
- **Shortened to one line (13):** Brand kit official icons and logo versions; Rules "Internal = every recipient is at …"; Assign "Replaces "X" for everyone. Department rules still apply."; People (2); Automation (2); Integrations (2); Integrity check; Analytics empty state; My signature; photo cropper.
- **Kept, trimmed to the essential sentence (6 warnings):** one-admin approvals (2), version rejected, live version doesn't match its seal, older HTML signature, Integrations "only creates a file".
- **Result:** 14 files, 47 lines out, 31 in. No text of 110+ characters is left (the 3 the scan still lists are code).
- **Checks:** type check passes. No behaviour changed.

### 4.54 Signature parts moving when clicked in Outlook (3 Dec, 14:00)

**Owner's report:** clicking the signature in Outlook makes everything move.

**Why:** Outlook's editor treats pictures and tables in the body as selectable and draggable, and the signature is part of the body.

**Change:** the add-in now inserts the signature as one non-editable block, with no draggable pictures: `sgFixed` wraps it in `<div contenteditable="false">` and adds `draggable="false"` to every `<img>`.
- These are standard HTML attributes. Recipients see no difference.
- The Send-time lock still compares text and links, which are unchanged by the wrapper.

**Limit:** classic Outlook for Windows (Word editor) ignores these attributes. There, anything moved or changed is undone by the check at Send (4.50).

**Not yet tested:** in real Outlook on the web, the new Outlook, and classic Outlook.

### 4.55 Independent review against Exclaimer, WiseStamp and Newoldstamp (4 Dec)

Full review: claude.ai/artifact/JJFsVnV4kKJhERCdk5FDLo ("SignGuard: honest architecture and quality review").

**Evidence gathered (no received-email test yet: the browser needs the owner to sign in again)**
- **Outlook on the web (3 Dec):** a new email carried Outlook's own saved signature, not SignGuard's. No `/icons/o/` images and no SignGuard notification appeared within 30 s. Root cause not yet proven.
- **Generated HTML (28 premium designs, long sample data)**
  - 21–49 tables each, nesting up to 14 deep. Executive Card has 41 fixed heights and 15 spacer cells.
  - 7 designs are over Gmail's 10,000-character limit, including live Executive Card (10,257) and Brand Header (10,750).
  - 18 designs use `border-radius`. Photos are rounded with CSS. Buttons are padded `<a>` tags.
- **Live logo:** 602×230 PNG, 122 KB, 0% transparent pixels (white box in dark mode).
- **Official icons:** 60×60 for 20 px display, 1.4–5.9 KB.
- **QR codes:** quiet zone of 2 modules. The vCard N field takes everything after the first word as the family name.
- **Brand kit:** the LinkedIn URL is an `/admin/` page.

**Prioritised plan (from the review)**
1. Fix add-in insertion; switch off roaming signatures (tenant approval); fix the logo and LinkedIn URL; real self-addressed tests.
2. Lighter Freeform output (padding, not fixed heights; under 6,000 characters); a 9,500-character Submit guard; bulletproof buttons; server-cropped round photos; image heights; QR quiet zone 4.
3. Server-side signatures (connector); a row/column builder; fewer, more distinct designs.

### 4.56 Occasion messages (6 Dec)

**What it does:** birthday, work and wedding anniversary, festival, onboarding, promotion, achievement, farewell, retirement, congratulations, customer appreciation and announcement emails. The wording is generated for the occasion and the details are filled in. The message goes at the top of the email and a matching signature below it. People review and edit it, then send it themselves. **SignGuard never sends email.**

**Who can do what**
- **Everyone:** use approved templates shared with them, generate wording, preview, and copy the result for other mail apps. They also add their own wedding anniversary (shared with HR only if they choose) and can opt out of the calendar.
- **Occasion managers:** admins, plus the emails an admin lists (Occasions → Settings). They run the template library, people's birthdays and joining dates (by hand or CSV), festival and company days, the calendar and scheduling. No new Entra role, so no tenant change.
- **Admins:** approve or reject templates. A rejection needs a reason. In two-admin mode nobody approves a template they wrote, last changed or submitted (this also closes the "submitter approves" gap from the 1 Dec review for occasions).

**Pieces**
- **Database:** migration `0014_occasions`.
  - New columns on `employees`: `birthday` (MM-DD, no year kept), `joined_on`, `wedding_anniversary`, `wedding_shared`, `celebrate`.
  - New tables: `occasion_templates`, `occasion_days`, `occasion_schedules`.
- **`app/occasions.py`:** occasions, tones, placeholders, wording and the automatic tidy, the message block and calendar maths.
  - Wording comes from Claude when `ANTHROPIC_API_KEY` is set. Otherwise it's ready-made English wording, labelled as such; other languages need the key.
  - The automatic tidy removes HTML and unknown placeholders, tidies spacing, caps subject and message length, cuts repeated "!" and fixes all-capitals subjects.
  - The message block is HTML that SignGuard builds itself, with every value escaped. Only https links (or SignGuard's own images) are allowed.
- **`app/routers/occasions.py`:** `/api/occasions/*` for the catalogue, templates (create, edit, duplicate, submit, withdraw, decide, delete), generate, compose, preview, used, people, dates and the CSV import, `me/dates`, days, calendar, schedules, `mine`, signatures, images and settings.
- **`signature.build(occasion_template_id=…)`:** an approved occasion's signature replaces the rule's signature. This only happens when it is live and its seal is intact. Recipients, verification codes, banners and disclaimers work as usual.
- **Add-in.** The occasion goes into the email's sessionData (`sgOccasion`) and is sent with every signature request, so the check at Send keeps the occasion signature instead of restoring the usual one. The API only honours it when the template is approved and shared with the sender.
  - The **Occasion message** tab in the SignGuard panel lists messages HR prepared for this person. The person picks an occasion and design, chooses a colleague, can ask for suggested wording, edits it and previews it.
  - **Put into this email:** sets the subject, fills in To from HR's schedule (only when the email has no recipients), adds the message at the top (`body.prependAsync`) and inserts the occasion signature with its Send-time lock.
- **Admin web:** an **Occasions** page in the menu, for everyone. Its tabs:
  - **Write a message:** a studio with occasion tiles, designs, details, AI wording, and a live preview in desktop, phone and dark mode.
  - **Template library:** cards, plus an editor with AI wording, alternatives, signature, image upload, button, audience and a live preview.
  - **Calendar:** upcoming occasions, scheduling, and festival or company days.
  - **People's dates:** per-person editing and CSV import.
  - **My occasions:** what HR prepared for you, and your own dates.
  - **Settings:** the occasion managers.

**Privacy**
- **Birth year:** never stored.
- **Wedding anniversaries:** visible to HR only when shared.
- **Opt-out:** people who opted out never appear in the calendar.
- **Audit log:** records which date fields changed, never the dates.

**Tests**
- **Run here:**
  - The migration was checked on SQLite and PostgreSQL 16: upgrade, downgrade, upgrade, no difference from the models, and existing rows kept on a copy of the local database.
  - The wording, tidy, escaping and calendar functions were tested.
  - The generated email was rendered in Chrome at desktop and phone widths, with no sideways scrolling on a phone.
  - The add-in's insert flow was run in a simulated Office host.
  - The admin web passed `tsc`.
- **Owner runs:** `pytest`, which includes 14 new tests in `tests/test_occasions.py`.

**Not yet tested / needs configuration**
- **Real Outlook:** the Occasion panel and the insertion haven't been tried. **The add-in's own signature insertion was not working in Outlook on the web on 3 Dec (4.55) and must be fixed first.**
- **AI wording:** needs `ANTHROPIC_API_KEY` in Render's environment. Without it, ready-made English wording is used.
- **Other mail apps:** Gmail and Apple Mail users copy and paste from the web page. There is no automatic insertion there without server-side signatures.
- **Drafts in mailboxes:** HR scheduling only prepares a message in the sender's panel. Drafts in mailboxes (`Mail.ReadWrite`) were deliberately not built.

### 4.56 Database moved from Render Postgres to Neon (7 Dec)

**Why:** the Render database (nexusai-db, database `signguard`) expires on 9 Dec.

**Steps**
- Neon project **signguard** (AWS US West 2) already held a 5 Dec copy at schema 0013 in database `neondb`. It was stale, because the live site had since applied 0014 (occasions). It was left untouched.
- A new empty database, **signguard_live**, was created in the same project.
- The owner ran `scripts/copy_database.py` (connection strings typed by her, hidden). Result: "Done: 639 rows in 23 tables copied; counts match. Schema 0014_occasions." Examples: templates 25, signature_policies 3, signature_seals 43, verification_codes 43, signature_events 206, settings 4.
- The owner replaced `DATABASE_URL` on the Render web service with the signguard_live string (pooling off) and redeployed.

**Checked after the switch:** `/api/health` ok on build bd34454; the logo image (stored in the database) loads.

**Checked in the admin API after the switch (signed in as admin@vknowtech.ai, 11:47):**
- 25 signatures. Live: Executive Card, Executive Prestige, Logo Panel and Brand Header (v2), plus Finance external, Finance external (copy) v2, Full external, Modern brand and Short internal.
- No broken integrity seals (CODE_SECRET unchanged).
- 3 rules; Outlook choices internal = 7, 8, 9; self_as = internal.
- Logo and the 5 official icons present.
- Latest audit entries: 5 Dec, "email.sent_with_code" (real sends recorded by the Outlook add-in).
- Noted: "Everyone to outside" now points to "Finance external (copy)", not Brand Header (changed after 2 Dec, outside this session).

**Open items**
- nexusai-db also holds NexusAI's database: don't delete it until NexusAI has moved.
- Its password was pasted into a chat on 7 Dec. Treat it as exposed until the database is deleted.

### 4.57 Occasion starter library and greeting banners (7 Dec)

**Problem found on live:** the occasion template library had 0 templates, so employees had nothing to pick.

**Built**
- `greetings.py` + `GET /greetings/{occasion}/{hex}.png` (public, cached 7 days):
  - a 600×150 banner drawn at 2× (1200×300 PNG, 16–21 KB) in the Brand kit colour with a warm gold accent;
  - a headline ("Happy Birthday", "Welcome Aboard", "Company Update", …), a short line under it, and abstract shapes per occasion (confetti, rings, rays, bars);
  - no photos, people or logos, so nothing to license; PNG, so it shows in Outlook.
- `occasions.starters()` + `POST /api/occasions/templates/starters` (occasion managers only):
  - adds one **draft** per occasion: "<Occasion> – starter";
  - the tone suited to it, the built-in wording plus 2 variations, the banner, and "Visit our website" / "Read more" buttons for customer appreciation and announcements;
  - skips templates already added; drafts still need approval before anyone can use them; audited.
- Template images may now be SignGuard banners (`{base_url}/greetings/…`) as well as uploads and https addresses.
- Occasions → Library: an "Add starter templates (n)" button, and "Add the starter library" when the library is empty.

**Checked locally:**
- All 12 banners rendered and inspected by eye. A first version had a muddy khaki accent and clipped circles; both fixed.
- `starters()` returns 12 complete templates.
- py_compile and `tsc` pass.

**Test:** `test_starter_library_adds_one_draft_per_occasion_once`. Not yet run (owner runs pytest).

### 4.58 Prompt library: phase 1 of the manager's AI prompt-to-signature brief (7 Dec)

**Brief:** subject → AI message → digital signature, from selectable prompts, with preview, edit, regenerate, tone/language, another signature, and approval before sending. Built on Occasions rather than a second module, because Occasions already had the template library with approval, AI wording, tones, languages, placeholders and the Outlook panel.

**Built**
- Purposes grouped into categories (`occasions.CATEGORIES`): Celebrations, Team moments, Business, Your own.
  - New business purposes: meeting follow-up, business introduction, marketing campaign, professional communication. Built-in wording leaves `[add …]` gaps for facts SignGuard can't know.
  - Custom prompt (`occasion: "custom"`, up to 1,000 characters). It needs the AI. Without a key, a blank starting point comes back with a notice naming `ANTHROPIC_API_KEY`.
  - The AI is told to write unknown facts as `[add …]` gaps, never invent them.
- Prompt history (`prompt_runs`, migration 0015): every generation is saved per person.
  - Private to that person; star or delete runs.
  - The last 50 are kept, plus all starred ones.
  - `GET /api/occasions/history`, `PUT /history/{id}/favourite`, `DELETE /history/{id}`.
- Starred templates (`occasion_favourites`): `PUT /templates/{id}/favourite`. Starred ones are listed first. Removed when the template is deleted.
- Another signature: `compose` takes `choice`, limited to the admin's Outlook choices for that kind of email. A choice wins over the template's own signature; anything else is ignored with a warning.
- Content check before delivery (`occasions.blocking`): an empty subject or message, a detail with no value, a `[add …]` gap left, or an unapproved template sets `ready: false`.
  - The Outlook panel refuses to insert until `ready`.
  - The admin site's "Approve and copy" stays disabled until `ready`.
- Use is audited: `occasion.used` for templates, `prompt.used` for own words or a history prompt.
- Admin site (Occasions → Write a message): grouped purposes, custom prompt box, Regenerate, Recent prompts / ★ Starred (Use again), template stars, signature picker, "6. Approve and send" with the checklist.
- Outlook panel: purposes in groups, custom prompt, tone and language, signature picker. "Approve and put into this email" checks first; a picked signature is kept at Send (`sgChoice`).
- Starter library: one starter per occasion with a greeting banner (still 12). Business purposes and custom have none.

**Sending:** by decision, through the Outlook add-in (the person presses Send). No server-side sending; that would need Microsoft Graph `Mail.Send` and admin consent.

**Checked locally:** py_compile on all changed Python; built-in wording for every purpose × tone; `blocking()` cases; `tsc` on the admin site; `node --check` on the add-in.

**Tests:** `tests/test_prompt_library.py` (9 tests); the starter test was updated for purposes without a banner. Not yet run (owner runs pytest).

### 4.59 Editor depth: reusable blocks and email-app previews (phase 2, 7 Dec)

**Already there (checked, not rebuilt):** in the freeform canvas, independent selection, resize, snapping to a grid and to other elements with alignment guides and distance labels, layers with lock, group/ungroup (Ctrl+G / Ctrl+Shift+G), undo/redo, copy/paste across signatures, align, distribute, stack with a gap, and tidy up.

**Built**
- Reusable blocks (`saved_blocks`, migration 0016; `GET/POST /api/blocks`, `DELETE /api/blocks/{id}`):
  - "Save as block" on any selection; the toolbox has a Saved blocks list.
  - Inserting puts in a copy as one group (Ctrl+Shift+G takes it apart). Editing or deleting the block never changes signatures that already use it, so every signature keeps its own approval.
  - Checked like a signature (`freeform.normalize`): known element types only, at most 40 elements, moved to start at 0,0.
  - Admins and department admins save; whoever saved it, or an admin, deletes; auditors can see the list. Audited (`block.created`, `block.deleted`).
- Email-app previews (`admin-web/src/emailClients.ts`): signature editor → Preview as sent → Email app.
  - Outlook for Windows: rounded corners, max-width, background pictures, shadows, transforms and positioning removed; SVG shown as alt text.
  - New Outlook / web: SVG not shown.
  - Gmail web and app: `<style>` blocks and classes removed, SVG not shown; warns over 102 KB (clipping) and over 10,000 characters (Gmail signature limit).
  - Apple Mail (iPhone).
  - Dark mode per app: Outlook and Apple Mail darken light backgrounds and lighten dark text (approximate shades); the Gmail app inverts everything; Gmail web stays white.
  - "Pictures off" shows each picture as a box with its alt text, and flags pictures without alt text.
  - Every change is listed under the preview with a count, or "No differences".

**Checked locally:** 8 unit tests for `emailClients` (run through a small shim here, since vitest can't start on this machine); `tsc` clean; py_compile.

**Tests:** `backend/tests/test_blocks.py` (2), `admin-web/src/emailClients.test.ts` (8). Owner runs pytest and `npm test`.

### 4.60 Quality intelligence (phase 3, 7 Dec)

**Built**
- Every compliance issue now carries "fix": how to fix it, in plain words (`compliance.HOW_TO_FIX`).
- Specific fixes (`quality.py`, `POST /api/quality/fixes`): off-brand colours → the closest brand colour; text below 4.5:1 contrast → the closest brand colour that passes (else dark grey or white); text under 9 px → 9 px; pictures without alt text → sensible alt; http:// → https://; signature colours and font → brand.
  - Each fix shows element, setting, before → after and why, plus the score before and after.
  - The editor's **Quality** button lists every check with its fix, and "Apply n fixes" for the chosen ones.
  - Applied fixes go in as an unsaved change (Undo works); the signature still needs approval. Nothing is saved by the server.
- Recommendations (`recommend.py`, `GET /api/recommendations`): gallery designs ranked by similarity to the live, approved signatures (elements, layout, width, tone).
  - Signatures the rules use weigh more; those for the asker's department and kind of email weigh most. The brand-check score accounts for 30%.
  - Each suggestion gives its reasons ("Like your approved X: a photo, the logo…", "Brand checks A (95)").
  - Read-only; shown as "Recommended" in New signature → Start from a layout.
- Version comparison (`GET /api/templates/{id}/compare?a=&b=`): element-by-element changes (added, removed, setting before → after, moved or resized), both versions rendered with your details, and their scores. Under Signatures → a signature → Versions → Compare.
- Compliance and health report (`GET /api/compliance/report`, `.csv`): per signature, health (healthy / needs attention / broken), problems (not live, seal broken, critical issues, no rule uses it, below the minimum score), score, seal, rules, real Outlook sends in 30 days, top issue and its fix. Shown in Insights → Analytics, with "Download report (CSV)".

**Tests:** `tests/test_quality.py` (5).

### 4.61 Sending from SignGuard (7 Dec)

**Decision (owner, 7 Dec):** the approved email goes out from SignGuard itself; no pasting, no Outlook step.

**Built**
- `mailer.py`: Microsoft Graph `POST /users/{sender}/sendMail`, from the signed-in person's own mailbox only (their Entra object id when known), saved to their Sent Items. Uses the existing app registration (client credentials).
- `sent_emails` (migration 0017): every send with status `sent` (Microsoft accepted it, HTTP 202) or `failed` (Microsoft's reason in plain words: missing Mail.Send permission, no mailbox, throttled, service error). The body is kept only while a retry may be needed.
- `POST /api/occasions/send`: the same checks as the preview must pass; then the real signature is built (verification code for outside recipients, recorded as a signature event with source "signguard") and sent. Audited (`email.sent`, `email.send_failed`).
- `/api/mail/status`, `/api/mail/sent` (yours; admins and auditors can see everyone's), `POST /api/mail/sent/{id}/retry`.
- Occasions → Write a message: To and Cc, **Approve and send**, the result, and a "Sent from SignGuard" list with Try again. Outlook panel and copy stay under "Other ways to send".

**Needs an admin (once):** Entra admin center → App registrations → the SignGuard API app → API permissions → Add a permission → Microsoft Graph → Application permissions → **Mail.Send** → Add → **Grant admin consent for VKnowTech**. Until then a send fails with that instruction; nothing is reported as sent.

**Tests:** `tests/test_send.py` (4), with Microsoft replaced by a fake.

### 4.62 Automatic emails: birthdays, work anniversaries, meeting reminders (7 Dec)

**Decisions (owner, 7 Dec):** celebrations come from one company mailbox to the person; meeting reminders are read from Outlook calendars automatically; an admin approves each rule once, then it runs on its own.

**Built**
- `auto_send_rules` + `auto_sends` (migration 0018). A rule is a kind (birthday, work anniversary, meeting reminder) + an approved occasion template + scope (departments).
  - Celebrations: sender mailbox, local time and UTC offset (default India +5:30).
  - Meeting reminders: hours before the meeting, and outside attendees only or everyone.
  - Draft → submit → admin approves (follows the approval setting) → switch on. Editing an approved rule makes it a draft and switches it off. A rule that has sent emails can't be deleted, only switched off.
- `autosend.py`:
  - Celebrations go out on the day at or after the set time (late if the server was asleep), from the company mailbox to the person, with that mailbox's signature. People who opted out of the calendar are skipped, as in the Calendar tab.
  - Meeting reminders: every 15 minutes, `calendarView` for each person in scope; for meetings they organise starting within the window, one email per attendee from the organiser's mailbox, with their signature. New placeholders: `{{meeting_subject}}`, `{{meeting_time}}`, `{{meeting_place}}` (Teams link or room). New purpose "Meeting reminder" with built-in wording.
  - Every email is filled in and checked like a manual one; an incomplete one is recorded as failed, not sent.
  - Never twice: a key per rule and occasion (person + year, or meeting + start + attendee) is committed before sending (unique constraint).
  - Failures keep Microsoft's reason; a missing Calendars.Read permission shows on the rule.
- Runs every minute while the server is awake (off the event loop), on **Run now** (admins), and on `POST /api/autosend/tick` with the `X-SignGuard-Tick` secret.
- `.github/workflows/autosend-tick.yml`: every 30 minutes, wakes the free Render server and calls the tick (about 1,500 Actions minutes a month; the free private-repo allowance is 2,000).
- Occasions → **Automatic** tab (occasion managers): rules with status, on/off, submit/approve/reject, next 30 days (who gets what), last emails with status, warnings when sending or the wake-up call isn't set up.

**Setup (once)**
1. Microsoft (an admin): the SignGuard API app registration → API permissions → Microsoft Graph → Application permissions → **Mail.Send** and **Calendars.Read** → Grant admin consent. Calendars.Read lets the app read every calendar in the tenant; Exchange "RBAC for Applications" can limit it to chosen mailboxes.
2. Render: environment variable `AUTOSEND_TICK_SECRET` = a long random value.
3. GitHub: repository secret `SIGNGUARD_TICK_SECRET` = the same value.

**Tests:** `tests/test_autosend.py` (4): birthday once on the day, rules checked, meeting reminders only to outside attendees from the organiser and never twice, the wake-up call needs the secret.

### 4.63 Automated email and signature delivery, v2 (8 Dec)

**Brief (owner, 8 Dec):** daily/weekly/monthly/yearly/custom schedules (e.g. every day at 12 PM, any time zone); an occasion engine for birthdays, work and wedding anniversaries, festivals, promotions, onboarding, achievements, farewells and custom occasions; prompt library or template wording; the greeting only in the email body, followed by the sender's official signature unchanged; recipients, senders, signatures, recurrence, approval modes and holiday rules; calendar, preview, test email, pause/resume, edit/cancel, bulk personalised delivery, history, failure notices, retries, no duplicates; server-side scheduling and real Microsoft 365 delivery.

**Built on 4.62**, extending the same engine (`autosend.py`), tables and tab rather than adding a second system.
- Kinds: birthday, work anniversary, wedding anniversary (only if shared), festival or company day (calendar), promotion, onboarding (HR record, and everyone's first day from the directory), achievement, farewell, custom occasion, meeting reminder, scheduled email.
- People's moments (`person_events`, migration 0019; `/api/autosend/events`): HR records person + moment + date + detail (`{{event_note}}`).
- Schedules (`schedule.py`): five-field cron in local time; daily, weekdays, weekly (chosen days), monthly (day), yearly (day and month) and custom are all stored as cron. Optional start and end dates. Time zone as a UTC offset (India +5:30 by default). Times from before a rule was switched on, or while it was paused, are never sent late.
- Wording: an approved template, or the prompt library (any purpose, a custom prompt, tone, language, optional subject).
  - Generated once per rule and day (kept in settings), then personalised with placeholders, so every recipient gets the same reviewed wording.
  - Incomplete messages are recorded as failed, never sent.
- Signature kept separate: the message block goes first, then `signature.build` output unchanged (the sender's rule-based signature, or a chosen live official signature). A test checks the signature part equals the sender's official signature and has no occasion text.
- Recipients:
  - About a person: the person; the person with their manager on Cc; their department; everyone; a list.
  - Festivals and scheduled emails: everyone; departments; a list, with one personalised email per recipient (up to 500 per run).
  - Optional Cc on any rule.
- Senders: a company mailbox; the person's manager (falling back to the mailbox); the organiser (meetings).
- Approval: approve the rule once, or approve every email (held in `/api/autosend/held` until an admin approves or rejects).
- Holidays: send, skip, next working day, or working day before. Weekend days are configurable; company holidays are calendar days marked "Office closed" (`occasion_days.is_holiday`).
- Retries (`mailer.py`): Microsoft busy (429/5xx) or network errors are retried after 10 minutes, 1 hour and 6 hours; permission errors are not. Manual "Try again now" stays.
- Failure notices: once a day per rule, an email to the rule's author listing failures, plus the error on the rule in SignGuard.
- Test email: `POST /api/autosend/rules/{id}/test` sends one real email exactly as the rule would, to the person testing, marked [Test]; it doesn't count as the occasion's email.
- Preview for every kind except meetings (`/upcoming`): date, time, who it's about, number of emails, holiday moves and skips. Delivery history (`/api/autosend/history`), filterable by rule and status.
- Pause/resume, edit (makes it a draft again), cancel (a rule with history is kept, switched off, and its waiting emails are cancelled).
- Persistent scheduling: the server runs due rules every minute while awake and on the GitHub wake-up call every 30 minutes; it doesn't depend on any browser.
- UI (Occasions → Automatic): Rules (with "Send me a test", Next 30 days, last emails), People's moments, Delivery history, a waiting-for-approval list, and the rule form (What, Wording, Who, When, Approval). Calendar days get "Office closed (holiday)".

**Tests:** `tests/test_autosend.py` rewritten (9):
- a birthday on the day, once, with the signature equal to the sender's official signature;
- daily at 12:00 India time, personalised per recipient, once per day, not while paused;
- a weekend birthday sent the working day before; a holiday skipped;
- approve each email; test email;
- retry after a 503, no retry after a 403, failure notice to the author;
- a promotion from an HR record with the manager on Cc; prompt-library wording generated once a day;
- validation; meeting reminders; the wake-up secret.
Microsoft is faked; nothing is sent.

### 4.64 Outlook signature picker, copy, rendering, speed (9 Dec)

**Findings on live (measured 8–9 Dec, signed in as admin@vknowtech.ai):**
- Outlook's own Insert → Signature list can't be filled by an app: Microsoft Graph has no signature API, and roaming signatures (the cloud list Outlook shows) have no supported API. Writing the old mailbox signature needs Exchange PowerShell and roaming signatures turned off for the whole organisation. So the picker lives in the SignGuard panel instead.
- admin@vknowtech.ai got the basic "Finance external (copy)" for outside email because the rule "Everyone to outside" points to it. Fixed additively, at the owner's request, by adding the rule "VKnowTech to outside" (priority 80 → VKnowTech – Executive Card). Nothing was changed or removed.
- "Contoso" in outside emails comes from the disclaimer "External confidentiality" (sample text). Left for the owner to edit (they asked that nothing existing be changed).
- About 70 px of empty space under freeform signatures: the empty campaign-banner slot kept its fixed 64 px height.
- The logo file is 120 KB but shown at 128 px wide.
- Cloudflare doesn't cache SignGuard's images (`cf-cache-status: DYNAMIC`): while the free server sleeps, images in emails load slowly or appear broken.
- Speed before (browser in India, server and Neon both in Oregon):
  - About 270–400 ms of network time per request (`/api/auth/config`, no database work: 274 ms; `/api/health`: 405 ms).
  - Home: `/api/automation` 1,178 ms, `/api/trust-center` 896 ms, `/api/assignments` 894 ms.
  - Signatures: 27 separate `/api/templates/preview` requests queued up to 3,183 ms; `/api/templates` 1,160 ms (332 KB).
  - Cold start: 19 s after the first 503 on 9 Dec, about 26 s on 8 Dec.
  - Admin site script: one 1.1 MB file (Brotli-compressed by Cloudflare).

**Built**
- Outlook panel, "Your signatures": every signature assigned to the person (what their rules give them for new emails and replies, to colleagues and outside, plus the admin's Outlook choices). Each card has a live preview exactly as it would go in, badges (In this email, Rules' choice, Your default, Colleagues/Outside only), **Use in this email** (replaces SignGuard's signature, never stacks; kept at Send) and **Make default**. Plus search, a sync status line, refresh when recipients change, and a re-sync every 5 minutes.
  - `POST /api/addin/signatures`, `PUT /api/addin/default`.
  - `signature.allowed_ids`: picking (now or as a default) is limited to the person's assigned signatures.
  - Defaults are applied in `signature.build` when nothing was picked for the email.
- Copy: `copySignature.ts`, formatted (HTML + plain text on the clipboard, with a selection fallback) and HTML source. On My signature and in each signature's details.
- Rendering:
  - An empty banner or disclaimer slot loses its fixed height (`place_extras`); sealed templates are untouched.
  - SignGuard-hosted pictures are requested at twice their shown width (`?w=`); `/img/` serves resized PNG/JPEG copies, cached in memory, never upscaled.
- Speed:
  - `Server-Timing` on every API response (`app`, `db`, query count).
  - `/api/templates/previews`: one request for all previews on the Signatures page.
  - `/api/templates` loads versions, designs and seals in four queries instead of 4–5 per signature.
  - `/api/trust-center`: grouped audit counts and batch seal checks.
  - Insights: batch seal checks.
  - Brand-check results cached by exact HTML + Brand kit.
  - `/assets/*` cached for a year (immutable).
  - Every admin page loads on first use (React.lazy) instead of one 1.1 MB script.

**Tests:** `tests/test_outlook_speed.py` (7). After numbers: to be measured on the deployed build.

### 4.65 Copying signatures and occasion messages; message-only insert in Outlook (9 Dec)

**Problem.** A pasted signature fell apart into loose pieces. The logo, text, icons and contact lines re-flowed, and pictures without a fixed size were stretched or shrunk by the mail app. There was no picture copy, no PNG or HTML download in the browser, and no copy of an occasion message on its own. The fallback copy also put signature HTML into the live admin page, where an `onerror` attribute in a template could run in the admin's browser.

**Built**
- **`admin-web/src/copySignature.ts`** (rewritten; `copyFormatted` and `copyHtmlSource` keep their names).
  - **Safe rendering:** every signature is rendered in a hidden sandboxed frame (`sandbox="allow-same-origin"`, no scripts). Scripts, frames, forms, `on*` attributes and `javascript:` links are removed. Blank paragraphs and `<br>`s are trimmed from both ends.
  - **Grouping:** each picture gets its exact shown width and height, and the whole signature sits in one table of its measured width, so it pastes as one aligned block.
  - **Copy signature:** HTML plus plain text. In the plain text, links keep their address, and icon-only links read e.g. `LinkedIn: https://…`.
  - **Copy as image:** a 3× PNG with a transparent background, as one non-editable picture.
    - Pictures are embedded first. A picture on a server that doesn't allow it (no CORS) is left out, and the person is told how many.
    - The canvas is capped at about 16 megapixels.
  - **Copy message + signature:** the occasion greeting as ordinary, editable email text, then the grouped signature.
  - **Copy message only:** the greeting with no signature.
  - **Download PNG** and **Download HTML** (an HTML page holding the message and signature).
  - The clipboard is written with promises, so the click still counts while the signature is measured. If the browser refuses, it falls back to a direct write, then to copying a selection made inside the sandboxed frame.
- **`admin-web/src/CopyActions.tsx`:** one toolbar for all of the above, used on Signatures (signature details), My signature and Occasions (Write a message → Other ways to send). The message options appear only where there is a message.
- **Outlook panel, Occasion tab:** a choice between **Message + signature** and **Message only (keep the email's current signature)**. Message only adds the greeting and leaves the signature and its Send lock alone. The signature on its own is still inserted from the Signature tab with **Use in this email**.
- **Occasion greetings never go inside a signature design.** They are the email text above it, and the greeting images belong to the message.

**Tests run (Chrome 1xx, headless, real clipboard API)**
- **Grouping:** one outer table 433 px wide. Every picture has width and height (logo 120×40, icons 20×20). There are no leading `<br>`s, no `<script>`, no `onerror` and no `javascript:` link.
- **Copy signature:** clipboard has `text/html` and `text/plain`. Pasted with Ctrl+V into a contenteditable editor, all three links survive (tel, mailto, https) and pictures keep their size. The planted `onerror`/`<script>` never ran.
- **Copy message + signature:** the message comes before the signature. After pasting, the greeting paragraphs are ordinary editable text outside the signature table.
- **Copy message only:** no signature in the clipboard.
- **Copy as image:**
  - The clipboard holds `image/png`, 1299×213 for a 433×71 signature (3×).
  - Corner alpha is 0 (transparent).
  - The one cross-origin picture without CORS was left out and reported.
- **Downloads:** `My signature.png` and `My signature.html`.
- **Outlook panel:** simulated Office host. With message + signature, the subject, the message and then the signature (locked, `contenteditable=false`) go in, carrying the occasion. With message only, the subject and message go in and the signature is untouched.
- **Type check:** `tsc` passes.

**Not tested / limits**
- **Real mail apps:** pasting into Outlook (web, new, classic) and Gmail hasn't been done, and neither has inserting from the real Outlook panel. The add-in's insertion in Outlook on the web is still unresolved (4.55).
- **Safari:** won't turn HTML into a picture (foreignObject marks the canvas as unsafe). Copy as image and Download PNG show a message there; Copy signature works.
- **Firefox:** before version 127 it can't put a picture on the clipboard. Download PNG works.
- **Pictures:** links don't work in a picture, by nature. A transparent PNG with dark text is hard to read on a dark mail background.
- **Classic Outlook for Windows** ignores `contenteditable=false`, so there the Send check puts the signature back if it was changed (4.50).

### 4.66 Copy on every signature; all your signatures for Outlook's Insert → Signature (9 Dec)

**Asked:** copy any signature (formatted, as an image, everything) from the list, and have SignGuard's signatures in Outlook's **Insert → Signature** list.

**Built**
- **Signatures page:** a **Copy ▾** menu on every signature, in both the Large and Compact views. It offers Copy signature, Copy as image, Copy HTML source, Download PNG and Download HTML, using the same code as 4.65 (`CopyMenu` in `CopyActions.tsx`). It copies the card's preview, filled in with your own details.
- **My signature → Your signatures in Outlook:** every live signature assigned to you, for colleagues and for outside, from the add-in's `/api/addin/signatures`, drawn with your details. Each has the copy and download buttons.
  - Steps for classic Outlook, new Outlook / Outlook on the web, and Mac.
  - **Download all for classic Outlook (.zip):** `GET /api/me/signatures/outlook.zip`, one `.htm` and `.txt` per signature named after it, plus `HOW TO INSTALL.txt`. Audited as `signature.exported_all_own`.

**How each Outlook gets the Insert → Signature list**
- **Classic Outlook for Windows:** files in `%APPDATA%\Microsoft\Signatures` appear in the list by name. The zip is made for that folder.
  - Rolling it out to many PCs without each person doing it needs a logon script or Intune. Not built, and it needs IT.
- **New Outlook and Outlook on the web:** the list is the mailbox's roaming signatures, and Microsoft gives apps no supported way to write them (no Graph API; `Set-MailboxMessageConfiguration` doesn't change them while roaming signatures are on).
  - Each person adds each signature once: Copy signature, then Settings → Signatures → New → paste.
  - Unofficial tools that write roaming signatures exist, but they use undocumented interfaces, so they weren't used.
- **Any Outlook running the add-in:** the SignGuard panel lists the same signatures and inserts the chosen one.

**Tests:** `test_all_my_signatures_for_outlook_insert_signature_list` covers these points:
- **Sign-in:** required.
- **The zip:** it contains install steps with Windows line endings, and one `.htm`/`.txt` pair per assigned signature, matching the add-in's list.
- **Contents:** each file is filled in with no leftover placeholders.
- **Audit:** the download is recorded.

**Checks run:** `tsc` passes and `py_compile` passes. The owner runs pytest.

**Not tested:** putting the files in a real classic Outlook folder and seeing them in Insert → Signature, and pasting into new Outlook's signature settings.

### 4.67 Four new card designs, and card settings in the designer (9 Dec)

**Asked:** the gallery designs felt plain. Sixteen concepts were drawn in VKnowTech's colours and the owner chose four: **Mirror Card**, **Photo Split**, **Edge Card** and **Reply Card**.

**Built**
- **`designer.py`, optional settings that existing designs don't use:**
  - Row: `frame` (a 1 px border colour), `radius` (rounded corners, 0–16 px), and `edge` / `edge_px` (a coloured left edge).
  - Column: `background` (a tinted panel, also as `bgcolor` for Outlook) and `padding`. When the card is rounded, the panel's corners follow it.
  - A row with any of these is never written as a "simple" row, so its box is always drawn.
- **Premium library:** a new **Cards** group with `card-mirror`, `card-photo`, `card-edge` and `card-reply`. They are built from the same blocks as the other 24 (name, title, contact, logo, photo, social, button, delegation, plus the verification, banner and disclaimer slots), so they're editable and go through the normal checks and approval.
- **Editor (rows-and-columns):**
  - The canvas draws the frame, rounded corners, left edge and column panels.
  - The row settings have Card frame, Rounded corners and Left edge; each column has Panel colour and Panel inner space.
  - `DesignRow` and `DesignColumn` in `api.ts` carry the new optional fields.

**Checked**
- **Rendering:** the four designs compiled with the VKnowTech brand colour and rendered in Chrome, filled in.
  - Sizes: 430×190, 408×227, 448×137 and 408×80 px.
  - No broken images; `check_template` finds nothing.
  - 2,200–5,200 characters, so under Gmail's limit.
- **No regressions:** the compiled output of all 44 earlier designs (24 premium plus 20 classic starters) is byte-for-byte identical to the previous commit.
- **Tests:** `tsc` passes. The existing library test (`test_premium_library_has_24_distinct_email_safe_designs`) covers the new four automatically: each compiles cleanly, contains name and email, and is distinct.

**Limits**
- **Classic Outlook for Windows:** draws rounded corners and round photos as square, and ignores the 1 px frame's rounding.
- **Photo Split** needs people's photos. Without one, the photo is hidden and the panel shows only the company name.

### 4.68 Four signature profiles and client-specific signatures (10 Dec)

**Manager's requirement:** four profiles. Plain Text (text only), Basic Corporate (logo, no social icons), Full Professional (everything), and Client-Specific (an authorised client logo and an approved client designation, e.g. "AI Data Engineer" for a client while the employee record says "AI Engineer").

**Owner's decisions (10 Dec)**
- **Leak rule:** a client signature is used only when every outside recipient is at that client.
- **Approval:** admins approve assignments.
- **Profiles:** existing signatures are tagged with a profile rather than kept in a separate system.

**Built**
- **Migration `0020_profiles_clients`:**
  - `templates.kind` (`plain`, `basic`, `full`, `client`; existing signatures are `full`).
  - `clients`: name, email domains, logo, colour, website, active.
  - `client_assignments`: person, client, client signature, project, designation, optional email/phone shown, start/end dates, auto-use, status `pending`/`approved`/`rejected`/`revoked`, and who decided.
- **`app/clients.py`:**
  - The profiles and their rules: plain has no logo, pictures or icons; basic has the logo and no social icons; client must show the client; client placeholders only in client signatures.
  - `usable()`: approved, current today, client active, signature live.
  - `fits()`: every outside recipient at the client's domains, subdomains included, colleagues allowed.
  - `pick()` and `values()`: the designation and contact details replace the person's own in that signature only.
- **`signature.build`:**
  - Client signatures are applied only through `clients.pick`. Picking one for the wrong recipients gives the usual signature and a reason.
  - A client signature reached any other way (a rule, an old default) gives no signature and a reason, never a half-filled one.
  - Not applied when sending on someone else's behalf.
  - Plain-text signatures get no campaign banner.
  - The result carries `kind` and `client`.
- **Rules and assignments:** `_not_client` refuses client signatures in rules, named-people assignments and the everyone-default.
- **Profile type:** set on create (from the gallery starter's `kind`); kept on duplicate; changed with `PUT /api/templates/{id}/profile`. That route refuses to make a rule's signature client-specific, or a client signature with assignments anything else.
- **Submit checks:** each profile's rules are checked on submit.
- **Four starter designs:** in a Profiles group.
  - **Client-Specific** shows the client logo, name, project and the approved designation, plus "On assignment from {company}", so the client designation is never presented as employment at the client.
  - **Plain Text** has no picture at all.
- **API (`routers/clients.py`):**
  - Clients: create, change and delete are admin-only; delete only when the client has no assignments.
  - Assignments: request (admins, or department admins for their own department); change (back to waiting); approve or reject (admins; nobody approves their own in two-admin mode; reject needs a reason; the signature must be live); revoke; duplicate.
  - Preview before approval; `GET /api/me/client-assignments`.
  - Everything is audited.
- **Outlook add-in:**
  - `/api/addin/signature` returns `kind` and `client`. Plain-text signatures have no Send lock and go in as ordinary editable text (no `contenteditable=false` wrapper).
  - `/api/addin/signatures` lists the person's client signatures with whether they fit this email, and why not. They are drawn as for an email to the client.
  - A client signature can be the person's default for outside email; it's then used only when the email fits.
- **Admin web:**
  - New **Clients** page: assignments with state (active, waiting, starts later, ended, rejected, revoked), real vs. client designation, approve/reject/change/duplicate/revoke, and a request form with live preview. A clients tab covers logo upload, domains, colour and active.
  - Signatures: a profile filter and badge, a profile picker in details, and new signatures taking the starter's profile.
  - My signature: "Your signatures in Outlook" grouped by profile, client designation, domains and end date shown, and "Your client assignments".
  - Copy toolbar: **Copy text** everywhere. **Copy HTML** is shown by default. Plain-text signatures offer Copy text first and no picture options.

**Native Outlook Signature dropdown:** unchanged and still not possible for new Outlook or Outlook on the web (no Microsoft API). Classic Outlook uses the zip (4.66). Client signatures are deliberately left out of that zip: a fixed file in Outlook's list could be inserted for any recipient, which the leak rule forbids. They're available through the add-in, which enforces the rule, and by copying.

**Checked here**
- **Migration:** SQLite, Postgres 16 and a copy of the local database (9 signatures kept as `full`); upgrade, downgrade, upgrade; no difference from the models.
- **Starter designs:** the four compile cleanly. Plain has 0 pictures, Basic 1 (logo), Full 10, Client 1 (the client logo).
- **Profile rules:** catch every mismatch tried.
- **Code checks:** `tsc` passes; `py_compile` and `node --check` pass.
- **Tests:** `tests/test_clients.py` has 9 tests. The owner runs pytest.

**Not yet tested:** real Outlook, the browser click-through, and the deployed build (after push).
