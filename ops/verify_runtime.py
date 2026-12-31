"""Exercise queued replay and linked repair through a running local API."""
import argparse
import hashlib
import http.cookiejar
import json
import time
import urllib.request
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--output", default="artifacts/runtime-validation")
    parser.add_argument("--timeout", type=float, default=240)
    args = parser.parse_args()
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
    )

    def request(path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(
            args.url.rstrip("/") + path, data=data,
            headers={"Content-Type": "application/json"}
        )
        with opener.open(req, timeout=30) as response:
            return json.load(response)

    def wait(run_id):
        deadline = time.monotonic() + args.timeout
        while time.monotonic() < deadline:
            report = request("/v1/runs/" + run_id)
            if report["phase"] in ["complete", "system_error", "cancelled", "superseded"]:
                if report["phase"] != "complete":
                    raise RuntimeError(str(report.get("error_message") or report["phase"]))
                return report
            time.sleep(2)
        raise TimeoutError("Run did not finish: " + run_id)

    health = request("/health")
    if health["execution_mode"] != "controlled_local":
        raise RuntimeError("This proof is only for an isolated controlled local stack.")
    created = request("/v1/demo/start", {"domain": "commerce", "execute_synchronously": False})
    original = wait(created["run_id"])
    assert original["decision"] == "block", original.get("summary")
    assert any(f["classification"] == "regression" for f in original["findings"])
    (output / "regression.json").write_text(json.dumps(original, indent=2), encoding="utf-8")
    fixed_source = Path("examples/commerce/consumer/variants/checkout_a_fixed.py")
    digest = "sha256:" + hashlib.sha256(fixed_source.read_bytes()).hexdigest()
    created_fix = request("/v1/runs/" + original["id"] + "/verify", {
        "fix_digest": digest, "checkout_a_variant": "checkout_a_fixed"
    })
    fixed = wait(created_fix.get("id") or created_fix["run_id"])
    assert fixed["decision"] == "pass", fixed.get("summary")
    assert fixed["parent_run_id"] == original["id"]
    reread = request("/v1/runs/" + original["id"])
    assert reread["report_digest"] == original["report_digest"]
    (output / "repair.json").write_text(json.dumps(fixed, indent=2), encoding="utf-8")
    print(json.dumps({
        "regression_run": original["id"], "decision": original["decision"],
        "repair_run": fixed["id"], "repair_decision": fixed["decision"],
        "original_report_preserved": True,
    }, indent=2))


if __name__ == "__main__":
    main()
