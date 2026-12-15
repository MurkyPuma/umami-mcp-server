# Changelog

## 0.5.0

### Added
- **`filters` on stats, metrics, the pageview series, event data and
  `run_report`.** Any dashboard field (country, device, path, referrer, utm...),
  with Umami's operator prefixes, so a figure can leave out bot countries or read
  one section of a site without saving a segment first. An unknown field is an
  error, because Umami ignores one and returns the unfiltered figure.

### Fixed
- **The documented operators.** `s.` and `ns.` were described as "starts with";
  Umami means "is set" and answers 500 for them on 3.1.0. A prefix is
  `re.^/blog/`.

## 0.4.0

### Added
- **Write tools.** `run_report` computes a funnel, goal, journey, retention, UTM,
  attribution or breakdown report without saving it; `save_report`,
  `list_reports` and `delete_report` manage the saved ones. `save_segment`,
  `list_segments`, `delete_segment` and `save_link`, `list_links`, `delete_link`
  do the same for segments and tracked links. Shapes follow Umami 3.1's API.
- **`segment_id` and `exclude_bounce` on `get_website_stats` and
  `get_website_metrics`**: apply a saved segment, or drop single-pageview
  (0-second) visits, as the dashboard's "Exclude bounce" checkbox does.

## 0.3.0

### Fixed
- **Installs and CI work again.** `mcp` 2.x renamed `FastMCP` and dropped
  `mcp.server.fastmcp`, so an unpinned `mcp>=1.2.0` resolved to 2.x and the server
  would not start. Pinned to `mcp>=1.2.0,<2` until the server moves to the v2 API.

### Added
- **`get_event_data`.** Custom event data was invisible: a tally said
  `feature-opened` fired 51 times but not which feature. With no arguments it lists
  every (event, property) pair that carried data; with `event_name` and
  `property_name` it returns that property's values and counts.
- **Hostname as a dimension and a filter.** `get_website_metrics` accepts
  `type="hostname"`, and it and `get_website_stats` take an optional `hostname`, so
  one Umami site that tracks several hosts (a marketing site and an app) can be
  read one host at a time.

## 0.2.2

### Fixed
- **The event-name filter on `get_session_ids` / `get_docs` works again.** The event
  name was sent to `/api/websites/{id}/events` as the `query` parameter, which current
  Umami interprets as the *URL query-string* filter (not a text search), so filtered
  calls matched the wrong events or nothing at all. The client now sends the `event`
  parameter (exact match on `event_name`) and additionally re-checks `eventName` on
  each returned row, so older self-hosted Umami versions that ignore the `event`
  parameter on this endpoint no longer silently return every session.

## 0.2.1

### Fixed
- **`get_website_metrics` with `type="url"` no longer 400s.** Current Umami renamed
  the page-path breakdown metric from `url` to `path` (and dropped `host`), so the
  long-standing `type=url` request now returns `400 Bad request`. The client maps the
  legacy `url` to `path` so existing callers and prompts keep working.

### Added
- **More metric dimensions.** `get_website_metrics` now accepts the current Umami set:
  `path`, `entry`, `exit`, `title`, `query`, plus `language` alongside the existing
  `referrer`, `browser`, `os`, `device`, `country`, and `event`.

## 0.2.0 (Modernized rewrite)

A ground-up modernization of the original
[`jakeyShakey/umami_mcp_server`](https://github.com/jakeyShakey/umami_mcp_server)
(Feb 2025). Same idea, rebuilt to be lighter, safer, and tested.

### Changed
- **Migrated to FastMCP.** Replaced the low-level `mcp.server.Server` implementation
  (~350 lines of hand-written JSON Schema) with the modern `FastMCP` API. Tool schemas
  are now generated from type hints and docstrings.
- **Async Umami client.** Rewrote the synchronous `requests` client as an
  `httpx.AsyncClient` so it no longer blocks the MCP event loop. The `httpx` dependency
  was already declared but unused.
- **No import-time side effects.** Config is now resolved lazily; importing the package
  no longer requires credentials or a successful Umami login (the original raised at
  import time and logged in during module import).
- **Dates are interpreted as UTC.** The original used a naive `datetime.timestamp()`,
  which silently used the host's local timezone, so the same query produced different
  ranges on different machines. Conversions are now UTC and deterministic.
- **Lighter, optional dependencies.** The core install is now just `mcp`, `httpx`, and
  `python-dotenv`. Heavy features moved behind extras:
  - `pip install umami-mcp-server[rag]` for semantic journey search (`get_docs`).
  - `pip install umami-mcp-server[screenshot]` for rendered screenshots (`get_screenshot`).

### Removed
- **Dropped crawl4ai.** `get_html` is now a direct `httpx` GET (no headless browser, no
  `crawl4ai-setup` subprocess on startup). `get_screenshot` uses Playwright behind the
  optional `screenshot` extra.
- **Dropped the langchain + faiss + scikit-learn stack** for RAG in favor of
  `sentence-transformers` + a few lines of NumPy. Same capability, far fewer
  dependencies, no deprecated `get_relevant_documents` calls.
- **Removed unused dependencies** `langchain-openai` and `openai` (declared but never
  imported).

### Fixed
- **RAG result contamination.** The original kept a module-level FAISS index and *added*
  to it on every call without clearing it, so repeated `get_docs` calls leaked chunks
  from earlier, unrelated queries. Each call is now self-contained.
- **Session-ID pagination crash.** The pagination loop ran on `while True` and raised a
  `TypeError` if a page came back empty/`None`. It now guards empty payloads and caps the
  page count.
- **`None` query params** are dropped instead of being sent as the literal string
  `"None"`.

### Added
- A `pytest` suite (dates, config, async client with `httpx.MockTransport`, server
  registration + graceful degradation, RAG helpers) and a GitHub Actions CI workflow
  (ruff + pytest).
- API-key authentication (`UMAMI_API_KEY`, sent as `x-umami-api-key`) alongside the
  existing username/password flow, with a transparent single re-login on token expiry.
