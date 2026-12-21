# SaaS Billing & Feature-Gating Audit

**Verified (`test_m1_packaging_billing.py`, `test_live_commercial.py`, `commerce.py`):**
- Tier definitions: STARTER / PROFESSIONAL / ENTERPRISE feature sets + legacy aliases; trial evaluation window honoured only for untouched default plans.
- Backend enforcement: every Professional router gated via `commerce.require_plan_feature` (403 `feature_not_entitled` with plan context) — frontend hiding is not the control (black-box: professional-plan tax specialist denied Enterprise vault/MCA in suites).
- Seat/client limits checked at write paths (migration client-cap test; commerce `check_limit` on documents).
- Subscription lifecycle: upgrade/downgrade/renew, status transitions, TaxShield GST invoices, payment history.
- Mock payment boundary: `MockPaymentGateway` deterministic; card/CVV/expiry fields rejected recursively (`reject_card_fields`) — no card data can be stored. Live gateway remains a separate configured integration (not claimed).

**Result:** Gating enforced server-side as designed; no client-side-only gates found in Professional surface.
