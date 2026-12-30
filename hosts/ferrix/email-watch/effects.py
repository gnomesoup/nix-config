"""Ferrix mail effects. The caller owns authorization, locking, state and retries.

Errors contain only fixed diagnostics. Persist/replay the same vetted log payload
until it verifies. These operations are read-back verified, not transactions
with external editors or the IMAP server. No command retries a mutation blindly.
"""
import datetime as dt
from email import policy
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from hashlib import sha256
import json
import os
import re
import selectors
import signal
import subprocess
import time
from zoneinfo import ZoneInfo


PERSONAL_BROWSER_URL = "https://silverbullet.tailbb897.ts.net"
MAX_ATTACHMENT_BYTES = 4 * 1024 * 1024
MAX_ATTACHMENT_TOTAL = 8 * 1024 * 1024
MAX_ATTACHMENTS = 12
MAX_NOTE_BYTES = 512 * 1024
MAX_JOURNAL_BYTES = 2 * 1024 * 1024
COMMAND_TIMEOUT = 15
PAGE_SIZE = 100
MAX_MAIL_PAGES = 20  # Includes the required empty page.
MAX_RAW_BYTES = 16 * 1024 * 1024
DIGEST_FROM = "inigo@mmjo.com"
DIGEST_TO = "michael@mmjo.com"


class EffectError(RuntimeError):
    """An effect did not verify; safe to surface without private command output."""


class Conflict(EffectError):
    """The target no longer matches the expected identity or content."""


class Uncertain(EffectError):
    """A mutation may have happened; reconcile before attempting it again."""


def _command(argv, *, data=None, limit=1024 * 1024):
    """Bound stdout and wall time, discard diagnostics, kill timed-out children."""
    deadline = time.monotonic() + COMMAND_TIMEOUT
    try:
        proc = subprocess.Popen(
            argv, stdin=subprocess.DEVNULL if data is None else subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True,
        )
    except (OSError, ValueError):
        raise EffectError("effect command could not start") from None
    out = bytearray()
    offset = 0
    completed = False
    try:
        with selectors.DefaultSelector() as sel:
            assert proc.stdout is not None
            sel.register(proc.stdout, selectors.EVENT_READ)
            if proc.stdin is not None:
                os.set_blocking(proc.stdin.fileno(), False)
                sel.register(proc.stdin, selectors.EVENT_WRITE)
            while sel.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(argv, COMMAND_TIMEOUT)
                for entry, event in sel.select(remaining):
                    pipe = proc.stdout if event == selectors.EVENT_READ else proc.stdin
                    assert pipe is not None
                    if event == selectors.EVENT_READ:
                        chunk = os.read(entry.fd, min(65536, limit - len(out) + 1))
                        if chunk:
                            out.extend(chunk)
                            if len(out) > limit:
                                raise EffectError("effect command output exceeds byte limit")
                            continue
                    else:
                        assert data is not None
                        if offset < len(data):
                            try:
                                offset += os.write(entry.fd, memoryview(data)[offset:offset + 65536])
                            except BlockingIOError:
                                continue
                            except BrokenPipeError:
                                pass
                            else:
                                if offset < len(data):
                                    continue
                    sel.unregister(pipe)
                    pipe.close()
        rc = proc.wait(timeout=max(0, deadline - time.monotonic()))
        completed = True
        if rc == 0 and data is not None and offset != len(data):
            raise EffectError("effect command did not consume its input")
        return rc, bytes(out)
    except subprocess.TimeoutExpired:
        raise EffectError("effect command timed out") from None
    except OSError:
        raise EffectError("effect command I/O failed") from None
    finally:
        if not completed:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
        for pipe in (proc.stdin, proc.stdout):
            if pipe is not None:
                pipe.close()


def _json(blob):
    try:
        return json.loads(blob)
    except (ValueError, RecursionError):
        raise EffectError("effect command returned invalid JSON") from None


def _sb(op, path, *args, data=None, limit=1024 * 1024):
    return _command(["inigo-sb", "personal", "fs", op, path, *args,
                     "--timeout", "10"], data=data, limit=limit)


def _read(path, limit):
    rc, content = _sb("read", path, "--max-bytes", str(limit), limit=limit)
    if rc == 3:
        return None
    if rc != 0:
        raise EffectError("SilverBullet read failed or exceeded byte limit")
    return content


def _revision(path):
    rc, output = _sb("stat", path, "--json")
    if rc == 3:
        return None
    if rc != 0:
        raise EffectError("SilverBullet stat failed")
    info = _json(output)
    revision = info.get("revision") if isinstance(info, dict) else None
    if not isinstance(revision, str) or not re.fullmatch(r'"[!#-~]{1,256}"', revision):
        raise EffectError("SilverBullet revision is unavailable")
    return revision


def _write(path, content, limit, *, revision=None):
    guard = ["--create"] if revision is None else ["--if-match", revision]
    if len(content) > limit:
        raise EffectError("SilverBullet write exceeds byte limit")
    try:
        rc, _ = _sb("write", path, *guard, "--file", "-", "--max-bytes", str(limit),
                    data=content)
    except EffectError as exc:
        raise Uncertain(f"SilverBullet write unverified: {exc}; reread before retry") from None
    if rc == 5:
        raise Conflict("SilverBullet write conflict; reread before retry")
    if rc != 0:
        raise Uncertain("SilverBullet write unverified; reread before retry")


def _journal_date():
    return dt.datetime.now(ZoneInfo("America/New_York")).date()


# A backstop for recognizable credentials, not a classifier of arbitrary text
# or opaque attachments. The caller must omit or redact confidential material.
_CREDENTIAL = re.compile(
    rb"(?i)-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|"
    rb"\b(?:password|passwd|api[ _-]?key|(?:access|refresh|auth)[ _-]?token|secret)"
    rb"[\"']?\s*[:=]\s*[\"']?\S+|\b(?:bearer|basic) [A-Za-z0-9+/_.=-]{5,}|"
    rb"\b(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    rb"sk-[A-Za-z0-9_-]{20,}|AKIA[A-Z0-9]{16})\b"
)
# Only generated static links use markup. Other extensions are stored as an
# opaque download so e.g. a .md or .js attachment cannot become space code.
_PASSIVE_SUFFIXES = {"pdf", "txt", "csv", "png", "jpg", "jpeg", "gif", "webp", "zip"}
_LITERAL_ESCAPE = str.maketrans({c: f"\\u{ord(c):04x}" for c in "`<>[]{}$"})


def _reject_secret(data):
    if _CREDENTIAL.search(data):
        raise EffectError("possible credential in email payload; omit or redact before retry")


def _text(value, limit):
    if not isinstance(value, str) or len(value) > limit:
        raise EffectError("email text is invalid or exceeds byte limit")
    try:
        data = value.encode("utf-8")
    except UnicodeError:
        raise EffectError("email text is not valid UTF-8") from None
    if len(data) > limit:
        raise EffectError("email text exceeds byte limit")
    _reject_secret(data)
    return data


def _literal(text):
    return json.dumps(text).translate(_LITERAL_ESCAPE)


def _log_payload(record, capture):
    fields = ("sender", "subject", "summary", "status", "detail")
    key = record.get("key") if isinstance(record, dict) else None
    if not isinstance(key, str) or not re.fullmatch(r"[A-Fa-f0-9]{32,128}", key):
        raise EffectError("email record key must be an opaque hexadecimal hash")
    lines = ["# Email disposition", "", "```text"]
    for field in fields:
        value = record.get(field)
        _text(value, 16 * 1024)
        lines.append(f"{field.capitalize()}: {_literal(value)}")
    lines += ["```", ""]
    assets = []
    if capture is not None:
        if (not isinstance(capture, dict) or type(capture.get("capture_complete")) is not bool
                or not isinstance(capture.get("attachments"), list)):
            raise EffectError("invalid email capture")
        body = capture.get("body")
        if not isinstance(body, str):
            raise EffectError("invalid email capture body")
        _text(body, 48 * 1024)
        lines += ["Capture complete." if capture["capture_complete"] else "Capture incomplete.",
                  "", "## Body", "", "```text"]
        lines += [_literal(line) for line in body.split("\n")]
        lines += ["```", ""]
        if len(capture["attachments"]) > MAX_ATTACHMENTS:
            raise EffectError("email capture exceeds attachment count limit")
        names = []
        total = 0
        for index, item in enumerate(capture["attachments"], start=1):
            if (not isinstance(item, (tuple, list)) or len(item) != 2
                    or not isinstance(item[1], bytes)):
                raise EffectError("invalid email attachment")
            name, data = item
            _text(name, 512)
            total += len(data)
            if len(data) > MAX_ATTACHMENT_BYTES or total > MAX_ATTACHMENT_TOTAL:
                raise EffectError("email capture exceeds attachment byte limit")
            _reject_secret(data)
            suffix = name.rpartition(".")[2].lower()
            if suffix not in _PASSIVE_SUFFIXES:
                suffix = "bin"
            path = f"assets/email/{key}/{index:02}.{suffix}"
            assets.append((path, data))
            names.append(f"Attachment {index}: {_literal(name)} (SHA-256 {sha256(data).hexdigest()})")
        if assets:
            lines += ["## Attachments", "", "```text", *names, "```", ""]
            lines += [f"- [Attachment {i}](/{p})" for i, (p, _) in enumerate(assets, 1)]
    payload = ("\n".join(lines) + "\n").encode()
    if len(payload) + 64 > MAX_NOTE_BYTES:
        raise EffectError("email note exceeds byte limit")
    return key, payload, assets


def _note_date(content, payload):
    if content is not None:
        prefix, _, rest = content.partition(b"\n")
        match = re.fullmatch(rb"<!-- email-watch-date: (\d{4}-\d{2}-\d{2}) -->", prefix)
        if match and rest == b"\n" + payload:
            try:
                return dt.date.fromisoformat(match[1].decode("ascii"))
            except ValueError:
                pass
    raise Conflict("SilverBullet email note differs from the requested record")


def _journal(day, paths):
    journal = f"Journal/{day.isoformat()}.md"
    revision = _revision(journal)
    original = _read(journal, MAX_JOURNAL_BYTES) if revision is not None else None
    if revision is not None and original is None:
        raise Conflict("SilverBullet journal disappeared; reread before retry")
    existing = original or b""
    entries, missing = [], []
    for path in paths:
        marker = f"<!-- email-watch:{sha256(path.encode()).hexdigest()} -->".encode()
        if path.endswith(".md"):
            link = f"[[{path[:-3]}]] — Recorded email disposition."
        else:
            link = f"[Email attachment](/{path}) — Captured email attachment."
        entry = b"- " + link.encode() + b" " + marker
        entries.append((entry, marker))
        if marker not in existing:
            missing.append(entry)
        elif existing.count(marker) != 1 or entry not in existing.splitlines():
            raise Conflict("SilverBullet journal has a conflicting email activity marker")
    if missing:
        content = existing + (b"\n\n" if existing else b"") + b"\n".join(missing) + b"\n"
        _write(journal, content, MAX_JOURNAL_BYTES, revision=revision)
        verified = _read(journal, MAX_JOURNAL_BYTES)
        if verified is None or not verified.startswith(content):
            raise Uncertain("SilverBullet journal append did not verify; reread before retry")
        lines = verified.splitlines()
        if any(verified.count(marker) != 1 or entry not in lines for entry, marker in entries):
            raise Conflict("SilverBullet journal activity markers did not verify")


def log(record: dict, *, capture: dict | None = None) -> str:
    """Verify a stable, immutable Personal note, optional assets and journal.

    Supply only vetted, non-secret data, including the attachment bytes. Replay
    the exact record/capture on failure; a different payload for the same key
    is a conflict. The immutable note anchors the New York journal date before
    assets are written, so a partial result can be resumed even after midnight.
    A partially captured note may temporarily link to missing attachments.
    """
    key, payload, assets = _log_payload(record, capture)
    note = f"Inbox/Email/{key}.md"
    existing = _read(note, MAX_NOTE_BYTES)
    day = _note_date(existing, payload) if existing is not None else _journal_date()
    missing = []
    for path, data in assets:
        stored = _read(path, MAX_ATTACHMENT_BYTES)
        if stored is None:
            missing.append((path, data))
        elif stored != data:
            raise Conflict("SilverBullet attachment bytes differ; not overwriting")
    if existing is None:
        wanted = f"<!-- email-watch-date: {day.isoformat()} -->\n\n".encode() + payload
        _write(note, wanted, MAX_NOTE_BYTES)
        if _read(note, MAX_NOTE_BYTES) != wanted:
            raise Uncertain("SilverBullet email note did not verify; reread before retry")
    for path, data in missing:
        _write(path, data, MAX_ATTACHMENT_BYTES)
        if _read(path, MAX_ATTACHMENT_BYTES) != data:
            raise Uncertain("SilverBullet attachment did not verify; reread before retry")
    _journal(day, [note, *(path for path, _ in assets)])
    return f"{PERSONAL_BROWSER_URL}/{note[:-3]}"


def _mail(*args, data=None, raw=False, limit=1024 * 1024):
    argv = ["himalaya", "--account", "proton", "--log-level", "off"]
    if not raw:
        argv.append("--json")
    return _command([*argv, *args], data=data, limit=limit)


def _valid_uid(uid):
    return (isinstance(uid, str) and re.fullmatch(r"[1-9][0-9]{0,9}", uid)
            and int(uid) <= 4294967295)


def _scan(mailbox, *, subject=None):
    action = "list" if subject is None else "search"
    # Quote for Himalaya's query parser, not for a shell. Keep Unicode literal.
    query = () if subject is None else ("--", "subject " + json.dumps(subject, ensure_ascii=False))
    rows = {}
    for page in range(1, MAX_MAIL_PAGES + 1):
        rc, output = _mail("envelope", action, "--backend", "imap", "--mailbox", mailbox,
                           "--page-size", str(PAGE_SIZE), "--page", str(page), *query)
        if rc:
            raise EffectError("Himalaya mailbox scan failed")
        payload = _json(output)
        if (not isinstance(payload, dict) or type(payload.get("queued")) is not int
                or payload["queued"] != 0 or not isinstance(payload.get("envelopes"), list)
                or len(payload["envelopes"]) > PAGE_SIZE):
            raise EffectError("Himalaya mailbox page is incomplete or invalid")
        if not payload["envelopes"]:
            return rows
        for row in payload["envelopes"]:
            if not isinstance(row, dict) or not _valid_uid(row.get("id")):
                raise EffectError("Himalaya mailbox page has an invalid UID")
            if row["id"] in rows:
                raise EffectError("Himalaya mailbox scan has a duplicate UID")
            rows[row["id"]] = row
    raise EffectError("Himalaya mailbox scan reached the page limit before an empty page")


def _mid(row):
    value = row.get("message-id")
    if value is not None and not isinstance(value, str):
        raise EffectError("Himalaya envelope has an invalid Message-ID")
    return value or None


def _seen(row):
    flags = row.get("flags", [])
    if (not isinstance(flags, list) or any(not isinstance(flag, dict)
            or not isinstance(flag.get("raw"), str)
            or (flag.get("iana") is not None and not isinstance(flag["iana"], str))
            for flag in flags)):
        raise EffectError("Himalaya envelope has invalid flags")
    return any(f["raw"].lower() == "\\seen" or f.get("iana") == "seen" for f in flags)


def _raw_hash(mailbox, uid):
    rc, raw = _mail("message", "read", "--backend", "imap", "--mailbox", mailbox,
                    "--raw", "--", uid, raw=True, limit=MAX_RAW_BYTES)
    if rc or not raw:
        raise EffectError("Himalaya could not read raw message identity")
    return sha256(raw).digest()


def _identity(mailbox, uid, row):
    mid = (_mid(row) or "").strip()
    if mid:
        return "mid:" + mid
    return "raw:" + _raw_hash(mailbox, uid).hex()


def mark_seen(mailbox: str, id: str, *, expected_identity: str) -> None:
    """Ensure Seen at this UID for the caller's original stable identity.

    Pass ``mid:`` plus the trimmed Message-ID, or ``raw:`` plus the lowercase
    SHA-256 hex digest of raw MIME when no Message-ID is present. The checks
    bracket the UID-based mutation; Himalaya cannot make the update conditional.
    """
    if (not _valid_uid(id) or not isinstance(mailbox, str) or not 1 <= len(mailbox) <= 256
            or mailbox.startswith("-") or not mailbox.isprintable() or not mailbox.strip()):
        raise EffectError("invalid mailbox or message UID")
    if not isinstance(expected_identity, str):
        raise EffectError("invalid expected message identity")
    kind, _, value = expected_identity.partition(":")
    if not ((kind == "mid" and value and value.isprintable() and value == value.strip())
            or (kind == "raw" and re.fullmatch(r"[0-9a-f]{64}", value))):
        raise EffectError("invalid expected message identity")
    before = _scan(mailbox).get(id)
    if before is None or _identity(mailbox, id, before) != expected_identity:
        raise Conflict("message UID does not match the expected identity")
    if _seen(before):
        return

    # An exit error need not mean no flag was applied. Read back either way.
    try:
        _mail("flag", "add", "--backend", "imap", "--mailbox", mailbox, "--flag", "seen", "--", id)
    except EffectError:
        pass
    try:
        after = _scan(mailbox).get(id)
        if (after is not None and _identity(mailbox, id, after) == expected_identity
                and _seen(after)):
            return
    except EffectError as exc:
        raise Uncertain(f"Seen not verified: {exc}") from None
    raise Uncertain("Seen not verified on the original message identity")


def _matching(rows, mid):
    return [uid for uid, row in rows.items() if _mid(row) == mid]


def archive(id: str, message_id: str) -> str:
    """Move Inbox -> Archive once and return a verified destination UID.

    Requires the Message-ID from the envelope, not a fallback hash. Unique
    Archive presence plus Inbox absence may reconcile an earlier move. Reject
    duplicate copies, a reused source UID, or a source that silently changed UID.
    """
    if (not _valid_uid(id) or not isinstance(message_id, str) or not 1 <= len(message_id) <= 998
            or any(c.isspace() or not c.isprintable() for c in message_id)):
        raise EffectError("archive requires a valid UID and nonempty Message-ID")
    destination = _matching(_scan("archive"), message_id)
    inbox = _scan("inbox")  # Check source immediately before the mutation.
    source = _matching(inbox, message_id)
    if not source and id not in inbox and len(destination) == 1:
        return destination[0]
    if source != [id] or destination:
        raise Conflict("archive source or destination identity is missing or ambiguous")
    try:
        _mail("message", "move", "--backend", "imap", "--from", "inbox", "--to", "archive", "--", id)
    except EffectError:
        pass
    try:
        inbox = _scan("inbox")
        destination = _matching(_scan("archive"), message_id)
        if id not in inbox and not _matching(inbox, message_id) and len(destination) == 1:
            return destination[0]
    except EffectError as exc:
        raise Uncertain(f"archive move not verified: {exc}") from None
    raise Uncertain("archive move not verified; reconcile before retry")


def _subject(value):
    _text(value, 200)
    if not value or value != value.strip() or not value.isprintable():
        raise EffectError("digest subject must be printable text on one line")


def validate_digest(subject: str, body: str) -> None:
    """Run the same payload preflight as send_digest, without accessing mail."""
    _subject(subject)
    _text(body, 128 * 1024)


def send_digest(subject: str, body: str) -> None:
    """Submit once. Success means SMTP acceptance, not verified Sent presence.

    The parent records acceptance and reconciles using sent_digest after sync.
    Never treat an uncertain send or an initially missing Sent copy as safe to
    repeat. The parent assigns a unique, stable subject per scheduled digest.
    """
    validate_digest(subject, body)
    message = EmailMessage(policy=policy.SMTP)
    message["From"] = DIGEST_FROM
    message["To"] = DIGEST_TO
    message["Subject"] = subject
    message["Date"] = formatdate(usegmt=True)
    message["Message-ID"] = make_msgid(domain="mmjo.com")
    message.set_content(body, cte="quoted-printable")
    try:
        rc, _ = _mail("message", "send", "--backend", "smtp", "--no-save",
                      data=message.as_bytes())
    except EffectError as exc:
        raise Uncertain(f"SMTP acceptance unknown: {exc}; reconcile Sent before retry") from None
    if rc:
        raise Uncertain("SMTP acceptance unknown; reconcile Sent before retry")


def sent_digest(subject: str) -> bool:
    """Return whether a complete bounded Sent subject search found exact Subject and To.

    False is not proof of non-delivery (e.g. Bridge may not have synced yet).
    Incomplete scans raise EffectError even if an earlier page had a match.
    """
    _subject(subject)
    matched = False
    for row in _scan("sent", subject=subject).values():
        found = row.get("subject", "")
        if not isinstance(found, str):
            raise EffectError("Himalaya Sent envelope has an invalid subject")
        if found == subject:
            targets = row.get("to")
            if not isinstance(targets, list) or any(not isinstance(target, dict)
                    or not isinstance(target.get("email"), str) for target in targets):
                raise EffectError("Himalaya Sent envelope has invalid recipient metadata")
            if [target["email"] for target in targets] == [DIGEST_TO]:
                matched = True
    return matched
