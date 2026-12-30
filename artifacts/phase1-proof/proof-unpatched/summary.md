# ImpactTrace AI Run Summary — `proof-unpatched`

- **Provenance:** `controlled_execution`
- **Phase:** `complete`
- **Verdict:** **Blocked** (`block`)
- **Summary:** Blocked: 4 confirmed unwaived regression finding(s).
- **Provider revision:** `shipping-provider-v1` → `shipping-provider-v2`
- **Policy:** `policy-commerce-v1` v1.0.0 (`sha256:7313e476a788…`)
- **Fixture:** `fixture-cart-v1` (`sha256:475b078955fb…`)
- **Mandatory coverage:** 5/5 scenarios, 15 rule checks evaluated, 0 missing, 0 infra errors
- **Elapsed:** 31510 ms
- **Evidence digest:** `sha256:f9ea738f6bc10f87412a981b74d2a45f485932a60f0997c89c759773c285de7f`
- **Report digest:** `sha256:21369123117a04d200361da69f062970deeb83ab2ef88b78bf9d4f9f503f9230`

## Findings

| Scenario | Consumer | Rule | Classification | Raw | Expected | Baseline | Candidate | First Diff |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `checkout-a-standard` | `checkout-a` | `R1` | `regression` | `fail` | "standard" | "standard" | "express" | Step 2: Shipping provider returns a quote |
| `checkout-a-standard` | `checkout-a` | `R2` | `regression` | `fail` | ₹1,050 | ₹1,050 | ₹1,150 | Step 2: Shipping provider returns a quote |
| `checkout-a-express` | `checkout-a` | `R1` | `baseline_fault` | `pass` | "express" | "standard" | "express" | Step 2: Shipping provider returns a quote |
| `checkout-a-express` | `checkout-a` | `R2` | `baseline_fault` | `pass` | ₹1,150 | ₹1,050 | ₹1,150 | Step 2: Shipping provider returns a quote |
| `checkout-a-standard-retry` | `checkout-a` | `R1` | `regression` | `fail` | "standard" | "standard" | "express" | Step 2: Shipping provider returns a quote |
| `checkout-a-standard-retry` | `checkout-a` | `R2` | `regression` | `fail` | ₹1,050 | ₹1,050 | ₹1,150 | Step 2: Shipping provider returns a quote |

## Rule Evaluations

| Scenario | Consumer | Rule | Baseline | Candidate | Classification |
| --- | --- | --- | --- | --- | --- |
| `checkout-a-standard` | `checkout-a` | `R1` | 2P/0F | 0P/2F | `regression` |
| `checkout-a-standard` | `checkout-a` | `R2` | 2P/0F | 0P/2F | `regression` |
| `checkout-a-standard` | `checkout-a` | `R3` | 2P/0F | 2P/0F | `pass` |
| `checkout-b-standard` | `checkout-b` | `R1` | 2P/0F | 2P/0F | `pass` |
| `checkout-b-standard` | `checkout-b` | `R2` | 2P/0F | 2P/0F | `pass` |
| `checkout-b-standard` | `checkout-b` | `R3` | 2P/0F | 2P/0F | `pass` |
| `checkout-a-express` | `checkout-a` | `R1` | 0P/2F | 2P/0F | `baseline_fault` |
| `checkout-a-express` | `checkout-a` | `R2` | 0P/2F | 2P/0F | `baseline_fault` |
| `checkout-a-express` | `checkout-a` | `R3` | 2P/0F | 2P/0F | `pass` |
| `checkout-b-express` | `checkout-b` | `R1` | 2P/0F | 2P/0F | `pass` |
| `checkout-b-express` | `checkout-b` | `R2` | 2P/0F | 2P/0F | `pass` |
| `checkout-b-express` | `checkout-b` | `R3` | 2P/0F | 2P/0F | `pass` |
| `checkout-a-standard-retry` | `checkout-a` | `R1` | 2P/0F | 0P/2F | `regression` |
| `checkout-a-standard-retry` | `checkout-a` | `R2` | 2P/0F | 0P/2F | `regression` |
| `checkout-a-standard-retry` | `checkout-a` | `R3` | 2P/0F | 2P/0F | `pass` |

## Simulated Dependencies & Limitations

- **Simulated:** SQLite test-mode order, charge, and fulfillment ledgers (no real payments).
- **Simulated:** Local loopback HTTP processes standing in for disposable GitHub Actions runners.
- **Limitation:** Controlled execution fixture; does not represent a connected external GitHub repository.
- **Limitation:** No AI agents or external model calls executed in Phase 1.
