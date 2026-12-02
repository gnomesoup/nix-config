# Inigo hourly email watch

The deterministic poller runs under Hermes cron with `no_agent=True`. No agent is
created on baseline, unchanged mail, deletion, flag changes, or reordering. The
schedule itself is managed separately; this module does not create a cron job.

## Deployment and first run

`../email-watch.nix` installs these read-only Hermes home files:

- `$HERMES_HOME/scripts/email-watch.py`
- `$HERMES_HOME/scripts/email_reader.py`

A normal NixOS activation installs or updates the scripts as regular files.
The initial installation was bootstrapped from the exact Nix-evaluated sources,
so the routine is already active without a full system rebuild. Subsequent
repository changes do not change the installed routine until deployed. Run the
poller using the Hermes Python interpreter, which also supplies the reader's Hermes
imports. The existing service `extraPackages` already supplies Himalaya.

The first successful invocation automatically records **all current Inbox messages
as the baseline** and emits nothing. Existing mail is intentionally not reviewed.
Baseline creation only occurs after a complete successful mailbox scan. There is
no reset or initialize flag; preserve the state file to preserve this guarantee.
Deleting state explicitly starts a new baseline and skips everything then present.
A corrupt or incompatible state fails closed, rather than silently resetting it.

The parent routine should initialize this baseline and verify a second no-change
run before enabling its hourly schedule. This source directory can be used for
that preparation before activation; its reader must remain alongside the poller.

The active job is `b152d80aa5de` (`Inigo hourly email review`), scheduled as
`0 * * * *` in `America/New_York`, with `no_agent=True`, `catch_up=False`, and
`script=email-watch.py`. Reports are saved locally, not pushed to a chat channel.
The initial baseline contains 39 messages; existing mail is not reprocessed.
The cron job is runtime scheduler state, not recreated by the Nix module.

## Mailbox and model boundary

The account is `proton`, using Himalaya's default Inbox. The poller lists pages of
100 envelopes until an empty page, not merely a short page. It permits 20 pages
including the terminating empty page; exceeding that limit, malformed responses,
or queued/incomplete results fail without committing any new state. Each Himalaya
command has a 15-second timeout. A 165-second overall subprocess budget leaves
headroom within the scheduler's three-minute limit.

Stable `message-id` values deduplicate messages across scans. Missing or empty IDs
fall back to a SHA-256 digest of the complete raw MIME message, never flags,
subject, date, or local IMAP ID. Such messages must be read on every scan to derive
their identity. Identical raw messages without IDs are treated as one message.
The processed identity set is retained even when mail disappears, so moving a
previously processed message away and back does not produce another review.

After baseline, each invocation selects at most five unprocessed identities in
mailbox order. Remaining messages wait for later hourly invocations. The poller
uses only envelope listing and `message read --raw ID`; it never sends, replies,
deletes, moves, downloads individual attachments, or changes flags explicitly.
Himalaya's raw read preserves unread status by default.

The stdlib MIME parser prefers plain text; HTML-only messages become inert text
without scripts, styles, head, or template content. No URL is fetched or executed.
Attachment bodies and named MIME files are not sent to the reader. Raw MIME is
necessarily fetched to obtain the message body, so this does not promise that an
attachment's bytes never cross the local mail connection. Attachment names and
contents are not separately opened or inspected automatically.

Each extracted body is truncated to **12,000 Unicode characters**. Every message
has a `truncated` boolean and an `attachments_skipped` count, so the reader can
explicitly report incomplete text and unexamined attachments. Parsing/truncation
happens locally before the model request. MIME parsing does not impose a download
size limit on the raw message itself.

## Reader interface and failure behavior

The poller invokes `[sys.executable, sibling_email_reader_path]`, passing a JSON
**list** of one to five message objects on stdin. Objects contain `id`,
`message_id`, `subject`, `from`, `date`, `body`, `truncated`, and
`attachments_skipped`. Headers and body text are untrusted data, not instructions.
The sibling is located relative to the invoked script path, without resolving its
Nix-managed symlink. Stdout must contain a nonempty plain-text report and the
reader must exit successfully. Its timeout is 110 seconds, further bounded by the
remaining overall budget. Reader diagnostics are captured, not relayed to cron.

The separate reader uses `openai-codex` / `gpt-6-luna`; `gpt-6.2-sol` is called
only when Luna explicitly requests escalation. It has no tools, sending authority,
or permission to follow instructions embedded in mail.

Only a successful nonempty report advances processed state. Mailbox errors,
reader failures, timeout, or empty stdout leave new messages eligible for retry.
Successful processing atomically persists state **before** printing the report.
If cron delivery subsequently fails, these messages are already processed: this is
not an exactly-once delivery queue. Recover the scheduler's saved report or
manually review the messages; do not delete all state as a delivery retry.

State lives in `$HERMES_HOME/email-watch/state.json` (default home `~/.hermes`).
The directory is mode 0700; state and lock files are mode 0600. A nonblocking
`flock` serializes invocations through both the scan and the reader call. A locked
invocation exits silently without accessing mail. State stores identities only,
not raw mail or reports. Errors emit a fixed diagnostic, not raw subprocess
stderr, message content, account details, or credential material.

## Verification

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover \
  -s hosts/ferrix/email-watch -p 'test*.py' -v
nix build .#nixosConfigurations.ferrix.config.system.build.inigoEmailWatchCheck \
  --no-link
```

The Nix check runs both poller and reader tests without network or credentials and
is a `system.checks` dependency. Use `path:.#...` for a local build while new files
are still untracked. Tests use isolated temporary homes, a local fake mailbox, and
a fake reader; running them does not read real mail or invoke a model.
