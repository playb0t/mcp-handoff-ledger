# Number the receipts

An observer can leave a request unanswered when it dislikes the reading. It can stamp a receipt with another time, or sign its whole history again afterwards. In a plain case none of that shows. Name a collector in the plan, and each of them leaves a mark.

A collector is the party that asks. It sends a fresh challenge with every request and signs a note of what it asked and what came back. The observer numbers its receipts and links each one to the one before.

![Two notebooks side by side. The observer's receipts 01 and 03 are tied to the asker's notes 01 and 03. Receipt 02 was torn out, and the thread from the asker's note 02 hangs loose, marked unanswered. No mark appears if the source changed before the reading, if two answers were signed and one handed over, or if one person keeps both notebooks.](../assets/diagrams/two-notebooks.svg)

This page continues [Connect a source](connect-a-source.md) in a new folder with the same `jobs.jsonl` and `read_log.py`.

## 1. Name the collector in the plan

```sh
handoff-ledger keygen --out observer.pem
handoff-ledger keygen --out collector.pem
```

Save this as `plan.json`, with the two public keys in their places:

```json
{
  "id": "report-0412",
  "title": "Build the report and upload it",
  "steward": "reports-team",
  "rules": "flight-record/rules-2",
  "collectors": {"shift-collector": "COLLECTOR_PUBLIC_KEY"},
  "effects": [
    {"id": "upload", "title": "The report was uploaded", "profile": "job-log/1",
     "subject": {"job": "report-0412"}}
  ],
  "profiles": {
    "job-log/1": {
      "observers": {"log-reader": "OBSERVER_PUBLIC_KEY"},
      "witness": "actor",
      "outcomes": {"done": "confirmed", "absent": "unknown"},
      "resources": null,
      "fresh_for_ms": null
    }
  }
}
```

```sh
handoff-ledger init plan.json --out initial.json
```

The collector is part of the plan, so this is another plan digest and another case than before.

## 2. Ask as the collector

Two things are new on the line: the collector's name and key, and a `--state` file in which the observer remembers its last number.

```sh
handoff-ledger collect --bundle initial.json --anchor PLAN_DIGEST --effect upload --collector shift-collector --collector-key collector.pem --out first.json -- handoff-ledger provider initial.json --anchor PLAN_DIGEST --effect upload --kind command --observer log-reader --key observer.pem --state log-reader.state.json -- python read_log.py jobs.jsonl
handoff-ledger review first.json --anchor PLAN_DIGEST
```

```text
report-0412  effects_confirmed  |  Build the report and upload it
Steward: reports-team    As of: …
  upload  confirmed  |  resource: not_applicable  |  The report was uploaded  |  witness: actor
  upload  its witness cannot report: repeated, ruled_out
Receipts: numbered
Snapshot: … (independent pin: False)
```

For the next request, pass the case you just got (`--bundle first.json`) and write a new one (`--out second.json`). The provider keeps reading the plan from `initial.json`.

Go on from the new file after a failed request too. `collect` then ends with exit code 1, and the file it wrote holds the note. If you ask again from the older case, the note is gone and no mark shows it.

## What a mark means for you

When something does not add up, the review prints a `tape` line and the case becomes `needs_review`:

```text
  tape  log-reader  unanswered: asked at …, no receipt was accepted
```

| You see | It usually means |
| --- | --- |
| `unanswered` | The reader failed, the provider ran without `--state`, or somebody kept a reading back. The file cannot tell which. |
| `restart` | The observer lost its state file and began a new run. |
| `fork` | Two copies of an observer, or an old copy of its state file, signed in parallel. |
| `unchained` | A receipt without a number: it came from `attest`, or from a request without `--collector` and `--state`. |
| `unrequested` | The observer numbered its receipt, but the request was made without `--collector`. |

[The marks](reference/report.md#marks) has the complete list.

**A mark stays.** If one request goes unanswered and the next one succeeds, the case still says `needs_review`, because the gap is a fact about this case. Somebody has to look at it and decide. Before you put a collector into a nightly job, make sure the reader is reliable, or expect to explain its failures.

## Rules that keep the line straight

- One collector keeps one copy of the case and asks one question after another. Two copies asked by the same collector and merged later read as a fork. Give parallel branches a collector key each. Branches that ask the same observer each show a `gap` until you merge them.
- The state file belongs to the observer. It may not be the source, lie inside it or sit beside it under a name that begins with the source's name. Add `--source jobs.jsonl` to the provider's line to have this checked for a source of your own.
- Two clocks may differ by 5 seconds. A larger difference gives a `time` mark.

## What numbers do not show

Numbers separate two parties. When `collect` starts the observer itself, as on this page, one party runs both, and the numbers add nothing against that party. They also start with the request: a source that was changed before the reading leaves no trace, and neither does a reading the observer kept to itself before it answered. It can even sign two answers to one request under the same number and hand over the one it likes.

A cut at the end does not show either: without the last receipt and the last note, the rest is in order. Give the recipient the snapshot digest that `collect` printed, by another route. [Where a verdict stops](limits.md#the-numbered-receipts) has the details.
