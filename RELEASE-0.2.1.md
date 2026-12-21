# Linked Bill Documents 0.2.1

- Resolve Koine interactive-bill pages (Duferco) through the public-access, document-info and media API instead of looking for a PDF anchor in the SPA shell.
- Upgrade allowlisted HTTP tracking links to HTTPS before downloading.
- Surface download failures in the status sensor and log instead of failing silently.

Duferco allowed hosts must include `backendebp.koinesolutions.it` in addition to `dufercoenergia.com, mailing-lists.it`.
