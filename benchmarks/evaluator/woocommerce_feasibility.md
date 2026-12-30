# Historical Open-Source Regression Feasibility Report

## Candidate: WooCommerce Blocks 4.0 vs 4.1 (and 4.2 Repair)

- **Status:** `PENDING EXTERNAL AUTHORIZATION / UNVERIFIED RUNTIME`
- **Issue Type:** Release-level checkout validation type mismatch for payment methods saved via My Account (distinct from silent pricing defaults).
- **Local Environment Check:** No PHP, WordPress, MySQL, or WooCommerce runtime is installed on this Windows host, and Docker Desktop daemon is currently stopped (`npipe:////./pipe/dockerDesktopLinuxEngine` unavailable).
- **Policy:** Per ImpactTrace engineering rules, **we do not claim historical reproduction** until WordPress, WooCommerce, WooCommerce Blocks 4.0/4.1/4.2, and a test-mode gateway plugin actually execute in an isolated store with repeated clean trials and redacted evidence captured.
- **Recommended Next Step:** Run pinned historical WooCommerce Blocks containers on a Linux host with Docker enabled, create fresh accounts and clean order state before each trial, keep the 4.2 upstream fix outside agent discovery context, and compare the agent's diagnosis separately from the 24-case benchmark.
