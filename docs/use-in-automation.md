# Use a case in automation

A pipeline or an agent holds a case file and has to go on, stop or call somebody. This page shows what to test, and which tests mislead.

## Exit codes

| Code | `handoff-ledger review` |
| ---: | --- |
| 0 | The file was checked. **The verdict can still be `open` or `needs_review`.** |
| 1 | The file was refused: a wrong digest, a bad signature, a field that does not belong. |
| 2 | The command could not run: a missing file, a missing extra, wrong options. |
| 3 | With `--require-complete`: checked, and the status is not `effects_confirmed`. With `--require-ruled-out`: checked, and the event is not ruled out. |

Without `--require-complete`, exit 0 says nothing about the operation.

## Act when everything happened

```sh
handoff-ledger review received.json --anchor PLAN_DIGEST --snapshot SNAPSHOT_DIGEST --require-complete
```

Exit 0 means that every effect in the plan is `confirmed`. Store the plan digest in your pipeline's own configuration. A pipeline that reads the digest out of the file it checks accepts any plan.

`acknowledged_only` gives exit 3: a reply is not a record. The exception is a file from version 0.3.0 or earlier, whose `receipt_form` is `legacy`. There a reply counts as `confirmed` and gives exit 0.

## Act when something did not happen

Here `--require-complete` gives the opposite of what you want: it succeeds when the event *did* happen. Name the effect that has to be ruled out instead:

```sh
handoff-ledger review CASE --anchor PLAN_DIGEST --snapshot SNAPSHOT_DIGEST --require-ruled-out EFFECT
```

Exit 0 means that the event is ruled out for the window and the question in the plan, and that nothing is left open. Every observer who looked has to have read the whole window in its own latest check and ruled the event out. There is no mark, no history gap for this effect, and no receipt about it that is dated after the review. Otherwise the exit code is 3, and standard error says why:

| Reason | What to do |
| --- | --- |
| `the outcome is unknown` | Read further and ask again. |
| `the latest check does not rule it out for …` | Ask the observer it names to read the whole window. |
| `the outcome is confirmed` | The event happened. Reading further will not help. |
| anything else | Have a person look at the case. |

The plan digest fixes the window and the question, so keep the digest of the plan you mean in your own configuration. The command refuses to run without the snapshot digest, because a receipt could otherwise be cut out of the file unseen. Read [what this cannot show](rule-out-an-event.md#what-this-cannot-show) before you let anything irreversible depend on it.

## Read the JSON

`review --json` prints one object. The fields most scripts need:

| Field | Use |
| --- | --- |
| `status` | the sum over all effects |
| `effects[].id`, `effects[].outcome` | the answer to one question |
| `effects[].resource` | the state at the last reading, or `unknown` when that reading is too old |
| `tape` | marks on the numbered receipts; an empty list means none |
| `history_gaps` | present only when an observer left a stretch uncovered |
| `later_receipts` | present only when the file holds receipts dated after the review; they are left out of the effects |
| `snapshot_pinned` | whether you supplied the snapshot digest |

[Report](reference/report.md) describes every field. To replay an old decision, take the file as it was then and pass the time of the decision with `--at`. States are judged as of that time. A newer file does not do: its receipts from later are left out, but a collector's note dated after the review gets a `time` mark.

## Let an MCP client read a case

```sh
handoff-ledger serve received.json --anchor PLAN_DIGEST --snapshot SNAPSHOT_DIGEST
```

This starts an MCP server on standard input and output and needs the `[mcp]` extra. It loads and checks one file at start and offers three read-only tools:

| Tool | Returns |
| --- | --- |
| `case_manifest` | the plan, the order of the receipts, the request notes and the snapshot digest |
| `get_receipt(receipt_id)` | one signed receipt |
| `review_case(as_of)` | the same report as `review --json` |

An agent that calls `review_case` trusts the server it is talking to. One that wants to check for itself rebuilds the file from the other two tools and reviews it locally; [`examples/mcp_receive.py`](../examples/mcp_receive.py) does that.

## What a case does not authorize

`confirmed` says that something happened. It does not say that the next step is allowed, that the world has not changed since, or that nobody else is acting on the same case. Keep those checks where the change is made.
