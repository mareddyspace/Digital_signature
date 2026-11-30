# SignGuard — product development documentation

Living record of what SignGuard does, what was added or changed, how each part was tested and what is still open.
Update it with every change: add the feature, the tests you actually ran and their real results.

- Last updated: 30 Nov 2026
- Repository: `mareddyspace/Digital_signature`
- Last pushed commit: `700910d` (details editor). Everything in section 4 is committed and pushed.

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
| 29 Nov | Outlook manifest validator (`npm run validate`) | Development PC | **Not run yet** (needs internet; Claude's environment can't reach the service) |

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
| Outlook add-in | Not run | Tenant change on hold until the manager approves |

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

## 7. Known limitations

- Signature links (verification page, banner click counting) point to `localhost` until SignGuard is hosted on a public HTTPS address.
- The copy-to-Outlook signature has no per-email verification code. That needs the add-in.
- Dev sign-in lets anyone act as anyone. It is refused on a public URL unless explicitly allowed.
- Approval mode "off" removes the human check. Seals and automatic checks still run, but nobody reviews the content.
- Rule dates are compared in UTC. The editor shows and accepts local time and converts.
- "Two admins" approval can't work with one admin. The app now warns about it, but a second admin (or "One admin") is needed.
- There is no "delete signature" in the app.
