# PAIRFLINT — Market Intelligence for GitHub Actions

**Other scrapers collect data. PAIRFLINT helps you discover what the data is missing.**

**Less processing. More intelligence.**

[Try PAIRFLINT on Apify](https://apify.com/oaresh/pairflint-website-market-intelligence-scraper) | [PAIRFLINT AI Agent Exams](https://apify.com/oaresh/pairflint-ai-agent-exams)

Turn GitHub workflows into repeatable market and website intelligence. This GitHub Action connects to the published PAIRFLINT Actor through the official Apify API, waits for the run, and exports its structured dataset as a JSON artifact. Automate competitor research, price monitoring, public developer-issue discovery or web content collection without maintaining your own crawler.

[![PAIRFLINT: collect data, discover gaps](https://raw.githubusercontent.com/Oaresh10/pairflint-market-intelligence-action/main/pairflint-overview.png)](https://apify.com/oaresh/pairflint-website-market-intelligence-scraper)

## What you can automate

| Mode | Use it for |
| --- | --- |
| Website scraper | Public website content, SEO metadata, structured product and price data (when published in JSON-LD). |
| Hybrid intelligence | Website content plus public GitHub issue searches and candidate solution evidence. |
| Market research | Investigate public issue signals, open/closed reports and evidence URLs. |
| Change monitor | Compare published content, prices and availability across successive runs. |

![Four PAIRFLINT modes: website scraper, hybrid intelligence, market research and change monitoring](https://raw.githubusercontent.com/Oaresh10/pairflint-market-intelligence-action/main/pairflint-four-modes.png)

Market-gap signals are research leads, not proof of demand or verified solutions. JavaScript-only pages, access restrictions, missing markup and API limits can restrict coverage.

## Quick start

1. Open [the Actor](https://apify.com/oaresh/pairflint-website-market-intelligence-scraper) and test a small input in Apify.
2. Obtain an Apify API token in [Apify Console](https://console.apify.com/settings/integrations). Use a limited token with resource-specific Run and Read permissions for Actor ID `1Lou7e1UbWURixfHJ`, Restricted access, and access to default run storages enabled. Do not allow full-permission Actors. Rotate the secret before the token expires. For monitoring with a named snapshot, review any additional storage permission requirements.
3. In **your** GitHub repository, create an Actions secret named `APIFY_TOKEN` (Settings → Secrets and variables → Actions). Never put it in code, a workflow file or a public issue.
4. Copy [example-workflow.yml](example-workflow.yml) into `.github/workflows/pairflint-research.yml` in your repo. Run it manually from the Actions tab. It uploads the JSON file as a workflow artifact.

```yaml
name: PAIRFLINT intelligence
on: workflow_dispatch
permissions:
  contents: read
jobs:
  research:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - name: PAIRFLINT
        id: pairflint
        uses: Oaresh10/pairflint-market-intelligence-action@v1
        with:
          apify-token: ${{ secrets.APIFY_TOKEN }}
          max-charge-usd: '0.25'
          actor-input: |
            {
              "mode": "crawl",
              "startUrls": [{"url": "https://example.com/"}],
              "maxPages": 1,
              "maxDepth": 0,
              "maxRequests": 10
            }
      - uses: actions/upload-artifact@v4
        with:
          name: pairflint-results
          path: ${{ steps.pairflint.outputs.results-path }}
          retention-days: 7
```

Review the artifact's `summary` record and the action's `complete` output before treating the results as complete. Keep datasets private if they contain sensitive or proprietary material; collect only authorized public data.

## Example: targeted market-gap research

Use this as the `actor-input` JSON:

```json
{
  "mode": "hybrid",
  "startUrls": [{"url": "https://openai.github.io/openai-agents-python/mcp/"}],
  "issueQueries": ["MCP \"duplicate tool names\" in:title"],
  "solutionChecks": {
    "MCP \"duplicate tool names\" in:title": ["include_server_in_tool_names"]
  },
  "maxPages": 1,
  "maxDepth": 0,
  "maxIssuesPerQuery": 20,
  "maxRequests": 10
}
```

## Results in practice

![Actual market research sample: 20 public issues, six open and 14 closed but unverified](https://raw.githubusercontent.com/Oaresh10/pairflint-market-intelligence-action/main/pairflint-market-gap-example.png)

The example is a research lead from the Actor, not a validated measure of demand. Candidate solution evidence requires human review.

![Two measured Apify engine times and a controlled simulated-host concurrency benchmark](https://raw.githubusercontent.com/Oaresh10/pairflint-market-intelligence-action/main/pairflint-performance-example.png)

Timing figures reflect the specific tests on December 29, 2026, excluding container cold start and dataset upload. The controlled benchmark compares worker counts on the same simulated workload, not PAIRFLINT against competitors. Real-world performance varies.

## Example: scheduled competitor monitoring

Use your authorized public product URL, a stable and unique snapshot key, and the same scope on each run.

```json
{
  "mode": "monitor",
  "startUrls": [{"url": "https://example.com/"}],
  "snapshotKey": "my-repo-site-watch",
  "onlyChanges": true,
  "maxPages": 1,
  "maxDepth": 0,
  "maxRequests": 10
}
```

The first successful run establishes a baseline. Later runs compare against it. For scheduled workflows add a cron trigger and use a concurrency group with `cancel-in-progress: false`. Avoid overlapping runs sharing one snapshot key. Start with manual runs and review actual costs before scheduling.

## Inputs and outputs

| Input | Required | Default | Meaning |
| --- | --- | --- | --- |
| `apify-token` | Yes | — | Token passed as a secret using the Authorization header. |
| `actor-input` | Yes | — | JSON object described by the Actor input schema. |
| `max-charge-usd` | No | 0.50 | Per-run cost limit sent to Apify. |
| `timeout-seconds` | No | 180 | Remote run timeout (30–900 seconds). |
| `output-path` | No | pairflint-results.json | Relative JSON artifact path in the runner workspace. |

Outputs: `run-id`, `dataset-id`, `results-path`, `result-count`, `complete`. A successful run with budget exhaustion, errors or no final summary can return partial results with `complete=false`; the example workflow shows how to flag that condition. If the Actor fails, aborts or times out, the action fails. No raw API responses or credentials are printed.

## Cost and reliability

- This integration itself has no additional purchase price. PAIRFLINT Actor usage is billed by Apify according to its published pricing. See the [Actor pricing tab](https://apify.com/oaresh/pairflint-website-market-intelligence-scraper/pricing).
- Start with a small cap and small input. A cap is **per run**, not a monthly budget. Repeated scheduled runs and post-run storage reads can generate costs; GitHub runner and artifact usage are governed by your plan.
- The action uses limited permissions, the standard-library HTTPS client, bounded timeouts and paginated downloads. It never automatically retries a run-start POST, since this could initiate duplicate paid runs. Check the Console before rerunning after a connection failure.
- Data exports are limited to 50,000 rows or 150 MiB; oversized datasets fail explicitly. The action expects a Linux runner with Python 3.9+ and bash (such as `ubuntu-latest`).
- The published Actor is a separate service. This repository contains the integration wrapper, not the commercial scraping engine.

## Verify the integration

Run the offline tests with `python3 -m unittest -v test_pairflint_action`. These use mocked API responses and do not bill your Apify account. A live GitHub Actions smoke test successfully ran PAIRFLINT on a single public example page and exported its dataset. Test the workflow with your own Apify token and spending limit before enabling recurring runs.

[Start collecting and discovering with PAIRFLINT →](https://apify.com/oaresh/pairflint-website-market-intelligence-scraper)
