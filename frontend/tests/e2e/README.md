# E2E

The Playwright gate covers the production-critical browser paths:

- `crm.spec.ts` — landing → Owner registration → tenant-scoped onboarding preview →
  HITL-bound atomic Apply → dashboard → Kanban.
- `hitl.spec.ts` — the confirmation protocol itself: a Kanban move raises a preview,
  cancelling leaves backend state untouched, confirming applies exactly the previewed
  command, and a confirmed action cannot be replayed.

Specs live inside the frontend package on purpose. Node resolves `@playwright/test` by
walking up from the spec file, so a spec outside `frontend/` cannot import it.

Run against the Compose stack:

```bash
cd frontend
npm run e2e
```

`E2E_BASE_URL` must be an origin listed in the backend's `CORS_ORIGINS`; browsers compare
origins literally, so `http://localhost:3000` and `http://127.0.0.1:3000` are different.

Tool/HITL replay, cross-tenant and FSM branches are also exercised at the backend
API/service layer, where those security invariants are authoritative.
