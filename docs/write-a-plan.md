# Write a plan

You know what the operation is supposed to do, and you want the next person to be able to check it. The plan is where you say what counts as done and whose word you accept. Write it before the evidence comes in: its digest is what keeps the questions from changing afterwards.

This is a complete plan with one effect:

```json
{
  "id": "report-0412",
  "title": "Build the report and upload it",
  "steward": "reports-team",
  "rules": "flight-record/rules-2",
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

[Connect a source](connect-a-source.md) uses it as it stands. The sections below are the decisions behind it. [Case file](reference/case-file.md#plan) lists every field.

## Name each effect as an event

Write the effect as the thing that can happen: "The report was uploaded", "An error was logged". `confirmed` will then always mean "this happened". With an effect called "No errors", `confirmed` would have to mean that something did not happen, and sooner or later somebody reads it the wrong way round.

Give the `subject` enough to tell this operation from every other one: the job ID, the repository, the account. Values are text, so write `"3"` and not `3`.

## Choose what the effect requires

| You want to know | `requires` | The answer comes from |
| --- | --- | --- |
| whether something happened, at least once | leave it out | the events observers report |
| how things stand at the time of the review | `"state"` | the latest reading of the state, while it is fresh |
| that something did not happen during a stretch of time | `"history-absence-v1"` | a search that covered the whole stretch |

"The grant was revoked" and "the grant opens nothing" are different requirements. `python examples/revoked_access.py` runs a service that answers "revoked" and deletes only its own record, while the system that honours the grant still accepts it:

| The plan asks | The effect comes out | The case |
| --- | --- | --- |
| the caller, whether it got the answer "revoked" | `acknowledged` | `acknowledged_only` |
| the honouring system, for an event | `unknown` | `open` |
| the honouring system, for the state | `ruled_out` | `needs_review` |

### A state

A state requirement needs two more things in its profile. `resources` maps what the source says now to `matches`, `different` or `unknown`. `fresh_for_ms` says how long such a reading counts. This plan asks whether a gate still refuses a revoked key:

```json
{
  "id": "key-7-revoked",
  "title": "Revoke access key 7",
  "steward": "access-team",
  "rules": "flight-record/rules-2",
  "effects": [
    {"id": "refused", "title": "The gate refuses key 7", "profile": "gate-check/1",
     "requires": "state", "subject": {"key": "key-7", "gate": "billing-api"}}
  ],
  "profiles": {
    "gate-check/1": {
      "observers": {"gate-reader": "OBSERVER_PUBLIC_KEY"},
      "witness": "independent",
      "outcomes": {"checked": "unknown"},
      "resources": {"refused": "matches", "accepted": "different"},
      "fresh_for_ms": 60000
    }
  }
}
```

The reader tries the key and prints `{"outcome": "checked", "resource": "refused"}` or the same with `accepted`. The first gives `confirmed`, the second `ruled_out`.

The answer is about the moment of the review. Here it is gone 60 seconds after the reading: the effect goes back to `unknown` and the case to `open`. That goes for a bad answer too: a key that was still accepted reads `unknown` once the minute is over. The signed reading stays in the file. Choose `fresh_for_ms` so that the recipient has time to look, or let them ask the observer again.

### An event that should not have happened

Ruling an event out has its own page: [Rule out an event](rule-out-an-event.md).

## Choose the witness

Every profile declares how its observer stands to the system that performed the effect.

| `witness` | The observer is | A positive report gives |
| --- | --- | --- |
| `independent` | a separate system of record | `confirmed` |
| `actor` | the performing system, reading its own record | `confirmed` |
| `caller` | the party that asked for the effect and knows only what came back | `acknowledged` |

"The call returned 200" is a caller's view. In `python examples/bridge_retry.py` a chat bridge loses a reply, the platform delivers the event again, and the bridge runs the work twice:

| Who witnesses the work | The effect comes out | The case |
| --- | --- | --- |
| the bridge, from its own log | `repeated` | `needs_review` |
| only the platform that received the reply | `acknowledged` | `acknowledged_only` |

The platform saw one reply. Nothing it holds can show that the work ran twice, and the case says no more than that.

The class is your statement. The tool checks that it is one of the three and cannot check that it is true.

## Translate the source's words

`outcomes` maps the codes your reader prints to the outcomes of a case.

| Map a code to | When the source shows |
| --- | --- |
| `confirmed` | a record that the effect occurred for this subject |
| `repeated` | by its own count, that it occurred more than once |
| `ruled_out` | a definite no that later events cannot turn around, such as "cancelled before it started" |
| `pending` | that it is under way |
| `unknown` | anything weaker, including an empty search |

An empty search is `unknown`, because the record may have expired or may arrive later. The one exception is `history-absence-v1`: there an empty search of the whole window may be mapped to `ruled_out`, and the signed coverage travels with it. A connection error is not a code at all. Let the reader fail: no receipt is written, and a [collector](number-receipts.md) records that its request went unanswered.

Counting is the source's job. The review does not add receipts up. There is no outcome called "once": when a code for `repeated` is mapped and the source counted one, the effect is `confirmed`, and `repeated` is absent from the line `its witness cannot report`. That is as good as the record your observer reads.

## Ask the plan what it cannot tell you

A plan shows its own blind spots before any evidence exists. Review the empty case:

```sh
handoff-ledger init plan.json --out initial.json
handoff-ledger review initial.json --anchor PLAN_DIGEST
```

```text
report-0412  open  |  Build the report and upload it
Steward: reports-team    As of: …
  upload  unknown  |  resource: not_applicable  |  The report was uploaded  |  witness: actor
  upload  its witness cannot report: repeated, ruled_out
Receipts: empty
Snapshot: … (independent pin: False)
```

If a double upload would hurt, this plan is the wrong one, and you know it before the first job runs.

## Plan for changes

The digest covers the whole plan, observer keys included. A new key, a new effect or a corrected mapping makes a new plan and a new case. Receipts signed under the old plan stay with the old one. [Keep it running](operate.md#keys) says what that means when a key is lost.
