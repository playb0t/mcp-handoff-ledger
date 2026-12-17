# Where a verdict stops

Read this page before you let a decision depend on a case. It says what a review establishes, whose word it rests on, and what it cannot know.

## What a review establishes

For someone who holds the plan digest from a source they trust:

- the plan in the file is the agreed one: changing any field of it would change the digest;
- every receipt was signed with the key of an observer the plan allows to speak about that effect, and was not changed afterwards;
- the outcomes follow from the receipts by the published rules, and everybody who checks the same file for the same time gets the same ones;
- with the snapshot digest as well: the file holds exactly the receipts that were handed over.

## Whose word it rests on

| You rely on | For |
| --- | --- |
| the owner of the plan | asking the right questions, naming the right observers, and declaring honestly how each one stands to its source |
| each observer | reading the source it claims to read and reporting what it found |
| each source | holding a correct record and returning it in full |
| the route of the digests | being a different one from the route of the file |

A signature shows which key reported. It does not show that the report is true.

## What it cannot know

**What the source did not show.** If a record was changed before it was read, or the source returned less than it held, the receipt carries that forward. This also holds for a source everyone trusts: a log store can accept an entry before its queries show it.

**Whether the reader opened the right source.** The plan names the subject, and for a ruled-out event a digest of the question. Only the reader can compare them with what it really opened.

**What nobody was asked.** A case is silent about every effect that is missing from its plan.

**What an observer has no words for.** The review prints `its witness cannot report: …` for each effect. An observer that can only say "found" or "not found" will never report a repeat.

**When a reading was really taken.** The observer writes the times in its receipts. Only a collector's note holds them against a second clock.

**What happened afterwards.** An event stays `confirmed` unless a later receipt contradicts it or reports a repeat. A state is as old as its last reading, and the report says when that was.

## The numbered receipts

When a plan names a [collector](number-receipts.md) and you trust that collector, the file also shows every request the collector noted, answered or not; that no note was taken out of the middle; that the receipts are numbered without holes; and that each one answers its own request and is dated, by the observer, no more than 5 seconds before it. The `checked_at` of a history coverage is not compared with the request.

It does not show:

- anything against a party that runs both the observer and the collector, which is the case when `collect` starts the observer itself;
- a reading the observer took and kept to itself, even a second signed answer to the same request;
- a request the collector did not note;
- that notes were cut from the end of the file, unless you hold a snapshot digest. A collector that goes on from the shortened file uses the same numbers again, so its later notes do not show the cut.

## What it does not do

It does not prevent a second run, undo a first one, lock anything or grant permission to act. It does not encrypt: everything in a case file is in clear text, facts and subjects included, and the queue's HTML page shows titles and owners. It does not authenticate the names in the queue.

## What has been tried

The results in this repository come from local Git, SQLite and log files, from simulated services and from MCP over standard input and output between processes on one machine. The automated checks run on Ubuntu and Windows with Python 3.11 and 3.13. The project knows of no observer that somebody else maintains and of no use in a production incident.

## Report a flaw

If you can make the review accept something this page says it refuses, please report it privately, as [SECURITY.md](../SECURITY.md) describes. For everything else there are [issues](https://github.com/playb0t/mcp-handoff-ledger/issues).
