# Email Worker

Watches a Gmail IMAP inbox for forwarded bank/payment notification emails, parses them into
transactions, and feeds them into Carange's review pipeline. Runs as a separate container
(`ghcr.io/thevivotran/carange-email-worker`) alongside the main app.

---

## How it works

1. **UID-cursor ingestion** — new messages are discovered by UID, not by the `\\Seen` flag.
   The worker keeps a per-`(account, folder)` high-water mark in the `imap_folder_state`
   table and searches `UID <last+1>:*` each cycle, so reading the mailbox from another
   client can never starve the worker. The cursor resets automatically when the server
   reports a new `UIDVALIDITY` (Message-ID dedup prevents double ingestion).

2. **Push, not poll** — when the server supports IMAP `IDLE` (Gmail does), new mail is
   processed within seconds of arriving. Without IDLE the worker falls back to sleeping
   `POLL_INTERVAL` between cycles. Bodies are fetched with `BODY.PEEK[]`, which never
   flips `\\Seen` as a side effect (messages are marked seen explicitly, as a courtesy).

3. **Raw copy stored for replay** — each new message is recorded in `EmailIngestLog`
   (keyed by `Message-ID`) with its zlib-compressed RFC 2822 source attached. Retries and
   manual reprocessing replay from this stored copy; the IMAP message is never needed
   twice. Once transactions are committed the blob is cleared — failed and
   zero-transaction rows keep it so they can be replayed after a parser fix via the
   **Reprocess** button in Import → Email Receipts.

4. Extracts MIME parts (`email_parser.py`) — plaintext, HTML, sender, subject,
   `Message-ID` — and unwraps forwarded/replied threads to find the original sender
   behind `>` quoting.

5. Routes the cleaned body through an ordered chain of source-specific parsers
   (`route_and_parse`); the first parser that recognises the sender/subject/body wins:

   `VCB → UOB → Payoo → VNPay → Shopee → Grab → Timo`

   An email a parser recognises but can't extract a transaction from (e.g. a Grab receipt
   in a new layout) is marked `failed` and shows on **Import → Email Receipts** for manual
   entry; its raw copy is kept so it can be reprocessed once the parser is fixed. An email
   no parser recognises (account notices, newsletters) is `done` with 0 transactions.

6. Parsed transactions go through the shared dedup → rules → review pipeline
   (`app.services.ingest_service.commit_ingest_batch`), landing in the Review Inbox unless
   confidence is high enough to auto-approve.

### Parsers

| Parser | Source |
|--------|--------|
| `VCBParser` | Vietcombank transfer receipts, card notifications and balance alerts. 0–1 VND card checks and declined payments are ignored; foreign-currency payments are marked failed for manual entry |
| `UOBParser` | UOB card alerts |
| `PayooParser` | Payoo |
| `VNPayParser` | VNPay |
| `ShopeeParser` | Shopee orders/payments |
| `GrabParser` | Grab Bike/Car/Food/Express (extracts pickup→dropoff route from HTML) |
| `TimoParser` | Timo debit/credit |

### Retry & failure handling

All retries are **database-driven** — they replay the stored raw copy, independent of the
IMAP mailbox state:

- Processing failures schedule a retry with exponential backoff (1 min, 2 min, 4 min, …)
  via `retry_after` / `retry_count`; after `MAX_EMAIL_RETRIES` the row is marked `failed`
  and its raw copy is kept for manual reprocessing.
- Rows stuck in `pending` with no `retry_after` (worker crashed mid-processing) are
  reclaimed after `STUCK_TIMEOUT_MIN` and retried from the stored copy.
- A liveness file at `/tmp/worker_alive` is touched at least every ~60 s for the
  container health check; worker health (`last seen`, last connection error) and 7-day
  counters are shown in **Import → Email Receipts**.

---

## Configuration

Most settings can be configured either via environment variables or from **Settings →
Email Integration** in the app (DB-stored values take precedence and are re-read every
cycle; host/credential/folder changes trigger a clean reconnect).

| Variable | Default | Purpose |
|----------|---------|---------|
| `IMAP_HOST` | `imap.gmail.com` | IMAP server |
| `IMAP_USER` | — | Full Gmail address (**required**) |
| `IMAP_PASSWORD` | — | Gmail **App Password** — not the account password; requires 2FA (**required**) |
| `IMAP_FOLDER` | `INBOX` | Mailbox to watch |
| `IMAP_TIMEOUT` | `60` | Socket timeout (seconds) — a hung connection reconnects instead of stalling |
| `DATABASE_URL` | `postgresql://carange:***@localhost:5432/carange` | Same PostgreSQL database as the main app |
| `POLL_INTERVAL` | `300` | Seconds between polls when IDLE is unavailable |
| `STUCK_TIMEOUT_MIN` | `30` | Minutes before a crashed `pending` row is reclaimed |
| `MAX_EMAIL_RETRIES` | `3` | Retry attempts (exponential backoff) before permanent failure |
| `MAIL_AUTHSERV_ID` | `mx.google.com` | Name your mail provider writes at the start of its `Authentication-Results` header |
| `TRUSTED_FORWARDERS` | — | Comma-separated addresses that forward bank mail by hand, e.g. `parent@example.com` |
| `FORWARDER_SPENDERS` | — | `alice@example.com=Alice` — spender on mail forwarded by hand from that address; unlisted addresses stay blank |
| `ADVANCE_FORWARDERS` | — | Comma-separated addresses, e.g. `alice@example.com` — expenses in mail forwarded by hand from them are marked as an advance; empty turns this off |
| `GRAB_FAMILY_CARDS` | — | Comma-separated last 4 digits of the family cards; empty turns the GrabFood split off |
| `GRAB_ACCOUNT_OWNERS` | — | `alice@example.com=Alice,bob@example.com=Bob` — Grab account address to profile name |

The app password belongs to one account. `IMAP_PASSWORD` is used only while the host and user are
the ones in `IMAP_HOST` and `IMAP_USER`, and a password saved in Settings is removed when either
changes there.

### Which mail skips review

Anyone can send mail to an inbox, so a message is auto-approved only when both are true:

- the topmost `Authentication-Results` header is from `MAIL_AUTHSERV_ID` and reports `dmarc=pass`
  for the domain in `From`;
- the `From` address is at a known provider (`timo.vn`, `grab.com`, `shopee.vn`, `payoo.com.vn`,
  `vnpay.vn`, `vnpayapp.vn`, `vietcombank.com.vn`, `uobgroup.com`, `uob.com.vn`, or a subdomain),
  or is listed in `TRUSTED_FORWARDERS`.

Everything else is still imported, but lands in the Review Inbox even if a rule says auto-approve.
If you forward receipts by hand ("Fwd:") from your own address, add it to `TRUSTED_FORWARDERS`.
Both variables are read from the environment only, not from Settings.

### Spender on hand-forwarded mail

`FORWARDER_SPENDERS` sets the spender on every transaction from mail that a listed address
forwarded by hand. The address is read from `From` and needs the same `dmarc=pass` as above.
Receipts that Gmail forwards automatically keep the merchant in `From`, so they are not affected.
A spender set by the GrabFood split below is kept. Read from the environment only, not from Settings.

### Advances on hand-forwarded mail

`ADVANCE_FORWARDERS` marks every expense from mail that a listed address forwarded by hand as an
unsettled personal advance. The sender check is the same as for `FORWARDER_SPENDERS`, but the two
lists are separate. Income and automatically forwarded receipts are not affected. The import sends
one Telegram message, which shows that the row is an advance; untick the advance in the app when
it is not one. Read from the environment only, not from Settings.

### GrabFood: family vs personal orders

With `GRAB_FAMILY_CARDS` set, a GrabFood order is imported as usual when it was paid with one of
those cards, or when the receipt has no payment label at all and no group-order text (supermarket
and fruit-shop orders). Any other food order (other card, cash, wallet, group order, a payment
label with no readable method) always lands in the Review Inbox, even if a rule says
auto-approve, with the Grab account owner as spender. The owner is read from the `To` header, then `X-Forwarded-For` / `Delivered-To`, then `From`; if it is
unknown the spender is left empty. Rides, tips and Express are not affected. Both variables are
read from the environment only, not from Settings.

Set up a Gmail filter that forwards bank/payment notification emails to the watched mailbox
(or watches the inbox directly), and create an [App Password](https://myaccount.google.com/apppasswords)
for `IMAP_PASSWORD`.

---

## Running

Enabled by uncommenting the `email_worker` service in `docker-compose.yml` and setting
the `IMAP_*` variables — see the **Self-Hosting** section of the [main README](../README.md).

Locally:

```bash
cd carange_app/carange
DATABASE_URL=postgresql://carange:***@localhost:5432/carange \
  IMAP_USER=you@gmail.com IMAP_PASSWORD=<app-password> \
  python -m email_worker.worker
```

It shares the main app's database, `requirements.txt` and container image
(`ghcr.io/thevivotran/carange`) — in Kubernetes/compose it is the same image started with
`python -m email_worker.worker`.
