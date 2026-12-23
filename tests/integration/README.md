# Integration test plan

- Backend health endpoint responds with HTTP 200.
- Quant engine health endpoint responds with HTTP 200.
- Frontend can reach the backend through the configured deployment path.
- Contract examples validate against versioned schemas once schemas are introduced.
- Risk validation rejects invalid quantities, stale signals, and proposals exceeding configured limits.

No test in this phase should submit a live broker order.
