# Report

`handoff-ledger review` prints a short text. With `--json` it prints everything as one object, and the MCP tool `review_case` returns the same one. This page lists the fields and the exact rules behind the words. New versions may add fields, so ignore the ones you do not know.

| Field | Meaning |
| --- | --- |
| `case`, `title`, `steward` | taken from the plan |
| `as_of` | the time of the review; receipts that became available later do not count towards the effects, while marks are worked out over the whole file |
| `status` | [the sum over all effects](#status) |
| `effects` | [one entry per effect](#effects), in the order of the plan |
| `blind` | [what the observers cannot report](#blind) |
| `tape` | [marks on the numbered receipts](#marks); empty when there are none |
| `receipt_form` | [how the receipts are written](#receipt-form) |
| `history_gaps` | [stretches an observer left uncovered](#history-gaps); absent when there are none |
| `later_receipts` | receipts dated after the review, each with `effect`, `observer`, `at` and its ID as `evidence`; they are in the file and do not count towards the effects; absent when there are none |
| `snapshot` | the digest of the file that was reviewed |
| `snapshot_pinned` | `true` when you supplied the snapshot digest |

`queue list` prints the same objects with `owner`, `offer` and `revision` added. `example --json` adds `anchor`, the plan digest.

## Effects

| Field | Meaning |
| --- | --- |
| `id`, `title`, `witness` | taken from the plan |
| `outcome` | [the answer](#outcome) |
| `outcome_as_of` | the time of the newest reading the answer rests on, or `null` |
| `resource` | [how the state stood](#resource) at the latest reading |
| `resource_as_of` | the time of that reading, or `null` |
| `resource_reason` | why `resource` has its value |
| `outcome_evidence`, `resource_evidence` | the IDs of the receipts behind each answer; for a `conflict`, those of both sides |
| `evidence` | the IDs of all receipts about this effect |

Under `history-absence-v1` there are four more:

| Field | Meaning |
| --- | --- |
| `history_absence_subject` | the window and the `request_binding` from the plan |
| `coverage_admits_absence` | `true` when the latest signed coverage is enough to rule the event out; it can be `true` while the outcome is `confirmed` |
| `unsettled_observers` | observers whose own latest check does not rule the event out over the whole window, whatever the others found; empty when there are none |
| `history_absence_response_digests` | the `response_sha256` facts from the latest check behind a `ruled_out`; only values of 64 lowercase hex digits, without `sha256:` |

## Outcome

For an event, all receipts about the effect count, whatever their order. The first line that applies gives the outcome.

| Outcome | When |
| --- | --- |
| `conflict` | some receipts say `ruled_out` while others say `confirmed` or `repeated` |
| `repeated` | a receipt says `repeated` |
| `confirmed` | a receipt says `confirmed` |
| `ruled_out` | a receipt says `ruled_out` |
| `pending` | the latest reading says `pending` |
| `unknown` | anything else |

Three rules change the result, in this order:

- With `"requires": "state"` the outcome follows the state: `matches` gives `confirmed`, `different` gives `ruled_out`, `conflict` stays `conflict`, and everything else is `unknown`.
- A `confirmed` from a `caller` becomes `acknowledged`.
- With `history-absence-v1`, `ruled_out` becomes `unknown` when the latest coverage is not enough. If several observers checked at the same moment, all of them have to have covered the window.

## Resource

| `resource` | `resource_reason` | When |
| --- | --- | --- |
| `matches`, `different` or `unknown` | `profile_mapping` | what the latest reading maps to |
| `conflict` | `inconsistent_observations` | two readings from the same latest moment disagree |
| `unknown` | `expired_observation` | the latest reading is older than `fresh_for_ms` allows |
| `unknown` | `no_observation` | nobody has read the state |
| `not_applicable` | `profile_has_no_resource` | the profile has no state to read |

## Status

The first line that applies gives the status.

| Status | When |
| --- | --- |
| `needs_review` | an outcome is `conflict`, `repeated` or `ruled_out`, or a `resource` is `conflict`, or there is a mark |
| `open` | there is a history gap |
| `effects_confirmed` | every outcome is `confirmed` |
| `acknowledged_only` | every outcome is `confirmed` or `acknowledged` |
| `open` | anything else |

## Blind

One entry per effect, worked out from the plan alone. `cannot_report` lists the outcomes among `confirmed`, `repeated` and `ruled_out` that no code in the profile maps to. For a state it lists `resource:matches` or `resource:different`. `reply_only` is `true` for a `caller`. The text output prints it as `its witness cannot report: …`.

## Marks

Each entry in `tape` has an `observer`, a `kind` and a `detail`. For the three `note_` marks, `observer` holds the collector's name. Every mark makes the status `needs_review`.

| Mark | What the file shows |
| --- | --- |
| `unanswered` | a request for which no receipt was accepted |
| `missing` | a note names a receipt that is not in the file |
| `gap` | a number within a run is not in the file |
| `restart` | the observer began a new run; the detail says whether it named the receipt before |
| `fork` | two receipts carry one number, or two follow the same receipt |
| `broken_link` | a receipt does not name the one before it, or the one before a new run is not in the file |
| `unchained` | a receipt without a number, under a plan that names a collector |
| `unrequested` | a numbered receipt without a request note, under a plan that names a collector |
| `challenge` | the accepted receipt does not answer this request, or answers two |
| `head` | the accepted receipt does not come after the one the collector held |
| `time` | a receipt is stamped outside its request, a reading is older than its request, or a note is dated after the review |
| `note_gap`, `note_fork`, `note_link` | the same faults in the collector's own notes |

Comparisons of time allow 5 seconds between two clocks.

## History gaps

Each entry repeats the signed coverage (`from_at`, `through_at`, `checked_at`, `status`, `reason`, and under `history-absence-v1` also `intervals` and `truncated`) and adds the `effect`, the `observer` and the receipt's ID as `evidence`. A gap closes when the same observer later reports `complete` for the same effect and exactly the same stretch.

## Receipt form

| Value | Meaning |
| --- | --- |
| `empty` | no receipts yet |
| `numbered` | every receipt has a number |
| `unnumbered` | none has |
| `mixed` | some have |
| `legacy` | the plan has no `rules`: a file from version 0.3.0 or earlier |

## What the text output leaves out

The text does not show the times of the readings, `coverage_admits_absence`, the evidence IDs or the reason behind a `resource`. Apart from `response_sha256`, neither form shows the `facts` of a receipt; read them in the case file. It never shows the plan digest, and neither does the JSON: you brought that one yourself. The bundled examples are the exception and print it.
