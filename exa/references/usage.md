# Search, content, and result handling

## Setup and interface

Install the bundled directory with `uv run --with /path/to/exa python ...` or
install it into a virtual environment. Import `exa`; do not install a similarly
named registry package as a substitute. Python 3.10+ and `httpx` are required.

The Python client checks `EXA_API_KEY` in the
current environment. Next it checks named assignments in `$PRIME_DOTENV`,
dedicated files such as `~/.prime/agent/keys/exa.key` and `~/.exa.env`,
then shared files including `~/.prime/agent/.env` and `~/.env`. Shared files
require a matching variable name. Only a dedicated file accepts a bare token.
Each lookup reads the current values without caching or exporting them.
Do not print keys or dump credential files.

## Modes and filters

| Mode | Category | Search type |
|---|---|---|
| `auto` | Unrestricted | `auto` |
| `lite` | Unrestricted | `lite` |
| `code`, `github` | `github` | `auto` |
| `company`, `lead`, `lead-generation`, `websets` | `company` | `auto` |
| `financial` | `financial report` | `auto` |
| `people` | `people` | `auto` |
| `paper`, `research`, `publication` | `publication` | `auto` |
| `personal-site`, `personal` | `personal site` | `auto` |
| `news` | `news` | `auto` |

Check `modes()` for aliases. `people` rejects published dates and
`exclude_domains`. `company` rejects published dates and may use
`exclude_domains`. Unknown categories fall back to unfiltered search with a
warning. `num_results` is 1–100.

`search_type` is open. Recommended: `lite`, `auto` (default), `deep`. Also
`deep-lite`. Legacy `instant` and `fast` still send and warn (use `lite`);
`deep-reasoning` still sends and warns (use `deep`). `magic` warns and is sent
as `deep`. Any other non-empty string is sent through. `semantic` is not an alias.

`lite` is cached-only: $4 per 1k requests for up to 10 results, plus $1 per 1k
results above 10 ([changelog](https://exa.ai/docs/changelog)). `auto` is $7 per
1k ([Exa 3.0](https://exa.ai/blog/exa-3)). It accepts `query`, `objective`,
`user_identifier`, `category`, `num_results`, `decisions`, highlights, text, `snapshot_as_of`,
`user_location`, domain filters, published dates, `moderation`, and `compliance`
([OpenAPI](https://exa.ai/docs/exa-spec.yaml)). Freshness, summary, synthesis,
and extra queries raise `ExaBadRequestError` locally. `search_lite(query, ...)` forces `lite` and rejects any other `search_type`. `search_near(query, user_location, ...)` requires a country code or `{latitude, longitude}`. `fetch_snapshot(urls, snapshot_as_of=...)` reads the stored page and never live-fetches.

- `objective`: ranking goal, max 4096 characters.
- `user_location`: a 2-letter ISO country code, or `{country?, latitude, longitude}`. Latitude and longitude go together; coordinates do not set a country.
- `user_identifier`: 1–64 `[A-Za-z0-9_-]`, no personal data. It does not change results. Also on `fetch`, `answer`, `stream_answer`, and `agent`.
- `include_domains` / `exclude_domains`: host lists. `start_published_date` / `end_published_date`: ISO bounds.
- `moderation=True` filters unsafe content. `compliance="hipaa"` requests cache-only retrieval.

Deprecated kwargs still send and raise `DeprecationWarning`: `start_crawl_date` / `end_crawl_date` (ignored), `text_include` / `text_exclude` (wire fields `includeText` / `excludeText`), `livecrawl` (use `max_age_hours`), `context`, search `subpages` / `subpage_target` (still valid on `fetch`), `extras_rich_links`, and `extras_code_blocks`. `use_autoprompt=True` sends autoprompt; `False` omits the field.

## Decisions

Pass `decisions` to `search`, `search_lite`, `search_near` or `run` to ask up to
100 named questions about the results. The optional `decisionPrompt` applies
to all questions. Use `output_schema` alongside Decisions for synthesis on Auto
or Deep. HIPAA requests cannot use Decisions.

```python
questions = {
    "supported": {"type": "noul", "instructions": "Does the library support Python 3.12?"},
    "status": {"type": "choice", "instructions": "What is its release status?",
               "criteria": {"stable": "A stable release", "preview": "An alpha or beta release"}},
    "fit": {"type": "score", "instructions": "Rate the documentation.",
            "criteria": ["Incomplete", "Complete", "Includes worked examples"]},
}
hits = exa.search_lite("httpx Python client docs", decisions={"questions": questions})
for name, answer in (hits.decisions or {}).get("answers", {}).items():
    if answer["type"] == "refusal":
        print(name, "unanswered")
    else:
        print(name, answer)
```

Preserve probabilities, confidence, and score legends. A refusal leaves a question
unanswered. Check primary sources before relying on model judgments.
[Question types and limits](https://exa.ai/docs/search/decisions)

## Timeouts and cancellation

`timeout` on a call is seconds (a number stays a number). `RequestTimeout(total, connect=, read=, write=, pool=)` or a dict with those keys sets httpx phases. A timeout raises `ExaTimeoutError` (`phase` is `connect`, `read`, `write`, `pool`, or `total`). `CancelToken` aborts one call: `token.cancel(reason)` closes that call's private client and raises `ExaCancelledError`. `with RequestScope(cancel=token):` covers every request in the block. An explicit `cancel=` wins over the scope. Uncancelled calls keep the shared client.

## Content retrieval

Request just enough content for the next decision:

```python
results = exa.search("incremental view maintenance benchmark", num_results=5,
                     with_highlights=True)
urls = [r.url for r in results][:3]
pages = exa.fetch(urls=urls, include_meta=True, max_characters=6000)
for page in pages["results"]:
    print(page.get("url"), page.get("status"), page.get("error"))
    print(page.get("text"))

cached = exa.search(
    "nearest pharmacy open now", mode="lite", num_results=5,
    objective="Prefer pages that name hours and a street address.",
    user_location={"latitude": 37.77, "longitude": -122.42},
    with_highlights=True,
)
print(cached.notices)
print(cached.to_agent())
```

Use exactly one of `urls` or `ids`. `include_meta=True` guarantees an envelope
with `results`, `request_id`, `cost_dollars`, and `search_time_ms`; metadata can
be null. Without it, `fetch` returns a list or a formatted string for a single
plain-text result—even when the input was a one-element list.

`mode="text"` retrieves text; `markdown` requests fuller text rendering rather
than guaranteeing faithful Markdown; `highlights` and `summary` request excerpts
and generated summaries. Use `with_highlights`, `highlights_query`,
`with_summary`, `summary_query`, and `summary_schema` for targeted extraction.
`max_characters` and highlight caps are 1–1000000 and can truncate evidence.
[Dynamic Highlights](https://exa.ai/docs/search/highlights) is the default when
requesting excerpts. Use `highlights_max_characters` for a per-URL limit.
Explicit legacy `highlights_dynamic` and `highlights_verbosity` still send the
old header and cannot be combined with a character cap.

[Snapshot](https://exa.ai/docs/search/snapshot) accepts an ISO date (midnight UTC)
or timestamp. Use Auto or Lite and omit freshness, live crawl and subpage
options. Deep search cannot use Snapshot. Published-date filters can be ignored.
Check `IGNORED_FIELD` diagnostics alongside hits. Archive the original response
when exact replay matters. A cutoff alone cannot freeze ranking.

`.warnings` are logged as `ExaWarning`. Ignored publication filters also appear
in `run()` and `to_agent()`. Other diagnostics stay in `to_meta()`. `.notices`
travel with the results. `resolved_search_type` may be empty.
Product, local-business, sports, weather, market, flight, event, transit, and
podcast coverage is natural-language index coverage, not a new category.

Advanced options include `text_verbosity`, `include_sections`, `exclude_sections`,
`include_html_tags`, `subpages`, `subpage_target`, `extras_links`,
`extras_image_links`, `extras_rich_links`, `extras_rich_image_links`, and
`extras_code_blocks`. Sections and subpages may be absent. Inspect the relevant
function signature: not every operation accepts every content option.

`max_age_hours` requests content freshness. `livecrawl` and `livecrawl_timeout` still send and warn; prefer `max_age_hours`.
The client documents `max_age_hours=0` as fresh and `-1` as cache-only; inspect
returned status/source rather than assuming a crawl succeeded. `compliance`
is a server feature request, not a certification of the caller's workflow.

## Results, entities, and exports

`SearchResults` supports iteration, indexing, and `len`. Each `Result` has
`title`, `url`, `published_date`, `author`, `score`, optional content, and `raw`.
Use `to_agent()` for compact output, `to_dicts()` or `to_json()` for processing,
and `to_markdown()` for a readable list. Compact output is not a strict token
budget or a lossless substitute for `raw`.

`entities()` deduplicates profiles; `entity_search()` searches and builds a roster.
`entity_summary()` normalizes one record, `entity_type()` reads its kind, and
`entity_schema()` inspects available fields. Entity arrays are optional even
with a category. IDs help join records; verify identity and important financial
or employment claims against source pages. `company_dossier()` composes a company
search and optional page fetch; its first match need not be the official website.

`domains()` / `top_domains()` reveal concentration; domain extraction uses a
heuristic rather than a public suffix list. `top_terms()` counts title terms.
`merge_searches()` and `deep_research()` deduplicate URLs and use query-hit counts;
repetition is relevance evidence, not independent confirmation. `news_roundup()`
runs one query per day-window; repeated hits are not proof of a trend.
`diff_results()` compares URL membership and selected metadata, not whole pages.

`search_to_jsonl()` uses the standard library. `to_dataframe()` and
`search_to_csv()` need optional `pandas`; `to_xlsx()` also needs an Excel writer
such as `openpyxl`. Request those dependencies only for the export being used.
`to_meta()`, `total_cost()`, and `cost_breakdown()` preserve reported usage;
missing costs are unknown, not zero. Aggregated search times are summed request
latencies, not elapsed wall time.

## Errors and API drift

Catch `ExaAuthError`, `ExaBadRequestError`, `ExaPlanError`, `ExaNotFoundError`,
`ExaRateLimitError`, and `ExaServerError` as appropriate (all derive from
`ExaError`). For rate limits and transient failures, check
`exc.retry_after_seconds`. If the provider requests more than eight seconds,
the client returns the error immediately and leaves the wait to the caller.
Do not repeatedly
retry auth, validation, or entitlement errors. Correct parameters or use an
available path while stating the limitation. For uncertain writes, inspect the
existing resource before retrying creation.

Error detail is read defensively: when a non-2xx response's body is not valid
JSON (an HTML error page, a CDN banner, or a truncated body), the raw text is
included in the raised message rather than crashing the parse. Only idempotent
requests (GET, or explicitly marked) are retried, so state-creating POST/PATCH/DELETE
calls are never double-sent.

Use the [official Exa documentation](https://exa.ai/docs) to verify changing
endpoint support; the bundled [module](../src/exa/__init__.py) determines Python
signatures. A wrapper's existence does not guarantee a plan permits its endpoint.
