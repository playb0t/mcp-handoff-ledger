# Rule out an event

You want to act because something did *not* happen: no error in the last hour, no second payment, no login after the key was revoked. A search that came back empty is weak ground for that. It may have stopped at a page limit, looked at another stretch of time or used the wrong name.

The requirement `history-absence-v1` accepts a "no" only together with a signed statement that the search covered the whole stretch. `python examples/log_window.py` shows the difference on two logs with the same first page. This page builds the same thing for a log of your own. Work in a new folder, with the MCP extra from [Connect a source](connect-a-source.md) installed.

## 1. Have a log that is longer than one page

Save this as `make_log.py` and run it. It writes an hour of entries, with one error in the last minutes.

```python
import json
with open("checkout.jsonl", "w", encoding="utf-8") as out:
    for n in range(120):
        level = "ERROR" if n == 110 else "INFO"
        out.write(json.dumps({"at": f"2026-12-16T10:{n // 2:02d}:{30 * (n % 2):02d}Z", "level": level}) + "\n")
```

```sh
python make_log.py
```

## 2. Write a plan that names the event and the window

The effect is the event itself, "An error was logged". The subject pins three things: the start, the end and `request_binding`, a digest of the question. Compute the digest from whatever identifies your query:

```sh
python -c "from flightrecord.codec import digest; print(digest({'log': 'checkout.jsonl', 'query': 'level = ERROR'}))"
handoff-ledger keygen --out reader.pem
```

Save this as `plan.json`, with the digest and the public key in their places:

```json
{
  "id": "checkout-1000",
  "title": "Errors in checkout between 10:00 and 11:00",
  "steward": "checkout-on-call",
  "rules": "flight-record/rules-2",
  "effects": [
    {"id": "error", "title": "An error was logged", "profile": "log-window/1",
     "requires": "history-absence-v1",
     "subject": {"request_binding": "REQUEST_DIGEST",
                 "start": "2026-12-16T10:00:00Z", "end": "2026-12-16T11:00:00Z"}}
  ],
  "profiles": {
    "log-window/1": {
      "observers": {"log-reader": "OBSERVER_PUBLIC_KEY"},
      "witness": "actor",
      "outcomes": {"error_seen": "confirmed", "no_error": "ruled_out", "page_ended": "unknown"},
      "resources": null,
      "fresh_for_ms": null
    }
  }
}
```

```sh
handoff-ledger init plan.json --out initial.json
```

The window includes its start and excludes its end. The checkout service writes this log itself, so the witness is an `actor`. A `caller` cannot witness an absence.

## 3. Let the reader say how far it got

The reader prints `history_coverage` beside its outcome, and it refuses to answer in two cases: when the log's name is not the one in the question, and when the log does not reach back to the start of the window, as an empty or rotated one would not. Save this as `read_window.py`:

```python
# read_window.py LOG LIMIT: looks for errors in the subject's window, reading at most LIMIT entries
import hashlib, json, sys
from datetime import datetime, timezone

subject, limit = json.load(sys.stdin), int(sys.argv[2])
question = json.dumps({"log": sys.argv[1], "query": "level = ERROR"}, sort_keys=True, separators=(",", ":"))
if subject["request_binding"] != "sha256:" + hashlib.sha256(question.encode()).hexdigest():
    sys.exit("this is not the question the plan asks")
rows = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8")]
when = datetime.fromisoformat
start, end = when(subject["start"]), when(subject["end"])
if not rows or when(rows[0]["at"]) > start:
    sys.exit("the log does not reach back to the start of the window")
window = [r for r in rows if start <= when(r["at"]) < end]
page, truncated = window[:limit], len(window) > limit
errors = sum(r["level"] == "ERROR" for r in page)
now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
print(json.dumps({
    "outcome": "error_seen" if errors else "page_ended" if truncated else "no_error",
    "outcome_at": now,
    "facts": {"entries_read": str(len(page)), "errors_seen": str(errors)},
    "history_coverage": {
        "from_at": subject["start"], "through_at": subject["end"], "checked_at": now,
        "status": "incomplete" if truncated else "complete",
        "reason": "the page ended before the window did" if truncated else "the whole window was read",
        "intervals": [] if truncated else [{"start": subject["start"], "end": subject["end"]}],
        "truncated": truncated}}))
```

**Only the reader can compare `request_binding` with what it opens.** The tool checks that the plan carries one and shows it in the report. A reader that skips the comparison can search the wrong log, and the case will say `ruled_out`. This reader compares the name as you typed it, so another file under the same name still passes. For real use, put a full path or the log's ID into the question.

`intervals` lists the stretches that were searched, and together they have to cover the window without a hole. A log read in several pages gives several intervals.

Take `truncated` from the source itself: a cursor for the next page, a flag that says there is more. If your source gives no such sign, treat a page that is exactly as long as your limit as cut.

## 4. Ask with a short page, then to the end

```sh
handoff-ledger collect --bundle initial.json --anchor PLAN_DIGEST --effect error --out short.json -- handoff-ledger provider initial.json --anchor PLAN_DIGEST --effect error --kind command --observer log-reader --key reader.pem -- python read_window.py checkout.jsonl 100
handoff-ledger review short.json --anchor PLAN_DIGEST
```

```text
checkout-1000  open  |  Errors in checkout between 10:00 and 11:00
Steward: checkout-on-call    As of: …
  error  unknown  |  resource: not_applicable  |  An error was logged  |  witness: actor
  error  its witness cannot report: repeated
Receipts: unnumbered
  history gap  error  |  log-reader  |  2026-12-16T10:00:00Z to 2026-12-16T11:00:00Z  |  the page ended before the window did
Snapshot: … (independent pin: False)
```

One hundred entries and no error among them. The case says `unknown` and names the gap. Now read to the end:

```sh
handoff-ledger collect --bundle short.json --anchor PLAN_DIGEST --effect error --out full.json -- handoff-ledger provider initial.json --anchor PLAN_DIGEST --effect error --kind command --observer log-reader --key reader.pem -- python read_window.py checkout.jsonl 500
handoff-ledger review full.json --anchor PLAN_DIGEST
```

```text
checkout-1000  effects_confirmed  |  Errors in checkout between 10:00 and 11:00
Steward: checkout-on-call    As of: …
  error  confirmed  |  resource: not_applicable  |  An error was logged  |  witness: actor
  error  its witness cannot report: repeated
Receipts: unnumbered
Snapshot: … (independent pin: False)
```

The error was there. Change the `110` in `make_log.py` to `999`, write the log again and start over from `initial.json`: the same full read gives `ruled_out`.

## Read the effect, not the status

The status answers "did everything in the plan happen". Here the plan asks about something you hoped would not happen, so the status runs against your wish. `--require-complete` follows the status. `--require-ruled-out error` asks your question:

| What was found | The effect | The case | `--require-complete` | `--require-ruled-out error` |
| --- | --- | --- | --- | --- |
| an error | `confirmed` | `effects_confirmed` | exit 0 | exit 3 |
| an error, on a page that ended early | `confirmed` | `open` | exit 3 | exit 3 |
| none, over the whole window | `ruled_out` | `needs_review` | exit 3 | exit 0 |
| none, over a part of it | `unknown` | `open` | exit 3 | exit 3 |

**Do not gate on the status or on `--require-complete` for an event you want to rule out.**

```sh
handoff-ledger review full.json --anchor PLAN_DIGEST --snapshot SNAPSHOT_DIGEST --require-ruled-out error
```

```text
handoff-ledger: error is not ruled out: the outcome is confirmed
```

Get the plan digest from the owner and the snapshot digest from whoever made the last reading, not from the file and not from the person who passed it on. Somebody can cut a signed "error seen" out of a file, and what is left says `ruled_out`. Without a collector only the digest of the full file shows the cut, and with one a cut at the end still needs it.

[Use a case in automation](use-in-automation.md#act-when-something-did-not-happen) describes the gate and its reasons.

## What later readings do

| After a `ruled_out`, the case gets | The effect becomes |
| --- | --- |
| a later check that did not cover the window | `unknown`; the earlier receipt stays in the file |
| a report that the event did happen | `conflict` |

If two observers checked at the same moment, both have to have covered the window.

## What this cannot show

Coverage is the source's word, signed by the observer. The review checks that the signed stretches cover the window. It cannot check that the reader asked the right source, or that the source returned everything it held. A log store can accept an entry before its queries show it, and an entry can arrive after you read. `truncated: false` means that the source returned everything it found at `checked_at`, and no more than that. For an action you cannot take back, wait until late entries have had time to arrive, then read again.

If your reader adds a `response_sha256` fact, the report lists that digest under `history_absence_response_digests`. You can compare it with a copy of the response you kept yourself.
