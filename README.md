# Linked Bill Documents

![Linked Bill Documents](custom_components/linked_bill_documents/brand/logo.png)

![Linked Bill Documents](docs/example.png)

Home Assistant integration for bills whose email contains only a link to an
interactive bill page. Detection is done by Home Assistant's built-in **IMAP**
integration; this integration only downloads the PDF inside Home Assistant
and delivers it, as a new email attachment, to the IMAP folder watched by
Billy. Billy itself is not modified, and no mailbox password is entered twice.

## How it works

1. The native IMAP integration watches the bill folder and fires an
   `imap_content` event for each new matching email.
2. This integration checks sender/subject, then reads the full body with the
   native `imap.fetch` action (HTML part included when needed).
3. It extracts links, upgrades allowlisted HTTP tracking links to HTTPS, and downloads only configured hosts/subdomains,
   including redirect checks. If the link opens an HTML page, it follows its
   PDF/download link. Koine interactive-bill pages (Duferco) are resolved through their public-access/document/media API. When the bill page host is allowlisted, the fixed Koine backend is trusted for that resolver even in older configurations that do not list it yet.
4. It validates PDF signature/EOF and size, deduplicates by subject + link,
   and appends a copy with the PDF attached to Billy's delivery folder,
   reusing the credentials of the selected native IMAP account (the native
   integration has no append action).

The delivered email keeps the original sender and subject, so Billy's
existing parser mapping keeps working. Its body contains no link, so it
cannot retrigger the download.

## Setup

1. Add Home Assistant's **IMAP** integration
   (Settings → Devices & services → Add integration → IMAP) on the folder
   receiving the bill emails, with a search that matches only those bills.
2. Install this integration with HACS/Marketplace as a custom repository,
   restart Home Assistant, then add **Linked Bill Documents**.
3. Pick the IMAP account, set **Delivery folder for Billy** to the folder
   selected in Billy's IMAP source, and list the allowed download hosts.

### Duferco example

Native IMAP entry:

- Server `imap.gmail.com`, port `993`, Gmail app password
- Folder: `HomeAssistant`
- Search: `FROM "noreply@dufercoenergia.com" SUBJECT "Fattura Nr."`

Linked Bill Documents entry:

- IMAP account: the entry above
- Delivery folder: the folder Billy watches (e.g. `HomeAssistant`)
- Sender contains: `noreply@dufercoenergia.com`
- Subject contains: `Fattura Nr.`
- Allowed hosts: `dufercoenergia.com, mailing-lists.it` (the fixed Koine backend is added automatically for interactive-bill resolution)

Keep Billy's existing Duferco parser mapped to the gas bill type. Test the
first delivery in Billy's review queue before enabling automatic import.
Note: on startup the native IMAP integration reports the latest matching
email, so the most recent bill may be delivered once after setup;
deduplication prevents repeats afterwards.

## Automation instead of the built-in listener

No automation is needed, but the same download/delivery is available as the
`linked_bill_documents.process` action, usable from the automation editor
(trigger: Event `imap_content`, action: Linked Bill Documents → Process
bill link) with `url` or `text`, plus `subject` and `sender`:

```yaml
alias: Bolletta Duferco PDF per Billy
triggers:
  - trigger: event
    event_type: imap_content
    event_data:
      sender: noreply@dufercoenergia.com
      initial: true
actions:
  - action: linked_bill_documents.process
    data:
      text: "{{ trigger.event.data.text }}"
      subject: "{{ trigger.event.data.subject }}"
      sender: "{{ trigger.event.data.sender }}"
```

For the `text` field to be present in the event, enable message text in the
native IMAP entry options; otherwise pass a `url` extracted your own way.

## Security

No provider credentials are used. Downloads are HTTPS-only,
host-allowlisted, size-limited and PDF-validated. Mailbox credentials stay
in the native IMAP config entry and are only read in-process for the final
IMAP APPEND delivery.
