# 03 — Deprecated / Deferred Feature Report (Phase 1)

No historical data deleted. Deprecated surfaces keep their data and routes where needed for records; user-facing navigation no longer promotes them.

| Module | Disposition | Implementation |
|---|---|---|
| POS Management (`/pos`) | **Deprecated (standalone)** | Page shows deprecation banner; removed from sidebar. Historical POS data untouched. |
| Inventory Management (`/inventory`) | **Deprecated (standalone)** | Page shows deprecation banner; removed from sidebar. Inventory values may still surface as optional accounting/audit info. |
| Business Health Score (standalone) | **Deferred as standalone; values folded into reports/intelligence context** | No dedicated menu entry in Practice navigation. |
| Financial Forecasting (standalone) | **Deferred as standalone** | Existing engine endpoints retained for records compatibility; not marketed as a module. |
| Standalone Anomaly Detection | **Consolidated** | Surfaced as contextual warnings in reconciliation/audit flows (`/intel/anomalies` retained internally). |
| Cash Flow Statement (as marketed module) | **Consolidated into Financial Reports** | Remains an available report (`/reports`). |
| Branch Management (user-facing) | **Deferred UI; architecture retained** | `branches` collection, `branch_id` on TenantContext/memberships and Enterprise `multi_branch` feature remain for architecture; no branch admin UI in this release. |
| Journal Reversal | Consolidated into Accounting | No separate menu item. |
| Document Upload (standalone) | Consolidated into Document Management | Single documents surface. |
| Invoice Numbering / Payment Tracking (standalone) | Consolidated into Invoicing & Receivables | One invoicing engine: `practice_fee` mode (firm→client fees) and `client_business` mode (client books), mode-separated. |
| Practice Invoicing + Client Business Invoicing | **Consolidated** | `backend/app/invoicing.py` single engine, two modes. |

Verification: sidebar contains no POS/Inventory links (grep); deprecated pages render banners (live E2E visited app shell successfully); `test_m1_packaging_billing.py` covers consolidation/gating.
