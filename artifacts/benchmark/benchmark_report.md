# ImpactTrace AI — Public Benchmark Report (16 Dev Cases)

- **Generated:** `2026-12-30T11:21:07.467085Z`
- **Public dev cases executed:** 16 (8 held-out slots pending independent author — NOT claimed as blind evaluation)
- **Elapsed:** 16 ms

## Configuration Comparison

| Configuration | Correct Blocks | Expected Blocks | False Blocks | False Approvals | Precision | Recall |
| --- | --- | --- | --- | --- | --- | --- |
| `structural_schema_diff` | 0 | 11 | 1 | 11 | 0.0 | 0.0 |
| `fixed_replay_r1_r8` | 11 | 11 | 0 | 0 | 1.0 | 1.0 |
| `agent_guided_replay` | unavailable | — | — | — | unavailable | unavailable |

## Case-Level Results

| ID | Category | Rule | Expected | Structural | Fixed Replay |
| --- | --- | --- | --- | --- | --- |
| 01 | `default_change` | `R1` | `block` | `pass` | `block` |
| 02 | `baseline_fault` | `R1` | `pass_with_advisories` | `pass` | `pass_with_advisories` |
| 04 | `unit_conversion` | `R4` | `block` | `pass` | `block` |
| 05 | `unit_conversion` | `R4` | `block` | `pass` | `block` |
| 07 | `rounding` | `R5` | `block` | `pass` | `block` |
| 08 | `rounding` | `R5` | `block` | `pass` | `block` |
| 10 | `pagination` | `R6` | `block` | `pass` | `block` |
| 11 | `pagination` | `R6` | `block` | `pass` | `block` |
| 13 | `state_transition` | `R7` | `block` | `pass` | `block` |
| 14 | `state_transition` | `R7` | `block` | `pass` | `block` |
| 16 | `side_effect` | `R3` | `block` | `pass` | `block` |
| 17 | `side_effect` | `R3` | `block` | `pass` | `block` |
| 19 | `intended_change` | `R2` | `pass_with_advisories` | `pass` | `pass_with_advisories` |
| 20 | `intended_change` | `R7` | `pass` | `pass` | `pass` |
| 22 | `harmless_change` | `R1` | `pass` | `block` | `pass` |
| 23 | `harmless_change` | `R6` | `pass` | `pass` | `pass` |

## Limitations

- Only the 16 public development scenarios were executed; 8 held-out slots remain unpopulated pending independent authoring.
- Structural baseline checks JSON field/type signatures as an illustration of why schema checks miss semantic changes.
