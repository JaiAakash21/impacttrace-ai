"""GitHub App JWT minting, installation token exchange, and Check Run publisher."""

from __future__ import annotations

import time
from typing import Any

import httpx
import jwt

from packages.contracts.models import ReleaseDecision, RunReport

CHECK_RUN_NAME = "ImpactTrace AI — Semantic Compatibility"


class GitHubNotConfiguredError(RuntimeError):
    """Raised when GitHub App credentials are missing."""


def build_check_run_payload(
    report: RunReport,
    *,
    head_sha: str,
    enforcement_mode: bool = False,
    evidence_url: str | None = None,
    repair_url: str | None = None,
    external_id: str | None = None,
) -> dict[str, Any]:
    """Build GitHub Checks API payload. Never emits neutral/skipped for required holds."""
    status = "completed"
    if report.decision == ReleaseDecision.BLOCK:
        conclusion = "failure"
    elif report.decision == ReleaseDecision.HOLD:
        # In enforcement mode, unresolved mandatory evidence fails closed; never neutral/skipped.
        conclusion = "failure" if enforcement_mode else "action_required"
    elif report.decision == ReleaseDecision.SYSTEM_ERROR:
        conclusion = "failure"
    else:
        conclusion = "success"

    lines = [
        f"**Verdict:** {report.decision_label} (`{report.decision.value}`)",
        f"**Provenance:** `{report.provenance}`",
        f"**Tested revision:** `{head_sha}`",
        f"**Policy:** `{report.policy_id}` v{report.policy_version} (`{report.policy_digest[:19]}…`)",
        f"**Mandatory coverage:** {report.coverage.mandatory_scenarios_completed}/{report.coverage.mandatory_scenarios_total} scenarios, "
        f"{report.coverage.mandatory_rules_evaluated} rule checks evaluated, {report.coverage.mandatory_rules_missing} missing.",
        "",
    ]
    if report.findings:
        lines.append("### Findings")
        for f in report.findings[:10]:
            diff_str = f" (first diff: step {f.first_divergence.step_index})" if f.first_divergence else ""
            lines.append(
                f"- `{f.rule_id}` · `{f.consumer_id}` · `{f.scenario_id}` — **{f.classification.value}**{diff_str}: {f.explanation}"
            )
    else:
        lines.append("All mandatory scenarios and approved business rules passed with no violation found.")

    if evidence_url:
        lines.append(f"\n[View reproducible evidence]({evidence_url})")
    if repair_url:
        lines.append(f"[Inspect proposed repair & verification]({repair_url})")

    return {
        "name": CHECK_RUN_NAME,
        "head_sha": head_sha,
        "external_id": external_id or report.run_id,
        "status": status,
        "conclusion": conclusion,
        "output": {
            "title": f"{report.decision_label} — {report.summary}"[:250],
            "summary": "\n".join(lines)[:65000],
        },
    }


class GitHubAppClient:
    """Minimal GitHub App REST client using short-lived installation tokens."""

    def __init__(
        self,
        *,
        app_id: str,
        private_key_pem: str,
        api_base_url: str = "https://api.github.com",
    ) -> None:
        self._app_id = app_id.strip()
        self._private_key_pem = private_key_pem.strip()
        self._api_base_url = api_base_url.rstrip("/")

    @property
    def is_configured(self) -> bool:
        return bool(self._app_id and self._private_key_pem)

    def mint_app_jwt(self) -> str:
        if not self.is_configured:
            raise GitHubNotConfiguredError("GITHUB_APP_ID and GITHUB_PRIVATE_KEY are required.")
        now = int(time.time())
        payload = {"iat": now - 60, "exp": now + 540, "iss": self._app_id}
        return jwt.encode(payload, self._private_key_pem, algorithm="RS256")

    def create_installation_token(self, installation_id: int) -> str:
        app_jwt = self.mint_app_jwt()
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                f"{self._api_base_url}/app/installations/{installation_id}/access_tokens",
                headers={
                    "Authorization": f"Bearer {app_jwt}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
            )
            resp.raise_for_status()
            return str(resp.json()["token"])

    def publish_check_run(
        self,
        *,
        installation_id: int,
        repository_full_name: str,
        payload: dict[str, Any],
        existing_check_run_id: str | None = None,
    ) -> dict[str, Any]:
        token = self.create_installation_token(installation_id)
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        with httpx.Client(timeout=15.0) as client:
            if existing_check_run_id:
                url = f"{self._api_base_url}/repos/{repository_full_name}/check-runs/{existing_check_run_id}"
                resp = client.patch(url, headers=headers, json=payload)
            else:
                url = f"{self._api_base_url}/repos/{repository_full_name}/check-runs"
                resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            return dict(resp.json())
