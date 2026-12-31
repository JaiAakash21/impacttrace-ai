"""Trusted Actions-only run preparation and evidence handoff. Never prints tokens."""
import argparse
import base64
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def oidc():
    url = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"]
    audience = urllib.parse.urlencode({"audience": "impacttrace-ai"})
    req = urllib.request.Request(url + "&" + audience, headers={
        "Authorization": "Bearer " + os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]})
    with urllib.request.urlopen(req, timeout=20) as response:
        token = json.load(response)["value"]
    # These values are forwarded as metadata only. The API independently verifies the signature and claims.
    raw = token.split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
    return token, claims


def post(path, payload, token):
    req = urllib.request.Request(os.environ["IMPACTTRACE_API_URL"].rstrip("/") + path,
        data=json.dumps(payload).encode(), headers={
            "Content-Type": "application/json", "Authorization": "Bearer " + token})
    with urllib.request.urlopen(req, timeout=40) as response:
        return json.load(response)


def prepare_context(body, token):
    deadline = time.monotonic() + 180
    for attempt in range(90):
        try:
            return post("/v1/runner/context", body, token)
        except urllib.error.HTTPError as error:
            try:
                detail = json.loads(error.read())
                code = detail.get("code") if isinstance(detail, dict) else None
            except (ValueError, UnicodeError):
                code = None
            waiting = error.code == 409 and code in {"WAITING_FOR_RUN", "WAITING_FOR_ANALYSIS"}
            transient = error.code in {429, 502, 503, 504}
            if (not waiting and not transient) or attempt == 89 or time.monotonic() >= deadline:
                raise RuntimeError(f"Run preparation rejected: {code or 'HTTP_' + str(error.code)}") from None
        except (urllib.error.URLError, TimeoutError):
            if attempt == 89 or time.monotonic() >= deadline:
                raise RuntimeError("Run preparation unavailable after bounded retries") from None
        time.sleep(2)
    raise RuntimeError("Run preparation exhausted retries")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["prepare", "handoff"])
    args = parser.parse_args()
    token, claims = oidc()
    context_path = Path("impacttrace-context.json")
    if args.operation == "prepare":
        body = {
            "repository": os.environ["GITHUB_REPOSITORY"],
            "repository_id": os.environ["GITHUB_REPOSITORY_ID"],
            "base_sha": os.environ["IMPACTTRACE_BASE_SHA"],
            "head_sha": os.environ["IMPACTTRACE_HEAD_SHA"],
            "actions_run_id": os.environ["GITHUB_RUN_ID"],
            "actions_run_attempt": os.environ["GITHUB_RUN_ATTEMPT"],
            "pull_request_number": int(os.environ["IMPACTTRACE_PR_NUMBER"]) if os.environ.get("IMPACTTRACE_PR_NUMBER") else None,
            "run_id": os.environ.get("IMPACTTRACE_RUN_ID") or None,
        }
        context = prepare_context(body, token)
        if not context.get("policy") or not context.get("fixture"):
            raise RuntimeError("Approve a policy and register a frozen fixture before execution.")
        context_path.write_text(json.dumps(context), encoding="utf-8")
        print("Resolved coordinator run", context["run_id"])
    else:
        context = json.loads(context_path.read_text())
        bundle = json.loads(Path("evidence_bundle.v1.json").read_text())
        body = {
            "run_id": context["run_id"], "repository": context["repository"],
            "repository_id": context["repository_id"], "base_sha": context["base_sha"],
            "head_sha": context["head_sha"], "merge_sha": context.get("merge_sha"),
            "actions_run_id": str(claims["run_id"]), "actions_run_attempt": str(claims["run_attempt"]),
            "workflow_ref": claims.get("job_workflow_ref") or claims["workflow_ref"],
            "harness_sha": context.get("harness_sha"), "evidence_bundle": bundle,
            "pull_request_number": int(os.environ["IMPACTTRACE_PR_NUMBER"]) if os.environ.get("IMPACTTRACE_PR_NUMBER") else None,
        }
        result = post("/v1/runner/artifacts", body, token)
        print("Server evaluated run", result["run_id"], result.get("decision"))


if __name__ == "__main__":
    main()
