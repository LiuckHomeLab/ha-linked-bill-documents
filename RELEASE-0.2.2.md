# Linked Bill Documents 0.2.2

- Fix Koine interactive-bill resolution: parse public-access/document JSON bodies even when Koine omits the JSON Content-Type (aiohttp `response.json()` rejected them).
- Trust the fixed Koine backend automatically when the bill page host is allowlisted, so configurations created before 0.2.1 work without adding `backendebp.koinesolutions.it` manually.
- Stop failing silently: no allowlisted link, missing PDF link, non-PDF downloads and redirect errors now set the status sensor to `error`, increment `errors`, expose `last_error`, and log a warning.
- Retry a transient download timeout or HTTP 5xx once, and stream downloads in chunks with the configured size limit.
