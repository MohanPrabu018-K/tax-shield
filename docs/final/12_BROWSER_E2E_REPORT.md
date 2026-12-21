# 12 — Browser E2E Report

**Script:** `scripts/e2e_pro_personas.py` (Playwright/Chromium, synthetic data only)
**Environment:** local MongoDB service with isolated DB `tax_shield_e2e_pro`; backend uvicorn :8000; production-built frontend (`npm run build` + `npm run start`) :3000.
**Results:** `docs/final/evidence/e2e_results.json` — **23/23 checks passed** (final run).

## What was exercised in a real browser
- UI login (email/password form → token persisted), then navigation to: `/practice`, `/practice/notices`, `/practice/tally`, `/practice/statutory`, `/practice/vault`, `/practice/mca`, `/practice/advance-tax`, `/practice/doc-intel`, `/practice/communications`, `/practice/calendar` — each rendered its Professional desk heading (screenshots in `evidence/`).
- Client Portal (`/portal`) rendered **live** workspace data for the created synthetic client (“E2E Apex Precision Pvt Ltd”), with real empty states and **no** hardcoded mock filings (legacy fake ACK/disclaimer strings absent — explicitly asserted).
- API probes with the browser session token: vault, MCA entities, advance-tax schedules, doc-intel, portal dashboard, statutory history, notices dashboard, tally jobs — all responded (200/403-gated as appropriate).

## Notes
- Fresh-firm 14-day trial evaluation grants Enterprise features during evaluation (documented product behaviour) — E2E reads are therefore 200s; plan-gate denial paths are covered deterministically in offline pytest.
- No real messages sent (mock providers). No production system touched.
