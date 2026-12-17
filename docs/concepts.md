# How a case works

You want to know what an operation really did, and you were not there. A case holds the question, the signed answers and the rules for weighing them. This page defines the words in the order you meet them.

## The words

**Operation.** Something an agent or a job did that has consequences in other systems: a release, a nightly upload, a revoked key.

**Effect.** One consequence you want established: "the build is registered", "the key opens nothing". An operation usually has several, and each gets its own answer.

**Source.** The system whose record shows the effect: a registry table, a Git history, a job log.

**Observer.** Whoever reads a source and signs what it found. An observer is known by its key.

**Plan.** The list of effects with the exact subject of each, and the public key of every observer that may speak about them. The owner writes it before the evidence comes in. Any change to the plan changes its digest.

**Profile.** The part of a plan that describes one kind of observer: its keys, how it stands to the system it reads, and how the source's own words translate into outcomes. For the registry observer, `row_matches` means `confirmed`.

**Witness.** How an observer stands to the system that did the work: a separate system of record (`independent`), the performing system reading its own record (`actor`), or the party that asked and only heard back (`caller`). The plan states it for every profile.

**Receipt.** One signed reading: what was found, when it was read, about which effect and under which plan.

**Collector.** The party that asks the observers. Naming one is optional. A collector signs a note of every request, so a reading that was asked for and never handed over leaves a trace.

**Case file.** The plan, the receipts and the request notes in one JSON file. The plan names a **steward**, the person or team responsible for the case.

**Review.** The check that turns a case file into answers. It runs offline and gives the same result to everyone who holds the same file, the same digests and the same review time.

## One case from end to end

This is the bundled case you can print with `handoff-ledger example after`.

1. Release engineering writes a plan with two effects: the build is registered, and the build was activated on the release channel at least once. The plan names one observer for the SQLite registry and one for the Git channel.
2. The release worker registers the build, switches the channel and stops before it can say so. Later a newer build goes out on the same channel.
3. A collector asks the registry observer. It finds the row and signs `row_matches`.
4. The collector asks the channel observer. Looking only at where the channel points now, it sees another build and signs `unresolved`.
5. The collector asks again, this time with the channel's history. The observer finds the entry for this release and signs `activation_recorded`.
6. The on-call engineer gets the file, and the two digests by another route. The review says `effects_confirmed`: both effects happened. It also says the channel has moved on.

The engineer needed no access to the registry or to the repository.

## What an effect can come out as

| Outcome | What has been shown |
| --- | --- |
| `confirmed` | An observer that reads a record of the effect reported that it happened. |
| `acknowledged` | Only the party that asked for the effect has spoken. It got a reply, and a reply is all it can show. |
| `pending` | The latest report says the effect is under way. |
| `repeated` | The source's own count shows the effect more than once. |
| `ruled_out` | An observer reported a definite no. |
| `unknown` | Nothing signed so far settles it. |
| `conflict` | Signed reports contradict each other. |

The three kinds of question give answers that age differently:

![Three answers over time. An event stays confirmed, also after a later search found nothing. A state is confirmed for 60 seconds and then unknown. An absence is ruled_out until a later read that was cut short makes it unknown, or a report of an error in the window makes it a conflict.](../assets/diagrams/answers-age.svg)

An effect is an event unless the plan says otherwise: it happened or it did not, and a later reading that finds nothing does not undo it. A plan can also ask about a **state** at the time of the review ("the key opens nothing"), or ask to **rule an event out** over a stretch of time ("no error was logged between 10 and 11"). [Write a plan](write-a-plan.md) explains how to choose.

## What the case comes out as

The status sums up the effects. The first line that applies wins.

| Status | When |
| --- | --- |
| `needs_review` | An effect is `conflict`, `repeated` or `ruled_out`, or two readings of a state disagree, or there is a mark: a request went unanswered, or receipts and request notes do not add up. |
| `open` | An observer reported that it could not cover a stretch of history, and it has not closed that gap since. |
| `effects_confirmed` | Every effect is `confirmed`. |
| `acknowledged_only` | Every effect is `confirmed` or `acknowledged`. |
| `open` | Anything else. |

Read the status as "did everything in the plan happen". When the plan asks about something you hoped would *not* happen, `effects_confirmed` is the bad news. [Rule out an event](rule-out-an-event.md#read-the-effect-not-the-status) shows what to read instead.

## Two digests

| Digest | Who gives it to you | What it settles |
| --- | --- | --- |
| of the plan (`--anchor`) | the owner, by a route other than the file | that the questions and the list of observers are the agreed ones |
| of the snapshot (`--snapshot`) | whoever made the last reading, by a route other than the file | that no receipt was cut off or added since |

Without the first one a review does not run. Without the second one it runs and prints `independent pin: False`.

## What the words do not say

`confirmed` means that an observer named in the plan signed for it. It does not mean the source was right, and it does not permit anybody to do anything. [Where a verdict stops](limits.md) draws the line.
