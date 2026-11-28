# Carved case watcher

`package.nix` installs `inigo-carved-case-watch`, `watch.py`, and its offline
stdlib tests. The wrapper supplies Python and Himalaya; Hermes, its gateway,
and an LLM are not runtime dependencies. The parent systemd module owns timer
scheduling and the service account/environment.

The adopted watcher keeps the existing two iPhone 18 Pro collections, candidate
ordering/high-water rules, exclusive file lock, recipient from existing state,
and quiet no-change behavior. It uses
`$HERMES_HOME/price-watches/carved-iphone-18-pro.json`, defaulting to
`$HOME/.hermes/price-watches/carved-iphone-18-pro.json`.

Normal startup refuses a missing baseline. The inherited `--baseline` option
refuses to replace an existing baseline; scheduled runs must not pass it.
Do not reset or replace the approved runtime state when installing this package.

SMTP success is persisted before Sent readback. Failed, malformed, timed-out,
or unmatched Sent results produce a fixed warning without replaying accepted
alerts. SMTP or collection-fetch failure does not advance persisted seen IDs.
This does not guarantee exactly-once delivery after a process crash or ambiguous
SMTP outcome: acceptance and local persistence are not one transaction.

Tests use temporary homes/state and mocked HTTP/mail. The two-process test uses
real file locking but fake collection and mail operations. The derivation runs
source and installed tests, including an installed launcher smoke test with an
empty incoming PATH. No test sends mail, fetches live pages, or reads credentials.

```sh
python3 -m unittest discover -s hosts/ferrix/carved-case-watch -v
```
