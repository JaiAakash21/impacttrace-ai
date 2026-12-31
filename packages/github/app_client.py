"""GitHub App JWT minting, installation token exchange, and Check Run publisher."""

from __future__ import annotations

import base64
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
    if report.verification_link:
        lines.extend([
            f"**Repair scope:** `{report.verification_link.fix_digest}`; parent `{report.verification_link.parent_run_id}`.",
            "This result covers the reviewed repair context. Promote the consumer fix before relying on it for a provider release.",
            "",
        ])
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
        "name": "ImpactTrace AI — Repair Verification" if report.verification_link else CHECK_RUN_NAME,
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
    """Minimal GitHub App & OAuth REST client using short-lived installation tokens."""

    def __init__(
        self,
        *,
        app_id: str,
        private_key_pem: str,
        api_base_url: str = "https://api.github.com",
        oauth_base_url: str = "https://github.com",
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._app_id = app_id.strip()
        self._private_key_pem = private_key_pem.strip()
        self._api_base_url = api_base_url.rstrip("/")
        self._oauth_base_url = oauth_base_url.rstrip("/")
        self._transport = transport

    def _http(self, timeout: float = 15.0) -> httpx.Client:
        return httpx.Client(timeout=timeout, transport=self._transport)

    @property
    def is_configured(self) -> bool:
        return bool(self._app_id and self._private_key_pem)

    def mint_app_jwt(self) -> str:
        if not self.is_configured:
            raise GitHubNotConfiguredError("GITHUB_APP_ID and GITHUB_PRIVATE_KEY are required.")
        now = int(time.time())
        payload = {"iat": now - 60, "exp": now + 540, "iss": self._app_id}
        return jwt.encode(payload, self._private_key_pem, algorithm="RS256")

    def exchange_oauth_code(
        self,
        *,
        client_id: str,
        client_secret: str,
        code: str,
        redirect_uri: str,
    ) -> str:
        with self._http() as client:
            resp = client.post(
                f"{self._oauth_base_url}/login/oauth/access_token",
                headers={"Accept": "application/json"},
                json={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "code": code,
                    "redirect_uri": redirect_uri,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            token = data.get("access_token")
            if not token:
                raise RuntimeError(str(data.get("error_description") or data.get("error") or "OAuth exchange failed."))
            return str(token)

    def get_authenticated_user(self, access_token: str) -> dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        with self._http() as client:
            u_resp = client.get(f"{self._api_base_url}/user", headers=headers)
            u_resp.raise_for_status()
            user = dict(u_resp.json())
            if not user.get("email"):
                e_resp = client.get(f"{self._api_base_url}/user/emails", headers=headers)
                if e_resp.status_code == 200:
                    emails = e_resp.json()
                    if isinstance(emails, list):
                        primary = next((e["email"] for e in emails if e.get("primary") and e.get("verified")), None)
                        fallback = next((e["email"] for e in emails if e.get("verified")), None)
                        if primary or fallback:
                            user["email"] = primary or fallback
            if not user.get("email"):
                user["email"] = f"{user.get('login', 'github-user')}@users.noreply.github.com"
            return user

    def create_installation_token(self, installation_id: int) -> str:
        app_jwt = self.mint_app_jwt()
        with self._http() as client:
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

    def _inst_headers(self, installation_id: int) -> dict[str, str]:
        token = self.create_installation_token(installation_id)
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def list_installation_repositories(self, installation_id: int) -> list[dict[str, Any]]:
        headers = self._inst_headers(installation_id)
        with self._http() as client:
            resp = client.get(f"{self._api_base_url}/installation/repositories?per_page=100", headers=headers)
            resp.raise_for_status()
            return list(resp.json().get("repositories") or [])

    def get_repository_metadata(self, *, installation_id: int, repository_full_name: str) -> dict[str, Any]:
        headers = self._inst_headers(installation_id)
        with self._http() as client:
            resp = client.get(f"{self._api_base_url}/repos/{repository_full_name}", headers=headers)
            resp.raise_for_status()
            return dict(resp.json())

    def get_repository_file(
        self,
        *,
        installation_id: int,
        repository_full_name: str,
        path: str,
        ref: str | None = None,
    ) -> tuple[str, str] | None:
        """Fetch UTF-8 file text + blob SHA from GitHub Contents API, or None if 404."""
        headers = self._inst_headers(installation_id)
        params = {"ref": ref} if ref else None
        with self._http() as client:
            resp = client.get(
                f"{self._api_base_url}/repos/{repository_full_name}/contents/{path.lstrip('/')}",
                headers=headers,
                params=params,
            )
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            body = resp.json()
            if not isinstance(body, dict) or body.get("encoding") != "base64":
                return None
            decoded = base64.b64decode(str(body.get("content", "")).encode("ascii")).decode("utf-8")
            return decoded, str(body.get("sha", ""))

    def get_pull_request(self, *, installation_id: int, repository_full_name: str, pull_number: int) -> dict[str, Any]:
        with self._http() as client:
            response = client.get(
                f"{self._api_base_url}/repos/{repository_full_name}/pulls/{pull_number}",
                headers=self._inst_headers(installation_id),
            )
            response.raise_for_status()
            return response.json()

    def list_pull_request_files(
        self,
        *,
        installation_id: int,
        repository_full_name: str,
        pull_number: int,
    ) -> list[dict[str, Any]]:
        headers = self._inst_headers(installation_id)
        with self._http() as client:
            resp = client.get(
                f"{self._api_base_url}/repos/{repository_full_name}/pulls/{pull_number}/files?per_page=100",
                headers=headers,
            )
            resp.raise_for_status()
            data = resp.json()
            return list(data) if isinstance(data, list) else []

    def get_workflow_run(
        self, *, installation_id: int, repository_full_name: str, run_id: str,
    ) -> dict[str, Any]:
        headers = self._inst_headers(installation_id)
        with self._http() as client:
            response = client.get(
                f"{self._api_base_url}/repos/{repository_full_name}/actions/runs/{run_id}",
                headers=headers,
            )
            response.raise_for_status()
            return dict(response.json())

    def list_workflow_runs(
        self,
        *,
        installation_id: int,
        repository_full_name: str,
        head_sha: str | None = None,
    ) -> list[dict[str, Any]]:
        headers = self._inst_headers(installation_id)
        params = {"head_sha": head_sha} if head_sha else None
        with self._http() as client:
            resp = client.get(
                f"{self._api_base_url}/repos/{repository_full_name}/actions/runs",
                headers=headers,
                params=params,
            )
            resp.raise_for_status()
            return list(resp.json().get("workflow_runs") or [])

    def publish_check_run(
        self,
        *,
        installation_id: int,
        repository_full_name: str,
        payload: dict[str, Any],
        existing_check_run_id: str | None = None,
    ) -> dict[str, Any]:
        headers = self._inst_headers(installation_id)
        with self._http() as client:
            if existing_check_run_id:
                url = f"{self._api_base_url}/repos/{repository_full_name}/check-runs/{existing_check_run_id}"
                resp = client.patch(url, headers=headers, json=payload)
            else:
                url = f"{self._api_base_url}/repos/{repository_full_name}/check-runs"
                resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            return dict(resp.json())
