# Technical walkthrough

Target a focused three-minute screen recording. Show actual results. Explain if replay time is shortened in the edit. Keep credentials, environment files and authentication screens outside the capture. No music is required.

| Time | Show | Narration |
| --- | --- | --- |
| 0:00–0:20 | Finding verdict and old/new delivery totals | “This API still returns a valid response, but standard delivery becomes express. The customer selected standard, so the unchanged checkout charges the wrong total.” |
| 0:20–0:45 | PR #2 one-line source diff, pinned workflow run | “We changed the actual provider source. Both sides use the same consumer commit, approved rules and frozen data.” |
| 0:45–1:15 | Finding first divergence, requests/responses, independent ledger evidence | “The reviewer can inspect where the result first changes. The separate control consumer still sends the selected method. An existing baseline fault is distinguished from the new regression.” |
| 1:15–1:40 | Live run agent steps and deterministic evaluator | “Agents propose investigation steps under typed limits. Executable observations go to a deterministic evaluator. The model does not approve the merge.” |
| 1:40–2:10 | Linked repair input, unchanged providers, fixed consumer, checklist | “The repair explicitly forwards the selection. A separate investigation reruns the original case, controls, alternate selection and required suite. The original failing evidence remains unchanged.” Only show a cleared state after it is actually verified. |
| 2:10–2:35 | GitHub semantic check and Rules approval/waiver view | “The App publishes the result on the tested commit. Rule approvals and time-limited waivers retain an audit trail. Reporting mode stays enabled during evaluation.” |
| 2:35–3:00 | Architecture and limitations | “This is a working reference integration. Other repositories need reviewed adapters and rules. Stronger malicious-code containment and independent discovery benchmarks remain future work.” |

Before recording, open the specific finding, linked Fix check, PR diff and Actions result. Use a large readable viewport. When live Gemini is configured, include its real role outputs, measured tokens and run time. If it is unavailable, show the unavailable state and do not imply a live model success.

Export the recording to a video format accepted by the chosen video host, upload it under the team's account, and verify the link is viewable by judges. The event requires a technical walkthrough video. [Official requirements](https://zyrelyx-global-ai-hackathon.devpost.com/)
