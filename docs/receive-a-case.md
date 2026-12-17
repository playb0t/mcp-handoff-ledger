# Receive a case

Somebody handed you a case file, and you have to decide whether the work is done, whether to go on with it, or whom to ask. You need the file, the `handoff-ledger` command ([install](start.md#install)) and the digest of the plan.

The commands below use the bundled case, so you can run them as they stand:

```sh
handoff-ledger example after --out received.json
```

## 1. Get the digests by another route

Ask the owner of the plan for its digest. Take it from a ticket, a call, a repository you already trust: anything but the file itself and the message it came in. Ask whoever made the last reading for the digest of the whole file too. It shows that nothing was cut off on the way to you. From the sender it shows only that you hold the file they sent.

A digest you copied from the file only shows that the file agrees with itself.

## 2. Check the file

```sh
handoff-ledger review received.json --anchor sha256:7614dd63c0efa50776d270638cff01cc92e57bfaea047afe758d259da481d65d --snapshot sha256:cff96ccfcc29452140c881e9ee87b1e8f2542d1739376b8c52745f4f4f2cb837
```

If the command refuses the file, stop here. [When a command refuses](reference/commands.md#when-a-command-refuses) says what each message means.

## 3. Read the status, then the effects

| Status | What it tells you | What to do next |
| --- | --- | --- |
| `effects_confirmed` | For every effect in the plan, an observer the plan names reported that it happened, or that the state was as required. | Read the list of effects and the `resource` column: `different` means that things have moved on since. If both cover what you care about, go on. |
| `acknowledged_only` | Somebody got a reply saying so. No record of the effect has been read. | Ask the steward for a reading from the system that holds the record. If the plan does not name an observer for it, that takes a new plan and a new case. |
| `open` | At least one effect has no answer, or an observer left a stretch of history uncovered. | Find the effect that is `unknown` or `pending`, or the `history gap` line. Ask the steward for a fresh reading, or look at the source yourself. |
| `needs_review` | Something happened twice, was definitely ruled out or is contradictory, or the receipts do not add up. | Find the line that says so and take it to the steward. The decision is a person's, and the case has no field for it: write it where your team keeps such decisions. |

`unknown` is not a no. It means that nothing signed so far settles the question. Running the operation again because an effect is `unknown` is how one release becomes two.

If the plan asks about something that should *not* have happened, `needs_review` with a `ruled_out` effect is the good result, and `effects_confirmed` is the bad one: [read the effect, not the status](rule-out-an-event.md#read-the-effect-not-the-status).

## 4. See what the file cannot tell you

Four kinds of line name the limits of this particular file.

| Line | Meaning |
| --- | --- |
| `its witness cannot report: repeated` | This observer has no way to say "twice". If a repeat matters to you, ask a source that counts. |
| `history gap …` | The observer did not cover the whole of this stretch of history, and says why. The line names the stretch that was asked for, not the part that was missed. |
| `later receipt …` | The file holds a receipt dated after your review. It was left out of the answers. A clock is wrong, or somebody dated it ahead: ask the steward. |
| `tape … missing:`, `unanswered:`, `restart:` and others | The numbered receipts have a hole or an inconsistency. [What a mark means for you](number-receipts.md#what-a-mark-means-for-you) explains the common ones, [the marks](reference/report.md#marks) lists all of them. |

A value in the `resource` column is a reading of how things stood at one moment. When it is older than the plan allows, it reads `unknown`, and only a fresh reading can change that.

## 5. Take it over

The queue keeps track of who holds a case. It is one SQLite file on your machine.

```sh
handoff-ledger queue --db shift.sqlite import received.json --anchor sha256:7614dd63c0efa50776d270638cff01cc92e57bfaea047afe758d259da481d65d --snapshot sha256:cff96ccfcc29452140c881e9ee87b1e8f2542d1739376b8c52745f4f4f2cb837
handoff-ledger queue --db shift.sqlite offer after_activation --actor release-engineering --to on-call --revision 1
handoff-ledger queue --db shift.sqlite accept after_activation --actor on-call --revision 2
```

```text
{"id": "after_activation", "revision": 1, "owner": "release-engineering", "offered": null}
{"id": "after_activation", "revision": 2, "owner": "release-engineering", "offered": "on-call"}
{"id": "after_activation", "revision": 3, "owner": "on-call", "offered": null}
```

The first owner is the plan's steward. The offer is the owner's to make, the acceptance yours, and the outgoing owner stays responsible until you accept. Every step names the revision it acts on, so an offer made before new evidence arrived cannot be accepted by mistake: a new receipt or request note raises the revision and withdraws the offer.

See what you hold, as JSON or as a page you can open offline. The page shows statuses and history gaps but no marks; for those, use the JSON or `review`:

```sh
handoff-ledger queue --db shift.sqlite list --owner on-call
handoff-ledger queue --db shift.sqlite list --owner on-call --html shift.html
handoff-ledger queue --db shift.sqlite history after_activation
```

## 6. Pass it on

```sh
handoff-ledger queue --db shift.sqlite export after_activation --out onward.json
```

The output repeats both digests. Send the file, and let the recipient get the plan digest from the owner of the plan, as you did. The file carries the evidence and the original steward. The history of who held the case stays in your queue.

## What the queue does not check

Names such as `on-call` are labels. The queue does not authenticate them, and anyone who can write to the SQLite file can change it. The HTML page shows titles, owners and effect descriptions in clear text, which may be enough to identify an incident.
