# Linked Bill Documents

![Linked Bill Documents](docs/example.png)

Home Assistant integration for bills whose email contains only a link to an interactive bill page. It downloads the PDF inside Home Assistant and delivers it, as a new email attachment, to the IMAP folder watched by Billy. Billy itself is not modified.

## How it works

1. Polls a configured IMAP source folder.
2. Matches sender/subject text.
3. Extracts HTTPS links and downloads only configured hosts/subdomains, including redirect checks.
4. If the link opens an HTML page, follows its PDF/download link.
5. Validates PDF signature/EOF and size.
6. Appends a copy with the PDF attached to the delivery folder.
7. Deduplicates by original message, subject and PDF hash.

## Setup

Install with HACS/Marketplace as a custom repository, restart Home Assistant, then add **Linked Bill Documents** under Settings → Devices & services.

Use an app password where your mail provider requires one. Set **Delivery folder for Billy** to the folder selected in Billy's IMAP source.

### Duferco example

- IMAP server: `imap.gmail.com`, port `993`, SSL on
- Source folder: `HomeAssistant` (or the folder/label receiving the original)
- Delivery folder: the folder Billy watches
- Sender contains: `noreply@dufercoenergia.com`
- Subject contains: `Fattura Nr.`
- Allowed hosts: `dufercoenergia.com, mailing-lists.it`

Keep Billy's existing Duferco parser mapped to the gas bill type. Test the first delivery in Billy's review queue before enabling automatic import.

## Security

No provider credentials are used. Downloads are HTTPS-only, host-allowlisted, size-limited and PDF-validated. IMAP credentials stay in the Home Assistant config entry.
