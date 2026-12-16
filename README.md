# ![MCP Handoff Ledger](assets/covers/between-hands.jpg)

MCP Handoff Ledger writes a case file for one operation: the plan of effects the operation must produce, and the signed observations of those effects. Anyone who has the file and the plan digest can check it offline.

A release worker registers a build in SQLite, then crashes. By the time the next engineer takes over, the Git release channel points to a newer build. The registry row is still there. To find out whether this build went live, the engineer checks the channel's reflog. The case file carries that evidence to the next shift, and it can also be collected fresh over MCP (Model Context Protocol).

A plan lists the effects an operation must produce. A receipt is one signed observation of one effect. Two digests pin a handoff: the plan digest says which plan and observer keys to trust, and the snapshot digest says exactly which receipts and request notes were handed over.

## What a review tells you

- **Which outcomes a witness is able to report.** Before anything runs, the plan shows for every effect what its observer cannot say. A reader of a turn log can report a repeat; a caller who holds only the reply cannot.
- **A reply acknowledges; a record confirms.** An effect seen only by the party that asked reads `acknowledged`, and the case `acknowledged_only`. `effects_confirmed` needs an observer that reads a record of the effect.
- **Whether receipts were withheld, picked, re-timed or signed again.** When a plan names a collector, receipts are numbered and linked, each answers a challenge from the collector, and the collector signs a note of every request. Of six such acts in [`tests/tamper_table.py`](tests/tamper_table.py), version 0.3.0 marks 1 and this version marks 6.

A record that was changed before the observer read it is outside what any reading can show. The guide lists [where the check's sight ends](docs/cases.md#where-the-checks-sight-ends).

## Try the release example

From the checkout, with Python 3.11 or later:

```sh
python -m pip install .
handoff-ledger example before
handoff-ledger example after
```

These commands read two cases captured on a local Git and SQLite test rig through the collector and both providers. The worker stopped just before it switched the channel in the first run, and just after the switch in the second.

| What the receiving engineer can check | [Before the switch](flightrecord/samples/before.json) | [After the switch](flightrecord/samples/after.json) |
| --- | --- | --- |
| Registry entry for the requested build | Present | Present |
| Git reflog entry for this activation | No match found | Matching entry found |
| Revision on the channel when checked | A newer build | A newer build |
| Marks on the tape | None | None |
| Case status | `open` | `effects_confirmed` |

A missing reflog entry leaves the first case open. Git history can expire. The review also prints `its witness cannot report: repeated, ruled_out` for both effects: the shipped readers say whether an entry is present and do not count entries. A source that counts its own records can report an effect as `repeated`; the [bridge example](docs/cases.md#a-source-with-no-witness-of-its-own) shows both kinds.

`handoff-ledger example before-0.3` and `after-0.3` review the same two windows as version 0.3.0 wrote them. A file from that version is read as it was read then.

![The release channel's reflog contains a matching entry only in the second run.](assets/diagrams/release-reflog.png)

## Hand a case to the next shift

![The sender pins the plan and collects signed Git and SQLite observations. The recipient verifies the receipts offline against trusted digests.](assets/diagrams/case-handoff.png)

The owner gives the recipient a digest of the plan by a route other than the file. To check exactly which receipts and request notes were handed over, the recipient also needs a snapshot digest obtained separately. Each signature identifies the key that reported a fact. The underlying service still decides who may change its state.

In the local custody queue, the outgoing engineer offers a specific revision of the case. They keep responsibility until the next engineer accepts. If another receipt or request note comes in first, the offer expires and the recipient can review the new evidence. The queue is a local SQLite file: actor names are labels and are not authenticated.

To run the handoff yourself, install Git and the optional MCP dependencies:

```sh
python -m pip install ".[mcp]"
python examples/case_handoff.py --mcp
```

The demo prints a path to an HTML queue. In the directory beside it you'll find the recipient's files, the replay reports and the SQLite custody history. The demo creates its own local identities and keys. The MCP SDK logs each request to stderr while it runs.

## Three failures, as case files

Each script runs one failure against plans that differ in who observes or in what the plan requires, and prints what each plan's review says.

```sh
python examples/bridge_retry.py     # a lost reply, a retried event, the work done twice
python examples/stale_grant.py      # a stored grant reused after the registration changed
python examples/revoked_access.py   # "revoked" answered while the grant still opens the data
```

## Guides

- To connect a source, start with the [profile and signing example](docs/cases.md#integrate-a-source) and the [connection worksheet](docs/cases.md#connection-worksheet). The [MCP guide](docs/cases.md#real-transports-and-reproducible-measurement) covers the stdio provider.
- To number receipts and note requests, see [the numbered tape](docs/cases.md#the-numbered-tape).
- To rule out an event over a time window, see [the history absence requirement](docs/cases.md#a-requirement-to-rule-out-an-occurrence-over-history).
- To take over a case, follow the [shift queue walkthrough](docs/cases.md#give-the-next-shift-the-case). For CI, see the [exit codes](docs/cases.md#first-use).
- For a file reader, use the [case schema](flightrecord/case.schema.json) and [verification rules](docs/cases.md#decision-and-interchange-rules). For an older journal, use the [v0.1 quickstart](docs/quickstart.md) or [import it](docs/cases.md#read-a-v01-recording).
- To reproduce the recorder measurements, see the [13 cases](docs/acceptance.md). The [design notes](docs/product/design.md) explain the scope of the experiment.

The Git and SQLite providers ship with this project. Results here cover the named local sources, test data and observation windows.

## Names

The project and the installed package are called MCP Handoff Ledger (`mcp-handoff-ledger`), and the command is `handoff-ledger`. The file format it reads and writes is called Flight Record: case files carry `flight-record/case-1` and the Python module is `flightrecord`.

## License

Apache License 2.0. See [LICENSE](LICENSE).
