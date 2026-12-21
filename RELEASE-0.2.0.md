# Linked Bill Documents 0.2.0

- Detection now uses Home Assistant's built-in IMAP integration
  (`imap_content` event + `imap.fetch`): no more mailbox polling and no
  second password to configure.
- Simple setup: pick the native IMAP account, Billy's delivery folder,
  sender/subject filters and allowed download hosts.
- Delivery still appends an email with the PDF attached to Billy's folder,
  reusing the native IMAP account credentials in-process (the native
  integration has no append action). Delivered mail keeps original sender
  and subject and carries no link, so it cannot retrigger.
- New `linked_bill_documents.process` action for automations created from
  the UI (url or email text, subject, sender). The old `scan_now` action
  and polling are removed.
- Deduplication by subject + link, before downloading.
- Existing 0.1.0 entries are migrated: matching native IMAP account is
  selected by username; if none exists yet, add the native IMAP integration
  and pick it in the options.
