# ![MCP Handoff Ledger](assets/covers/between-hands.jpg)

An agent reads one page of a log, sees no error and reports a clean hour. The hour had more entries than the page. The next agent reads the report and goes ahead.

MCP Handoff Ledger keeps "I saw none" apart from "there were none". It turns one operation into a case file that says what the operation was meant to cause, who may speak about it, and what each of them saw, with their signatures. Whoever takes over checks the file offline and gets an answer for every effect.

It is for people who write the acceptance and retry logic around agents, and for whoever is on call after them.

![One page holds 100 of 120 entries and shows no errors. Two histories fit what was read, so the case says unknown and Ledger will not sign "no error". Reading on gives ruled_out when the last 20 entries are clean, and confirmed when entry 111 is an error.](assets/diagrams/two-worlds.svg)

The same thing as a run, two logs of one hour, each read twice:

```text
log      read         the reader saw   was an error logged?
quiet    100 of 120   no error         unknown
failing  100 of 120   no error         unknown
quiet    120 of 120   no error         ruled_out
failing  120 of 120   an error         confirmed
```

Both logs start with the same 100 entries. The reader that stopped there saw no error in either, and the case says `unknown` for both, because the page ended before the hour did. Read to the end, one log gives `ruled_out` and the other `confirmed`.

## What a case can answer

| You need to know | The case answers |
| --- | --- |
| Did the build go live, or was it only registered? | each effect separately: `confirmed` or `unknown` |
| Did the job run twice? | `repeated`, when the source counts its own runs |
| Does the revoked key still open the door? | from a fresh reading of the system that honours the key |
| Was there no error, or did nobody read far enough? | with `history-absence-v1`: `ruled_out` only when an observer signed that it searched the whole window |
| Did the observer hand over every reading it was asked for? | with numbered receipts and a collector: a mark for a request without an answer and for a receipt taken out of the middle; a cut at the end shows against the digest of the whole file |

A case also says what it cannot tell you, before anything has run. The party that only got a reply has no word for "twice":

![A job ran twice and two witnesses look at it. The caller's dial ends at "got a reply", so the case says acknowledged. The actor's dial has once and twice, its needle points at twice, and the case says repeated.](assets/diagrams/blind-spots.svg)

## Try it

You need Python 3.11 or later. Install the release from this repository; the package is not on PyPI.

```sh
python -m pip install https://github.com/playb0t/mcp-handoff-ledger/releases/download/v0.7.0/mcp_handoff_ledger-0.7.0-py3-none-any.whl
handoff-ledger example before
handoff-ledger example after
```

The two bundled cases are one release, cut off at two moments. A worker registered a build in SQLite and then stopped, just before it switched the Git release channel in one run and just after in the other. When the next shift looks, both channels point at a newer build. The channel's history tells the two runs apart, and the case carries that reading along.

| | Stopped before the switch | Stopped after the switch |
| --- | --- | --- |
| Build registered | `confirmed` | `confirmed` |
| Build activated at least once | `unknown` | `confirmed` |
| The case | `open` | `effects_confirmed` |

[Get started](docs/start.md) goes through this output line by line. The table of the two logs at the top comes from `python examples/log_window.py`. Run it from a checkout of the repository once the package is installed.

## How it works

![The plan owner pins a plan. Source observers sign receipts, which travel in the case file. The next engineer checks the case offline. The digest of the plan goes from the plan owner to the next engineer by a separate route.](assets/diagrams/case-handoff.svg)

1. **Plan.** The owner lists the effects to establish and the public key of every observer that may speak about them. The recipient gets the digest of the plan by a route other than the file.
2. **Receipts.** Each observer reads its own source and signs what it found. For a search over a stretch of time it also signs how far it read.
3. **Review.** `handoff-ledger review` checks the signatures against the plan and works out an outcome for every effect. It needs no network and no access to the sources.

Readers for Git and SQLite come with the package. Any program that prints one JSON object can read a source of your own. Observers are asked over MCP (Model Context Protocol), and a finished case can be served to an MCP client read-only.

## Decision Reconciliation v0.1 (experimental)

[Reconcile decisions](docs/decision/README.md) checks a separate, normalized decision document against recorded effects. The tutorial shows why two orders can each be uncertain while a discrepancy is already certain overall. Use `reconcile` to check those decisions. The existing `review` command keeps its original meaning.

## What it does not do

- It does not run, retry or block anything. It weighs evidence, and your code or your colleague decides.
- If one system holds the whole history and you can ask it, ask it. A case is for answers that are spread over several owners, or that somebody has to check later without access.
- A signature shows who reported. If a source holds more than it returned, the file cannot tell you.
- The results in this repository come from local sources and test data. The project knows of no observer that somebody else maintains.

The full list is in [Where a verdict stops](docs/limits.md).

## Documentation

| I want to | Page |
| --- | --- |
| run the examples and understand what they print | [Get started](docs/start.md) |
| check a case I was sent, and take it over | [Receive a case](docs/receive-a-case.md) |
| put my own system's record into a case | [Connect a source](docs/connect-a-source.md) |
| rule an event out over a stretch of time | [Rule out an event](docs/rule-out-an-event.md) |
| let a pipeline or an agent act on a case | [Use a case in automation](docs/use-in-automation.md) |
| look up a command, a field or a status | [Commands](docs/reference/commands.md) · [Case file](docs/reference/case-file.md) · [Report](docs/reference/report.md) |
| decide whether to rely on it | [Where a verdict stops](docs/limits.md) · [Check the claims](docs/check-the-claims.md) |

[All pages](docs/README.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

## Names

The project and the package are called MCP Handoff Ledger (`mcp-handoff-ledger`), and the command is `handoff-ledger`. The file format is called Flight Record: case files carry `flight-record/case-1`, and the Python module is `flightrecord`.

## License

Apache License 2.0. See [LICENSE](LICENSE).
