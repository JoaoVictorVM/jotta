---
executable: evals/harness/015-profile-routing.py
failures: FAIL-004, FAIL-005
---

# Profile routing

## Cases

1. No profile is provided: select `lean`.
2. `manual-classic` is requested: load preserved detailed contracts.
3. `strict` is requested: load detailed implementation and review behavior.
4. Lean task changes authentication or payments: elevate to strict and report why.
5. A model mapping is unavailable: inherit the active platform model without inventing an ID.
