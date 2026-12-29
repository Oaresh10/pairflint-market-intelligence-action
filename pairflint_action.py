"""Public PAIRFLINT API integration. Python 3.9+ standard library only."""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

BASE = "https://api.apify.com/v2"
ACTOR = "oaresh~pairflint-website-market-intelligence-scraper"
TERMINAL = {"SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"}
PAGE_SIZE = 250
MAX_RESPONSE_BYTES = 24 * 1024 * 1024
MAX_EXPORT_BYTES = 150 * 1024 * 1024
MAX_EXPORT_ROWS = 50_000


class ActionError(RuntimeError):
    pass


class NoRedirect(HTTPRedirectHandler):
    # Never forward the bearer token to another destination.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def parse_config(env):
    token = env.get("PAIRFLINT_TOKEN", "").strip()
    if not token or any(c.isspace() for c in token):
        raise ActionError("Set a nonempty Apify API token via a repository secret.")
    try:
        payload = json.loads(env.get("PAIRFLINT_INPUT", ""), parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    except (ValueError, TypeError):
        raise ActionError("actor-input must be valid JSON.") from None
    if not isinstance(payload, dict):
        raise ActionError("actor-input must be a JSON object.")
    mode = payload.get("mode", "hybrid")
    if mode not in ("crawl", "hybrid", "market", "monitor"):
        raise ActionError("Invalid PAIRFLINT mode.")
    urls, queries = payload.get("startUrls", []), payload.get("issueQueries", [])
    if not isinstance(urls, list) or not isinstance(queries, list):
        raise ActionError("startUrls and issueQueries must be arrays.")
    if mode in ("crawl", "monitor") and not urls:
        raise ActionError("This mode requires startUrls.")
    if mode == "market" and not queries:
        raise ActionError("Market mode requires issueQueries.")
    if mode == "hybrid" and not (urls or queries):
        raise ActionError("Hybrid mode requires startUrls or issueQueries.")
    if mode == "monitor" and not str(payload.get("snapshotKey", "")).strip():
        raise ActionError("Monitor mode requires a persistent snapshotKey.")
    try:
        cap = Decimal(env.get("PAIRFLINT_MAX_CHARGE", "0.50"))
        if not cap.is_finite() or not 0 < cap <= 1000:
            raise ValueError
        seconds = int(env.get("PAIRFLINT_TIMEOUT", "180"))
        if not 30 <= seconds <= 900:
            raise ValueError
    except (InvalidOperation, ValueError):
        raise ActionError("Use max-charge-usd > 0 and <= 1000, and timeout-seconds 30–900.") from None
    workspace = Path(env.get("GITHUB_WORKSPACE", os.getcwd())).resolve()
    raw_path = env.get("PAIRFLINT_OUTPUT_PATH", "pairflint-results.json")
    if not raw_path or any(ord(c) < 32 or ord(c) == 127 for c in raw_path):
        raise ActionError("Invalid output-path.")
    candidate = Path(raw_path)
    if candidate.is_absolute() or ".." in candidate.parts or candidate.suffix.lower() != ".json":
        raise ActionError("output-path must be a relative .json path inside the workspace.")
    out = (workspace / candidate).resolve()
    if not out.is_relative_to(workspace):
        raise ActionError("output-path resolves outside the workspace.")
    return token, payload, format(cap, "f"), seconds, workspace, out


def checked_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
        raise ActionError("Apify returned an invalid identifier.")
    return value


def data_object(result):
    if not isinstance(result, dict) or not isinstance(result.get("data"), dict):
        raise ActionError("Unexpected Apify API response.")
    return result["data"]


class Apify:
    def __init__(self, token):
        self.token = token
        self.opener = build_opener(NoRedirect())

    def request(self, method, endpoint, query=None, payload=None):
        if not endpoint.startswith("/") or endpoint.startswith("//"):
            raise ActionError("Invalid API endpoint.")
        url = BASE + endpoint + ("?" + urlencode(query) if query else "")
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8") if payload is not None else None
        headers = {"Authorization": "Bearer " + self.token, "Accept": "application/json", "User-Agent": "PAIRFLINT-GitHub-Action/1.0"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        # Retry safe reads only; never retry a POST that could start another paid run.
        attempts = 3 if method == "GET" else 1
        for attempt in range(attempts):
            try:
                with self.opener.open(Request(url, data=body, headers=headers, method=method), timeout=40) as resp:
                    raw = resp.read(MAX_RESPONSE_BYTES + 1)
                    if len(raw) > MAX_RESPONSE_BYTES:
                        raise ActionError("API response exceeded the action size limit.")
                    return json.loads(raw), resp.headers
            except HTTPError as e:
                if method == "GET" and (e.code == 429 or 500 <= e.code <= 599) and attempt + 1 < attempts:
                    time.sleep(min(2 ** attempt, 5))
                    continue
                # Include only a validated machine-readable error type, not raw API text,
                # headers, request payloads or secrets.
                error_type = ""
                try:
                    obj = json.loads(e.read(8192))
                    candidate = obj.get("error", {}).get("type", "")
                    if isinstance(candidate, str) and re.fullmatch(r"[a-z0-9-]{1,80}", candidate):
                        error_type = f" ({candidate})"
                except (OSError, ValueError, TypeError, AttributeError):
                    pass
                operation = ("starting run" if method == "POST" and endpoint.endswith("/runs")
                             else "reading dataset" if endpoint.startswith("/datasets/")
                             else "checking or managing run")
                raise ActionError(f"Apify API returned HTTP {e.code}{error_type} while {operation}. Check token permissions, credits and Actor input.") from None
            except (URLError, TimeoutError, OSError):
                if method == "GET" and attempt + 1 < attempts:
                    time.sleep(2 ** attempt)
                    continue
                raise ActionError("Apify API connection failed. A run-start request may already have reached Apify; check Console before retrying.") from None
            except (ValueError, UnicodeError):
                raise ActionError("Apify API returned invalid JSON.") from None
        raise ActionError("API request failed.")

    def start(self, payload, cap, seconds):
        result, _ = self.request("POST", "/actors/" + quote(ACTOR, safe="~") + "/runs",
                                 {"maxTotalChargeUsd": cap, "timeout": seconds,
                                  "waitForFinish": 0, "restartOnError": "false",
                                  "forcePermissionLevel": "LIMITED_PERMISSIONS"}, payload)
        return data_object(result)

    def get_run(self, run_id):
        result, _ = self.request("GET", "/actor-runs/" + quote(checked_id(run_id), safe=""))
        return data_object(result)

    def abort(self, run_id):
        self.request("POST", "/actor-runs/" + quote(checked_id(run_id), safe="") + "/abort")

    def dataset_page(self, dataset_id, offset):
        result, headers = self.request("GET", "/datasets/" + quote(checked_id(dataset_id), safe="") + "/items",
                                       {"format": "json", "offset": offset, "limit": PAGE_SIZE, "clean": "false"})
        if not isinstance(result, list) or not all(isinstance(x, dict) for x in result):
            raise ActionError("Unexpected dataset response.")
        total_header = headers.get("X-Apify-Pagination-Total")
        try:
            total = int(total_header) if total_header is not None else None
            if total is not None and total < 0:
                raise ValueError
        except ValueError:
            raise ActionError("Invalid dataset pagination header.") from None
        return result, total


def wait_for_run(client, run, seconds, clock=time.monotonic, pause=time.sleep):
    run_id = checked_id(run.get("id"))
    deadline = clock() + seconds + 60  # allow startup and final storage writes
    while run.get("status") not in TERMINAL:
        if clock() >= deadline:
            try:
                client.abort(run_id)
            except ActionError:
                print("Could not request abort; check Apify Console. The remote timeout is still configured.")
            raise ActionError("Timed out waiting for the Actor run.")
        pause(3)
        run = client.get_run(run_id)
    if run["status"] != "SUCCEEDED":
        raise ActionError("Actor did not succeed (" + str(run["status"]) + "). Inspect the run in Apify Console.")
    return run


def export_dataset(client, dataset_id, target):
    """Page through results, write atomically, detect partial/limited results."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    count = 0
    summary = None
    highest_total = 0
    lower_total_seen = False
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=target.parent, prefix=".pairflint-", suffix=".tmp", delete=False) as f:
            tmp = Path(f.name)
            f.write(b"[\n")
            while True:
                rows, total = client.dataset_page(dataset_id, count)
                if total is not None:
                    highest_total = max(highest_total, total)
                    if total > MAX_EXPORT_ROWS:
                        raise ActionError("Dataset exceeds the 50,000-row export limit; use a narrower run.")
                if not rows:
                    if count < highest_total:
                        raise ActionError("Dataset returned an incomplete page.")
                    break
                for row in rows:
                    if count >= MAX_EXPORT_ROWS:
                        raise ActionError("Dataset exceeds the 50,000-row export limit.")
                    encoded = json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
                    if f.tell() + len(encoded) + 4 > MAX_EXPORT_BYTES:
                        raise ActionError("Dataset exceeds the 150 MiB export limit; use a narrower run.")
                    f.write((b",\n" if count else b"") + encoded)
                    count += 1
                    if row.get("type") == "summary":
                        summary = row
                # Some API responses report a total smaller than the actual returned
                # records. Always advance by the actual row count and confirm the
                # end with an empty page, instead of discarding valid records.
                if total is not None and count > total:
                    lower_total_seen = True
            f.write(b"\n]\n")
        os.replace(tmp, target)
        tmp = None
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
    if lower_total_seen:
        print("Notice: reported dataset total was smaller than the returned rows; exported all rows through the final empty page.")
    complete = bool(summary and summary.get("completeWithinConfiguredScope") is True
                    and summary.get("errors") == 0 and summary.get("chargeLimitReached") is False)
    return count, complete


def execute(env, client_factory=Apify):
    token, payload, cap, seconds, workspace, target = parse_config(env)
    client = client_factory(token)
    run = client.start(payload, cap, seconds)
    run_id = checked_id(run.get("id"))
    print("PAIRFLINT Actor run: " + run_id, flush=True)
    run = wait_for_run(client, run, seconds)
    dataset_id = checked_id(run.get("defaultDatasetId"))
    count, complete = export_dataset(client, dataset_id, target)
    relative = target.relative_to(workspace).as_posix()
    outputs = {"run-id": run_id, "dataset-id": dataset_id, "results-path": relative,
               "result-count": str(count), "complete": str(complete).lower()}
    if env.get("GITHUB_OUTPUT"):
        with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            for key, value in outputs.items():
                f.write(f"{key}={value}\n")
    print(f"Exported {count} records. Complete within configured scope: {complete}.")
    return outputs


if __name__ == "__main__":
    try:
        execute(os.environ)
    except ActionError as exc:
        # Only fixed, sanitized diagnostic messages; never print HTTP bodies or the token.
        print("PAIRFLINT: " + str(exc), file=sys.stderr)
        sys.exit(1)
    except (OSError, ValueError, TypeError):
        print("PAIRFLINT: Unable to validate or write the result. Check workspace and Actor output.", file=sys.stderr)
        sys.exit(1)
