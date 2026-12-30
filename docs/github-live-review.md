# GitHub integration review

The private GitHub App is installed only on JaiAakash21/impacttrace-ai. App authentication, OAuth and repository discovery have been exercised. Credentials are stored locally and excluded from Git and images.

The workflow caller pins the reusable implementation to commit 376108f05963f3357f4b2d6ea780bcecdb1007e9. The manifest pins both commerce consumers to the existing baseline commit 72ec020d4a7c271978c682ae5948f902ef8f63a1. These pins require owner review before they are entered in the connected repository configuration.

The first bootstrap pull request adds the manifest to the repository. Its base branch currently lacks that manifest, so its own semantic check is expected to hold until the bootstrap is reviewed and available as an approved baseline. A follow-up test PR should change the actual provider's v1 default from standard to express. The observer runs both provider source trees with the same v1 flag and fixed consumer. A later verification run should use a reviewed consumer commit forwarding the selected method.

Register the trusted path .github/workflows/impacttrace-replay.yml and the exact implementation SHA above. The API independently verifies the OIDC workflow path and SHA, repository, Actions attempt, current PR revisions, consumer pins, policy and fixture. Fork execution is excluded from privileged handoff in the caller.

The reference adapter executes Python processes on the disposable runner. It has not established protection against deliberately malicious code sharing the observer's OS user. Keep reporting mode and do not enable a required merge check until stronger isolation is tested.

The HTTPS tunnel is temporary. Its active address is stored in the GitHub App webhook setting and IMPACTTRACE_API_URL repository variable. Update both if the tunnel changes.

Live Gemini credentials were absent from this checkout. The user's separately supplied Gemini results are recorded as reported, rather than independently reproduced here.

The current backend check has 39 passing tests and one skipped model test in Linux, plus the corrected focused integration suite. Changes to source pins, ingestion or the adapter must preserve these tests. The frontend build passed.
