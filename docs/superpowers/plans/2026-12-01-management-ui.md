# Management UI Integration Implementation Plan

> **For agentic workers:** Execute in this session using superpowers:executing-plans; final independent review per requesting-code-review.

**Goal:** Wire the existing V1 personal submissions and admin entry points to current real APIs.
**Architecture:** Extend generated-call adapter; reuse submission and detail components for authorized scopes; focused list/admin pages with current visual classes. No new backend state model, dependency, mock, or deployment.
**Tech Stack:** Existing React19, React Router7, TanStack Query5, Orval8.50.0; Python pytest/Playwright with real local FastAPI/SQLite/SMTP sink.
**Spec:** User's explicit integration instruction plus docs/yixue_v1_development_plan_updated.md A4.5.7–8 and B5/B7/B9, current frozen openapi.json and docs/yixue_v1_backend_handoff.md. Existing V1 state rules govern this integration; broader Model domains are not reimplemented.

## Global Constraints
- Preserve current styles and role/session guards; no blank/mock actions, no new auth bypass.
- Owner edit returns review to pending; hidden/withdrawn remain so. Withdrawal requires confirmation; no republish owner button.
- Admin approve does not publish hidden content; reject/hide need reasons; withdrawn cannot be published/approved/hidden.
- Batch partial failures retain per-item id/message; no generic all-success.
- No push, deployment, external SMTP, server changes, or renewed performance work.

## Review Focus
- Foreign owner IDs / normal user admin URLs must show a truthful permission error and no edit form (browser test).
- Hidden/withdrawn edits and stale status changes must not resurrect public visibility (browser+HTTP assertions).
- Replacement attachments require new sharing confirmation; unchanged attachments not deleted on edit (browser full upload/hash test).
- Partial batch failure and retry must not replay successful creations (browser import/batch tests).
- Inactive historical categories and closed linked requests must not be silently cleared on edit (preserve IDs; browser verification).

## Task 1: Personal and resource-management flows
Files: client.ts, main.tsx, layouts.tsx, Submission.tsx, ResourceDetail.tsx, ResourcePreview.tsx; new Management.tsx/MySubmissions.tsx/AdminResources.tsx; tests/v1/test_management_browser.py.
- [x] Add real browser tests entering Profile/My submissions and Admin navigation; observe missing-link RED.
- [x] Adapter uses generated own GET/PATCH/withdraw and admin GET/PATCH/review/visibility/batch/audit calls.
- [x] Reuse full form for edit with existing attachments/fields; role-scoped details, confirm withdrawal, stale-cache invalidation.
- [x] Wire resources search, college/course/review/visibility filters, paging, audit and basic moderation batch with per-item feedback.
- [x] Run targeted main-chain desktop/mobile browser tests, record evidence.

## Task 2: Remaining explicit admin entry points
Files: new AdminCategories.tsx, AdminRequests.tsx, AdminImport.tsx; generated adapter and routes; same browser suite.
- [x] Observe missing category/request/import links RED before implementation.
- [x] Category CRUD/active states, course aliases/college relations; request CRUD/status/linked submissions using existing APIs.
- [x] Batch import shares metadata and real uploader, creates separate resources per file with stable per-item idempotency keys and per-item retry/result.
- [x] Test real UI creation/edit/inactivation, request close/reopen/link, multiple-file import, failures and restart persistence.

## Task 3: Verification and delivery
- [x] Build/typecheck, ESLint, generated API reproducibility/transport tests, all pytest; archive commands/exit codes and synthetic browser evidence.
- [x] Independent read-only review; fix actionable issues with reproduction tests.
- [x] Update current acceptance with explicit done/remaining matrix; local commit and clean tree. Preserve historical performance/evidence files.

## Execution ledger
- Scope verified against actual routes: personal center has no submissions link; Admin only dashboard. Generated endpoints already exist. No model/API redesign required.
- Known contract limit: private Resource responses currently omit moderation reason (reason exists only in admin audit). Do not invent it in owner UI; state this limitation in acceptance.

- Final: pytest90 passed163.73s, no skips; typecheck/lint/frozen40paths/generated consistency/build and3 HTTP transport tests passed. Same-tab real OTP UI admin-to-A-to-B isolation passed, including live DOM observer on protected history navigation. Four independent review findings fixed with RED evidence and re-review. Import per-row year/type added per A4.5.8. API omissions remain documented in docs/v1-management-ui-acceptance.md; local commit only.
