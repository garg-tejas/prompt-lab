"""Create a PromptLab run, wait for it, and exit non-zero unless it clears the bar.

Standard library only, so the action needs no install step.
"""
import json
import os
import time
import urllib.error
import urllib.request

TERMINAL = ("completed", "failed", "cancelled")


def verdict(run: dict, metric: str, floor: float, min_coverage: float) -> tuple[bool, str]:
    """Decide from a finished run. A mean over a handful of surviving rows never passes."""
    summary = run.get("results_summary") or {}
    if run["status"] != "completed":
        return False, f"run ended as {run['status']}: {summary.get('error', 'no error recorded')}"
    stats = (summary.get("metrics") or {}).get(metric) or {}
    mean, scored = stats.get("mean"), stats.get("n", 0)
    eligible = (summary.get("metric_eligible_rows") or {}).get(metric)
    expected = len(eligible) if eligible is not None else summary.get("total_samples", 0)
    if mean is None or not expected:
        return False, f"{metric} has no scores in this run"
    detail = f"{metric} = {mean:.4f} on {scored}/{expected} rows (floor {floor}, coverage {min_coverage:.0%})"
    if scored / expected < min_coverage:
        return False, f"{detail}: too few rows were scored"
    if mean < floor:
        return False, f"{detail}: below the floor"
    return True, detail


def call(method: str, path: str, body=None) -> dict:
    request = urllib.request.Request(
        os.environ["PROMPTLAB_API_URL"].rstrip("/") + path,
        data=None if body is None else json.dumps(body).encode(),
        method=method,
        headers={
            "Authorization": f"Bearer {os.environ['PROMPTLAB_API_TOKEN']}",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode())


def wait(run_id: str, timeout_s: float, interval_s: float = 5) -> dict:
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            run = call("GET", f"/api/v1/eval-runs/{run_id}")
            if run["status"] in TERMINAL:
                return run
            state = run["status"]
        except urllib.error.HTTPError as exc:
            if exc.code < 500:
                raise
            state = f"HTTP {exc.code}"
        except urllib.error.URLError as exc:
            state = str(exc.reason)
        if time.monotonic() > deadline:
            raise SystemExit(f"run {run_id} did not finish within {timeout_s:.0f}s (last state: {state})")
        time.sleep(interval_s)


def main() -> None:
    env = os.environ
    min_coverage = float(env.get("PROMPTLAB_MIN_COVERAGE") or 0.95)
    created = call("POST", "/api/v1/eval-runs", {
        "name": env.get("PROMPTLAB_RUN_NAME") or "ci",
        "prompt_id": env["PROMPTLAB_PROMPT_ID"],
        "prompt_version_id": env["PROMPTLAB_PROMPT_VERSION_ID"],
        "dataset_id": env["PROMPTLAB_DATASET_ID"],
        "model_id": env["PROMPTLAB_MODEL_ID"],
        "judge_model_id": env["PROMPTLAB_JUDGE_MODEL_ID"],
        "config": {"concurrency": 4, "retry_count": 2, "min_coverage": min_coverage},
    })
    run = wait(created["id"], float(env.get("PROMPTLAB_TIMEOUT_MINUTES") or 20) * 60)
    passed, message = verdict(
        run, env["PROMPTLAB_METRIC"], float(env["PROMPTLAB_MIN_SCORE"]), min_coverage
    )
    if env.get("GITHUB_STEP_SUMMARY"):
        with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
            handle.write(f"### PromptLab: {'passed' if passed else 'failed'}\n\n{message}\n")
    if not passed:
        raise SystemExit(message)
    print(message)


if __name__ == "__main__":
    main()
