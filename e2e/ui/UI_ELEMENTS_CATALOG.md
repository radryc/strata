# Strata UI Elements & User-Journey Catalog

**Purpose:** single inventory of every UI surface, interactive element, state/style
variant, and alert/notification pattern across the Strata products. Use this as
the source list when writing Playwright E2E tests (`strata/e2e/ui/suites/*.mjs`)
and user-journey tests. Coverage spans **every product domain** — not only alerts:
deployments/rollouts, injection/ingestion/authoring, SLOs, on-call, incidents,
telemetry, dashboards, security/supply chain, fleet/partitions/flags, Agent,
Kestrel, MonoFS, Forge, LB Edge, Atlas, and Hub.

**Date:** 2026-12-16  
**Scope:** every user-facing web surface found in the workspace:

| Product | App key (e2e) | Surface / entry | Routes or views | Source of truth |
|---|---|---|---|---|
| **Guardian** | `guardian` | Control Center SPA | 7 primary panels + set page + 5 partition tabs + 2 Adopt subtabs + Builder | `guardian/internal/ui/templates/index.html`, `guardian/internal/ui/static-src/*.ts`, `main.css`, `guardian/internal/ui/static/` |
| **Guardian Forge** | n/a (separate `forge ui` binary) | Partition workbench | 8 tabs | `guardian/internal/forge/ui/static/{index.html,app.js,app.css}` |
| **Doctor** | `doctor` | Telemetry triage SPA (HashRouter: `/#/…`) | 30 routes, 22 sidebar entries | `doctor/frontend/src/**` |
| **Doctor Classic Query UI** | `doctor` (same host, `/v1/ui/*` config) | Query workbench | 7 tabs (dashboard, traces, logs, metrics, topology, events, health) | `doctor/internal/query/ui/index.html` + `ui/dist` |
| **Agent** | `agent` (also embedded in Doctor/Guardian/MonoFS via Ask) | AI workspace (`Assistant`, `Outage Otto`, `Software Steve`) | 10 routes incl. `/embed/ask` | `agent/frontend/src/**` |
| **MonoFS Router UI** | `monofs` | Vue 3 operator console | 16 routes | `monofs/internal/router/ui/src/**` |
| **Kestrel** | `kestrel` | Issues + unified reviews workspace | Onboarding + 3 views (Inbox, Track, Review) + 2 detail pages + modals | `kestrel/web/src/**` |
| **LB Edge** | `atlasGateway` / LB ingress | Embedded registry / drain console | 4 views (Routes, Upstreams, Connections, Failover) + drain modal | `lb/pkg/registry/server.go` |
| **Hub landing + demos** | public site | Marketing site + simulated product consoles | 7 site pages + `/demo/` + 6 demo consoles + 404 | `hub/landing/**` (built to `hub/public/**`), `hub/contact-worker`, `hub/functions/api/contact.js` |
| **Shared design system** | all | Tokens, themes, CSS primitives | 5 themes + system; shared `.s-*` classes | `design/{tokens.css,ui.css,ui-kit.html,tokens.json}` and per-app copies |

> Route convention note: **Doctor SPA uses `/#/route`** (HashRouter). Guardian, Agent,
> MonoFS, Kestrel use history/path routes. LB Edge is a single page with client-side
> `data-lb-view` panels.

---

## 1. Shared design system & style variants

### 1.1 Themes

Every main console reads `localStorage["strata.theme"]` (legacy keys accepted per app)
and applies `data-theme` on `<html>`.

| Theme id | Mode | Used by | Notes |
|---|---|---|---|
| `system` | resolves to `daylight`/`midnight` via `prefers-color-scheme` | Guardian, Doctor, Agent, MonoFS, LB Edge | Stored preference |
| `midnight` | dark (default) | all shared-token apps | Accent `#00ade4` |
| `graphite` | dark | all shared-token apps | Accent amber |
| `ocean` | dark | all shared-token apps | Cyan accent |
| `forest` | dark | all shared-token apps | Green accent |
| `daylight` | light | all shared-token apps | Light surfaces, dark text |
| Forge `system` / `light` / `dark` | light/dark | Forge only | `localStorage["forge.theme"]`, `data-theme="light|dark"` |
| Hub light/dark | light/dark | Hub landing | `localStorage["strata-theme"]`, `aria-pressed` on theme toggle |

**Tokens to assert/responsive-test:** `--strata-bg`, `--strata-panel`, `--strata-elevated`,
`--strata-input`, `--strata-overlay`, `--strata-border`, `--strata-border-strong`,
`--strata-text`, `--strata-text-secondary`, `--strata-text-tertiary`,
`--strata-accent`, `--strata-accent-strong`, `--strata-ai`, `--strata-healthy`,
`--strata-warning`, `--strata-critical`, `--strata-pending`, `--strata-unknown`,
`--strata-scrim`, `--strata-focus-ring`, `--strata-chart-1..8`, radius/spacing/type scales.

### 1.2 Shared primitives (`design/ui.css`; Doctor adds `.s-tabs`/`.s-tab`)

| Style group | Selectors / classes | Variants / states | Where |
|---|---|---|---|
| App shell | `.s-app`, `.s-sidebar`, `.s-sidebar__brand`, `.s-sidebar__nav`, `.s-sidebar__footer`, `.s-sidebar-toggle`, `.s-topbar`, `.s-topbar__crumb`, `.s-topbar__sep`, `.s-topbar__title`, `.s-topbar__spacer`, `.s-topbar__actions`, `.s-main`, `.s-content` | Desktop sidebar, mobile collapsed, skip link | Doctor, Agent, MonoFS, LB Edge; Guardian uses own shell with same tokens |
| Navigation | `.s-nav-item`, `.is-active`, `[aria-current="page"]` | Hover/active | Guardian demo, LB Edge, Agent/MonoFS/Doctor sidebars |
| Page header | `.s-page-header`, `.s-page-header__copy`, `.s-eyebrow`, `.s-title`, `.s-subtitle`, `.s-meta`, `.s-actions` | Used across page tops | Doctor, Guardian, Agent, MonoFS, LB |
| Buttons | `.s-btn`, `.s-btn-primary`, `.s-btn-secondary`, `.s-btn-ghost`, `.s-btn-danger`, `.s-icon-btn` | Default, hover, active (translateY 1px), `:disabled` (opacity .45) | All `.s-*` apps |
| Forms | `.s-field`, `.s-label`, `.s-input`, `.s-select`, `.s-textarea` | Focus ring, placeholder, disabled | All `.s-*` apps |
| Cards | `.s-card`, `.s-card__header`, `.s-card__title`, `.s-card__body` | Nested body/header | All `.s-*` apps |
| Status / badges | `.s-status` + `.s-status-healthy`, `-warning`, `-critical`, `-pending`, `-unknown` (dot via `::before`); `.s-badge`; `.s-kbd` | Healthy/warn/critical/pending/unknown | Agent, MonoFS, Doctor, Guardian |
| Toolbar / table | `.s-toolbar`, `.s-table-wrap`, `.s-table` | Hover row, header/body | Agent tables, Doctor, Guardian, MonoFS |
| Empty / loading | `.s-empty`, `.s-empty__title`, `.s-empty__text`, `.s-skeleton` | Static empty state, shimmer skeleton | Shared; apps also have custom variants |
| Drawer | `.s-drawer-backdrop`, `.s-drawer`, `.s-drawer__header`, `.s-drawer__title`, `.s-drawer__body` | Ask Strata drawer, Guardian, MonoFS, Doctor | all consoles |
| Menu | `.s-menu`, `.s-menu__item`, `.is-danger` | Popover menu | Doctor user menu |
| Tabs (Doctor) | `.s-tabs`, `.s-tabs--flush`, `.s-tab`, `.is-active`, `[aria-selected="true"]` | Underline tabs, hover/active | Doctor `Tabs` component |
| Toast base | `.s-toast` | Shared style primitive | Available in design system |
| Utility | `.s-skip-link` | Focus-visible skip-to-content | All apps |

### 1.3 Typography / visual tokens

- Fonts: `--strata-font-ui` Manrope, `--strata-font-display` Space Grotesk,
  `--strata-font-mono` JetBrains Mono (bundled `.woff2` in each app's `public/fonts`).
- Type scale `.s-eyebrow` (uppercase 10–11px), `.s-title`, `.s-subtitle`; app-specific
  classes use `text-[10px]`–`text-3xl`.
- Accessibility defaults: `:focus-visible` outline using `--strata-focus-ring`;
  `prefers-reduced-motion` disables animations; `option` inherits panel colors.
- `design/ui-kit.html` is the canonical style review page (status, buttons, forms,
  cards, empty, table, loading skeletons, color swatches, theme switcher).

---

## 2. Alerts, notifications, and status styles catalog (all UI styles)

> This is the checklist for “show alert / fire or create alert / verify in UI” tests.
> Each row is a distinct visual + behavioural style that should have at least one
> positive, negative/dismiss, and empty-state test where applicable.

| ID | Product | Style / element | Selector / anchor | Visual / ARIA behaviour | How to trigger | How to verify |
|---|---|---|---|---|---|---|
| **ALT-01** | Guardian | Success toast | `.toast.toast-success` or `.toast.success` (see note below), appended in `#toastContainer[aria-live="polite"]` | role=`status`, aria-live=`polite`; auto-removes ~3.6s + fade | Reconcile a partition (`#reconcileButton`) → “Reconciliation requested.”; copy buttons → “Copied to clipboard”; save builder, register pusher/repo, runbook queue, waiver save, lb-edge action | `#toastContainer > .toast` visible with text, then auto-dismisses |
| **ALT-02** | Guardian | Error toast | `.toast.toast-error` / `.toast.error` | Same container, error color | Trigger validation/API failure: reconcile with no partition, register pusher without URL, builder save with problems, runbook/scan validation errors, fetch error handler | Error toast text matches message |
| **ALT-03** | Guardian | Info toast | `.toast.toast-info` | Same container, info variant (no explicit CSS rule currently — verify fallback/neutral style) | Actions that call `toast(msg, "info")` (e.g. copy fallback) | Toast exists; note possible styling gap |
| **ALT-04** | Guardian | Compiler diagnostic banner | `.compiler-diagnostic[role="alert"]` with `.compiler-diagnostic-message`, `.compiler-diagnostic-text`, `.compiler-diagnostic-action` | Full-width inline alert block, critical left border | Invalid `state.json`/manifest in Builder or compile error during render | role=alert visible, message + suggested action |
| **ALT-05** | Guardian | Builder Problems strip | `#builderProblems`, `.builder-problems-head`, `.builder-problem.error/.warning`, `#builderProblemsClose` | Bottom panel listing errors/warnings count and clickable items | Delete required asset field, add unsupported type, create invalid connection, server save error | Problem count text, click issue selects/focuses node, close hides |
| **ALT-06** | Guardian | Inline warnings / callouts | `.assignment-warning`, `.assignment-warnings`, `.info-callout`, `.builder-assignment-warning`, `.builder-problems` | Amber accent callout blocks | Partition assignment issues, observed/AWS intents, builder notes | Warning text and icon visible |
| **ALT-07** | Guardian | Tile/list error line | `.app-tile-error`, `.partition-list-error` equivalents | Critical-colored tiny text in tile | Partition with load/health error | Error text inside partition tile/list |
| **ALT-08** | Guardian | Health/status badges | `.badge.badge-healthy`, `-attention`, `-failing`, `-pending`, `-neutral`, `-drifted`, `-driftedlocked`; `.badge-clickable` | Colored pill; clickable opens diagnostics | Partition health changes, drift, pending, failing rollouts | Badge class/text; click opens `#diagnosticsModal` |
| **ALT-09** | Guardian | Diagnostics modal | `#diagnosticsModal`, `.diagnostics-modal-card[role="dialog"][aria-modal="true"]`, `#diagnosticsModalTitle`, `#diagnosticsModalBody`, `.diagnostics-close` | Modal overlay with raw diagnostic JSON/text | Click health badge (`.badge-clickable`) in app tile/service card | Dialog visible, title “Status details”, body text, close via ×/backdrop/Esc |
| **ALT-10** | Guardian | Status dots & phases | `.status-dot-healthy/-attention/-failing/-pending/-neutral/-locked`; `.rollout-phase-badge` variants; `.rollout-gate-box` proceed/hold/pause/abort; `.chip-current/-degraded/-failing/-rollback` | Color-coded rollout & gate states | Open Rollouts/History/Flags for partitions with rollout state | Legend + badge/gate class and label |
| **ALT-11** | Guardian | Activity error/stale/running | `.activity-error`, `.activity-error-row`, `.activity-task-status-stale`, `.activity-task-status-running`, `.activity-drift` | Inline drawer errors/warnings | Open activity drawer (`[data-activity-intent]` button ◉) on intent with failed/lost task | Drawer shows error text or stale/running status block |
| **ALT-12** | Guardian | Set modal validation/delete | `.set-modal`, `window.confirm` for delete/remove | Native confirm + modal | Manage sets → Delete set / remove partition | Confirm dialog accepted/cancelled; toast result |
| **ALT-13** | Guardian | Refresh sync indicator | `#syncIndicator`, `#refreshPopover`, `#refreshSlider[type=range]`, `#refreshIntervalLabel` | Click opens auto-refresh slider popover | Click topbar `#syncIndicator` | Popover visible; slider changes label |
| **ALT-14** | Forge | Toast variants | `#toast.toast` + `.good` / `.bad` / `.warn` / `.info`; hidden after 5s | Single toast slot at top of main | Save quota/values/access, validate, submit proposal, write alerts, invalid JSON | `#toast` text + class, then `.hidden` |
| **ALT-15** | Forge | Inline bad/warn notes & diagnostics | `.bad.small`, `.muted.small`, `#alertPreview`, validation diagnostics table `.sev-*` rows | Red/bad notes in panels; severity rows | Load partition with invalid quota profile, run Validate with errors, Alert tab before suggest | Text visible; diagnostics count/table |
| **ALT-16** | Forge | Alerts preview/actions | `#alertPreview` + `[data-action="suggest-alerts"]` + `[data-action="write-alerts"]` | Alerts tab shows YAML preview; button disabled until preview exists | Alerts tab → Suggest alerts → preview; Write alerts | Preview contains alert group; write enabled then toast |
| **ALT-17** | Doctor | Global alerts-page notice strip | AlertsPage header strip: classes `border-rose-500/30 bg-rose-500/10 text-rose-300` (error) or emerald (notice) | Inline page-level strip above tab content | Save rule/silence/broadcast/routing, ack, error responses | Strip text equals notice/error, disappears/updates on next action |
| **ALT-18** | Doctor | Sentinel severity badge | Alert row/detail span with `severityClass`: critical rose, warning amber, info/default sky | Uppercase tiny bordered chip | Alert instances / inventory / subspace rows | Class + text `critical`/`warning`/`info` |
| **ALT-19** | Doctor | Alert state badge | `statusClass`: firing rose, pending amber, silenced violet, resolved emerald, no_data slate | Uppercase bordered chip | Filter alert rows by state; inspect row | Class + state text |
| **ALT-20** | Doctor | Ack/silence flags in alert table | Chips `ack` (emerald) and `silenced` (amber) | Tiny bordered chips in Flags column | Ack alert / create silence | Chip appears; Ack toggles to Unack in detail |
| **ALT-21** | Doctor | Alert detail pane | Right aside with selected alert, severity chip, summary, Timeline (Started/Last notified/Acked/Resolved), metadata | Empty state: bell icon + “Select an alert to inspect…” | Click any alert row | Detail fields/actions render; empty state before selection |
| **ALT-22** | Doctor | Alert lifecycle actions | Buttons `Triage` (+ sparkle button title “Triage this alert in Agent”), `Logs/Traces/Metrics` links, `Ack`/`Unack`, `Silence`, `Runbook` | Capability-gated (`alerts.ack`, `alerts.silence`) | On firing alert row/detail | Triage opens Agent chat with payload; Ack updates flag/button; Silence opens modal |
| **ALT-23** | Doctor | Rule preview state | Rule editor preview block: `preview.expr`, “Would fire now” / “Not firing right now” + series count, error `text-rose-300` | Inline result box | Rule editor → Preview/Test; invalid PromQL | Success or error message; series/kind-specific text |
| **ALT-24** | Doctor | Rule kind / severity chips | Inline buttons Guided/PromQL/Logs/Traces; severity chip `border-rose-500/40…` for critical else amber | Segmented-style toggle buttons | Edit/create rule in Inventory → Manage rules | Active toggle background; severity chip class |
| **ALT-25** | Doctor | Broadcast subspace modal | Modal: heading “Broadcast subspace alert”, fields Alert name/Summary/Severity/Audience/targets/Dedupe/Expires, Cancel/Broadcast (Sending…) | No `role=dialog` currently — match by text/field labels | Subspace tab → Broadcast | Modal opens/closes; validation/notice; new row appears in Subspace alerts |
| **ALT-26** | Doctor | Silence modal | Modal heading “Silence alert”, Scope select (instance/rule/service/partition), Duration (minutes), Comment, permission error text | Inner disabled Create when partition scope lacks `alerts.silence.partition` | Alert detail → Silence | Modal open, create adds row to Silences tab, remove trash button deletes |
| **ALT-27** | Doctor | Broadcast/resolve subspace states | Subspace table `Resolve` button; row status badges | Resolve only for unresolved if `alerts.subspace.write` | Create broadcast then Resolve | Row status transitions, notice “Subspace alert resolved” |
| **ALT-28** | Doctor | Routing destination modal | `role="dialog"` `aria-label="Add destination"`/`"Edit destination"`; type preset buttons (PagerDuty, Slack, GoAlert, Teams, Zoom, FCB, Kestrel, Webhook); fields Name/Description/URL/urlEnv/secretEnv/severities; Save destination/Cancel | Modal with preset selector + credential env fields | Routing tab → Add destination / edit pencil / delete trash | Dialog labels, save updates card, default/partition labels, drag-drop routing |
| **ALT-29** | Doctor | Routing drag/drop + route cards | Drop zones “Default destination”, “Partition destination”, destination cards, `default`/`partition`/severity chips, Label routes Add route/Remove, Save routing (* dirty marker) | Drag alert cards onto destinations; route cards editable | Routing tab → add route/drop alert | Save routing button text `*`, notice, tags update |
| **ALT-30** | Doctor | Delivery log status | Delivery table: Alert, Channel, Status (failed rose vs neutral), Attempts, Error (`lastError`), Updated; empty text “No delivery attempts.” | Table row badges | Delivery tab | Failed channel badge/status/error; empty state |
| **ALT-31** | Doctor | Sources/policy notices | Sources tab cards + Save buttons; AWS/GCP textareas; Guardian policy inputs + checkbox `Alert on locked drift`; disabled without `alerts.sources.write` | Textareas + save notices | Sources tab edit/save | Notice/error strip and persisted values |
| **ALT-32** | Doctor | Inventory summary counters | Chips `N defined`, `N unmanaged` (amber), `N firing/pending` (rose); table Kind/State chips (`defined` emerald, `unmanaged` amber), `View instances` link | Header counters + rows | Inventory tab with rules/live alerts | Counts and labels match filtered data |
| **ALT-33** | Doctor | Dashboard on-call banner | `.oncall-banner.oncall-banner--healthy|attention|failing`, `.oncall-banner__dot`, `.oncall-banner__copy` | Full-width status banner | Dashboard `/` with on-call coverage | Tone class and copy text |
| **ALT-34** | Doctor | Dashboard alerts loading/empty | “Refreshing alerts…” inline status; ActiveIncidentsPanel empty text; active incident count chip amber | Inline panel | Dashboard load / no active incidents / active incidents | Text and chips; incident links navigate |
| **ALT-35** | Doctor | Federation banners | `.fed-banner.fed-banner--warn` and `.fed-banner--err` | Amber/red stacked banners | Federation tab when targets have warnings/errors | Banner visible with message |
| **ALT-36** | Doctor | Page error / empty / notice styles | `.dash-error`, `.dash-error--inline`, `.dash-widget__error`, `.import-error`, `.quota-error`, `.quota-empty`, `.incidents-error`, `.incidents-error-inline`, `.incidents-empty`, `.slo-notice`, `.slo-edit-form__error`, `.atlas-notice`, `.atlas-inline-error`, `.xp-empty`, `.dash-empty`, `.empty`, `.status-error` | Inline red/amber/neutral blocks | Force API error / no data / validation errors across pages | Class + text displayed; layout intact |
| **ALT-37** | Doctor | Loading states | `.dash-stat__loading`, `Loading…`, `Refreshing…`, spinner icons `animate-spin`, topbar `.app-topbar__activity[role="status"][aria-live="polite"]` (“Refreshing…”), topbar progress bar `.app-topbar__progress.is-active` | aria-busy on header; status live region | Slow request / navigation | Loading indicator visible then cleared |
| **ALT-38** | Doctor | SQL error/result status chips | SQL error box with AlertTriangle + rose border; result chips nodes/rows/failed/visible partitions/truncated amber | Inline error and result summary | Run invalid SQL or query | Error message visible; chips values |
| **ALT-39** | Doctor | Incident states/severities | `.incident-state--open/-acknowledged/-mitigated/-resolved/-analyzing/-analyzed/-published/-failed`; `.incident-severity--critical/-warning`; `.incident-stat--*`; `.incident-card--*`; `.incident-pill`; timeline dots | Color-coded incident cards, stat buttons, tabs with counts | Incidents page/detail after alert sets fire/ack/mitigate/resolve | Class/state labels, counts, tabs |
| **ALT-40** | Doctor | Alert-set/rule config notices & preview | `.incident-preview`, `.incident-inline-form`, `.incidents-error-inline`; rule editor notices | Forms with preview/error | Incidents → New alert set / Preview; Rules → save/test | Preview content and error/success strip |
| **ALT-41** | Doctor | SLO / probe / quota states | `.slo-state--ok/-warn/-err/-muted`, `.slo-notice`, `.probe-dot--passing/-failing/-stale`, `.probe-stat--ok/-warn/-err`, `.quota-badge--observe/-enforce/-blocked`, `.quota-bar__fill--warn/-danger`, `.cache-badge--ok/-warn/-danger`, `.atlas-state--ok/-warn/-danger/-neutral`, `.atlas-notice` | Status badges/progress bars/tables | Visit SLOs/Probes/Quota/Cache/Atlas pages | State class, label, bar width/color |
| **ALT-42** | Doctor | Trace/log/metric warning styles | `.log-badge.badge-err/-warn/-info/-dbg`, `.sev-pill-err/-warn/-info/-dbg.xp-active`, `.log-sev-bar`, `.probe-row__error`, `.services-row__error`, `.trace-logs__empty`, `.dash-log-sev--*` | Severity badges, colored bars, inline errors | Logs severity toggles, trace logs error, service errors | Badge/class and text |
| **ALT-43** | Doctor | Inspector drawer states | `.inspector-drawer[role="dialog"][aria-modal="true"]`, `.inspector-error`, `.inspector-empty`, `.inspector-loading`, close button title “Close (Esc)” | Right drawer overlay | Click node/trace/log inspector trigger | Drawer opens, loading/error/empty states, Esc/close |
| **ALT-44** | Doctor | Modal/import/error patterns | `.modal-backdrop`, `.modal`, `.modal__header/body/footer`, `.import-error`, `.widget-editor`, role dialog (`SLOObjectiveModal`, `TraceHelpButton`, `ChartExpandModal`) | Centered modal with backdrop | Dashboard import/widget/SLO edit/trace help/chart expand | Open/close, backdrop/Esc, inline errors |
| **ALT-45** | Agent | Chat error alert | `div[role="alert"]` in `ChatMessages` with red border/background | role=alert, icon + text | Send message while agent errors / WS error | Alert message visible in stream |
| **ALT-46** | Agent | Error cards | Rose bordered card / text-rose-400 in Dashboard, Incidents, Sessions, Nightwatch, Skills validation, AuthGate, Settings authError | Inline error card/text | Simulate API error, SSO error, invalid skill, failed investigate | Error text visible; retry works |
| **ALT-47** | Agent | Status badges & severity classes | `.s-status.s-status-healthy/-warning/-critical/-unknown`, `.s-status-pending`; Nightwatch `STAGE_STYLES` (change/root_cause/propagation/symptom/impact colors); `s-badge` (shadow, handoff, escalate, confidence) | Badge/pill + colored dot | Nightwatch incidents, Incidents queue, Shift handover | Class + text; filter by status/partition |
| **ALT-48** | Agent | Escalation/approval warnings | Amber escalation recommendation box (`border-amber-500/30 bg-amber-500/10`), ContextRail pending approvals warning (`ShieldAlert`), `ApprovalCard` approve/reject | Amber warning callout/cards | Nightwatch escalation recommendation; pending agent approval | Box text, Approve & run / Reject buttons |
| **ALT-49** | Agent | Nightwatch banner | `NightwatchBanner` full-width violet strip button with counts (`resolved`, `handed off`, `escalations`) | Clickable banner | Nightwatch brief with noteworthy events | Banner text, click navigates `/nightwatch` |
| **ALT-50** | Agent | Shift handover cards | `.s-card` with `.s-status-healthy`, badges `resolved/handed off/escalated/recommendations`, “While you were away”, empty-state card | Landing page top widget | Visit `/` with brief data | Card/text and action buttons |
| **ALT-51** | Agent | Skill validation/status | Inline green/rose box, validation errors/warnings list (`role` none; text bullets), `statusMsg`, testResult pre | Inline panel | Skills page → Validate / Generate / Test | List items + colors |
| **ALT-52** | MonoFS | Toast (4 types) | ToastContainer fixed bottom-right `aria-live="polite"`; toast div classes `border-emerald/rose/sky/amber-500/40 bg-*-950/80`; icon per type; X remove button | State-driven from Pinia store; auto-dismiss after 4s | Clients whitelist add/remove/toggle errors; Repositories rebalance/check; Indexer rebuild; Ingest validation/submit | Toast message, type color icon, manual X dismiss/auto timeout |
| **ALT-53** | MonoFS | Card loading/error states | `DataCard` loading spinner + “Loading...”, error state “Error: …” in rose, `v-else` content | Replaces card body | Slow API / forced error on any page | Loading/error text visible |
| **ALT-54** | MonoFS | Inline info/warn/error banners | Sky info box (CI/CD how-it-works), amber warning TriangleAlert (Dashboard router warnings, active failovers), rose pill (`r.error`, job.error_message), amber stale/error text (Registry tags, Fetchers probe errors), empty states | Inline badges/banners | Dashboard router errors, active failover, ingest/registry/fetcher failures | Text/class matches data |
| **ALT-55** | MonoFS | Node/feature badges | `NodeBadge` (Healthy emerald / Critical rose), CI/CD enabled/disabled pill, `ProgressBar` violet/amber/rose at thresholds, Pipeline state pill (succeeded/failed/running/unknown), Bazel state icons | Pills/progress/icons | Dashboard, CI/CD, Pipelines, Bazel, Replication, Cluster | Class/text/width |
| **ALT-56** | Kestrel | Top error banner | `.banner[role="alert"]` fixed top with message + `<button aria-label="Dismiss">` | role=alert, dismissible | Trigger API error (bad project/item action), then Dismiss | Banner text, role alert, dismiss removes |
| **ALT-57** | Kestrel | Review decision notice / subject banner | `.decision-notice` (changes requested by …), `.subject-banner` (Subject code ref), `.all-clear` (inbox zero) | Inline notice blocks | Review detail after request changes; review with subject ref; empty inbox | Text visible in correct panel |
| **ALT-58** | Kestrel | Checks/state badges & dots | `.badge.badge-ok/-warn/-bad/-info/-ai`; `.status-pill.status-pending/-passing/-failing/-neutral` + `.status-dot`; `.state-icon.state-*`; `.checks-ok/.checks-warn/.checks-bad/.checks-empty`; `.prio-*`; `.kind-*`; `.column-dot-*` | Colored pills/dots/icons | Track/Review board filters, Issue/Review properties, checks status | Class/title/aria-label; summary counts |
| **ALT-59** | Kestrel | On-call/sync status | `.oncall-card`, `.oncall-dot`, on-call error text “Provider error”, syncNote, `Sync` button (“Syncing…”) | Sidebar card | Configured on-call provider success/error | Card content and button state |
| **ALT-60** | Kestrel | Spinner / empty / form errors | `.spinner[aria-label="loading"]`, `.boot`, `.empty`, `.panel-empty`, `.column-empty`, `.palette-empty`, `.modal-lead`, `.field-hint` | Loading spinner, empty containers, modal hints | Load pages, empty filters, palette no match | Text/aria-label |
| **ALT-61** | LB Edge | Error box | `#lbError.lb-error[hidden]` (red bordered block) | Inline error text, hidden when empty | API/control failures | `hidden` false + text |
| **ALT-62** | LB Edge | Flash status | `#lbFlash.lb-flash[role="status"][aria-live="polite"]`, `.is-critical` (success vs critical) | Auto-hides after timer | Drain/restore applied, drain clear, copy success/failure | Visible text + critical class then hidden |
| **ALT-63** | LB Edge | Notice banner | `#lbNotice.lb-notice` (+ `.is-critical`) | Registry-only mode / all routes drained warnings | Load registry with no data plane / drain all routes | Notice text visible |
| **ALT-64** | LB Edge | Drain modal + confirm | `#lbDrainModal.lb-modal`, `role=dialog[aria-modal=true]`, `#lbDrainTitle`, `#lbDrainTarget`, `#lbDrainReason`, `#lbDrainTTL` + datalist, Cancel/Confirm, Esc/backdrop close; restore uses `window.confirm` | Modal + native confirm | Routes/Upstreams/Failover backend Drain button / Restore | Modal fields, confirm action, flash/error |
| **ALT-65** | Hub | Contact form status | `#contactForm`, `#contactStatus[aria-live="polite"]` | Live status text success/error | Submit contact form (valid/invalid/network) | Status text updates (`Message sent...`, validation messages) |
| **ALT-66** | Hub | Demo toast | `.demo-toast[role="status"][aria-live="polite"]` created dynamically, `.is-visible` | Bottom toast, 2.4s | Demo actions: hydrate, repo check/rebalance, drain/restore, Nightwatch re-investigate/refresh, approvals, reset | Toast text visible then hidden |
| **ALT-67** | Hub | Demo alert/incident callouts | `.incident-alert`, `⚠ Active failover` sections, demo mode pill, badges (`demo-tab-dot-*`), Grafana log filters; guide modal/overlay | Static/inline simulated alerts | `/demo/` monofs tabs, guardian/agent/grafana demos | Text/visibility; reset reloads |

> **Guardian toast class note:** `guardian/internal/ui/static-src/utils.ts` sets
> `className = "toast toast-<type>"`, while `main.css` styles `.toast.success` and
> `.toast.error`. Tests should assert text/role rather than relying on colour, and
> this is a good candidate for a small UI bug fix.

---

## 3. Per-product UI element inventory

### 3.1 Guardian Control Center (`guardian`)

**Shell / chrome**

| ID | Element / selector | Action / state | Test hook |
|---|---|---|---|
| GRD-01 | Skip link `.s-skip-link`, `#mainContent` | Focus reveals, jumps to main | Keyboard Tab first |
| GRD-02 | Top nav `nav#topnav`, brand link, `#topnavBreadcrumb`, `#topnavPartition` | Breadcrumb updates with selected partition | Text assertions |
| GRD-03 | `#sidebarToggle` (aria-label “Toggle navigation”, aria-expanded) | Mobile sidebar open; backdrop `#sidebarBackdrop` closes | Viewport 390px test |
| GRD-04 | `#askStrataButton` + `#askStrataDrawer[role=dialog][aria-modal=true]` | Opens Ask Strata drawer iframe; close via `#askStrataClose`, backdrop, Esc; focus trap; `#askStrataExternal` opens Agent | Drawer open/close/focus |
| GRD-05 | `#themeSelect` (aria-label “Color theme”) | Options System/Midnight/Daylight/Graphite/Ocean/Forest → sets `data-theme` + `localStorage` | Theme persistence across reload |
| GRD-06 | `#displayProfileSelect` | Display label profile selector | Change updates labels |
| GRD-07 | `#buildVersionStamp`, `#currentUser`, Sign out link `/auth/logout` | Static info / auth | Signed-in user label |
| GRD-08 | `#syncIndicator` → `#refreshPopover`, `#refreshSlider` (range 1–120), `#refreshIntervalLabel` | Click opens auto-refresh popover; slider changes label | Slider input + label |
| GRD-09 | Sidebar nav: Overview, Traffic, Connections, Adopt, Build, Runbooks, Supply chain (`.nav-item[data-tab-target]`) | Switches panels; active class | Panel visibility, `aria` |
| GRD-10 | `#commandTrigger`, `#commandPalette[role=dialog][aria-modal=true]`, `#commandSearch`, `#commandList` | Opens palette; filter commands/partitions; ArrowUp/Down/Enter/Esc; Ctrl/Cmd+K and `/` shortcuts; `#commandList .command-item`, `.command-empty` | Keyboard + click tests |
| GRD-11 | `#partitionSearch` | Filters sets/partitions list | Typing narrows `#partitionList` |
| GRD-12 | `#createPartitionButton` “New set”, `#refreshButton`, `#reconcileButton` | New set modal / refresh data / reconcile selected partition (toast) | Toast + state change |
| GRD-13 | `#partitionList` buttons `.partition-list-item[data-partition]` | Select partition; shows health/meta/rollout | Click doctor partition |
| GRD-14 | Header: `#pageEyebrow`, `#pageTitle`, `#pageSubtitle`, `#headerContextPills` | Page context | Text changes per panel |
| GRD-15 | Summary cards `#summaryGrid` values `#summaryPartitions`, `#summaryIntents`, `#summaryAssets`, `#summaryStable`, `#summaryAttention`, `#summaryFailed` | Stat cards | Numeric assertions |
| GRD-16 | `#overviewHealthLine`, `#selectedPartitionHero` (`#heroContent`) | Health rollup + selected partition hero | Text/health badges |
| GRD-17 | Partition tabs `#partitionTabs .tab-button[data-tab-target]`: Summary, Topology, Rollouts, Flags, History | Tab switching; panels `#overviewPanel`, `#topologyPanel`, `#rolloutsPanel`, `#flagsPanel`, `#historyPanel` | Active panel visibility |

**Overview panel (`#overviewPanel`)**

- `#attentionAssetsList` needs-attention assets, `#intentCards` intent map, `#serviceHealthCards` service health, `#assignmentCard` / `#assignmentBadge` / `#assignmentGrid` source & targets.
- Set cards section `#setCardsSection`: `#newSetButton`, `#manageSetsButton`, `#setCards` `.set-card`, `.subset-card`, `.set-tree-row`.
- Partitions grid `#appGridSection`: `#appGridSearch`, `#overviewCreatePartitionButton` “New”, `#appGrid` `.app-tile[data-partition]` with `.app-tile-name`, status badge, rollout/meta/origin.
- Set page `#setPanel` / `#setPage`: hero, tree, app list rows (`.set-app-row`, `.set-app-healthy/-attention/-failing/-pending`), actions Open→, Unassign, New subset, Edit set, Delete, Add partitions, Move/edit, Create a set.

**Traffic panel (`#trafficPanel`)**

- Filters: `#trafficProviderFilter` (All providers/AWS/GCP/Kubernetes/lb-edge), `#trafficSourceFilter` (All/Managed/Observed/Registry), `#trafficSearch`, `#trafficRefresh`, `#trafficSummary`.
- Table `#trafficTable` (Provider, Name, Kind, Status, Source, Endpoint, Listeners, Backends, Owner, Updated, Actions); row actions drain/restore for lb-edge with toast.

**Topology panel (`#topologyPanel`)**

- Controls: `#topologyZoomOut`, `#topologyZoomValue`, `#topologyZoomIn`, `#topologyResetLayout`; edge checkboxes `#showContainEdges`, `#showInfrastructure`, `#showJoinEdges`, `#showSemanticEdges`, `#showUsesEdges`, `#showAssetEdges`, `#showOutputEdges`.
- `#topologyCanvas` SVG nodes/edges, `#topologyLegend`, `#topologyDetails` node details (click node).

**Rollouts / Flags / History**

- Rollouts `#rolloutsPanel`: `#rolloutsTimeline`, legend status dots, rollout cards (`Show N assets`/`Hide details`), lane points, event expand buttons, gate history `<details>`, `#refreshRolloutsButton`.
- Flags `#flagsPanel`: `#flagsList` flag cards (`.flag-card`, `.flag-card-killed`, `.flag-key`, `.flag-description`, `.flag-badges`, `.flag-variants`, `.flag-rule`), `#flagsCount`.
- History `#historyPanel`: `#historyLimit` (number), `#historySince` / `#historyUntil` (`datetime-local`), `#historyApply`, `#historyReset`, `#historyFilter`, `#historyGroupToggle`; timelines `#deploymentTimeline`, `#eventTimeline`.

**Connections/Registry panel (`#registryPanel`)**

- Register agent form: `#pusherName`, `#pusherAccount`, `#pusherRegion`, `#pusherUrl`, `#pusherTokenEnv`, `#pusherToken` (password), `#pusherDescription`, `#pusherSaveButton`.
- `#pusherList` with remove/ingest actions.
- Register repo form: `#repoName`, `#repoPusher`, `#repoPartitionPicker` checkboxes, `#repoSourceType` (git/monofs), `#repoSource`, `#repoBranch`, `#repoAssemblySubdir`, `#repoSaveButton`.
- `#repoList`; assignment panel `#repoAssignPanel`, `#repoAssignName`, `#repoAssignCancel`, `#repoAssignPusher`, `#repoAssignPicker`, `#repoAssignSave`.

**Adopt (`#unmanagedPanel` / `#scanPanel`)**

- Subtabs `[data-adopt-tab]` Unmanaged stacks / Scan & import.
- Unmanaged: `#unmanagedRefreshButton`, `#adoptScanButton`, `#unmanagedList` (associate repo buttons).
- Scan: `#scanPusher`, `#scanRegions`, `#scanIncludeTypes`, `#scanExcludeTypes`, `#scanInventory` checkbox, `#scanStartButton`, `#scanList`.
- Scan detail: `#scanDetailWrap`, `#scanDetailTitle`, `#scanDetailSubtitle`, `#scanSummary`, `#scanManagedList`, `#scanUnmappedList`, `#scanInventoryList`, `#scanErrorsList`; build bundle: `#scanStackAll`, `#scanStackNone`, `#scanStackSelect`, `#scanPartitionName`, `#scanGrouping`, `#scanGenerateButton`, `#scanBundleResult`.

**Runbooks (`#runbooksPanel`)**

- `#runbooksRefresh`, `#runbooksSummary`, `#runbookSearch`, `#runbookList` (runbook buttons), `#runbookDetail` form (`#runbookRunForm`, parameter inputs/selects, `details` Steps, Run button; approval actions Approve/Deny/Cancel), `#runbookRuns` table.

**Supply chain (`#supplyChainPanel`)**

- `#supplyChainRefresh`, `#supplyChainPolicySummary`; lookup form `#supplyChainLookup` inputs `#supplyChainTenant`, `#supplyChainRepo`, `#supplyChainDigest` + Look up → `#supplyChainAttestation`.
- Waiver form `#supplyChainWaiverForm`: `#supplyChainWaiverCve`, `#supplyChainWaiverExpires` (date), `#supplyChainWaiverApprover`, `#supplyChainWaiverReason`, Add waiver; waivers list `#supplyChainWaivers`.

**Builder (`#builderPanel`)**

- Topbar: `#builderPartitionLabel`, `#builderDirtyBadge` “Unsaved changes”, `#builderStatusText`, `#builderRestoreDraft`, `#builderDiscard`, `#builderAutoLayout`, `#builderSave`.
- Palette: `#builderPaletteSearch`, `#builderPaletteList` buttons `.builder-palette-item[data-asset-type]` (drag/drop, `unsupported` state), template items with delete `×`, `#builderAddLane` “+ New intent”.
- Canvas `#builderCanvasContent`, SVG `#builderEdgeLayer`, nodes `.builder-node`, sockets/connect flows, `#builderProblems` (see ALT-05).
- Inspector `#builderInspector` dynamically renders:
  - Partition inspector: `#builderPartitionName`, `#builderDeletionPolicy`, `#builderReconcileMode`, `#builderReconcileInterval`, `#builderDefaultPusher`, `#builderOpenConnections`.
  - Intent: `#builderIntentPusher`, `#builderMigratePusher`, `#builderIntentType`, `#builderIntentLocked`, chip checkboxes, `#builderSaveTemplate`, `#builderDeleteIntent`.
  - Asset: `#builderAssetName`, `+ Connect`, payload path inputs, `#builderAssetSkip`, `#builderDuplicateAsset`, `#builderDeleteAsset`, Advanced `<details>`.
  - Template/field controls: inputs/selects/checkboxes/textareas `builder-json`.
- Modals: tutorial `#builderTutorialOverlay` (`#builderTutorialClose` Got it, `#builderTutorialHide` Don't show again), generic `showModal` (`[role=dialog]`, `[data-modal-field]`, `[data-modal-action]`), confirm deletion (including `window.confirm`).

**Diagnostics & misc**

- `#diagnosticsModal` (see ALT-09); copy buttons `.copy`; activity drawer (`[data-activity-intent]`, `.activity-drawer`, `.activity-loading`, `.activity-error`).

---

### 3.2 Guardian Forge (`forge ui` workbench)

Shell: `.sidebar` brand “Forge · partition workbench”, `#repoInfo`, `.nav` buttons `[data-tab]`
(Overview, Partition, Assets, Access, Alerts, Validate, Submit, Status), `#partitionList`
`.partition[data-action=select]` + `[data-action=new-partition]`, `#displayBadge`,
`#themeButton` + `#themeMenu[role=menu]` radio items `[data-theme-choice]`,
`#title`/`#subtitle`, `#topActions`, `#toast`, `#content`.

| ID | Tab / element | Selectors / labels | Action |
|---|---|---|---|
| FRG-01 | Overview | Cards Root/Partitions/errors/warnings; diagnostics table; `[data-action=refresh]` | Refresh readiness |
| FRG-02 | Partition config | Pre `.yaml`; quota form `[data-form=quota]`: profile radios `[data-quota-profile]`, enforcement radios `[data-quota-enforcement]` (observe/enforce), `[data-quota-preview]`, Debug `<details>`, Save quota, `[data-action=clear-quota]`, `[data-action=reload-profiles]` | Select quota, save, clear |
| FRG-03 | Partition/intent value overrides | `[data-form=values]` with `[data-values-input]` (JSON textarea), `[data-values-preview]`, Save partition/intent overrides, `[data-action=values-example]`, `[data-action=clear-partition-values]`, `[data-action=clear-intent-values]` | Validate JSON preview + save |
| FRG-04 | Assets | Forms `[data-form=intent]` (name, pusher, cluster, namespace, Create intent); `[data-form=asset]` (intent select, type select `[data-asset-type]`, name, dynamic `[data-asset-fields]`, submit); `[data-form=ref]` (intent/asset/env/ref Attach reference); `[data-form=connect]` (intent/from/to Add dependsOn); asset/values override forms | Create/connect assets, generated field types (checkbox/select/json/text/number/list) |
| FRG-05 | Access | `[data-form=access]` textarea `name=yaml` + Save access.yaml; document annotation saves access.yaml | Save invalid (error) / valid (toast) |
| FRG-06 | Alerts | `[data-action=suggest-alerts]`, `#alertPreview` `<pre>`, `[data-action=write-alerts]` | Suggest starter group, write `alerts/suggested-health.yaml`, toast |
| FRG-07 | Validate | `[data-action=validate]`, result counts + diagnostics table | Run validation, see diagnostics |
| FRG-08 | Submit | `[data-form=submit]` inputs `name=message`, `name=title`, textarea `name=body`, checkbox `name=all`, buttons `[data-mode=dry]` Dry run / `[data-mode=real]` Submit PR/MR; result panel operations table, PR link, job id | Dry run vs submit; inline/toast errors |
| FRG-09 | Status | `[data-action=refresh-status]`, Proposals table (Partition/Job/Branch/PR/Submitted), external open link, empty state | Refresh proposal cache |

---

### 3.3 Doctor SPA (`doctor`, HashRouter `/#/…`)

**Global shell**

| ID | Element / selector | Action / state | Test hook |
|---|---|---|---|
| DOC-01 | Skip link `.s-skip-link`, `#main-content` | Accessibility | Keyboard |
| DOC-02 | Sidebar `.sidebar`, `.brand` (“Doctor · Telemetry triage”), `.command-trigger` “Quick jump ⌘K” | Opens command palette | Click or Ctrl/Cmd+K |
| DOC-03 | Sidebar `.tab-nav` / `.tab-link` (22 links): Overview `/`, On-call `/oncall`, Incidents `/incidents`, Errors `/errors`, Backups `/backups`, RUM `/rum`, Profiles `/profiles`, Dashboards `/dashboards`, APM Services `/services`, Federation `/federation`, Alerts `/alerts`, SLOs `/slos`, Recording Rules `/rules`, Quotas `/quota`, Cache `/cache`, Traces `/traces`, Logs `/logs`, Metrics `/metrics`, SQL `/sql`, Fleet `/fleet`, Atlas Capacity `/atlas`, Synthetics `/probes` | Route navigation, active class | Each route smoke |
| DOC-04 | Sidebar footer tenant label + Guardian UI external link | Link opens Guardian | href |
| DOC-05 | `TopBar`: toggle nav `.app-topbar__toggle` (aria-label Toggle navigation), crumb/title, `aria-busy`, `.app-topbar__progress` | Responsive sidebar + loading bar | Mobile |
| DOC-06 | `GlobalTimePicker`: shift back, range label, shift forward, zoom out, auto-refresh `<select aria-label="Auto-refresh interval">`, refresh now; popover presets + absolute `From`/`To` inputs + `Apply time range` | Time range mutations | Open picker, choose preset/absolute |
| DOC-07 | `FederationStatusPill`: `.fed-pill__btn` (aria-expanded/haspopup), popover table Name/Kind/Backend/Signals/Status, empty/loading | Check federated backend health | Click pill |
| DOC-08 | `DisplaySwitcher` `<select class="app-topbar__select">` (Canonical labels + profile options) | Label profile switch | Change option |
| DOC-09 | `AskDrawer` button (sparkles “Ask”) → `.s-drawer-backdrop[role=dialog]`, close, Open in Agent link | Embedded Agent | Open/close |
| DOC-10 | `ThemePicker` `<select aria-label="Color theme">` | Themes | Change theme |
| DOC-11 | `UserMenu` button aria-label “Open user menu” → `.s-menu[role=menu]` user info + Sign out | Menu + logout link | Open menu |
| DOC-12 | `CommandPalette`: `role=dialog aria-label="Command palette"`, search input, groups Go to/Investigate/Partitions/Actions, `.command-item[role=option]`, `.command-empty` | Ctrl/Cmd+K or `/`; arrows/Enter/Esc; commands include routes, investigate actions, partition jumps, actions (copy/triage/alerts) | Filter/navigate |
| DOC-13 | `InspectorDrawer` `role=dialog`, `.inspector-drawer__close` title “Close (Esc)”, `.inspector-loading/-error/-empty` | Opens from graph/data clicks; Esc/close | Open + keyboard |
| DOC-14 | Keyboard shortcuts: Ctrl/Cmd+K, `/`, `g d/b/s/r/t/l/m/f/p/a` (when not typing), Esc | Navigation chords | Shortcut tests |
| DOC-15 | Global feedback styles | `.status-*`, `.badge-*`, `.stat-card*`, `.xp-empty`, `.dash-empty`, loading/error classes | See §2 |

**Page inventory**

| Route / page | Primary elements & actions | States / selectors to verify |
|---|---|---|
| `/#/` Dashboard (Triage) | `h1` “Doctor Triage”; auto-refresh toggle button (`Live · 30s` / `Paused`, title Toggle 30 second auto-refresh); Refresh button; `oncall-banner`; ActiveIncidentsPanel (“Open incident board” link; incident links); triage rows `.triage-row` with actions Assets / Logs / Traces / Metrics / Copy triage (`Copied`) / Guardian; quick-actions; partitions table (Health, Assets, Failing, Attention, Last reconciled, Investigate); stat cards/charts | `.oncall-banner--healthy/attention/failing`, `.triage-row--healthy/attention/failing`, ActiveIncidents empty/error, Refresh spinner |
| `/#/oncall` | Heading “On-call”; `#oncallPartition` select; Refresh; Import toggle/form (`importProvider` PagerDuty/GoAlert/FCB, `importBaseUrl`, `importToken` password, `importDryRun` checkbox, submit); “New schedule” inline form (`scheduleDraft.id/name/timezone`, JSON textarea `rotationText`, Cancel/Save); “New override” (`schedule`, `user`, datetime-local from/to, `reason`, Cancel/Save); “New policy” (JSON textarea, Cancel/Save); Schedules / Overrides / Escalation policies lists | Empty lists, saved toast/refresh, permission/validation errors, datetime inputs |
| `/#/incidents` | Header “Incidents”; partition select; Refresh; tabs `incidents`, `alert sets`, `policy` (`.incidents-tab`, counts); stat buttons open/acknowledged/mitigated/resolved (`.incident-stat`); “New alert set”/“New set”; incident cards with Ack/Unack/Mitigate/Resolve/Reopen buttons; matcher editor (`aria-label` Label name/Operator `= != =~ !~`/Value, Remove matcher, Add matcher); alert-set editor fields (Name, Description, severity floor critical/warning/info, Group by, Respect silences, Ignore acked alerts, notify receivers select, update interval, analysis provider agent/none, postmortem engine, auto-publish; Save set, Preview, Cancel, Delete set confirm); policy fields (mitigate delay, auto-resolve delay, Auto-mitigate, Auto-resolve, resume window, reopen window, updates per hour, analysis provider, default postmortem engine, auto-publish, Save) | `.incidents-error`, `.incidents-empty`, `.incident-preview`, `.incident-inline-form`, `.incident-state-*`, `.incident-severity-*`, confirm delete |
| `/#/incidents/:id` | Incident detail: Refresh; Acknowledge/Unacknowledge (`.incident-primary-button`/secondary); Mitigation note input + `Alerts still firing` checkbox + Mark mitigated; Resolution summary input + Resolve; Reopen; Add timeline note (`placeholder="Add a timeline note"`) + Add note; tabs Postmortem / Alerts (count) / Timeline (`.incidents-tab`); postmortem Analyze/Publish buttons, `Open published document` link, draft textarea + Save | `incidents-error`, disabled busy buttons, postmortem error inline, tab panels |
| `/#/errors` | Heading “Errors”; partition select (Select partition), status select (All statuses/Open/Resolved/Ignored); Refresh; error list + detail; buttons Resolve / Ignore / Reopen (updateStatus) | Empty/selected error groups, `.page-title`, detail `h2` |
| `/#/backups` | Heading “Backups”; Refresh; Recovery objectives table (Component/RPO/RTO/Method/Drill cadence); Restore order table | Table data, empty/loading |
| `/#/rum` | Heading “Real user monitoring”; Refresh; Web vitals table (Metric/p50/p75/p95/Samples); Top pages table (URL/Views) | Tables, empty |
| `/#/profiles` | Heading “Profiles”; Refresh; filters service/type (cpu/heap/goroutine)/baseline selects; profile rows (select); `Raw pprof` link; profile detail `FlameGraph`; table Date/Service/Type/Count/Bytes | Loading/empty, selection, comparison baseline |
| `/#/dashboards` | Heading “Dashboards”; `Search dashboards…`; Import; Show hidden/Hide hidden; Export JSON/YAML; New; empty state `Create one`; card actions (Clone to shared, Download JSON, Download YAML, Hide/Show built-in icons with aria-label, Delete). New dashboard form: Title/Description/Tags/Affected partitions, Cancel/Create. Dashboard view: partition selector input, JSON/YAML/Clone, Add widget, Edit, Cancel, Save, widget cards (Edit widget / Remove widget), empty “Add the first widget”. Modals: ImportExportModal (`input[type=file]`, `.import-paste` textarea, Cancel/Import; `.import-error`), WidgetEditorModal (`role=dialog`, Title, Type select, Description, Markdown textarea, Datasource select, Legend format, Query textarea, grid X/Y/Width/Height, Display line/area/bars, Unit select, Cancel/Save; close aria-label) | `.dash-error`, `.dash-empty`, `.dash-widget__error`, `.import-error`, hidden dashboard cards, export download |
| `/#/services` | Heading “Application Performance Monitoring Component Catalog”; `Search components…`; partition/intent selects; `Show assets` checkbox; service rows; service detail (back icon title “Back to catalog”; Logs/Traces/Metrics links; RED cards; probes; recent traces/logs; `.xp-empty` cases) | `.services-row*`, `.service-detail*`, errors |
| `/#/federation` | Heading “Federation Catalog”; Refresh (`.refresh-btn`); `.fed-banner--warn/err`; search `Search target, account/project, region, endpoint, partition…`; filters provider/account/region/partition/health (healthy/degraded/open/unhealthy); provider rows/expanded detail; Previous/Next pager | `.fed-empty`, `.fed-detail__empty`, `.fed-detail__error`, pagination disabled states |
| `/#/probes` | Heading “Synthetic Probes”; `Search probes…`; filters Kind (Journeys/Shallow checks), Partition, Type, Status (Passing/Failing/Stale/not connected); Refresh; “Probe metric” link; probe row Journey/Shallow badges, errors, Service/Logs/Metrics buttons; stats cards | `.probe-row--passing/failing/journey/shallow`, `.probe-dot-*`, `.probe-row__error`, `.dash-error` |
| `/#/alerts`, `/#/alerts/:tab` | Heading “Alerts & delivery”; Tenant input; Partition select (disabled no-access option); Refresh; `Tabs ariaLabel="Alert sections"`: Alerts, Alerts inventory, Subspace, Silences, Sources, Routing, Delivery; notice/error strip; partition warnings/denied picker buttons. **Alerts tab**: filters All states/severities/sources; clear alert-name filter chip; count; table Severity/State/Alert/Source/Age/Flags with row select, `ack`/`silenced` chips, Triage sparkle; detail pane actions Triage/Logs/Traces/Metrics/Ack-Unack/Silence/Runbook; Timeline; AlertMetadata with Copy JSON, JSON/Parsed toggle, URL links, state chips, raw `<pre>`. **Inventory tab**: header counters; `Manage rules` toggle; filter input `Filter alerts, expressions, sources…`; engine select All kinds/PromQL/Guided/Log/Trace/Guardian/AWS/GCP/Unmanaged source; table Alert/Kind/Definition/For/Severity/Notify/Instances/State/`View instances`; Rule editor (see flows below). **Subspace**: Broadcast, table Alert/Severity/Audience/Source partition/State/Resolve, empty text. **Silences**: table Scope/Matchers/Created by/Until, delete trash, empty “No silences.” **Sources**: source list, AWS/GCP policy textareas + Save, Guardian policy (Attention/Error/Observability failure delay inputs, Alert on locked drift checkbox, Save), disabled permissions. **Routing**: dest/routing board (see ALT-28/29), alert routing cards grouped, drag handles, default/partition selects, destinations cards, label routes, Advanced JSON textarea + Builder toggle, Save routing, destination dialog. **Delivery**: table Alert/Channel/Status/Attempts/Error/Updated, empty. Modals: Broadcast && Silence (see ALT-25/26). | `.btn`, `role=tab`, all states/severity chips, modals, capability gating; `alerts` route also `/#/alerts/inventory` etc. |
| `/#/slos`, `/#/slos/:id` | Heading “SLOs”; partition select + input fallback; Refresh; create form (Component/service, SLI source probe_availability/http_errors/http_latency, Probe, Latency threshold, Objective %, Window 7/28/30 days, Name, Notify receivers, Create); suggestions Use/Dismiss; SLO table rows clickable (`role=button`, title Open SLO detail), edit/delete icon buttons; detail page range buttons, Edit objective (`slo-ghost`), Refresh, chart/timeline/incidents; SLOObjectiveModal (`role=dialog aria-modal`, Objective % number, Window spec input, Cancel/Save, Esc/close title, `.slo-edit-form__error`) | `.slo-notice`, `.dash-error`, `.slo-state--ok/warn/err/muted`, empty states |
| `/#/rules` | Heading “Recording Rules”; list/groups, `New`/editor open, examples `Copy example`; editor: back button, Partition input/select, Group input, YAML textarea, Save (emerald), Cancel; group detail back, group title, delete, Evaluate, Refresh; rule table Partition/Group/Interval/Rules | Save/delete confirmations, errors, `.xp-empty` |
| `/#/quota` | Heading “Partition Quotas”; `Filter partitions…`; collapse all button aria-label; Refresh; collapsible sections subject/partitions with `aria-expanded`; tables & usage bars | `.quota-empty`, `.quota-error`, `.quota-badge--*`, `.quota-bar__fill*`, collapse toggles |
| `/#/cache` | Heading “Metric Cache & Self-Learning Prefetch”; `Filter tenant…`; Refresh; transition table Time/Transition/Reason/Hit Rate; query template table Query Template/Brain/Hits/Avg Latency/Total Saved | `.quota-table`, `.quota-empty`, `.quota-error`, `.cache-badge--*` |
| `/#/traces` | Heading “Traces”; filter selectors partition/intent/asset; Run button; active service filter `×`; input `Filter this page or open trace ID…`; Open trace; Live toggle; copy view link; pagination Previous/Next; trace row click → detail with Copy ID, Logs for trace, Back to list, Open in Logs, copy-mini; TraceHelpButton modal (`role=dialog aria-label="How distributed tracing works"`); waterfall/spans/logs; `.xp-empty` | Live on/off classes, trace detail tabs, error/empty states |
| `/#/logs` | Heading “Logs”; filters partition/intent/asset; Run; service filter ×; log group select (All local logs); severity pill toggles ERR/WARN/INFO/DBG; `Filter loaded results…`; Live; Download; copy view link; query form (`log-query-input` placeholder LogQL examples, Run, Clear, `?` help toggle/panel); facet sidebar `<details>` groups with include `+` / exclude `−` buttons, facet chips remove `×`; log rows expandable detail, `View trace →`, Copy trace ID | `.log-row`, `.xp-expanded`, `.log-badge--*`, `.log-facet-empty`, `.xp-empty`, `.log-query-help` |
| `/#/metrics` | Heading “Metrics”; source/partition/intent/asset selects; Run; Refresh; Retry; metric filter input; `Known useful metrics` `<details>` list; PromQL form (`#metrics-expression` textarea, Query timeout select 15s/1m/2m/5m, Copy, Advanced toggle, Run query, Range/Instant modes, Step input); active filter chips remove/Clear all; request details `<details>` with GET link; rejected metrics expandable/table; chart header actions/legend/SeriesDetails/ChartExpandModal | `.xp-empty`, `.dash-error`, `.metric-filter-chip`, `.chart-modal`, loading/error |
| `/#/sql` | Heading “SQL console”; dataset tabs logs/metrics/traces (`role=tablist aria-label="SQL dataset"`), time range select, row limit select (100/500/1000/5000 rows), `⌘/Ctrl + Enter to run`, Run query; textarea `aria-label="SQL query"`; Syntax help `<details>`; error box; results header node/row/failed/visible-partition chips, Re-run, node tabs, table, empty node message | Tabs, keyboard run, error/empty/truncated states |
| `/#/fleet` | Heading “Fleet”; detail window presets 15m/1h/6h/24h; Helper file input (`input[type=file] accept=.json`); Refresh; error banner with Retry; topology error amber; KPI cards Partitions/Assets/Needs attention/Failing/Firing alerts; overall tone banner Fleet is healthy / failing / attention; search `Search partitions, intents, or assets…`; sort buttons Health/Name/Assets with arrows; Compact/Detailed view icon buttons (aria-label/title); helper manifest loaded/upload error lines; FleetView partitions, hub detail (`HubDetailView`: back Fleet, range buttons, Refresh, open inbox → alerts, latency/throughput tables, edges/assets/alerts, open alert buttons) | Overall tones, file upload feedback, alert links to `/alerts` |
| `/#/atlas` | Heading Atlas Capacity; Freeze (partition input + button), Unfreeze, Refresh; drain TTL input `#atlas-drain-ttl`; pools table Name/Kind/Cloud/Region/Tier/Enabled/Target/Actions (Drain/Restore); tenants; workloads Explain/Decision/epoch input; simulation form (tenant/partition/service/fail pools/replicas/freeze checkbox/Run simulation + result); API key form (tenant/partition/pool sets/models/RPM/TPM/concurrency/daily/monthly budget/Create); keys table Revoke; decisions table | `.atlas-notice`, `.quota-error`, `.atlas-inline-error`, `.atlas-state--*`, `.atlas-table`, empty/disabled |
| `/#/partition/:name` | Heading `Partition: {name}`; stat cards with titles Health Level/Health Score/Recent Drifts/Recent Failures; Guardian partition link; Copy diagnostics button; Refresh; recent events table Time/Kind/Status/Message | Copy feedback, empty/error |
| `/#/partition/:name/assets` | Heading partition name; back Fleet; range buttons; full explorer button; Guardian partition button; Refresh; open inbox →; RED/topology/edges/assets tables; alerts chips/buttons; hub detail; loading/error | Navigation between partition views and alerts |
| `/#/partition/:name/telemetry` (legacy) | Back to Fleet; Helper file input; zoom/pan controls (zoom in/out/reset); state editor toggle/copy link/Load current/Apply state; custom query textarea/run; graph builder (title, dashboard name, Add graph, Save graph, Save dashboard, Export JSON/YAML, Import file); saved graphs/dashboards lists (add/promote/delete); adhoc graphs (move up/down, refresh, remove, range select, interval input, query textarea) | Legacy explorer smoke/regression |

**Doctor Alerts deep-dive (user-journey critical)**

1. **Create alert rule** — `/#/alerts/inventory` → `Manage rules` → `New` (rule group) → `input[aria-label="Rule group name"]` → `select[aria-label="Evaluation interval"]` (30s/1m/5m/15m/1h) → `Add alert` → `input[aria-label="Alert name"]` → choose `Guided`/`PromQL`/`Logs`/`Traces`:
   - Guided builder: `1 · Choose the signal` cards, `2 · What to watch` metric input/datalist, group-by input, `Add filter` rows (label/operator/value/remove), function/reduce/quantile selects, `Add ratio` denominator metric/by, `3 · When should it alert?` condition op (gt/gte/lt/lte/eq/neq/absent), threshold number, unit select, `For` duration, evaluation `window`, severity info/warning/critical, destination select, summary input.
   - PromQL: expression textarea placeholder `sum(rate(http_requests_total{status=~"5.."}[5m])) > 0.05`, For select, Severity select, Destination select, Summary input.
   - Logs/Traces builder: selector/query textarea, condition type (count/rate/absent), operator, threshold number, Window, label allowlist, Preview.
   - Actions: `Preview` (shows “Would fire now”/“Not firing right now” or error), `Test` (evaluate group), `Raw YAML`/`Builder` toggle (textarea), `Save`, `Delete`; each rule `Remove alert` aria-label; `Add alert`.
2. **Trigger/fire & verify** — After save, switch Alerts tab; row shows alert name, severity chip, state (`firing`/`pending`/etc.), source `sentinel`, age, flags. Filter by state/severity/source; click row; detail shows summary/labels/annotations/timeline. Preview can be used to verify rule fires before/when saving.
3. **Triage actions** — Detail or sparkle button → Agent chat (`/chat?triage=...`); Ack/Unack updates `ack` chip; Silence modal creates silence shown in Silences tab (`scope`, matchers, created by, Until), delete trash removes; Runbook link when annotation present; Logs/Traces/Metrics links open targeted explorer views.
4. **Inventory verification** — Inventory table lists defined/unmanaged sources; counters `defined/unmanaged/firing+pending`; `View instances` filters Alerts by `alertname` (shows clear-filter chip); filter engine select all 8 kinds; unmanaged row state amber.
5. **Subspace broadcast** — Subspace tab → Broadcast → fill Name/Summary/Severity/Audience (partition-owners/partitions/tenant-admins/groups/all) → conditional partitions/groups input → Dedupe/Expires → Broadcast; row appears with alert/severity/audience/source partition/state; Resolve removes active state and notice `Subspace alert resolved`.
6. **Routing** — Add destination modal presets PagerDuty/Slack/GoAlert/Teams/Zoom/FCB/Kestrel/Webhook; fill credential env vars; Save destination; choose Default/Partition destination; Add route with Name/Match/Destination; drag alert/group cards to destination; Save routing; verify tags and counts; invalid drop shows error strip.
7. **Sources/policies** — edit AWS/GCP JSON policy textareas + Save; Guardian policy per partition delays, `Alert on locked drift` checkbox, Save; verify persisted and notice/error.
8. **Delivery** — table attempts/failed statuses/errors; empty state “No delivery attempts.”
9. **Alert-set/incident integration** — Incidents → New alert set with matchers → Save set → Preview; when alerts fire, incident appears in list and Dashboard ActiveIncidentsPanel; detail Ack/Mitigate/Resolve/Reopen/Add note + Postmortem Analyze/Publish/Save.

---

### 3.4 Doctor Classic Query UI (`doctor/internal/query/ui/index.html`)

Shell: `.app` with `.sidebar` brand + `.tab-nav#tab-nav` `.tab-link[data-tab]`
(dashboard, traces, logs, metrics, topology, events, health), Guardian external link,
`.main` with panels `#tab-dashboard` … `#tab-health` (`.tab-panel.is-active`).

| Tab | Elements |
|---|---|
| Dashboard | `.panel-header`, `#dash-partition` input (`placeholder="all partitions"`), `#dash-window` select, `#dash-refresh-btn` Refresh, `.xp-presets` buttons `data-mins` 15/60/360/1440; error `#dash-error.dash-error`; stat cards `#ds-score`, `#ds-failures`, `#ds-drifts`, `#ds-rec.rec-badge[data-rec=proceed|hold|rollback]`, `#ds-computed-at`; gauge `#gauge-svg`, `#gauge-level[data-level]`, `#gauge-reason`; `#event-chart`; health table `#dash-health-table-wrap`; `.dash-empty` |
| Traces | Header status `#traces-header-status`, presets, service select `#traces-svc`, search `#traces-q` (`Filter trace ID or service…`), Live button `#traces-live-btn` (`.xp-live-on`), rows `#traces-rows`, empty `#traces-empty`, row click waterfall |
| Logs | Header status `#logs-header-status`, presets, service select `#logs-svc`, severity filter buttons `.sev-pill[data-sev]` ERR/WARN/INFO/DBG (`.xp-active`), search `#logs-q`, Live `#logs-live-btn`, histogram `#logs-hist-wrap`, rows `#logs-rows`, empty `#logs-empty`, row click expands `.log-row.xp-expanded`, detail `.log-expand-detail`, `.log-trace-btn` |
| Metrics | Form `[data-query-form]`: tenant, metric name, time from/to — Run metric query; header status `.status[data-kind=loading|ok|error]`, `.request a`, `.summary .pill`, `.results .result-block`, tables, `<details><summary>Raw JSON</summary><pre data-json>` |
| Topology | Form: tenant/partition/datetime from/to — Run topology query; same status/pills/results/raw JSON |
| Events | Form: tenant/partition/intent/kind select/from/to/limit — Run event query; status/results/raw JSON |
| Health | Form: tenant/partition/intent/window — Compute health; status/results/raw JSON |

---

### 3.5 Agent (`agent`)

Routes: `/` Landing, `/dashboard` Mission Control, `/chat` and `/chat/:sessionId`, `/nightwatch`, `/incidents`, `/sessions`, `/skills`, `/settings`, `/embed/ask` (no SSO gate, used in Ask drawers).

**Shell & chat components**

| ID | Element / selector | Action / state | Test hook |
|---|---|---|---|
| AGT-01 | `AuthGate` (when SSO required/offline): “Sign in with SSO” button (disabled if unavailable), “Continue with the machine identity (limited telemetry visibility)”, loading state, error text; SsoStatusButton (`Sign in with SSO`, `SSO error` title) | Auth wall / skip | Anonymous SSO flow |
| AGT-02 | `AppLayout`: `.s-skip-link`, responsive sidebar, `TopBar`: “Toggle sidebar” aria-label, crumb `Agent / {title}`, CommandPalette icon button aria-label “Quick jump” + dialog `aria-label="Quick jump"` input placeholder “Jump to a page or session…”, ArrowUp/Down/Enter/Esc, groups Go to/Sessions, `.command-empty`; ThemePicker `select[aria-label="Color theme"]`; Settings icon link | Navigation, shortcuts Ctrl/Cmd+K, Ctrl/Cmd+E in chat | Keyboard + mobile |
| AGT-03 | Sidebar `aside[aria-label="Sessions"]`: `Hide sidebar` aria-label, AgentSwitch personas (auto/assistant/otto/steve), nav buttons Skill Builder, Mission Control, Nightwatch (shadow badge), Incidents, Sessions, New Chat, session list (click switch, double-click rename, edit input Enter/Escape/blur, Rename/Delete aria-labels, Delete icon), Settings, empty “No sessions yet” | Session CRUD/navigation | Creation/rename/delete |
| AGT-04 | Landing `/`: three persona videos, h1 “Meet Assistant, Otto & Steve”, “Start a session” button, Recent sessions list buttons; ShiftHandover card (see ALT-50) | Start chat | Click starts session → `/chat/:id` |
| AGT-05 | Dashboard `/dashboard` “OutageOtto Mission Control”: auto-refresh/Refresh, persona/engine status cards, infrastructure feed table (Partition/Health/Assets/Intents/OK/Attn/Fail/Last reconciled), error banner text, charts | Overview load + refresh |
| AGT-06 | Chat `/chat/:id`: title button (double-click rename) + title input; view toggle Chat/Split/Terminal buttons (titles/labels), persona/telemetry info; `ChatMessages` empty prompt suggestion buttons, MessageBubble markdown, copy button title “Copy”, “Detailed SRE notes” `<details>`, CodeBlock copy title “Copy code”, error `role=alert`; `ChatInput` textarea placeholder “Type a message...”, Send message button aria-label, Enter send/Shift+Enter newline, disabled while streaming; `ApprovalCard` Approve & run / Reject; `VerdictCard` sections (Causal chain, rollouts, Why, Route, What would prove this wrong, Open in platform links, Ranked candidates/Candidates drawer tabs Timeline/Evidence/Golden signals, Observability follow-ups, Next actions buttons); `ContextRail` (session context, persona, crew pipeline, pending approvals warning, Active diagnosis, mode/terminal connection, cwd, recent commands, Settings button); `CrewTimeline` collapse/clear/details; `NightwatchBanner`; `Terminal` xterm canvas with start/stop/clear?; triage query payload `?triage=` creates session + auto-send | Stream message, tools, approvals, terminal view, triage deep link |
| AGT-07 | Nightwatch `/nightwatch`: header “Shadow SRE observer”, badges shadow/watching/unavailable, Refresh; NOT connected card with last_error; stat cards; Watched partitions badges; filters `select[aria-label="Filter by status"]` (All/Open/Investigating/Resolved/Failed) & `select[aria-label="Filter by partition"]`, last poll meta; proposalError banner; incident list buttons (status dot, title, partition/alerts/time, root cause, severity/status status pills, escalate badge); detail: title, severity/status badges, handoff/escalation badges, “Investigate with Otto”/“Re-investigate”, deep links, Causal chain card (evidence id buttons jump), rollouts near onset, Agent assessment (confidence bar, rationale, golden-signal coverage chips, escalation recommended amber box, investigation error), Alerts list (status pill, summary), Related incidents buttons, Candidates table, Improvement proposals (Ask Software Steve for a diff, Open Steve session), Timeline tabs Telemetry/Audit Ledger, Evidence filter chips (all/kinds) + `<details>` cards, Activity table, shadow footnote | Filters, incident selection, evidence jump, reinvestigate, handoff |
| AGT-08 | Incidents `/incidents`: breadcrumb eyebrow “Incidents”, h1 “Incident queue”, total badge, Refresh; error banner; 3 stat cards Open/Investigating/Resolved; Incidents table (Incident/Partition/Severity/Status/Alerts/Opened/Inspect link), loading/empty states; Open Nightwatch button | Filter/list/refresh |
| AGT-09 | Sessions `/sessions`: h1 “Chat & workspace”, badges, Refresh, New chat; stat cards Sessions/Otto-auto/Steve; Sessions table (Session/Persona/Created/Updated/Open link), empty/loading; Workspace card headless with Start a workspace session button | New/open session |
| AGT-10 | Skills `/skills`: h1 “Skills, Subagents & LLM Routing”; preset buttons (Lead Coordinator/Developer/Code Reviewer/Web Researcher), AI goal input + Generate; skill list buttons (readonly lock icon, mode badge, description, status), editor: Raw YAML/Builder toggle, Validate, Delete with confirm, Save SKILL.md; validation box (errors/warnings); form: Name slug, Mode (subagent/persona/inline), LLM Profile select, Description, Model Override, Allow mutating tools checkbox, Allow spawning checkbox, Max rounds number, Allowed Tools grouped toggle buttons, Instructions (Markdown) textarea; Test Sandbox prompt input + Run test + `<pre>` result; **SkillBuilderDrawer** close button aria-label “Close Skill Builder” | Create/edit/validate/test skill |
| AGT-11 | Settings `/settings`: h1 Settings + Save Settings (Saving…/Saved! disabled states); sections: Otto SRE Prompt (Local LLM Model select, Local Endpoint, Local API Key password, system prompt textarea, LLM mode select local/external/hybrid, grammar/hybrid checkboxes, escalate-after rounds, max tool rounds, fallback engine URL/model/API key); Steve Harness (Coding Engine select incl. discovered provider + opencode, API base/model/key, system prompt textarea, agent flow/auto switch/auto push checkboxes, Reset to Seed (seed-v1) with title, harness enabled/interlock/verify exec checkboxes, max rounds number, harness telemetry `<details>`); MonoFS workspace (router/mount/overlay inputs); Gemini image (API key password, Imagen model, aspect ratio select `16:9` etc., image count number); OpenCode (API key, server URL, Refresh models button, Provider ID/Model ID selects, system prompt textarea); SSO/OIDC (Sign out button, Issuer, Token URL, Device Authorization URL, Authorization URL, Redirect URL, public base URL, Client ID, Client Secret, Audience, Scope, static token, Start SSO / check status buttons, device login verification link); links | Save persistence, model refresh, SSO device login errors (`authError`), reset harness |
| AGT-12 | Embed `/embed/ask?context=Label`: header “Ask Strata”, context label, “Open workspace” link, ChatMessages + ChatInput; auto-creates session and sends view-context prompt | Embedded ask flow inside Doctor/Guardian/MonoFS |
| AGT-13 | `AgentAvatar`: click opens video modal `role=dialog aria-label="Agent video"`, closes on click/X | Video modal |
| AGT-14 | Misc: `AgentSwitch`, `SsoStatusButton`, notification/status patterns from §2 | — |

---

### 3.6 MonoFS Router UI (`monofs`, Vue)

Shell `AppLayout.vue`: skip link; mobile sidebar toggle `aria-label="Toggle navigation"`;
sidebar brand `MONOFS v{version}`, 16 RouterLinks (Dashboard, CI/CD, Pipelines, Bazel,
MetaStores, Clients, Performance, Replication, Repositories, Ingest, Search, Indexer,
Fetchers, Span engine, Dependencies, Registry); topbar `app-topbar` breadcrumb, AskDrawer
button “Ask” + drawer `role=dialog aria-label="Ask Strata"` (Open in Agent link, close),
CommandPalette button “Quick jump ⌘K” + dialog `aria-label="Quick jump"` input
placeholder “Jump to a page…”, user name, ThemePicker `select[aria-label="Color theme"]`,
Sign out link; `ToastContainer` (see ALT-52).

| Route / page | Elements & actions |
|---|---|
| `/` Dashboard | PageHeader Dashboard; warning cards (TriangleAlert/amber badges for router errors); Routers Overview cards (NodeBadge, Drain badge, error pill, node metrics, links); MetaStore Nodes table; Workspace Sync Jobs (status, error text); Cluster Health; Fetcher Cluster; Search Engine; Recent Activity; Refresh/auto-refresh 15s; DataCard loading/error; StatCard components |
| `/cicd` | Feature Controls cards: enabled/disabled badge, Help hint, enable/disable command code blocks; Feature Help and Tutorial (Quick Tutorial ordered list, runtime-config features); empty “CI/CD feature controls unavailable” |
| `/pipelines` | Pipeline Workers; Pipeline Configurations cards with last_run_state badge (succeeded/failed/running/unknown), run count, `Run` button (Starting… disabled); empty “No pipelines configured” |
| `/bazel` | Bazel Adoption heading; Adoption Progress bars; Repositories table; Migration Queue amber banner; State Reference; empty with AlertTriangle |
| `/pipelines` (PipelineHelp) | Pipeline Documentation slide-over drawer: loading, markdown content, close button |
| `/cluster` | MetaStores PageHeader; Storage Nodes table/cards; Active Failovers amber section; auto-refresh 5s |
| `/clients` | Tabs `.segmented` style buttons (Clients / Guardian clients / Whitelist); Connected FUSE clients table (Client ID/Hostname/Mount Point/Operations/Bytes Read/Errors/Last Seen); Guardian Clients table; Ingestion Whitelist: input `Client ID to whitelist...`, Add button, rows Remove button; toasts success/error |
| `/performance` | Top Clients by Operations/Data cards; All Clients table; Cluster pprof: advanced checkbox, CPU duration number input, button; Prefetch Predictor (Markov) section |
| `/replication` | Active Failovers amber; Node Replication Status table; Replication Health; Data Distribution; auto-refresh |
| `/repositories` | Ingesting Now section; repository filter input `Filter by repo, URL, branch, or storage ID...`; Repository cards/table (grid/card layout) with expand details, action buttons (`check`, `rebalance`) calling toasts, detail panel buttons (Dependencies, etc.), Close `✕`; empty/loading |
| `/ingest` | Form: Source Type select (Git Repository / Local Directory / S3 disabled); source mode buttons Upload from this computer / Path on router host; file input `type=file` or path/URL input; Branch input (`main`); Advanced `<details>` (Source ID input, Storage Backend select git/blob/s3 disabled/local disabled); submit button; Result panel success/error; About Ingestion; toasts |
| `/search` | Search input `Search code...`, Search button; repo select (All repositories + indexes); File pattern input `*.go`; Case sensitive / Regex checkboxes; results list, pagination Prev/Next; file viewer drawer/panel with close `✕`; empty states |
| `/indexer` | Rebuild All button; Failed Repositories rose card with Rebuild All Failed + per-row rebuild button + error messages/dates; Indexes table (Repository/Status/Files/Index Size/Last Indexed/Actions); toasts |
| `/fetchers` | Summary cards; Repository Watcher table with probe error text; Object Store cards; Durable Uploads & S3 Read-Through metrics; Blob Layout & Compaction; Backend Storage Objects search input `Search by key or bucket name...`, type select (All/S3/GCS/Local), table + Prev/Next pagination; Archive Storage table; Per-Dependency Files; Fetcher Instances cards; Statistics toggle `Per-source stats` checkbox, per-source breakdown tables; Refresh; tooltips via `title` |
| `/span-engine` | Refresh button; signal storage/compaction tables; server disk; connection details; duckdb query engine table; no nodes empty card |
| `/dependencies` | Package Manager Overview cards; Node Distribution table (Node/Files/Distribution) |
| `/registry` | Image stats cards; search input `Search image name...`, Search/Clear buttons, Prev/Next pagination, page range; refresh error amber text; repo list accordion buttons (▼/▶), tags table Tag/Digest, loading/empty/no-tags/stale error text |

---

### 3.7 Kestrel (`kestrel`)

Views: Onboarding (no projects), Inbox, Track, Review, Issue detail, Review detail.
Create modals: Project, Issue, Review. Shell: sidebar project select `#project-select`
(aria-label Project), nav buttons Inbox/Track/Review with `.nav-count` + `aria-current`,
Create buttons New issue/New review, Search ⌘K button, on-call card, ACTING AS
`#principal-input` (dev mode) or signed-in footer with Sign out, New project link,
version. Topbar: mobile nav button aria-label “Open navigation”, breadcrumb, search
button “Search or jump to… ⌘K”. Command palette: backdrop `.palette-backdrop`,
`.palette[role=dialog][aria-modal][aria-label="Command palette"]`, `.palette-input`
aria-label Search, grouped buttons `.palette-item`, active state, `.palette-empty`,
footer hints; Ctrl/Cmd+K and `/` open, Esc/backdrop close.

| ID | View / element | Details |
|---|---|---|
| KES-01 | Onboarding `.setup` | `.setup-card`, brand, h1 “Set up your first project”, `ProjectForm` fields key/name/description + submit (busy/disabled), error surfaced via banner |
| KES-02 | Sidebar `Support` | Oncall card `.oncall-card` with `.oncall-dot`, assignee avatar/name, error/sync text, Sync button (disabled Syncing…) |
| KES-03 | Inbox | PageHeader “Inbox” + actions, `.all-clear` zero state or `.inbox-grid` (assigned items, review queue, recent activity feed `.activity-item/.event-dot`), `.panel-empty` empty sections, item rows `WorkRow`/`ReviewRow`/`ReviewCard` buttons open detail, stat strip (roles `.stat-card`, `.stat-review`, `.stat-issue`, `.stat-ok`, `.stat-bad`) |
| KES-04 | Track | PageHeader “Track”; New issue; `.segmented[role=tablist][aria-label="Issue state"]` tabs (All, Open, In progress, In review, Blocked, Closed, Won't fix, Duplicate, counts `.seg-count`); search input aria-label “Filter issues” placeholder; select filters aria-label “Status filter”, “Priority filter”; `Clear filters`; loading `Spinner`; `.panel-empty`/`.empty` with action; `.work-row` buttons (row-title/ref/assignee/comments/checks) |
| KES-05 | Review | PageHeader “Review”; New review; `.segmented[aria-label="Review kind"]` kind tabs (all + review kinds); search aria-label “Filter reviews”; risk select aria-label “Risk filter” (Any/Low/Medium/High); Clear filters; board `.board` columns with `.column-head`, `.column-dot-*`, `.column-empty` “Nothing here”; `.review-card` buttons meta/checks/votes |
| KES-06 | Issue detail | Back button `.back-link`; header kind/ref/createdBy, h1 title, issue type/state/priority/label pills; Description panel markdown; **Evidence**: links cards (link kinds guardian/monofs/deploy/etc., copy reference button title/aria “Copy reference”, external link), “Attach link” toggle + `.inline-form` Kind select/Label/Reference/Cancel/Attach; **Activity**: comment composer `textarea[aria-label="Comment"]` + submit (disabled empty/busy), event feed; **Properties** panel: selects aria-label State/Issue type/Priority, Assignee input + datalist `#kestrel-assignees`, label editor pills with remove buttons + input aria-label “Add label” Enter/blur |
| KES-07 | Review detail | Back; header state/priority/risk/label pills, `.subject-banner` with code; Decision panel: rationale textarea aria-label “Decision rationale”, Approve / Request changes / Reject buttons (busy disabled), `.decision-notice`, resolved `.decision-outcome`/`.outcome-mark`; Checks panel: count, `Add check` toggle + inline-form Name/Status select (pending/passing/failing/neutral)/Detail/Cancel/Add (busy), check rows `.check-row` with `.status-pill.status-*`, name/detail/time, empty `Empty`; Votes section vote rows; Evidence/Activity; Properties panel like issue detail (priority/assignee/labels) |
| KES-08 | Create modals | `.modal-backdrop`, `.modal[role=dialog][aria-modal][aria-label=title]`, `.modal-head` close aria-label Close, `.modal-lead`, forms: Project key/name/description; Issue title/type/priority/assignee/labels/body/kind?; Review title/kind/risk/subjectRef/priority/body; Cancel/Create buttons disabled while busy/invalid, errors go to top banner |
| KES-09 | Command palette | Search input, project switch commands, navigate views, open items, create issue/review, `palette-state`, empty state; Escape closes |
| KES-10 | Misc states | `.boot` spinner; `.banner` alert; `.spinner`; `.empty`; `.status-pill`; `.badge-*`; `.decision-*`; `.check-*`; `.all-clear`; `.oncall-*`; `.tag`/labels; tooltips via `title` |

---

### 3.8 LB Edge Registry UI (embedded in `lb/pkg/registry/server.go`)

Shell: `.s-app`, sidebar brand LB Edge + `.s-nav-item[data-lb-view]` buttons
Routes/Upstreams/Connections/Failover + `#lbSidebarState` badge; mobile toggle
`#lbSidebarToggle` aria-label Toggle navigation; topbar crumb `#lbPageTitle`; user block
`#lbUser`/`#lbUserName`/`#lbUserOut`; ThemePicker `#themeSelect` aria-label Color theme;
content `#lbContentTitle`, Reload page button, Operations card `#lbPlaneState`,
`#lbRefresh`; token bar `#lbTokenBar` with SSO `/auth/login` link, `#lbTokenInput`
aria-label Service token, `#lbTokenSave`; `#lbError`, `#lbFlash` (see ALT-61/62),
`#lbNotice` (ALT-63); KPI cards (`#lbKpiRoutes`, `#lbKpiConnections`, `#lbKpiHealthy`,
`#lbKpiP95`).

| View | Elements |
|---|---|
| Routes (`data-lb-view=routes`) | Filter bar: `#lbFilterSearch` aria-label Filter routes (placeholder service/port/backend), `#lbFilterAccount` select, `#lbFilterHealth` select (All/Healthy/Degraded/Draining/Down/Unknown), `#lbFilterCount`; Route table card with `#lbRouteCount`, empty/loading `#lbRouteEmpty`, wrap `#lbRouteWrap`, table columns Listener/Service/Protocol/Health/Connections/Backends/actions; expanded backend rows `.lb-backend-table` with per-backend Drain/Restore buttons (`data-backend-action`, title tooltips), route-level drain/restore buttons |
| Upstreams | `#lbUpstreamCount`, `#lbUpstreamsEmpty`, table Upstream/Route/Service/State/Connections/Failures/action |
| Connections | `#lbConnectionCount`, table Route/Service/Upstream/State/Connections; sparkline `#lbSpark` role img aria-label Active connection history + `#lbSparkCopy`; empty `#lbConnectionsEmpty` |
| Failover | Breaker table `#lbBreakerCount`/`#lbBreakersEmpty`/body (Upstream/Route/State/Consecutive failures/Connections); Operator drains card `#lbDrainStore`, `#lbDrainsEmpty`, table Scope/Target/Actor/Expires/Reason/Clear button; `#lbDrainModal` dialog with Reason/TTL datalist/Cancel/Drain; restore uses native confirm |
| Shared | Copy buttons write to clipboard and flash “Copied …” / “Copy failed”; loading states before data |

---

### 3.9 Hub landing site & interactive demos (`hub`)

**Site pages** (`hub/landing/…`, deployed to `hub/public/…`):

- Global shell: skip link, brand, primary nav (`/`, `/demo/`, `/architecture/`, `/systems/`, `/capabilities/`, `/benchmarks/`, `/security/`, `/#about`, `/#contact`), `#themeToggle` button aria-label Switch to light/dark theme aria-pressed, GitHub link, `#menuBtn` aria-expanded/controls/aria-label Open menu, footer links and status.
- `/` landing: hero CTAs (`/demo/`, GitHub, `#topology-map`), copy quickstart button (`data-copy-raw`), interactive schematic rows (`#layer-agent/lb/doctor/guardian/monofs`), showcase tabs `.showcase-tab[role=tab][data-screen=doctor|kestrel|guardian|lbedge|grafana]` + `#showcaseLaunch`, portal cards, spotlight links, layer links, flow steps `.flow-step[role=tab][data-flow=write|plan|route|observe|ask|watch]` + panels, code tabs `[role=tab][data-tab=monofs|guardian|doctor|lb|agent|tlsx]` + copy code button, quickstart copy button, FAQ `<details>`, contact form `#contactForm` (name/email/subject/message + honeypot website hidden + submit) + `#contactStatus`, copy email button.
- `/architecture/`: in-page section nav (`#topology`, `#atlas`, `#bets`, `#state`, `#ports`, `#failures`, `#boundaries`) with active state, cross-CTA buttons.
- `/systems/`: filter buttons `.filter-btn[data-filter=all|core|decision|storage|federation|runtime|security]` aria-pressed + `.filter-count`, repo cards/links, coverage links.
- `/capabilities/`: section nav (`#matrix`, `#monofs`, `#guardian`, `#doctor`, `#lb-edge`, `#agent`, `#collab`) + CTA buttons.
- `/benchmarks/`: section nav (`#throughput`, `#matrix`, `#federation`, `#micro`, `#hotspots`), tables/charts, CTA buttons.
- `/security/`: section nav (`#post-quantum`, `#privacy`, `#mtls`, `#encryption`, `#rbac`, `#isolation`, `#audit`, `#checklist`), copy buttons.
- `/demo/` console: `.demo-masthead` (facts, mode pill), `.demo-console` toolbar with demo tabs `[role=tab][data-target=doctor|guardian|monofs|grafana|lb-edge|agent]` + frames (`#doctorFrame`, `#guardianFrame`, `#monofsContent`, `#grafanaFrame`, `#lbEdgeFrame`, `#agentFrame`), `#demoFullLink`, `#demoOpenTab`, `#demoExit`, `#demoReset` (toast + reload/reset), `#demoGuideLink`/guide overlay/`#demoGuideClose`, Monofs simulated nav buttons `[data-monofs-view=dashboard|repositories|ci|cache|replication]`, file buttons `.mono-file`, `#monofsRepoFilter`, repo action buttons (`check`, `rebalance`), `#hydrateBtn`/`#hydrateLog`, `#cacheMeter`/`#cacheMeterText`, `#progress`, simulated Nightwatch tabs `[data-nw-tab]`, deep-link buttons `[data-nw-link]`, approval demo buttons, Grafana demo `#gfRange`, `#gfRefresh`, `#themeSelect`, side items `[data-gf-dashboard]`, `#gfAddPanel`, log filters `[data-gf-level]`, `#gfDrawerClose`.
- `404.html`: message + nav/CTA links.

**Hub demos** (built static copies): `/demo/doctor/` (real Doctor frontend mock), `/demo/agent/` (Agent mock), `/demo/guardian/` (Guardian mock), `/demo/monofs/`? index via `/demo/` pane, `/demo/grafana/` (interactive Grafana-style dashboard), `/demo/lb-edge/` (LB console mock with `#lbError`, `#lbFlash`, `#lbNotice`, `#lbDrainModal`, view nav, markers), plus `/demo/agent` embed styles. Each demo has `.demo-toast[role=status][aria-live=polite]` (ALT-66), reset button, and simulated alerts/failovers.

**Contact form** (`hub/contact-worker/src/index.js`, `hub/functions/api/contact.js`): server limits name 100/email 254/subject 200/message 5000, min fill time 1500ms, honeypot `website`; validation errors (`name_required`, `email_invalid`, `subject_required`, `message_too_short`, `rejected`, `too_fast`, `spam`); JSON responses `{ok, id}` or `{ok:false,error,message}`. UI `#contactStatus` renders friendly messages; copy email button.

---

## 4. Element-type coverage matrix (checklist for “all styles”)

| Element style / pattern | Variants to exercise | Where to test |
|---|---|---|
| Buttons | Primary, secondary, ghost, danger, icon-only, icon+label, link button, disabled, busy/loading label, small (`btn-sm`, `text-xs`), segmented/toggle active, copy button with copied feedback | Shared `.s-btn*`; Guardian `.btn-primary/.btn-secondary/.btn-ghost`; Doctor `.btn/.btn--primary/.btn--link/.icon-btn/.xp-live-btn/.xp-preset/.slo-*/.incident-*/.atlas-*`; Forge default/ghost; Kestrel `.btn-approve/.btn-request/.btn-reject/.btn-ghost/.btn-secondary/.btn-sm`; MonoFS buttons; LB `.s-btn`; Hub `.btn-primary/.btn-ghost/.btn-quiet` |
| Text & search inputs | Text, search, password, number, datetime-local, date, email, textarea, datalist-backed, JSON/YAML textarea, URL/monospace | §3 forms; password fields Agent Settings (API keys/SSO secret), Guardian `#pusherToken`, LB `#lbTokenInput`, Forge token query param |
| Selects | Simple, grouped, datalist-like, filter selects, theme/display selects, multi-select chips/checkboxes | Doctor filters, MonoFS pages, Agent Settings, Kestrel selects, Guardian filters, LB filters, Forge radio groups |
| Checkboxes / radios / toggles | Boolean checkbox, inline filter checkbox, radio quota/enforcement/theme menu, toggle-style buttons (`Live`, Check `Per-source stats`) | Guardian topology checks/scan full inventory; Doctor `Show assets`, incident checks, alert locked-drift; Agent Settings/Skills; MonoFS search/fetchers; Forge radios; Kestrel checks |
| Range / slider | Auto-refresh slider with live label | Guardian `#refreshSlider`; progress bars (quota/bazel/rollout/ProgressBar) |
| File upload / download | File picker (json/yaml, CSV?), download JSON/YAML/raw pprof, copy-to-clipboard | Doctor Fleet Helper, Dashboards import/export; Guardian builder/scan/state editor import/export; MonoFS Ingest file; copy buttons across all apps |
| Tabs / segmented controls | Underline tabs (`s-tabs`), pill/segmented (`segmented`), panel tabs (`data-tab-target`, `data-lb-view`, `data-tab`), view toggles | Doctor alerts/incidents/SLO/SQL; Guardian panels/partition tabs/adopt subtabs; Kestrel Track/Review segmented; MonoFS tabs; LB views; Hub showcase/flow/code/demo tabs; Doctor query tabs |
| Modals / dialogs / drawers | Centered modal with backdrop, role=dialog aria-modal, close ×/Esc/backdrop, right drawer, slide-over help drawer, confirm dialogs (`window.confirm`), context menus, popovers | §2 ALT rows; Doctor SLO/TraceHelp/Import/Widget/Routing/Broadcast/Silence; Guardian builder/set/scan/diagnostics/Ask drawer; MonoFS Ask/PipelineHelp; Kestrel create modals/command palette; LB drain modal; Hub guide overlay/mobile menu |
| Tables / lists | Data tables with header, hover, row selection, clickable rows, nested backend tables, pagination, empty rows/cards, card grids | Doctor every page; Guardian traffic/history/runbooks/scan/flags; MonoFS tables; Kestrel lists/tables; LB tables; Forge tables |
| Cards / stats / charts | Stat cards, KPI cards, glass cards, chart cards, gauge, sparkline, waterfall, flamegraph, topology graphs, progress bars, timelines | Doctor dashboards/triage/RED; Guardian overview/sets/rollouts/topology; MonoFS StatCard/ProgressBar; LB KPI/sparkline; Hub demos |
| Badges / status / chips | Status dots, pills, count badges, severity badges, tag chips, filter chips, KBD hints, origin pills | §1 + §2; e.g. Guardian `.badge-*`, `.origin-pill`; Doctor `.badge-*`, `.pill`; Kestrel `Badge`/`StatusPill`/`LabelPills`; MonoFS ci/cd & node pills; LB `.s-badge` |
| Feedback / states | Toast (success/error/info/warning), banner (role=alert), inline notice/error/warning, empty state, loading spinner/skeleton/progress, disabled/busy state, validation messages, copy confirmation | §2 ALT-01..67; every page smoke test should assert no unexpected error/console failures and visible empty/loading transitions |
| Navigation / keyboard | Sidebar nav, breadcrumb, command palette (Ctrl/Cmd+K, `/`, arrows, Enter, Esc), skip link, keyboard run SQL Ctrl/Cmd+Enter, Agent Ctrl/Cmd+E, Guardian palette "/" + Ctrl/Cmd+K, focus-visible rings | §3 shell tables; add keyboard-only journeys |
| Theming / responsive | 5 themes + system, light/dark (Forge/Hub), mobile sidebar drawers + backdrops, horizontal overflow checks, reduced motion | Global theme toggles; viewports 390×844 and desktop; compare tokens/screenshot per theme |
| Auth / identity | SSO redirect for anonymous, agent gate + skip machine identity, role/capability-gated buttons/hints, sign out | Platform suite; Doctor alerts caps; Agent auth; Kestrel principal |

---

## 5. User-journey & E2E scenario catalog

### 5.1 Alert lifecycle journeys (priority)

| Journey ID | Name | Steps (UI) | Assertions / verification |
|---|---|---|---|
| **JRN-ALERT-01** | Create guided alert rule and preview fire | Doctor → `#/alerts/inventory` → `Manage rules` → `New` → set group/name/interval → `Add alert` → Guided builder: choose signal (errors/latency/saturation/availability), metric, filters, threshold/condition, severity, summary → `Preview` | Preview shows “Would fire now” (or “Not firing right now” + series count); invalid state shows error; Save persists group (appears in left list with rule chips and interval) |
| **JRN-ALERT-02** | Create PromQL alert rule, fire, and verify in Alerts UI | `New` group → `Add alert` → `PromQL` toggle → expr `vector(1) > 0` (or known firing metric) → severity critical → `Preview` → `Test` → `Save` → switch to `Alerts` tab | Row appears with alert name/severity/state; filter by critical/firing/sentinel narrows; select row shows detail, timeline, labels/annotations; empty search/filter shows expected empty text |
| **JRN-ALERT-03** | Verify alert appears in Inventory and instances filter | Inventory tab → search alert name / filter engine `Guided`/`PromQL` → `View instances` (when live) | Table row `defined` state, severity/notify/for columns, counters updated; `View instances` switches Alerts tab with clear-filter chip `alert: <name> ×`; clearing restores all rows |
| **JRN-ALERT-04** | Ack / Unack alert from UI | Select firing alert → click `Ack` → verify `ack` chip + timeline `Acked <user>` + button `Unack` → click `Unack` | Strip/notice if error; state returns; flags match |
| **JRN-ALERT-05** | Silence alert and remove silence | Alert detail `Silence` → Scope (instance/rule/service/partition) → duration/comment → `Create silence` → `Silences` tab → verify row → trash delete | Modal closes, notice updates, alert row shows `silenced` chip, Silences table row matches matchers/createdBy/Until, delete removes row; partition-scope permission message when lacking cap |
| **JRN-ALERT-06** | Broadcast subspace alert and resolve | `Subspace` tab → `Broadcast` → Name/Summary/Severity/Audience/Partitions/Dedupe/Expires → `Broadcast` → verify row → `Resolve` | Row visible with severity/audience/source partition/state; resolve updates state/notice; empty state if no alerts |
| **JRN-ALERT-07** | Configure destination + routing and verify | `Routing` tab → `Add destination` → pick preset (PagerDuty/Slack/etc.) → Name/Description/URL/urlEnv/secretEnv/severities → `Save destination` → select Default/Partition destination → `Add route` (Name/Match/Destination) → `Save routing` | Dialog role/aria label; destination card fields and `default`/`partition` tags; save button dirty `*`; notice; invalid drop/without destination shows error strip |
| **JRN-ALERT-08** | Edit source policies | `Sources` tab → edit AWS/GCP policy textarea → Save; edit Guardian delays (Attention/Error/Observability) + checkbox Alert on locked drift → Save | Notice/error strip; values persist after Refresh; capability-disabled Save button state |
| **JRN-ALERT-09** | Delivery log inspection | Seed a failing channel/attempt (via test fixture/API) → `Delivery` tab | Table shows failed status rose, attempts count, error text, Updated timestamp; no-records empty message |
| **JRN-ALERT-10** | Alert → incident lifecycle | Create alert set (`Incidents` → `New alert set`, matchers, severity floor, grouping, receivers, postmortem options) → `Save set` → `Preview` → when alerts fire open incident on Incidents board / detail; Ack, Mitigate (with note, Alerts still firing override), Resolve (resolution summary), Reopen, Add note; Postmortem Analyze → edit draft → Save → Publish → Open published document | Incident card/state classes updated; timeline notes; postmortem published link; active incident visible on Dashboard panel; disabled/busy states respected |
| **JRN-ALERT-11** | Triage alert into Agent | On firing alert row click sparkle or detail `Triage` | Agent chat opens (new session/title) with triage prompt; Agent page shows session and context |
| **JRN-ALERT-12** | Guardian toast/diagnostic alert flow | Guardian: click health badge → Diagnostics modal; click Reconcile → success toast; trigger validation error (scan/generate/register missing field) → error toast; trigger builder problems | Modal opens/closes Esc/backdrop; toast role=status text; problems strip count and click-to-focus; error toast |
| **JRN-ALERT-13** | MonoFS toast + state alerts | Clients → add/remove whitelist (success toast), force invalid input/API error (error toast); Repositories repo action (`check`, `rebalance`) → toast; Indexer rebuild → toast; Ingest invalid source → error toast; Dashboard/Registry/DataCard error/loading states | Toast text/type, X dismiss, auto-dismiss; DataCard loading/error; inline banners |
| **JRN-ALERT-14** | Kestrel banner error + review alert states | Trigger action error (bad API route/stop backend) → top `.banner[role=alert]`; click `button[aria-label=Dismiss]`; inspect review with failing check / changes requested | Banner visible then removed; decision notice; checks status pills; review modal validation error leads to banner |
| **JRN-ALERT-15** | LB Edge notice/flash/modal | Open LB UI with registry-only / no data plane → `#lbNotice`; drain a route → drain modal → Reason/TTL → confirm → `#lbFlash`; restore with native confirm; cause control error → `#lbError` | Modal fields open/close (Esc/backdrop); flash success/critical and auto-hide; notice/error text; route table label Drain/Restore |
| **JRN-ALERT-16** | Forge alert suggestion | Forge → select partition → Alerts tab → `Suggest alerts` → inspect `#alertPreview` → `Write alerts/suggested-health.yaml` | Preview YAML before/after; button enabled only after preview; success toast; write error toast handling |
| **JRN-ALERT-17** | Hub demo/feedback | Hub `/` contact form valid/invalid; copy buttons; showcase/flow/code tabs; `/demo/` reset + guide + simulated actions (hydrate, repo check/rebalance, drain/restore, Nightwatch refresh/reinvestigate/handoff, approvals) | `#contactStatus` live text; `.demo-toast[role=status]` messages; reset toast; tab/panel visibility; no JS errors |

### 5.2 Cross-product user journeys

| Journey ID | Goal | Coverage |
|---|---|---|
| **JRN-NAV-01** | Navigate every Guardian panel/partition tab via sidebar + command palette; verify empty/loading/data states | GRD-01..17, ALT-01..13 |
| **JRN-NAV-02** | Doctor global time/theme/display/command palette and every route smoke + mobile layout | DOC-01..15 + route table |
| **JRN-NAV-03** | MonoFS route-by-route navigation (16 routes), toasts, filters, pagination, search, ingest validation | MFS pages + ALT-52..55 |
| **JRN-NAV-04** | Agent auth gate → landing → new chat → send message/approval/verdict/terminal → settings save → skills validate/test → nightwatch/incidents/sessions | AGT-01..14 + ALT-45..51 |
| **JRN-NAV-05** | Kestrel create project (onboarding) / create issue/review → detail edits (state/type/priority/assignee/labels) → add check → decide approve/request/reject → evidence link + comment → palette search | KES-01..10 + ALT-56..60 |
| **JRN-NAV-06** | LB Edge view switching (Routes/Upstreams/Connections/Failover), filtering, expanded backends, sparkline, drain/restore | LBE + ALT-61..64 |
| **JRN-NAV-07** | Forge tabs: quota save/clear, values JSON preview, create intent/asset/connect, access save, alerts, validate, submit dry/real, status | FRG-01..09 + ALT-14..16 |
| **JRN-NAV-08** | Hub site pages, tabs/filters/copy, theme toggle, mobile menu, 404, demo console tabs/reset/guide | HUB + ALT-65..67 |
| **JRN-NAV-09** | Doctor Classic Query UI tabs dashboard/traces/logs/metrics/topology/events/health with forms, status badges, expandable rows/raw JSON | DQ table |
| **JRN-THEME-01** | Switch every shared app through 5 themes + system/daylight; assert `data-theme`, token changes, no overflow/broken contrast; persist after reload | §1.1 |
| **JRN-EMPTY-01** | Empty/error/loading states on each page (filter to no results, disable backend/route or mock error, slow network) | §2 + page tables |
| **JRN-A11Y-01** | Keyboard-only: skip link, command palette, modal focus/close Esc, tabs arrow/click, focus-visible, labels/aria on inputs/buttons | Every shell |

---

## 6. Selector strategy & automation gaps

**Suggested locator priority:** `role` + accessible name → `aria-label` / `title` /
`placeholder` → stable `id` (Guardian/LB/Forge mostly have ids) → visible text
(buttons/headings) → CSS class. Avoid brittle Tailwind class chains where possible.

**Stable hooks that exist:**
- Guardian: many `#id`s (`#commandTrigger`, `#overviewCreatePartitionButton`,
  `#partitionTabs`, `#diagnosticsModal`, `#toastContainer`, `#builderSave`, `#scan*`,
  `#repo*`, `#pusher*`, `#runbook*`, `#supplyChain*`, `#setModal*`, `#history*`).
- LB Edge: every control has an id (`#lbFilterSearch`, `#lbDrainModal`, etc.).
- Forge: `data-action`, `data-form`, `data-tab`, `#alertPreview`, `#toast`.
- Doctor: `aria-label`s on rule editor inputs; tabs `role=tab`; many buttons have
  titles; however alert modals lack `role=dialog` and some icon-only buttons only
  have `title` or no label (e.g. broadcast/silence close `XCircle` buttons).
- Agent: `aria-label`s on command palette/sidebar controls; many page buttons rely
  on text; chat/terminal internals are canvas/xterm (assert via API/DOM text hooks).
- MonoFS: Tailwind-heavy markup; almost no `aria-label`/ids; prefers visible
  text/placeholders. Toast close button has icon only (add aria-label).
- Kestrel: good semantic ARIA on filters/palette/modals; many icon-only buttons have
  `aria-label` (`Remove label …`, `Add label`, `Copy reference`, `Dismiss`, `Close`).
- Hub: ids for major controls (`#themeToggle`, `#menuBtn`, `#contactForm`,
  `#contactStatus`, `#demoReset`, demo tab `data-target`, etc.).

**Known gaps / candidates for `data-testid` or small fixes:**
1. Guardian toast classes are `toast-<type>` in JS vs `.toast.success/.error` in
   CSS; `info` toast has no dedicated CSS rule.
2. Doctor broadcast & silence modals are plain fixed divs without `role="dialog"`/
   `aria-modal` or `aria-label`; add for reliable a11y tests.
3. Doctor Alerts row action buttons (Ack/Unack/Silence/Triage) and route/delete
   icons rely on text/title; add `aria-label` where icon-only (e.g. remove silence,
   close modal X buttons).
4. MonoFS Vue buttons often only contain icons/emoji + dynamic text; add
   `aria-label`/`data-testid` for table action buttons, toast dismiss, pagination
   and tabs.
5. Doctor SPA uses hash routes; test helpers must normalize `/#/route` vs
   `URL.pathname` checks (existing suites do this; reuse `ctx.open("doctor", route)`).
6. Real-time/streaming areas (Agent terminal/chat stream, Nightwatch live polls,
   Auto-refresh pages) need deterministic waits on visible text/DOM condition rather
   than fixed sleeps; existing `settle`/`waitForFunction` patterns apply.
7. Seeds/fixtures needed for alert firing tests: create rule via UI (guided/PromQL)
   or seed via API; check capabilities (`alerts.rules.write`, `alerts.ack`,
   `alerts.silence`, `alerts.subspace.write`, `alerts.sources.write`,
   `alerts.receivers.write`) before asserting gated controls.
8. Capability/empty states double as permission tests: buttons hidden or disabled
   when identity lacks caps; alerts partition-denied warning offers allowed
   partition quick buttons.

---


---

## 7. Full product-domain coverage (deployments, injection, SLOs, and every other domain)

The matrices above cover element *types* and alert *styles*. This section is the
domain index: every product capability that must have element + user-journey
coverage, not only alerts. Existing element IDs in §3 remain valid; this adds
missing detail and domain-scoped journeys (`JRN-DEP-*`, `JRN-INJ-*`, `JRN-SLO-*`,
`JRN-ONC-*`, `JRN-INC-*`, `JRN-TEL-*`, `JRN-DASH-*`, `JRN-SEC-*`, `JRN-COL-*`,
`JRN-AGT-*`, `JRN-MFS-*`, `JRN-LBE-*`, `JRN-ATL-*`, `JRN-FRG-*`, `JRN-HUB-*`).

### 7.1 Domain → UI surface / element / journey matrix

| Domain | UI surfaces & key elements | Related IDs / pages | Required journeys |
|---|---|---|---|
| **Deployments, rollouts, reconcile** | Guardian Rollouts tab, History tab, sidebar **Reconcile now**, Builder Save/Discard/Auto-layout; Forge Submit/Status tabs; MonoFS Pipelines Run, CI/CD controls, Repositories check/rebalance, Ingest→Repositories flow; Doctor Fleet partition health; Agent ApprovalCard (`Approve & run` / `Reject`) & proposal handoff; Atlas placement plan/drain/freeze/simulate; Kestrel review decision/approval | GRD-09/12/17, DOC `/fleet`, `FRG-07..09`, `MFS /pipelines`, `/cicd`, `/repositories`, `AGT-06`, `ATL`, `KES-07` | `JRN-DEP-01..08` |
| **Injection / ingestion / authoring** | MonoFS Ingest form + DirBrowser folder picker + upload/file modes; MonoFS whitelist; Guardian Scan & import, Adopt/Unmanaged associate, Connections repos/pushers/bindings/ingest; Builder add intent/assets/connect/save bundle; Forge create partition/intent/asset/probe/secret/values/access/quota; Agent chat/tool approvals & workspace proposals; API-only injection endpoints (`/api/guardian/inject`, `/api/ingest*`, `/v1/...` ingest) have no GUI control — verified via API + resulting UI | GRD-01/10/11/12/15/17, DOC `/partition/:name/assets`, `/alerts`? no; `MFS /ingest`, `MFS /clients`, `FRG-01..09`, `AGT-06`, `FRG-10` | `JRN-INJ-01..07` |
| **SLOs / error budgets** | Doctor `/#/slos` (SLOs + Suggestions tabs, partition picker, Objectives table, Quick define form, suggestion cards Use/Dismiss), `/#/slos/:id` (status badge, range 24h/7d/28d, Edit objective modal, SLI/Budget/Burn/Last evaluated cards, availability + failed-checks charts, overlapping incidents timeline) | `DOC SLOs`, `DOC SLODetail`, `SLOObjectiveModal` (§3.3); `SLO` API §4.3 | `JRN-SLO-01..06` |
| **On-call / escalation** | Doctor `/#/oncall`: partition select, Refresh, Import form (PagerDuty/GoAlert/FCB, base URL, token, Preview only), New schedule/override/policy inline forms, schedules/overrides/escalations lists; Kestrel on-call card + Sync; Agent/Nightwatch shifts | `DOC OnCall`, `KES-02`, `AGT-07/09`; API-ONC-* | `JRN-ONC-01..04` |
| **Incidents / postmortems** | Doctor `/#/incidents` (tabs incidents/alert sets/policy, stat buttons, matcher rows, set editor, Preview/Save/Delete, policy form), `/#/incidents/:id` (Ack/Unack, Mitigate+override, Resolve, Reopen, note, Postmortem tabs Analyze/Publish/Save/Open doc), Dashboard ActiveIncidentsPanel, SLO detail overlapping incidents | §3.3/§2 ALT-39/40, §5 JRN-ALERT-10; API-INC-* | `JRN-INC-01..04` |
| **Telemetry & observability** | Doctor Dashboards/Triage, Services, Logs, Traces, Metrics, SQL, Profiles, Errors, Backups, RUM, Quota, Cache, Federation, Probes, Atlas, Fleet, partition assets/legacy explorer; Doctor Classic Query UI 7 tabs; MonoFS Dashboard, MetaStores, Clients, Performance, Replication, Search, Indexer, Fetchers, Span engine, Dependencies, Repositories | §3.3, §3.4, §3.6, §7.3/7.4 | `JRN-TEL-01..08` |
| **Dashboards & visualization** | Doctor Dashboards list/cards/actions (New, Import, Export JSON/YAML, Show/Hide hidden, Clone, Download, Delete), dashboard view (edit mode, Add widget, Edit widget, Remove widget, Save/Cancel), ImportExportModal, WidgetEditorModal (types `timeseries|stat|toplist|gauge|table|logs|traces|topology|markdown`, datasources `prometheus|tempo|loki|native_logs|native_traces`), chart expand modal, series legend/details, saved graphs/legacy explorer promote/import/export | §3.3 DOC dashboards; §2 ALT-44 | `JRN-DASH-01..04` |
| **Fleet, partitions, topology, sets, flags** | Guardian Overview/Sets/Topology/Rollouts/Flags/History/partitions tiles; Doctor Fleet & Partition pages; Atlas capacity page; MonoFS topology/replication; Topology graphs & node detail panels | §3.1, §3.3 | `JRN-DEP-01..04`, `JRN-TEL-01` |
| **Registry, traffic, LB, runbooks, supply chain** | Guardian Connections, Traffic, Runbooks, Supply chain, Adopt; LB Edge routes/upstreams/connections/failover/drain modal; Runbooks library/run form/approval queue/recent runs; Supply chain lookup/waivers/policy; display profiles | §3.1, §3.8, §2 ALT-61..64; API §2 | `JRN-SEC-01..03`, `JRN-LBE-01..03` |
| **Auth, settings, themes, roles** | SSO login walls, user menus/sign out, Agent Settings (LLM/Steve/harness/workspace/Gemini/OpenCode/OIDC), Kestrel principal/project members, Guardian display/theme, shared theme pickers, capability-gated controls | §1, §3.5 AGT-11, §3.7 KES-06 | `JRN-THEME-01`, `JRN-A11Y-01` |
| **Collaboration (Kestrel)** | Projects/onboarding, Inbox/Track/Review, issue/review detail, comments, evidence links, checks, votes/decisions, labels/assignee/state/priority, event feed, command palette | §3.7 | `JRN-COL-01..04` |
| **Agent workspace** | Landing, Dashboard, Chat (messages, code blocks, approvals, verdicts, context rail, terminal, triage deep links), Nightwatch, Incidents, Sessions, Skills (presets, AI generate, form, raw YAML, validate, test sandbox, save/delete), Settings, Embed `/embed/ask`, AgentAvatar video modal | §3.5 | `JRN-AGT-01..05` |
| **MonoFS operator console** | All 16 routes: Dashboard, CI/CD, Pipelines, Bazel, MetaStores, Clients, Performance, Replication, Repositories, Ingest, Search, Indexer, Fetchers, Span engine, Dependencies, Registry; DirBrowser/PipelineHelp/ToastContainer/CommandPalette/AskDrawer | §3.6 | `JRN-MFS-01..06` |
| **Forge workbench** | Tabs Overview, Partition, Assets, Access, Alerts, Validate, Submit, Status; partition selector + New partition; quota/values JSON; create intent/asset/connect/probe/secret; submit dry-run/real confirm; proposal table | §3.2 | `JRN-FRG-01..05` |
| **LB Edge / Atlas** | LB Edge 4 views + drain/restore/modal; Doctor Atlas page (freeze/unfreeze, TTL, pools Drain/Restore, workloads Explain/Decision, simulate, key CRUD, decisions table); Atlas gateway only API-visible (no UI) | §3.3 Atlas page, §3.8; API §9 | `JRN-LBE-01..03`, `JRN-ATL-01..04` |
| **Hub** | Marketing site pages, tabs/filters/copy/theme/mobile menu/contact form/404, `/demo/` console with demo tabs, reset/guide, embedded doctors/guardian/monofs/grafana/lb-edge/agent simulations and toasts | §3.9 | `JRN-HUB-01..03` |

### 7.2 Deployment & rollout element detail (Guardian + Forge + MonoFS + Agent/Atlas)

**Guardian Rollouts (`#rolloutsPanel`) — read-only observability today (no
approve/abort/pause/resume buttons in UI; those exist only in API §2.2):**
- Panel header + `#refreshRolloutsButton`; legend: status dots for Current
  (`status-dot-healthy`), Error (`failing`), Degraded (`attention`), New intent
  (`pending`), Self-heal (violet `#A78BFA`), Rollback (`attention`), Superseded
  (`neutral`).
- `#rolloutsTimeline` renders:
  - **Configured rollout policy** section (`.rollout-config-section`, pill count):
    `.rollout-config-card` per intent/asset with strategy badge
    `.rollout-badge-canary|bluegreen|rolling`, deployment pill, analysis policy
    (`onMissingData`, `insufficientSamplesAction`, Gate hold config), SLO gate
    policy (`rollout-gate-config`) and stage rail (`.rollout-step-rail .rollout-step`
    weights/pause/manual approval), health-query block (`.rollout-query-row` with
    name/thresholds/expression, empty text “No health queries configured —
    analysis passes immediately.”).
  - **Automatic rollouts** (`.rollout-exec-section`): execution cards
    `.rollout-exec-card` with phase badge (`.rollout-phase-badge` paused/rollback/
    failed/completed/progressing/rolling/baking/switching), revision from→to,
    reason, gate decision box (`.rollout-gate-box.rollout-gate-proceed|pause|hold|abort`,
    mode observe/enforced, warnings, SLO id, message, `<details class="rollout-gate-history">`
    gate history rows), health queries.
  - **Archived rollout timeline** (`.rollout-history-section`): time axis with
    NOW line/ticks, per-intent lanes/segments, event stream rows
    `.rollout-event-row` with dot/label/time/rev/target/assets, expandable asset
    details button `[data-rollout-toggle]` (`Show N assets` / `Hide assets`),
    asset change badges (`.rollout-event-assets-detail`).
- States: loading `Loading rollouts…`, errors in `rolloutsError`, empty
  “No rollout configuration or archived rollouts were found…” / “Select a
  partition to inspect rollouts.”

**Guardian History (`#historyPanel`):**
- Filters `#historyLimit`, `#historySince`/`#historyUntil`, Apply/Reset,
  `#historyFilter`, `#historyGroupToggle` “Group by type”.
- `#deploymentTimeline`: `.timeline-stack` deployment cards (intent, revision,
  target, asset list, timestamp/summary) or empty “No deployment entries match the
  current filter.”
- `#eventTimeline`: grouped/ungrouped event timeline cards; empty “No events
  match the current filter.”

**Guardian deploy controls:** sidebar `#reconcileButton` (calls reconcile +
toast); Builder `#builderSave` (PUT bundle, success toast `Saved N intents…`),
`#builderDiscard`, `#builderAutoLayout`, `#builderRestoreDraft`, `#builderSaveTemplate`,
`#builderDeleteIntent`, `#builderDuplicateAsset`; `#builderStatusText` and
`#builderDirtyBadge` “Unsaved changes”; validation Problems strip blocks save.

**Forge deployment proposal:** Validate (diagnostics), Submit form
(`Commit message`, `Pull request title`, `Pull request body`, checkbox “submit the
whole partition instead of changed files”, **Dry run** / **Submit PR/MR** with
`window.confirm("Open a real PR/MR through MonoFS?")`), result panel (partition,
status, dry-run marker, operations table, PR URL link, job id), Status tab
(Proposals table Partition/Job/Branch/PR/Submitted, open link, empty state).

**MonoFS deploy/CI:** Pipelines `Run`/`Starting…`, workers/config cards; CI/CD
feature controls show `enabled`/`disabled` + enable/disable flags; Repositories
`Rebalance`, repo check actions, watcher status; Bazel migration queue; Agent
`ApprovalCard` shows tool labels (`Guardian reconcile partition`, `Guardian
deploy partition`, `Apply staged workspace changes`, `Commit workspace changes`,
`Push workspace commits`), rationale, args JSON, optional diff, `Approve & run` /
`Reject`; Atlas page placement/simulation/drain/freeze; Kestrel review Approve/
Request changes/Reject + checks.

### 7.3 Injection / ingestion / authoring element detail

- **MonoFS Ingest (`/ingest`)**: `Source Type*` select (`Git Repository`,
  `Local Directory`, disabled `S3 Bucket (Coming Soon)`); Local Source mode buttons
  `Upload from this computer` / `Path on router host`; dynamic source input
  (file folder picker `<input type=file webkitdirectory>` or path/URL input) +
  helper text; `Branch` input (`main`); `<details><summary>⚙️ Advanced Options</summary>`
  with `Source ID (optional)` and `Storage Backend` select (`Git (Lazy Fetch)`,
  `Blob (Packager Archive)`, disabled S3/Local); submit button with spinner
  (`Ingesting…`/`Ingest Repository`); Result card (`success` emerald vs `error`
  rose + message); About Ingestion card. `DirBrowser.vue` modal: Up button, crumbs,
  loading/error/empty “Empty directory”, directory rows, `Select "<path>"`.
- **MonoFS Clients whitelist**: `Ingestion Whitelist` enable toggle button,
  `Client ID to whitelist...` input, `Add`, per-row `Remove` (affects `/api/ingest`
  whitelist).
- **MonoFS Repositories/Indexer/Fetchers**: repo cards, action buttons, watcher
  statuses, rebuilds, storage objects/observability.
- **Guardian Registry/Connections (`#registryPanel`)**: Register agent/pusher
  form, registered agents list, Register repo form (source type git/MonoFS, branch,
  assembly subdir, partition picker checkboxes), registered repos list with
  bind/ingest/notify/remove actions, `#repoAssignPanel` bind partitions.
- **Guardian Scan & import (`#scanPanel`)**: pusher select, regions, include/exclude
  types, Full inventory checkbox, Start scan; scans list `.btn-ghost[data-scan-select]`;
  scan detail summary pills (Regions/Buckets/EFS/Params/Secrets/Services/LBs/Stacks/
  Inventory/Managed/Errors), managed list, unmapped/inventory `<details>` trees,
  errors list; build bundle: stack select all/clear/checkboxes, partition name,
  grouping select (by CloudFormation stack / one per resource), Generate bundle,
  intent checkboxes, Manifest preview `<details>`, **Save & reconcile** / **Save only**.
- **Guardian Adopt/Unmanaged (`#unmanagedPanel`)**: Refresh, Scan account,
  stacks table with `Associate repo` button (`[data-unmanaged-associate]`).
- **Guardian Builder (`#builderPanel`)**: palette search, palette asset-type
  buttons `[data-asset-type]` (drag/click, unsupported badge), template list,
  `+ New intent` lane, canvas node/socket wiring, inspector fields per asset type,
  partition/bundle save; tutorial modal.
- **Forge authoring (`forge ui`)**: New partition (`+ New partition`), Partition
  config/quota profiles/values overrides, Assets create intent/asset/connect/secret/
  probe and override forms, Access YAML, Validate, Submit, Status — see §3.2.
- **API-only injection surfaces** (verify via API §6/§2 and then inspect resulting
  UI): `POST /api/ingest`, `POST /api/ingest/file`, `POST /api/guardian/inject`,
  `GET /api/guardian/partitions`, and Doctor ingestion `POST /v1/{traces,logs,metrics}`.
- **Workspace/agent authoring**: Agent Chat turns with `ApprovalCard` gating
  `workspace_apply_draft|workspace_commit|workspace_push`; Skills editor creating
  subagents/personas; Embedded Ask drawer (`/embed/ask`) opened from Doctor/Guardian/
  MonoFS; Nightwatch→Steve proposal/improvement handoff.

### 7.4 SLO element detail (Doctor)

- **SLOs page (`/#/slos`)**: header “SLOs” + subtitle; Partition select (or fallback
  text input while catalog loads) + Refresh; `Tabs ariaLabel="SLO views"` with
  **SLOs** and **Suggestions**; `.dash-error` / `.slo-notice` strips.
  - **Objectives list**: section head “Objectives” + `N defined`; table head
    Name | Target | SLI | Budget | Burn | State | actions; `.slo-table__row--clickable`
    (`role=button`, tabIndex=0, Enter/Space opens detail), fields
    `objective% / window`, SLI %, budget remaining %, `burnFast x / burnSlow x`,
    `.slo-state--ok|warn|err|muted` for `healthy|slow_burn|fast_burn|exhausted|no_data|pending`;
    actions Edit objective (aria-label `Edit objective for <name>`), Delete SLO
    (aria-label `Delete <name>`, immediate delete + notice `Deleted <id>`).
  - **Quick define form**: Component/service input (`payments.app`), SLI source
    select (`probe_availability`, `http_errors`, `http_latency`), conditional Probe
    input (`auto or probe name`) or Latency threshold (`500ms`), Objective % number
    (min 50, max 99.999, step 0.001), Window select (7/28/30 days = 168h/672h/720h),
    Name optional, Notify receivers optional (comma separated), Create SLO button
    (`Creating…`, disabled while creating/no partition), hint “Fast burn 1h /
    14.4x · slow burn 6h / 6x. Empty receivers use the partition default.”
  - **Suggestions tab**: section “Suggested SLOs” + `N candidates`; cards with
    state chip `auto-create` (ok) or `suggested` (warn), service h4, reason, `Use`
    (switches to SLOs tab and pre-fills Quick define) and `Dismiss`; empty “No
    suggestions yet…”
- **SLO detail (`/#/slos/:id?tenant=&partition=`)**: Back to SLOs link; title +
  state badge; subtitle partition · service · target/window; range buttons
  `24h` / `7d` / `28d` (`.slo-range`); `Edit objective` (opens modal), Refresh;
  cards Current SLI, Budget remaining (partial/rolling), Burn rate (fast/slow),
  Last evaluated (error or state); availability EChart (aria-label “SLO
  availability over time”), failed checks per bucket EChart, incidents in range
  timeline with links to incident detail, `related` badge, empty states.
- **SLOObjectiveModal**: backdrop + `.modal.slo-edit-modal[role=dialog][aria-modal=true]`;
  header + close title `Close (Esc)`; subject; form Objective % (number, autoFocus),
  Window spec input (placeholder `28d or 672h`), error block, Cancel / Save
  (`slo-edit-btn--primary`, disabled while saving).

### 7.5 Telemetry & observability element detail (beyond alerts)

- **Doctor logs**: 3-pane layout, query form/help, facet sidebar `<details>` include
  `+`/exclude `−`, severity pills, expandable log rows, service filter, Download,
  Live, copy view link, trace links.
- **Doctor traces**: filters partition/intent/asset, Run, trace list pagination
  (cursor), `Open trace`, direct trace ID, trace detail waterfall/spans/tags,
  correlated logs, help modal, copy ID, Logs-for-trace.
- **Doctor metrics**: source/partition/intent/asset selects, metric browser/filter,
  known useful metrics, PromQL form (Range/Instant, step, timeout, advanced),
  label filter chips, chart/legend/series details/expand modal, rejected metrics,
  request details.
- **Doctor SQL**: dataset tabs logs/metrics/traces, range/limit selects, textarea,
  `⌘/Ctrl+Enter`, results node tabs/tables/failed/truncated chips.
- **Doctor Services / Errors / Profiles / RUM / Backups / Quota / Cache /
  Federation / Probes / Partition Assets / Legacy Telemetry** as detailed in §3.3.
- **Doctor Classic Query UI**: Dashboard (score/rec/gauge events/health table),
  Traces, Logs (severity filters/histogram/expand), Metrics/Topology/Events/Health
  forms + raw JSON.
- **MonoFS observability pages**: Dashboard cards, MetaStores, Performance,
  Replication, Fetchers observability, Search indexer/stats, Span engine, Dependencies.

### 7.6 Element details added for other domains

- **On-call (Doctor)**: `/#/oncall` forms and lists (see §3.3); Import provider
  select PagerDuty/GoAlert/FCB; Preview only checkbox; schedule editor fields
  `id,name,timezone,rotations JSON`; override fields `schedule,user,from,to,reason`
  with `datetime-local`; escalation JSON textarea; save/cancel.
- **Dashboards (Doctor)**: Dashboard card actions and hidden toggles; dashboard view
  edit mode; widget types/datasources as listed; table/topology/log/trace/gauge widget
  internal states (`.dash-widget__error`, `.dash-empty`); legacy partition telemetry
  explorer (state editor, graph builder, saved graphs/dashboards, import/export,
  promote).
- **Kestrel collaboration detail**: Evidence attach link form (kind select, label,
  reference), Activity comment composer + event dots, Checks add form, Votes,
  Decision rationale + Approve/Request changes/Reject, project/personnel/member
  management API-only (members list/add/remove have no dedicated UI yet).
- **Agent detail**: SkillBuilderDrawer close; Terminal xterm canvas (not
  DOM-addressable — assert via backend chat/WS or surrounding UI); ApprovalCard tool
  labels; VerdictCard tabs and deep links; Nightwatch evidence/improvement cards;
  Settings secrets masked inputs and reset harness button.
- **Atlas page detail**: Freeze partition input + Freeze/Unfreeze, Refresh, Drain
  TTL input, Pool table columns + Drain/Restore, Explain/Decision/epoch controls,
  simulation form fields + result PlanDetail, API key form fields + table + Revoke,
  decision history table (grouped counts/tooltip).
- **LB Edge detail**: drain modal datalist TTL options (`1h`, `6h`, `24h`, `168h`,
  `0`), toast/flash/notice/error, backend-level drain buttons with disabled tooltip.

### 7.7 Domain user-journey catalog

| Journey ID | Domain | Steps / verification |
|---|---|---|
| **JRN-DEP-01** | Guardian reconcile & rollout inspect | Select partition → Overview hero/health; click `Reconcile now` → success toast; Rollouts tab → verify strategy cards (policy fields/health queries/SLO gate/stages), automatic rollout execution cards, archived timeline expand assets, Refresh; History tab → filter/group deployments/events, Apply/Reset date range |
| **JRN-DEP-02** | Guardian builder save/edit | New partition → add lane/intent → drag assets → configure inspector fields → connect assets/volumes/configs → resolve Problems → Save → success toast/bundle reload; Discard/Restore draft; Auto-layout; Save as template; Delete asset/intent confirm |
| **JRN-DEP-03** | Forge proposal | Select partition → Validate diagnostics → Submit Dry run → verify result ops table/status; Submit PR/MR → confirm dialog → result PR link/job id; Status tab lists proposal; API/UI verify branch/PR link |
| **JRN-DEP-04** | MonoFS pipelines/CI/CD | Pipelines list/configs → Run → Starting/state badge/run count; CI/CD feature cards enabled/disabled hints; Repositories Rebalance/check + toast; Indexer rebuild; Bazel migration queue |
| **JRN-DEP-05** | Atlas capacity operations | Freeze (scope) → Unfreeze; Drain pool with TTL → Restore; Run simulation (fail pools/replicas/freeze) → PlanDetail; Create virtual key → table row → Revoke; Decision epoch lookup → Explain/Decision plan detail; verify errors/notices |
| **JRN-DEP-06** | Agent/deployment approvals | Chat turn triggers ApprovalCard (reconcile/deploy/workspace actions) → Approve & run vs Reject → WS completes; Nightwatch incident → improvement → Ask Steve proposal session → approval/handoff state |
| **JRN-INJ-01** | MonoFS Ingest Git/upload/path | Ingest `/ingest` → select Source Type; Git URL + Branch; Advanced source ID/backend; submit → success toast + result card; verify Repositories shows repository/Ingesting Now; error paths (missing source, no folder selected, invalid path, non-whitelisted client) |
| **JRN-INJ-02** | MonoFS path browser & whitelist | Local Directory → Path on router host → DirBrowser: Up, crumbs, enter dirs, Select `<path>`; Clients → whitelist add/remove/toggle → toasts + rows |
| **JRN-INJ-03** | Guardian AWS scan/import injection | Adopt → Scan & import → select pusher/regions/types/full inventory → Start scan → toast → scan list Inspect/View → summary pills/details/errors → select stacks/grouping → Generate bundle → intent checkboxes/preview → Save only vs Save & reconcile → partition/events updated |
| **JRN-INJ-04** | Guardian Adopt/unmanaged | Adopt → Unmanaged stacks → Refresh → associate repo on stack → toast/MR branch/link → verify partition/unmanaged state |
| **JRN-INJ-05** | Guardian Connections registration | Register pusher (fields → toast) → list/detail; Register repo (source type/branch/subdir/partition bindings) → list; bind partitions panel save; ingest → toast/intents; delete permissions/errors |
| **JRN-INJ-06** | Forge authoring injection | Create partition → create intent → add asset types (Compute/Secret/etc. key fields) → connect dependency → add probe → secret ref → values override JSON preview/save → access YAML save → validate |
| **JRN-INJ-07** | API-only injection verify | API seed via MonoFS `/api/ingest`, `/api/ingest/file`, `/api/guardian/inject`, Doctor `/v1/{logs,metrics,traces}` → reload UI pages (Repositories/Logs/Metrics/Traces/Dashboard) to verify ingested items appear; negative 400/403/404 |
| **JRN-SLO-01** | Create SLO (probe & RED) | Doctor SLOs → choose partition → Quick define component/service, SLI source probe_availability/http_errors/http_latency, conditional probe/latency threshold, objective %, window, name, notify → Create SLO → row appears with target/SLI/budget/burn/state; notice/error |
| **JRN-SLO-02** | Suggestions flow | Suggestions tab → candidate cards show auto-create/suggested, reason → Use prefills form and switches tab → create; Dismiss removes candidate + reload empty state |
| **JRN-SLO-03** | Edit objective modal | Row/Detail `Edit objective` → dialog role, objective/window inputs, Esc/Cancel close, Save updates row/detail + notice `Updated <id> to ...%`, error state when invalid |
| **JRN-SLO-04** | SLO detail charts & incidents | Open SLO detail → verify status badge, cards, range switches 24h/7d/28d, availability/failed-check charts, bucket counts/step, overlapping incidents list links to incident detail, empty states |
| **JRN-SLO-05** | SLO delete & permissions | Delete SLO icon → removed row + `Deleted <id>` notice; API negative capability/404; partition picker no-access |
| **JRN-SLO-06** | SLO API contract | `GET/POST/PUT/DELETE /v1/slos*`, `GET /series` bounds (≤90d, step ≥30s), suggestions/dismiss, forbidden write role; assert UI reflects API state |
| **JRN-ONC-01** | On-call schedule lifecycle | Doctor On-call → New schedule (id/name/timezone/rotations JSON) → Save → list/refresh; invalid JSON error; Create override (schedule/user/from/to/reason) → list; create escalation policy JSON → list |
| **JRN-ONC-02** | On-call import | Import → provider PagerDuty/GoAlert/FCB, base URL, token, Preview only → submit → preview/import result list; error paths (missing URL/disabled provider) |
| **JRN-ONC-03** | Kestrel current on-call | Kestrel sidebar on-call card → Sync button (Syncing…/sync note) → issues reassigned; error provider state |
| **JRN-ONC-04** | On-call resolve API | `GET /v1/oncall/resolve` + schedules/overrides/escalations CRUD; assert UI lists and error envelopes |
| **JRN-INC-01** | Incident alert set CRUD | Incidents → alert sets tab → New set → matcher add/remove, name/description/severityFloor/groupBy/respect toggles/receivers/update interval/postmortem options → Preview → Save/Delete confirm; policy tab fields save |
| **JRN-INC-02** | Incident lifecycle | Incident card/detail → Ack/Unack, Mitigate note + alert override (409 error path), Resolve summary, Reopen, Add timeline note; tabs Postmortem/Alerts/Timeline; state classes/timeline |
| **JRN-INC-03** | Postmortem AI flow | Detail Postmortem → Analyze → draft textarea edit → Save → Publish → Open published document link; error/disabled states |
| **JRN-INC-04** | Dashboard active incidents | Dashboard ActiveIncidentsPanel → count chip, links to detail, empty/error states |
| **JRN-TEL-01** | Logs query & facets | Filter partition/intent/asset/service/log group/severity; query form Run/Clear/help; Live toggle; Download; copy view link; facet include/exclude chips; row expand + View trace + Copy trace ID; empty/error states |
| **JRN-TEL-02** | Traces explore | Filters + Run; direct trace ID open; pagination Prev/Next; trace detail waterfall/spans/tags/logs, back, copy ID, Logs for trace, help modal |
| **JRN-TEL-03** | Metrics PromQL | Browse known metrics/select metric; enter PromQL; range/instant; step/timeout; Run; legend toggle/series details/expand chart; label filter chips/clear; rejected metrics/request details; error/retry |
| **JRN-TEL-04** | SQL console | Switch dataset tabs, range/limit, run valid SELECT (Ctrl/Cmd+Enter), node tabs, results table/chips; invalid query error; truncated/restricted states |
| **JRN-TEL-05** | Services APM | Search/filter/Show assets; service detail RED, Logs/Traces/Metrics links, probes, recent traces/logs empty states |
| **JRN-TEL-06** | Errors/Profiles/RUM/Backups | Errors list/detail action statuses; Profiles filters/flamegraph/diff/raw pprof; RUM tables; Backups tables |
| **JRN-TEL-07** | Quota/Cache/Federation/Probes | Quota filters/collapse/bars; Cache tenant filter/tables; Federation filters/banners/pager/detail; Probes filters/stats/row actions/links |
| **JRN-TEL-08** | Doctor Classic Query UI | 7 tabs forms/metrics range/topology/events/health, raw JSON details, error/loading states |
| **JRN-DASH-01** | Dashboard list actions | Search/Show hidden/Export JSON/YAML/Import/New; card clone/download/hide/delete; New dashboard form validation/create; hidden cards toggle |
| **JRN-DASH-02** | Widget editor CRUD | Open dashboard → Edit → Add widget (test each kind/datasource, query, grid X/Y/W/H, display, unit) → Save/Cancel; edit/remove widget; discard local changes |
| **JRN-DASH-03** | Import/export | Import modal paste JSON/YAML + file upload → error handling; Export JSON/YAML downloads; clone preset; `If-Match` conflict handling via UI/API |
| **JRN-DASH-04** | Legacy partition telemetry | Partition telemetry: helper upload, state editor load/apply/copy link, custom query/run, add/save graph, save/export/import dashboards, saved/adhoc graph actions |
| **JRN-SEC-01** | Supply chain | Lookup tenant/repo/digest → attestation result/error; waivers list/form add (cve/expires/approver/reason) → validation/error; policy summary display |
| **JRN-SEC-02** | Runbooks | Search/list runbook; choose runbook form/hints/steps; Run with parameters → queued toast/run state; Approve/Deny/Cancel; recent runs table; error/empty |
| **JRN-SEC-03** | Registry/traffic/flags | Traffic filters/provider/source/search + drain/restore action toast; Feature flags list/badges/rollout %/metadata/empty reason; display profiles select; connections CRUD |
| **JRN-COL-01** | Kestrel onboarding/projects | No-project onboarding create project validation; project switch; New project modal; member API contract |
| **JRN-COL-02** | Kestrel issues | Track filters/search/segmented state, New issue modal validation; detail edits state/type/priority/assignee/labels; evidence link add; comment; activity/events |
| **JRN-COL-03** | Kestrel reviews | Review board kind/risk/search; New review; detail rationale + Approve/Request changes/Reject outcomes; add check status/detail; votes; subject banner; evidence/comment |
| **JRN-COL-04** | Kestrel palette/inbox | Command palette Ctrl+K/`/`, filter/arrow/Enter/Esc, project switch, create actions; Inbox all-clear/assigned/review queue/activity; empty states |
| **JRN-AGT-01** | Agent auth/landing | Anonymous AuthGate sign-in/skip machine identity/error; landing Start a session/recent sessions; ShiftHandover cards/actions; NightwatchBanner navigation |
| **JRN-AGT-02** | Agent chat & approvals | New chat, send message streaming tokens/done, persona switch, copy/code block/details, verdict card tabs/deep links/next actions, approval approve/reject, terminal view/Ctrl+E, triage deep link, error role=alert |
| **JRN-AGT-03** | Agent sessions/sidebar | Rename (double-click/button/Enter/blur/Escape), delete, switch, New Chat, hide sidebar, empty state persistence |
| **JRN-AGT-04** | Agent Skills | Presets load into editor; AI generate; raw YAML/Builder toggle; validate errors/warnings/valid; save/delete readonly checks; test sandbox result/error |
| **JRN-AGT-05** | Agent Settings | Change select/inputs/checkboxes/textareas/secrets, Save (Saving→Saved), model refresh, reset harness confirm/state, SSO device flow start/poll/error/sign out |
| **JRN-MFS-01** | MonoFS dashboard/cluster | Dashboard cards/errors/sync jobs; MetaStores node health/failovers; Replication failovers/health/distribution; read-only refresh |
| **JRN-MFS-02** | MonoFS clients/whitelist | Tabs Clients/Guardian/Whitelist; add/remove/toggle whitelist toasts/error; client tables |
| **JRN-MFS-03** | MonoFS performance/pprof | Top clients tables; pprof advanced checkbox/duration/collect action; predictor section |
| **JRN-MFS-04** | MonoFS repositories/bazel | Repo filter/actions check/rebalance → toasts; detail panel/dependencies/close; Bazel adoption progress/repos/migration queue/state reference/empty |
| **JRN-MFS-05** | MonoFS search/indexer/fetchers | Search query/repo/file pattern/case/regex → results/pagination/file viewer close; Indexer failed repos/rebuild all/single actions/toasts; Fetchers tables/toggles/search/pagination/refresh |
| **JRN-MFS-06** | MonoFS registry/span/dependencies | Registry search/clear/pagination/repo accordion/tags/stale errors; Span engine tables/refresh; Dependencies overview/distribution; PipelineHelp drawer close |
| **JRN-FRG-01** | Forge overview/config | Partition select + New partition; Overview cards/diagnostics; Partition quota profile/enforcement/preview/debug/save/clear; values preview/save/clear/example |
| **JRN-FRG-02** | Forge assets/access | Create intent; add asset by type/dynamic properties; connect dependsOn; secret/probe/values; save access.yaml validation |
| **JRN-FRG-03** | Forge validate/submit/status | Validate diagnostics; Submit dry/real confirm/results/ops table/PR link; Status proposals table/open/empty |
| **JRN-FRG-04** | Forge alerts | Suggest alerts preview; write suggested-health with conflict/overwrite error + toast |
| **JRN-FRG-05** | Forge auth/theme | Missing/wrong token 401 UI error; theme menu system/light/dark aria-checked; cross-origin/error paths |
| **JRN-LBE-01** | LB Edge views/filters | Routes/Upstreams/Connections/Failover nav + mobile toggle; filters search/account/health; expanded backends; sparkline; empty/error/notice states; token bar/SSO |
| **JRN-LBE-02** | LB Edge drain/restore | Drain modal reason/TTL datalist, Cancel/Esc/backdrop, confirm drain → flash/table label; restore confirm → flash/route restored; clear persisted drain; 503 no data plane |
| **JRN-ATL-01** | Atlas pools/freeze | Freeze global/partition, Unfreeze; Drain TTL + Drain/Restore; notices/errors/state pills |
| **JRN-ATL-02** | Atlas plan/simulate/keys | Workloads Explain/Decision with epoch; simulation form (fail pools/replicas/freeze) → result PlanDetail; create virtual key → list/revoke; decisions table grouping |
| **JRN-ATL-03** | Atlas API/gateway contract | API-ATL-* scope/CAS/errors; gateway `/healthz` + virtual-key limits/errors/SSE |
| **JRN-HUB-01** | Hub site interactions | Theme toggle/mobile menu; showcase tabs/flow steps/code tabs/copy buttons; systems filters; page nav; 404 CTA |
| **JRN-HUB-02** | Hub contact form | Valid submit (after >1500ms) → status message; invalid fields/too fast/honeypot → error status; copy email; fallback behavior |
| **JRN-HUB-03** | Hub demo console | Demo tabs doctor/guardian/monofs/grafana/lb-edge/agent; reset/guide overlay/full link/new-tab link; simulated actions (monofs views/files/filter/actions/hydrate), grafana filters/drawer, lb-edge/lb drain, toasts; no runtime errors |

---

## 8. Source map (files scanned)

- Shared design: `design/tokens.css`, `design/ui.css`, `design/ui-kit.html`, `design/tokens.json`
- Guardian: `guardian/internal/ui/templates/index.html`, `guardian/internal/ui/static-src/{main.ts,builder.ts,registry.ts,runbooks.ts,scan.ts,sets.ts,supplychain.ts,traffic.ts,unmanaged.ts,utils.ts,main.css,design/*}`; `guardian/internal/ui/static/`
- Forge: `guardian/internal/forge/ui/static/{index.html,app.js,app.css}`
- Doctor SPA: `doctor/frontend/src/{App.tsx,index.css,pages/*.tsx,components/**/*.tsx,components/**/*.css,design/*}`
- Doctor Classic Query UI: `doctor/internal/query/ui/index.html`
- Agent: `agent/frontend/src/{App.tsx,index.css,pages/*.tsx,components/**/*.tsx,design/*}`
- MonoFS Router UI: `monofs/internal/router/ui/src/{router/index.ts,pages/*.vue,components/*.vue,stores/app.ts,style.css,design/*}`
- Kestrel: `kestrel/web/src/{App.tsx,Activity.tsx,CommandPalette.tsx,CreateModals.tsx,Evidence.tsx,IssueDetail.tsx,ReviewDetail.tsx,components.tsx,styles.css}`
- LB Edge: `lb/pkg/registry/server.go` (embedded HTML/CSS/JS)
- Hub: `hub/landing/**/*.html`, `hub/landing/assets/{app.js,demo.js,ui.css,style.css,tokens.css,console-mode.js}`, `hub/layouts/_default/baseof.html`, `hub/contact-worker/src/index.js`, `hub/functions/api/contact.js`
- Existing e2e framework: `strata/e2e/ui/{README.md,run.mjs,lib/*,suites/*}`

---

*Generated from source inspection on 2026-12-16. If a surface gains new routes,
modals, or alert variants, add a row with a new stable ID (`ALT-nn`, `DOC-nn`, etc.)
and a journey (`JRN-…`) so automation coverage stays traceable.*
