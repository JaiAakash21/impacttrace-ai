# ImpactTrace AI Run Summary — `proof-repair-verified`

- **Provenance:** `controlled_execution`
- **Phase:** `complete`
- **Verdict:** **No violation found** (`pass`)
- **Summary:** No violation found: 5/5 mandatory scenarios and 15 rule checks passed.
- **Provider revision:** `shipping-provider-v1` → `shipping-provider-v2`
- **Policy:** `policy-commerce-v1` v1.0.0 (`sha256:7313e476a788…`)
- **Fixture:** `fixture-cart-v1` (`sha256:475b078955fb…`)
- **Mandatory coverage:** 5/5 scenarios, 15 rule checks evaluated, 0 missing, 0 infra errors
- **Elapsed:** 32479 ms
- **Evidence digest:** `sha256:6950e354a842b749092bcf872a449d30623529ddfa183a0ede8f0beb46db98a3`
- **Report digest:** `sha256:0758d8b4faf5993c0a5ebd90b097e515f24ca0127b68fd9af92a25535907fd15`

## Repair Verification Link

- **Parent run:** `proof-unpatched`
- **Parent findings:** `proof-unpatched:checkout-a-standard:checkout-a:R1`, `proof-unpatched:checkout-a-standard:checkout-a:R2`, `proof-unpatched:checkout-a-standard-retry:checkout-a:R1`, `proof-unpatched:checkout-a-standard-retry:checkout-a:R2`
- **Fix digest:** `sha256:261b4edc456e5e5f75fd62ce5066f94cda30f193f0cca27dfa3d0f00e8c7d864`
- **Changed consumers:** checkout-a
- **Cleared:** `True`
- **Original case passed:** `True`
- **Control passed:** `True`
- **Alternate selection passed:** `True`
- **Mandatory suite passed:** `True`
- **R3 ledger counts verified:** `True`

## Findings

| Scenario | Consumer | Rule | Classification | Raw | Expected | Baseline | Candidate | First Diff |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| — | — | — | No findings | — | — | — | — | — |

## Rule Evaluations

| Scenario | Consumer | Rule | Baseline | Candidate | Classification |
| --- | --- | --- | --- | --- | --- |
| `checkout-a-standard` | `checkout-a` | `R1` | 2P/0F | 2P/0F | `pass` |
| `checkout-a-standard` | `checkout-a` | `R2` | 2P/0F | 2P/0F | `pass` |
| `checkout-a-standard` | `checkout-a` | `R3` | 2P/0F | 2P/0F | `pass` |
| `checkout-b-standard` | `checkout-b` | `R1` | 2P/0F | 2P/0F | `pass` |
| `checkout-b-standard` | `checkout-b` | `R2` | 2P/0F | 2P/0F | `pass` |
| `checkout-b-standard` | `checkout-b` | `R3` | 2P/0F | 2P/0F | `pass` |
| `checkout-a-express` | `checkout-a` | `R1` | 2P/0F | 2P/0F | `pass` |
| `checkout-a-express` | `checkout-a` | `R2` | 2P/0F | 2P/0F | `pass` |
| `checkout-a-express` | `checkout-a` | `R3` | 2P/0F | 2P/0F | `pass` |
| `checkout-b-express` | `checkout-b` | `R1` | 2P/0F | 2P/0F | `pass` |
| `checkout-b-express` | `checkout-b` | `R2` | 2P/0F | 2P/0F | `pass` |
| `checkout-b-express` | `checkout-b` | `R3` | 2P/0F | 2P/0F | `pass` |
| `checkout-a-standard-retry` | `checkout-a` | `R1` | 2P/0F | 2P/0F | `pass` |
| `checkout-a-standard-retry` | `checkout-a` | `R2` | 2P/0F | 2P/0F | `pass` |
| `checkout-a-standard-retry` | `checkout-a` | `R3` | 2P/0F | 2P/0F | `pass` |

## Simulated Dependencies & Limitations

- **Simulated:** SQLite test-mode order, charge, and fulfillment ledgers (no real payments).
- **Simulated:** Local loopback HTTP processes standing in for disposable GitHub Actions runners.
- **Limitation:** Controlled execution fixture; does not represent a connected external GitHub repository.
- **Limitation:** No AI agents or external model calls executed in Phase 1.
