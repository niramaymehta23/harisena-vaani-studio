"""Budget kill switch (deployed by deploy/guardrails.sh as a Cloud Run function on the budget's Pub/Sub topic).

When the month's cost reaches the budget it cancels any GPU job still running (what costs the most) and takes the
website offline (removes public access, as by hand on 11 Nov 2026), if it is armed (KILLSWITCH_ARMED=1, see
deploy/config.sh); unarmed, it only logs what it would have done. Nothing is deleted. Each step is tried even when
another failed, and a step that failed makes the function fail, so its logs say so. To bring the site back, run
deploy/deploy.sh, or the add-iam-policy-binding command in docs/deploy-cloud-run.md once you have raised the budget.
"""

import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request

import functions_framework

API = "https://run.googleapis.com/v2"
TOKEN_URL = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token"
FAILURES = (OSError, ValueError, KeyError, TypeError)  # urllib's errors are OSErrors; a malformed answer the others


def _token() -> str:
    request = urllib.request.Request(TOKEN_URL, headers={"Metadata-Flavor": "Google"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read())["access_token"]


def _call(method: str, url: str, body: dict | None = None) -> dict:
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    request.add_unredirected_header("Authorization", f"Bearer {_token()}")  # never on to a redirect's address
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read() or b"{}")


def running_executions(project: str, region: str, job: str) -> list[str]:
    """The names of the GPU job's executions that have not finished, from every page of the list."""
    url = f"{API}/projects/{project}/locations/{region}/jobs/{job}/executions"
    names, page = [], ""
    while True:
        answer = _call("GET", f"{url}?pageToken={urllib.parse.quote(page)}" if page else url)
        names += [
            execution["name"] for execution in answer.get("executions", []) if not execution.get("completionTime")
        ]
        page = answer.get("nextPageToken")
        if not page:
            return names


def cancel_gpu_jobs(project: str, region: str, job: str, done: list[str], failed: list[str]) -> None:
    try:
        names = running_executions(project, region, job)
    except FAILURES as error:
        failed.append(f"could not list the GPU job's executions ({error})")
        return
    for name in names:
        short = name.rsplit("/", 1)[-1]
        try:
            _call("POST", f"{API}/{name}:cancel", {})
            done.append(f"cancelled {short}")
        except urllib.error.HTTPError as error:
            if error.code not in {400, 404, 409}:  # those: finished meanwhile
                failed.append(f"could not cancel {short} ({error})")
        except FAILURES as error:
            failed.append(f"could not cancel {short} ({error})")


def remove_public_access(project: str, region: str, service: str, done: list[str], failed: list[str]) -> None:
    resource = f"{API}/projects/{project}/locations/{region}/services/{service}"
    try:
        policy = _call("GET", f"{resource}:getIamPolicy")
        bindings = policy.get("bindings", [])
        public = False
        for binding in bindings:
            if binding.get("role") == "roles/run.invoker" and "allUsers" in binding.get("members", []):
                binding["members"] = [m for m in binding["members"] if m != "allUsers"]
                public = True
        if public:
            policy["bindings"] = [b for b in bindings if b.get("members")]
            _call("POST", f"{resource}:setIamPolicy", {"policy": policy})
            done.append("removed public access from the website")
    except FAILURES as error:
        failed.append(f"could not remove public access from the website ({error})")


def take_offline(project: str, region: str, service: str, job: str) -> tuple[list[str], list[str]]:
    """Cancel running GPU executions, then remove public access from the website; return what was done and what
    failed. The GPU goes first: it costs the most, and it is not stopped by the website going offline."""
    done: list[str] = []
    failed: list[str] = []
    cancel_gpu_jobs(project, region, job, done, failed)
    remove_public_access(project, region, service, done, failed)
    return done, failed


@functions_framework.cloud_event
def stop_spending(cloud_event):
    message = json.loads(base64.b64decode(cloud_event.data["message"]["data"]))
    cost, budget = float(message.get("costAmount", 0)), float(message.get("budgetAmount", 0))
    if not budget or cost < budget:
        print(f"Spent {cost:.2f} of {budget:.2f}: nothing to do.")
        return
    if os.environ.get("KILLSWITCH_ARMED") != "1":
        print(f"Budget used up ({cost:.2f} of {budget:.2f}), but the kill switch is not armed: nothing was changed.")
        return
    done, failed = take_offline(
        os.environ["PROJECT_ID"], os.environ["REGION"], os.environ["SERVICE"], os.environ["GPU_JOB"]
    )
    print(f"Budget used up ({cost:.2f} of {budget:.2f}): {'; '.join(done) or 'already offline'}.")
    if failed:
        raise RuntimeError(f"The kill switch did not finish: {'; '.join(failed)}.")
